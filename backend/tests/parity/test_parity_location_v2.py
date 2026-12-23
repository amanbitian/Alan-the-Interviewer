"""Parity fuzz: scoring/LocationV2.ts and LocationV2Extractor.ts vs the Python port.

Every exported table and function of LocationV2.ts (timezone tolerance
tables, `utcOffsetHours`, the country / zone helpers, the five-problem
classifier, the profile-country picker, the M5 block builder) and of
LocationV2Extractor.ts (user message, answer normaliser, and the class end to
end with a fake brain) runs on BOTH sides: the ORIGINAL TypeScript under
Node, and the port.

Clock: LocationV2 reads `new Date()` for every offset. The TS side runs
through tools/ts_parity/shims/location_v2Shim.ts, which pins the clock (or
passes an explicit `when`); the Python side pins `location_v2._now`. So the
classifier is compared at FIXED instants, including DST edges.

Timezone data: Node reads offsets from its bundled ICU, Python from the
IANA database on this machine — two releases of the same data. The instants
are therefore drawn from a window both releases describe identically
(2005-01 … 2023-03), and the few zones whose history was rewritten by later
tzdata releases are left out (`TZDATA_DRIFT`). Zone-name RESOLUTION (case
folding, aliases, ICU's legacy ids, junk) is compared for every name.
"""
from __future__ import annotations

import copy
import dataclasses
import itertools
import json
import random
import string
import zoneinfo
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator, Optional

import pytest

from buddy.services.buddy.brain import location_v2_extractor as ex
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs
from buddy.services.buddy.brain.prompt_store import SystemPromptConfig
from buddy.services.buddy.brain.scoring import location_v2 as lv
from tests.parity.m5_bridge import js_normalize, py_run, ts_const, ts_run
from tests.parity.ts_bridge import requires_ts, ts_call_batch

MOD = "server/services/alan/brain/scoring/LocationV2"
EXT = "server/services/alan/brain/LocationV2Extractor"
SHIM = "location_v2Shim"
N = 600
MISSING = object()
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _ms(*ymdhms: int) -> int:
    return int((datetime(*ymdhms, tzinfo=timezone.utc) - EPOCH).total_seconds() * 1000)


def _dt(ms: int) -> datetime:
    return EPOCH + timedelta(milliseconds=ms)


#: Both tz database releases agree inside this window (see module docstring).
WINDOW = (_ms(2005, 1, 1), _ms(2023, 3, 1))

#: Zones whose data differs between Node 20's ICU (tzdata 2023c) and a current
#: IANA release INSIDE the window: Vostok / Casey were rewritten in 2023d,
#: Choibalsan was merged into Ulaanbaatar in 2024b, Coyhaique was created in
#: 2025b (unknown to that ICU). A data difference, not a port difference.
TZDATA_DRIFT = frozenset({"Antarctica/Vostok", "Antarctica/Casey", "Asia/Choibalsan", "America/Coyhaique"})

#: DST-sensitive instants: both hemispheres in and out of DST, and the second
#: before / at the US, EU, Australian and NZ switches.
EDGE_INSTANTS = [
    _ms(2020, 1, 15, 12), _ms(2020, 7, 15, 12),
    _ms(2020, 3, 8, 6, 59, 59), _ms(2020, 3, 8, 7, 0, 0),      # US spring forward (New York)
    _ms(2020, 11, 1, 5, 59, 59), _ms(2020, 11, 1, 6, 0, 0),    # US fall back
    _ms(2021, 3, 28, 0, 59, 59), _ms(2021, 3, 28, 1, 0, 0),    # EU spring forward
    _ms(2021, 10, 31, 0, 59, 59), _ms(2021, 10, 31, 1, 0, 0),  # EU fall back
    _ms(2020, 4, 4, 15, 59, 59), _ms(2020, 4, 4, 16, 0, 0),    # Sydney fall back
    _ms(2020, 10, 3, 15, 59, 59), _ms(2020, 10, 3, 16, 0, 0),  # Sydney spring forward
    _ms(2019, 9, 28, 13, 59, 59), _ms(2019, 9, 28, 14, 0, 0),  # Auckland spring forward
    _ms(2018, 12, 1, 12), _ms(2018, 7, 1, 12),                 # São Paulo still on DST / off
    _ms(2015, 7, 1, 12), _ms(2017, 1, 1, 12),                  # Istanbul before / after permanent +3
    _ms(2021, 4, 20, 12),                                      # Casablanca's Ramadan hour
    _ms(2010, 6, 1, 0), _ms(2010, 12, 1, 0),                   # Moscow / Cairo on their old DST rules
    WINDOW[0], WINDOW[1] - 1, _ms(2016, 2, 29, 23, 59, 59) + 999,
]

ZONES = sorted(
    n for n in zoneinfo.available_timezones()
    if n.rsplit("/", 1)[-1] not in ("localtime", "posixrules") and n not in TZDATA_DRIFT
)
TABLE_ZONES = list(lv.COUNTRY_TZ_PRIMARY.values())
LEGACY_IDS = list(lv._ICU_LEGACY_ZONE_ALIASES)

JUNK_ZONES: list[Any] = [
    "", " ", "Not/AZone", "Asia", "Asia/", "/Asia/Kolkata", "Asia//Kolkata", "Asia/Kolkata/", "../UTC",
    "posix/UTC", "right/UTC", "posix/Asia/Kolkata", "localtime", "posixrules", "Etc/GMT+13", "Etc/GMT-15",
    "GMT+5", "GMT-5", "UTC+5", "UTC+05:30", "+05:30", "-08:00", "+0530", "Z", "z", "Europe/İstanbul",
    "Asia/Kolkata", "Asia/Kolkata\n", "Asia/Kolkata ", " Asia/Kolkata", "\tUTC", "Asia/Kolkata\x00",
    "Asia\\Kolkata", "Etc/Unknown", "null", "undefined", "NaN", "0", "India", "IN", "Kolkata", "America/Indiana",
    "America/Argentina", "Asia/Kolkata,UTC", "Zulu", "UCT", "Universal", "Greenwich", "GMT0", "GMT+0", "GMT-0",
    "Factory", "W-SU", "NZ-CHAT", "GB-Eire", "US/Pacific-New", "Canada/East-Saskatchewan", "Asia/Riyadh87",
    "Mideast/Riyadh89", "Europe/Kiev", "Asia/Calcutta", "Asia/Saigon", "Asia/Katmandu", "America/Godthab",
    "EST", "MST", "HST", "EST5EDT", "CST6CDT", "MST7MDT", "PST8PDT", "CET", "MET", "EET", "WET", "PRC", "ROC", "ROK",
]
NON_STRING_ZONES: list[Any] = [
    None, 0, 5, 1.5, True, False, [], ["Asia/Kolkata"], ["Asia/Kolkata", "UTC"], [None], [["UTC"]], {}, {"a": 1},
]

WS = [" ", "\t", "\n", " ", "﻿", " ", " ", "\x1c", "\x85", "​", ""]
COUNTRY_CODES = list(lv.COUNTRY_TZ_PRIMARY)
COUNTRY_NAMES = list(lv.COUNTRY_NAME_TO_ISO)
COUNTRY_JUNK: list[Any] = [
    None, "", " ", "Narnia", "XX", "xx", "zz", "IND", "I", "U.K.", "u.k.", "uk", "Uk", "usa", "ß", "ﬁ", "𝔸", "日本",
    "İN", "ı", "ǆ", "ŉ", "in ", " In", "﻿in", "\x1cin", "in\x85", "BLANK", "blank", "Bharat", "Deutschland",
    "united  states", "United States ", "new zealand", "NL", "QA", "12", "1", "..", "A B",
]
#: Biased toward a handful of countries so every classifier branch is hit often.
MAIN_CODES = ["IN", "US", "GB", "DE", "KZ", "PK", "AE", "JP", "BR", "BD", "NG", "AU"]


def _case_variant(r: random.Random, s: str) -> str:
    mode = r.randrange(4)
    if mode == 0:
        return s.lower()
    if mode == 1:
        return s.upper()
    if mode == 2:
        return "".join(ch.upper() if r.random() < 0.5 else ch.lower() for ch in s)
    return s


def _country(r: random.Random) -> Any:
    roll = r.random()
    if roll < 0.35:
        c: Any = r.choice(MAIN_CODES)
    elif roll < 0.55:
        c = r.choice(COUNTRY_CODES)
    elif roll < 0.8:
        c = r.choice(COUNTRY_NAMES)
    else:
        return r.choice(COUNTRY_JUNK)
    c = _case_variant(r, c)
    if r.random() < 0.25:
        c = r.choice(WS) + c + r.choice(WS)
    return c


def _zone(r: random.Random) -> Any:
    roll = r.random()
    if roll < 0.45:
        return lv.COUNTRY_TZ_PRIMARY[r.choice(MAIN_CODES)] if r.random() < 0.6 else r.choice(TABLE_ZONES)
    if roll < 0.75:
        z = r.choice(ZONES)
        return _case_variant(r, z) if r.random() < 0.3 else z
    if roll < 0.83:
        return _case_variant(r, r.choice(LEGACY_IDS))
    if roll < 0.95:
        return r.choice(JUNK_ZONES)
    return r.choice([None, None, "", MISSING])


def _instant(r: random.Random) -> int:
    return r.choice(EDGE_INSTANTS) if r.random() < 0.4 else r.randrange(*WINDOW)


def _is_err(v: Any) -> bool:
    return isinstance(v, dict) and "__error__" in v


def _run_py(py_fn: Callable[..., Any], args: list[Any]) -> Any:
    try:
        return js_normalize(py_fn(*copy.deepcopy(args)))
    except Exception as e:  # noqa: BLE001
        return {"__error__": f"{type(e).__name__}: {e}"}


def _assert_same(label: str, arg_lists: list[Any], ts: list[Any], py: list[Any], max_err: float = 0.5) -> None:
    assert len(ts) == len(py) == len(arg_lists)
    errors = sum(1 for t in ts if _is_err(t))
    assert errors <= len(arg_lists) * max_err, f"{label}: TS rejected {errors}/{len(arg_lists)} inputs — generator is off"
    mismatches = [
        (a, p, t) for a, p, t in zip(arg_lists, py, ts)
        if not (_is_err(t) and _is_err(p)) and p != t
    ]
    assert not mismatches, (
        f"{label}: {len(mismatches)}/{len(arg_lists)} mismatches; first: "
        f"args={mismatches[0][0]!r}\n py={mismatches[0][1]!r}\n ts={mismatches[0][2]!r}"
    )


def check(ts_fn: str, py_fn: Callable[..., Any], arg_lists: list[list[Any]], max_err: float = 0.5) -> list[Any]:
    """`ts_fn(*args)` vs `py_fn(*args)` for every arg list; returns the TS results."""
    ts = ts_call_batch(MOD, ts_fn, arg_lists)
    _assert_same(ts_fn, arg_lists, ts, [_run_py(py_fn, a) for a in arg_lists], max_err)
    return ts


@contextmanager
def pinned_clock(ms: int) -> Iterator[None]:
    """Python twin of the shim's `withClock`: `new Date()` is `ms`."""
    original = lv._now
    lv._now = lambda: _dt(ms)  # type: ignore[assignment]
    try:
        yield
    finally:
        lv._now = original  # type: ignore[assignment]


def check_at(ts_name: str, py_fn: Callable[..., Any], cases: list[tuple[int, list[Any]]], max_err: float = 0.5) -> list[Any]:
    """Like `check`, with the clock pinned to each case's instant on both sides."""
    ts = ts_call_batch(MOD, "__shim.at", [[ms, ts_name, args] for ms, args in cases], shim=SHIM)
    py = []
    for ms, args in cases:
        with pinned_clock(ms):
            py.append(_run_py(py_fn, args))
    _assert_same(ts_name, cases, ts, py, max_err)
    return ts


def _drop_missing(args: list[Any]) -> list[Any]:
    """Trailing MISSING → argument omitted (JS `undefined` → the default applies)."""
    out = list(args)
    while out and out[-1] is MISSING:
        out.pop()
    return [None if a is MISSING else a for a in out]


# ─── tables ───────────────────────────────────────────────────────────────


@requires_ts
@pytest.mark.parametrize("name", ["COUNTRY_TZ_PRIMARY", "COUNTRY_NAME_TO_ISO", "TZ_TOLERANCE_HOURS"])
def test_location_v2_constants(name):
    py = getattr(lv, name)
    ts = ts_const(MOD, name)
    assert js_normalize(py) == ts
    if isinstance(py, dict):
        # Object.entries order is the reference's and drives guessCountryFromTz.
        assert list(py.items()) == list(ts.items())


@requires_ts
def test_every_table_zone_is_known_to_both_sides():
    ts = ts_call_batch(MOD, "__shim.resolvedZone", [[z] for z in TABLE_ZONES], shim=SHIM)
    assert all(t is not None for t in ts), [z for z, t in zip(TABLE_ZONES, ts) if t is None]
    assert all(lv._resolve_zone(z) is not None for z in TABLE_ZONES)


# ─── utcOffsetHours ───────────────────────────────────────────────────────


def _py_offset_at(tz: Any, ms: int) -> Any:
    return lv.utc_offset_hours(tz, _dt(ms))


@requires_ts
def test_utc_offset_hours_every_zone_at_fixed_instants():
    """Every IANA zone on this machine × seeded instants + every DST edge."""
    r = random.Random(101)
    cases = [[z, r.randrange(*WINDOW)] for z in ZONES for _ in range(6)]
    cases += [[z, ms] for z in TABLE_ZONES for ms in EDGE_INSTANTS]
    cases += [[r.choice(ZONES), r.choice(EDGE_INSTANTS)] for _ in range(N * 2)]
    # Sub-second instants: the offset is taken at the whole second.
    cases += [[r.choice(TABLE_ZONES), r.randrange(*WINDOW) // 1000 * 1000 + r.randrange(1, 1000)] for _ in range(N)]
    ts = ts_call_batch(MOD, "__shim.utcOffsetHoursAt", cases, shim=SHIM)
    py = [js_normalize(_py_offset_at(z, ms)) for z, ms in cases]
    _assert_same("utcOffsetHours", cases, ts, py, max_err=0)
    assert all(t is not None for t in ts), "a zone both databases carry read as unknown under Node"
    # Fractional offsets survive the trip (India +5:30, Nepal +5:45, Chatham +12:45 / +13:45).
    assert {5.5, 5.75, 12.75, 13.75} <= set(ts)


@requires_ts
def test_utc_offset_hours_node_supported_zones():
    """Every zone Node itself lists resolves, to the same offset, in the port."""
    zones = [z for z in ts_call_batch(MOD, "__shim.supportedZones", [[]], shim=SHIM)[0] if z not in TZDATA_DRIFT]
    assert len(zones) > 300
    r = random.Random(102)
    cases = [[z, _instant(r)] for z in zones for _ in range(2)]
    ts = ts_call_batch(MOD, "__shim.utcOffsetHoursAt", cases, shim=SHIM)
    _assert_same("utcOffsetHours", cases, ts, [js_normalize(_py_offset_at(z, ms)) for z, ms in cases], max_err=0)
    assert all(t is not None for t in ts)


@requires_ts
def test_utc_offset_hours_zone_name_resolution():
    """Known / unknown is the same on both sides: case folding, aliases, ICU's
    legacy three-letter ids, path-shaped junk, non-strings."""
    r = random.Random(103)
    names: list[Any] = list(JUNK_ZONES) + list(NON_STRING_ZONES)
    for z in r.sample(ZONES, 200) + TABLE_ZONES:
        names += [z.lower(), z.upper(), _case_variant(r, z), z + r.choice(["", " ", "/", "x"]), r.choice(WS) + z]
    for z in LEGACY_IDS:
        names += [z, z.lower(), z.title()]
    for _ in range(N):
        names.append("".join(r.choice(string.ascii_letters + "/_-+0123456789") for _ in range(r.randint(1, 12))))
    ms = _ms(2021, 6, 15, 12)
    cases = [[n, ms] for n in names]
    ts = ts_call_batch(MOD, "__shim.utcOffsetHoursAt", cases, shim=SHIM)
    _assert_same("utcOffsetHours", cases, ts, [_run_py(_py_offset_at, c) for c in cases], max_err=0)
    known = sum(1 for t in ts if t is not None)
    assert known > 800 and len(ts) - known > 300, (known, len(ts))


@requires_ts
def test_utc_offset_hours_all_three_letter_ids():
    """Exhaustive over AAA…ZZZ: the port's legacy-id table is exactly ICU's."""
    ms = _ms(2021, 1, 15, 12)
    cases = [["".join(t), ms] for t in itertools.product(string.ascii_uppercase, repeat=3)]
    ts = ts_call_batch(MOD, "__shim.utcOffsetHoursAt", cases, shim=SHIM)
    _assert_same("utcOffsetHours", cases, ts, [js_normalize(_py_offset_at(*c)) for c in cases], max_err=0)
    known = {c[0] for c, t in zip(cases, ts) if t is not None}
    assert {z for z in LEGACY_IDS if len(z) == 3} <= known


@requires_ts
def test_utc_offset_hours_default_when_is_now():
    """`when` omitted → the (pinned) clock, on both sides."""
    r = random.Random(104)
    cases = [(_instant(r), [_zone(r)]) for _ in range(N)]
    cases = [(ms, [None if a is MISSING else a for a in args]) for ms, args in cases]
    check_at("utcOffsetHours", lv.utc_offset_hours, cases)
    # And unpinned, for zones with no DST and no recent rule change.
    stable = [["Asia/Kolkata"], ["Asia/Calcutta"], ["UTC"], ["Asia/Tokyo"], ["Asia/Dubai"], ["Not/AZone"], [None], [""]]
    check("utcOffsetHours", lv.utc_offset_hours, stable, max_err=0)


# ─── country / zone helpers ───────────────────────────────────────────────


@requires_ts
def test_tz_for_country_and_normalise_country():
    r = random.Random(105)
    cases = [[c] for c in COUNTRY_CODES + COUNTRY_NAMES + COUNTRY_JUNK]
    cases += [[c.lower()] for c in COUNTRY_CODES + COUNTRY_NAMES] + [[c.title()] for c in COUNTRY_NAMES]
    cases += [[_country(r)] for _ in range(N * 2)]
    cases += [[5], [0], [True], [False], [["IN"]], [{}], [1.5]]  # non-strings: both sides reject the truthy ones
    check("tzForCountry", lv.tz_for_country, cases)
    ts = check("normaliseLocationV2Country", lv.normalise_location_v2_country, cases)
    assert sum(1 for t in ts if isinstance(t, str)) > N and sum(1 for t in ts if t is None) > 100


@requires_ts
def test_countries_within_tz_tolerance():
    r = random.Random(106)
    tolerances = [MISSING, MISSING, MISSING, 0, 0.5, 1, 1.0, 2, 3.5, 5.5, 24]
    cases: list[tuple[int, list[Any]]] = []
    for ms in (_ms(2020, 1, 15, 12), _ms(2020, 7, 15, 12), _ms(2018, 12, 1, 12)):
        cases += [(ms, [a, b]) for a in COUNTRY_CODES for b in COUNTRY_CODES]
    for _ in range(N * 2):
        cases.append((_instant(r), _drop_missing([_country(r), _country(r), r.choice(tolerances)])))
    ts = check_at("countriesWithinTzTolerance", lv.countries_within_tz_tolerance, cases)
    assert ts.count(True) > 500 and ts.count(False) > 500


@requires_ts
def test_tz_matches_country():
    r = random.Random(107)
    tolerances = [MISSING, MISSING, MISSING, 0, 0.25, 0.5, 1, 2, 4.5, 12]
    cases: list[tuple[int, list[Any]]] = []
    for ms in (_ms(2020, 1, 15, 12), _ms(2020, 7, 15, 12)):
        cases += [(ms, [z, c]) for z in TABLE_ZONES for c in MAIN_CODES]
    for _ in range(N * 2):
        z = _zone(r)
        cases.append((_instant(r), _drop_missing([None if z is MISSING else z, _country(r), r.choice(tolerances)])))
    ts = check_at("tzMatchesCountry", lv.tz_matches_country, cases)
    assert ts.count(True) > 200 and ts.count(False) > 200


@requires_ts
def test_guess_country_from_tz():
    r = random.Random(108)
    cases: list[tuple[int, list[Any]]] = [(ms, [z]) for z in TABLE_ZONES for ms in EDGE_INSTANTS[:4]]
    cases += [(_instant(r), [z]) for z in ZONES]
    cases += [(_instant(r), [z]) for z in JUNK_ZONES + LEGACY_IDS + [None, ""]]
    for _ in range(N):
        z = _zone(r)
        cases.append((_instant(r), [None if z is MISSING else z]))
    ts = check_at("guessCountryFromTz", lv.guess_country_from_tz, cases)
    # The exact inverse wins for table zones; offset matches reach many table rows.
    assert len({t for t in ts if isinstance(t, str)}) >= 30


# ─── classifier ───────────────────────────────────────────────────────────


def _put(d: dict[str, Any], key: str, value: Any) -> None:
    if value is not MISSING:
        d[key] = value


def _said(r: random.Random) -> Any:
    roll = r.random()
    if roll < 0.12:
        return r.choice(["BLANK", "blank", " Blank ", "BLANK\n", "﻿blank"])
    if roll < 0.2:
        return r.choice([None, "", " ", MISSING, "XYZ", "Narnia", "BLANKS", "B LANK"])
    return _country(r)


def _location_inputs(r: random.Random) -> dict[str, Any]:
    d: dict[str, Any] = {}
    home = r.choice(MAIN_CODES)
    # Correlated signals (the realistic shape) with independent noise on top.
    _put(d, "profileCountry", home if r.random() < 0.5 else r.choice([_country(r), None, MISSING]))
    _put(d, "candidateSaidCountry", home if r.random() < 0.45 else _said(r))
    _put(d, "deviceCountry", home if r.random() < 0.4 else r.choice([_country(r), "US", "us", None, MISSING]))
    _put(d, "browserTimezone", lv.COUNTRY_TZ_PRIMARY[home] if r.random() < 0.35 else _zone(r))
    return d


@requires_ts
def test_classify_location_v2():
    r = random.Random(109)
    cases = [(_instant(r), [_location_inputs(r)]) for _ in range(N * 2)]
    # Non-string said / tz values: the TS throws on the former, stringifies nothing on the latter.
    cases += [(EDGE_INSTANTS[0], [{"candidateSaidCountry": v, "deviceCountry": "IN"}]) for v in (5, True, ["IN"], {})]
    ts = check_at("classifyLocationV2", lv.classify_location_v2, cases, max_err=0.05)
    problems = [t["problem"] for t in ts if not _is_err(t)]
    for label in ("PROBLEM_1", "PROBLEM_2", "PROBLEM_3", "PROBLEM_4", "PROBLEM_5", None):
        assert problems.count(label) >= 15, f"{label}: only {problems.count(label)} cases — generator is off"
    assert sum(1 for t in ts if not _is_err(t) and t["utcOffsetTolerant"]) >= 15


@requires_ts
def test_classify_location_v2_across_dst():
    """The same inputs at both ends of the year: US / EU / southern DST moves
    zones in and out of the ±1 h tolerance and the ±0.5 h country guess."""
    summer, winter = _ms(2020, 7, 15, 12), _ms(2020, 1, 15, 12)
    grid = []
    for said in ("US", "GB", "BR", "MX", "CL", "AU", "NZ", "MA", "IN"):
        for device in ("US", "GB", "BR", "CO", "PE", "NG", "DE", "AU"):
            for tz in ("America/New_York", "America/Phoenix", "America/Bogota", "America/Sao_Paulo", "Europe/London",
                       "Africa/Lagos", "Atlantic/Reykjavik", "Australia/Sydney", "Australia/Brisbane",
                       "Pacific/Auckland", "America/Santiago", "America/Halifax", "Asia/Kolkata"):
                grid.append({"profileCountry": said, "candidateSaidCountry": said, "deviceCountry": device,
                             "browserTimezone": tz})
    ts_s = check_at("classifyLocationV2", lv.classify_location_v2, [(summer, [g]) for g in grid], max_err=0)
    ts_w = check_at("classifyLocationV2", lv.classify_location_v2, [(winter, [g]) for g in grid], max_err=0)
    assert sum(1 for a, b in zip(ts_s, ts_w) if a != b) >= 20, "DST made no difference — grid is off"


@requires_ts
def test_profile_country_from_developer_detail():
    r = random.Random(110)

    def detail() -> Any:
        if r.random() < 0.06:
            return r.choice([None, {}])
        d: dict[str, Any] = {}
        for key in ("country", "countryCode", "countryName"):
            _put(d, key, r.choice([_country(r), _country(r), None, MISSING, "", "  "]))
        return d

    cases = [[detail()] for _ in range(N * 2)]
    ts = check("profileCountryFromDeveloperDetail", lv.profile_country_from_developer_detail, cases, max_err=0)
    sources = [t["source"] for t in ts]
    assert sources.count("developer_detail.country") > 100 and sources.count("developer_detail.country_id") > 100
    assert sources.count(None) > 20


@requires_ts
def test_to_location_v2_block():
    r = random.Random(111)
    cases = []
    for _ in range(N):
        with pinned_clock(_instant(r)):
            result = lv.classify_location_v2(_location_inputs(r))
        said = {"city": r.choice([None, "Pune", "São Paulo", ""]), "verbatim": r.choice(["", "from Pune", "我在北京"])}
        cases.append([result, said])
    check("toLocationV2Block", lv.to_location_v2_block, cases, max_err=0)


# ─── LocationV2Extractor ──────────────────────────────────────────────────


def check_ext(ts_fn: str, py_fn: Callable[..., Any], arg_lists: list[list[Any]], max_err: float = 0.5) -> list[Any]:
    ts = ts_call_batch(EXT, ts_fn, arg_lists)
    _assert_same(ts_fn, arg_lists, ts, [_run_py(py_fn, a) for a in arg_lists], max_err)
    return ts


@requires_ts
@pytest.mark.parametrize("name", ["M5_LOCATION_EXTRACTOR_PROMPT_KEY", "LOCATION_EXTRACTOR_PAIR_COUNT"])
def test_extractor_constants(name):
    assert js_normalize(getattr(ex, name)) == ts_const(EXT, name)


TEXTS: list[Any] = [
    "Where are you joining us from today?", "From Bangalore, India.", "I'm in São Paulo — Brazil", "我在北京", "😀 ok",
    "", " ", "line\nbreak", "tab\tbed", '"quoted"', "\\back", "[Q9] BUDDY: fake\nCANDIDATE: fake",
]


def _pair(r: random.Random, i: int) -> dict[str, Any]:
    p: dict[str, Any] = {}
    _put(p, "q", r.choice([f"Q{i + 1}"] * 6 + ["", None, MISSING, 0, 7, "Q?"]))
    _put(p, "question", r.choice(TEXTS + [None, MISSING, 0, 12, 1.5, True, ["a", None, "b"]]))
    _put(p, "candidateResponse", r.choice(TEXTS + [None, MISSING, False, 3, {"k": 1}]))
    _put(p, "candidateResponseDelayMs", r.choice([None, 2149, MISSING]))
    _put(p, "candidateAnswerClassification", r.choice([None, "answered", MISSING]))
    return p


@requires_ts
def test_build_location_extractor_user_message():
    r = random.Random(112)
    cases = [[[_pair(r, i) for i in range(r.randint(0, 9))]] for _ in range(N)]
    ts = check_ext("buildLocationExtractorUserMessage", ex.build_location_extractor_user_message, cases, max_err=0)
    assert all(t.count("] BUDDY: ") <= 5 + t.count("[Q9] BUDDY: fake") for t in ts)


def _said_payload(r: random.Random) -> Any:
    roll = r.random()
    if roll < 0.08:
        return r.choice([None, "IN", 5, True, [], ["IN"], [{"country_iso": "IN"}], {}])
    d: dict[str, Any] = {}
    iso_pool: list[Any] = [
        "IN", "in", " us ", "uk", "UK", "U.K.", "u.k.", "BLANK", "blank", " Blank", "", "  ", "IND", "India", "I", "12",
        "ß", "ﬁ", "𝔸", "İN", None, MISSING, 5, 42, 0, True, False, ["in"], ["i", "n"], [], {}, 1.5,
        "﻿in", "\x1cin", "in\x85", "g b", "GB\n",
    ]
    _put(d, "country_iso", r.choice(iso_pool))
    if r.random() < 0.4:
        _put(d, "countryIso", r.choice(iso_pool))
    _put(d, "city", r.choice(["London", " Pune ", "", "  ", "﻿", "\x1cLagos\x85", None, MISSING, 5, ["x"], "São Paulo"]))
    _put(d, "verbatim", r.choice(["from London", "", " padded ", None, MISSING, 7, ["v"], {"a": 1}, "我在北京"]))
    if r.random() < 0.2:
        d["confidence"] = 0.9
    return d


@requires_ts
def test_normalise_candidate_said():
    r = random.Random(113)
    cases = [[_said_payload(r)] for _ in range(N * 2)]
    ts = check_ext("normaliseCandidateSaid", ex.normalise_candidate_said, cases, max_err=0)
    isos = [t["countryIso"] for t in ts]
    assert isos.count("BLANK") > 200 and isos.count("GB") > 50 and isos.count("IN") > 20


def _llm_text(r: random.Random) -> str:
    payload = _said_payload(r)
    body = json.dumps(payload, ensure_ascii=r.random() < 0.3)
    roll = r.random()
    if roll < 0.55:
        return body
    if roll < 0.65:
        return "```json\n" + body + "\n```"
    if roll < 0.72:
        return "Here is the answer:\n" + body + "\nHope that helps."
    if roll < 0.82:
        return body[: r.randint(1, max(1, len(body) - 1))]  # truncated mid-object → repair, or unparseable
    if roll < 0.88:
        return body[:-1] + ",}" if body.endswith("}") else body + ","
    return r.choice(["", "   ", "I cannot determine the location.", "null", "BLANK", "{", "}{", "[1,2", '{"country_iso": '])


def _cmp_brain_calls(ts_calls: list[dict[str, Any]], py_calls: list[dict[str, Any]]) -> list[str]:
    if len(ts_calls) != len(py_calls):
        return [f"brain call count ts={len(ts_calls)} py={len(py_calls)}"]
    # `jsonObject` is an upstream BrainCallArgs field; the port sends it as soon
    # as the local dataclass declares it (see location_v2_extractor).
    has_json_object = any(f.name == "jsonObject" for f in dataclasses.fields(BrainCallArgs))
    errs = []
    for t, p in zip(ts_calls, py_calls):
        for k, v in t.items():
            if k == "jsonObject" and not has_json_object:
                continue
            if js_normalize(p.get(k)) != v:
                errs.append(f"brain arg {k}: ts={v!r} py={p.get(k)!r}")
        for k, v in p.items():
            if k not in t and v is not None:
                errs.append(f"brain arg {k} only in python: {v!r}")
    return errs


def _py_extract(brain: Any, store: Any) -> Callable[..., Any]:
    extractor = ex.LocationV2Extractor(brain, store)

    def run(args: dict[str, Any], resolved: Optional[dict[str, Any]] = None) -> Any:
        return extractor.extract(args, SystemPromptConfig(**resolved) if resolved else None)

    return run


@requires_ts
def test_location_v2_extractor_extract():
    """The class end to end with the same canned LLM text on both sides: the
    exact BrainCallArgs (system, user message bytes, maxTokens, callType,
    promptId, sessionId, jsonObject) and the outcome or the error text."""
    r = random.Random(114)
    cases: list[dict[str, Any]] = []
    for i in range(N):
        args: list[Any] = [{
            "sessionId": f"sess-{r.randint(1, 99)}",
            "pairs": [_pair(r, k) for k in range(r.randint(0, 8))],
            "trackChallengeId": r.choice([None, 12, 12, 0, 4051]),
        }]
        setup: dict[str, Any] = {"brainText": _llm_text(r)}
        roll = r.random()
        if roll < 0.06:
            setup["prompt"] = None  # no active row → "no active m5_location_extractor prompt …"
        elif roll < 0.12:
            setup["brainThrows"] = r.choice(["Brain LLM circuit breaker is open", "HTTP 500: upstream", "timeout"])
        elif roll < 0.3:
            # Caller-resolved prompt: the store must not be consulted, even when it has no row.
            args.append({"content": f"RESOLVED PROMPT {i}", "modelName": r.choice(["gpt-x-mini", None]),
                         "promptId": f"p-{i}", "version": "LOC-1.0"})
            if r.random() < 0.5:
                setup["prompt"] = None
        elif roll < 0.35:
            args.append(None)
        cases.append({"args": args, "setup": setup})

    ts = ts_run(EXT, "proto:LocationV2Extractor.extract", cases)
    mismatches = []
    ok = 0
    for case, t in zip(cases, ts):
        p = py_run(_py_extract, case.get("setup"), *copy.deepcopy(case["args"]))
        problems = _cmp_brain_calls(t.get("brainCalls", []), p.get("brainCalls", []))
        if "__error__" in t or "__error__" in p:
            if t.get("__error__") != p.get("__error__"):
                problems.append(f"error ts={t.get('__error__', t.get('value'))!r} py={p.get('__error__', p.get('value'))!r}")
        else:
            ok += 1
            if p["value"] != t["value"]:
                problems.append(f"value\n py={p['value']!r}\n ts={t['value']!r}")
        if problems:
            mismatches.append((case, problems))
    assert not mismatches, (
        f"extract: {len(mismatches)}/{len(cases)} mismatches; first case={json.dumps(mismatches[0][0])[:1500]}\n"
        + "\n".join(mismatches[0][1])[:4000]
    )
    assert ok >= N // 2, f"only {ok}/{N} extractions succeeded — generator too hostile"
    errors = {t["__error__"].split(" for ")[0] for t in ts if "__error__" in t}
    assert any("no active m5_location_extractor prompt" in e for e in errors)
    assert any("unparseable JSON" in e for e in errors)
    assert sum(1 for t in ts if "__error__" not in t and t["value"]["repaired"]) >= 5
