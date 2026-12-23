"""Port of server/services/alan/brain/scoring/LocationV2.ts.

Location v2 — the brain team's five-problem location classifier, ported
from `code/prompts/location_v2/{classifier,tz_tolerance}.py` of the Nov 10
2026 fraud-stack handoff. Pure code: no DB, no LLM. The country the
candidate SAID comes from `LocationV2Extractor` (the LLM half); everything
else is deterministic.

Replaces the legacy résumé-vs-phone country mismatch rule in the verdict:
the M5 v2.9 prompt's R14 reads this block "instead of" that rule, and the
pipeline substitutes it for the tiered path's LL1 / Tier 2 location
judgement the same way (see `FraudStackRules`).

Problem taxonomy (labels and narratives are the brain team's, verbatim —
the v2.9 prompt copies `narrative` into the reviewer's Location card):

  PROBLEM_1  said_country ≠ profile_country
  PROBLEM_2  candidate_said_country == BLANK
  PROBLEM_3  said, device, browser_tz all three different
  PROBLEM_4  said == device but browser_tz outside the expected country
  PROBLEM_5  US device with a non-US browser_tz

Precedence, per the spec: P2 → P5 → P3 → P4 → P1. None → `problem: None`
(CLEAN). A ±1 h UTC-offset tolerance between the said and device countries
suppresses P1 and P3 (Kazakhstan vs India style legitimate cases).

The reference tables below are the brain team's and are kept in lockstep
with `tz_tolerance.py` / `classifier.py` — do not "improve" them without a
matching change on their side.

Port note — timezones: the TS reads UTC offsets through `Intl.DateTimeFormat`
(Node's bundled ICU); this port reads them through `zoneinfo` (the system /
`tzdata` IANA database). Zone NAMES are resolved the way ICU resolves them
(ASCII case-insensitively, plus ICU's legacy three-letter ids), so the same
name is known / unknown on both sides; the OFFSETS agree wherever the two
tz database releases agree (see `utc_offset_hours`).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
import threading
import zoneinfo
from datetime import datetime, timezone
from typing import Any, Literal, Optional, TypedDict

from buddy.services.buddy.brain.scoring.m5_aggregator import js_string, js_trim, js_truthy
from buddy.services.buddy.brain.types.fraud_stack import LocationV2Block, LocationV2Problem

logger = logging.getLogger("buddy.location_v2")

#: ISO country → canonical IANA zone of its main business hub (`COUNTRY_TZ_PRIMARY`).
#: Insertion order is the reference's and is load-bearing (`guess_country_from_tz`).
COUNTRY_TZ_PRIMARY: dict[str, str] = {
    "IN": "Asia/Kolkata",
    "US": "America/New_York",
    "GB": "Europe/London",
    "KZ": "Asia/Almaty",
    "PK": "Asia/Karachi",
    "BD": "Asia/Dhaka",
    "PH": "Asia/Manila",
    "MY": "Asia/Kuala_Lumpur",
    "SG": "Asia/Singapore",
    "ID": "Asia/Jakarta",
    "VN": "Asia/Ho_Chi_Minh",
    "TH": "Asia/Bangkok",
    "CN": "Asia/Shanghai",
    "JP": "Asia/Tokyo",
    "KR": "Asia/Seoul",
    "AE": "Asia/Dubai",
    "SA": "Asia/Riyadh",
    "TR": "Europe/Istanbul",
    "EG": "Africa/Cairo",
    "NG": "Africa/Lagos",
    "KE": "Africa/Nairobi",
    "ZA": "Africa/Johannesburg",
    "MA": "Africa/Casablanca",
    "DE": "Europe/Berlin",
    "FR": "Europe/Paris",
    "ES": "Europe/Madrid",
    "IT": "Europe/Rome",
    "PL": "Europe/Warsaw",
    "RO": "Europe/Bucharest",
    "UA": "Europe/Kyiv",
    "RU": "Europe/Moscow",
    "CA": "America/Toronto",
    "MX": "America/Mexico_City",
    "BR": "America/Sao_Paulo",
    "AR": "America/Argentina/Buenos_Aires",
    "CO": "America/Bogota",
    "CL": "America/Santiago",
    "PE": "America/Lima",
    "AU": "Australia/Sydney",
    "NZ": "Pacific/Auckland",
}

#: Country-name → ISO fallback (`_COUNTRY_NAME_TO_ISO`). The profile country
#: source stores full names ("India", "United States"), not codes.
COUNTRY_NAME_TO_ISO: dict[str, str] = {
    "INDIA": "IN",
    "UNITED STATES": "US",
    "UNITED STATES OF AMERICA": "US",
    "USA": "US",
    "UNITED KINGDOM": "GB",
    "UK": "GB",
    "U.K.": "GB",
    "GREAT BRITAIN": "GB",
    "ENGLAND": "GB",
    "PAKISTAN": "PK",
    "BANGLADESH": "BD",
    "PHILIPPINES": "PH",
    "NIGERIA": "NG",
    "CANADA": "CA",
    "GERMANY": "DE",
    "FRANCE": "FR",
    "SPAIN": "ES",
    "ITALY": "IT",
    "BRAZIL": "BR",
    "MEXICO": "MX",
    "ARGENTINA": "AR",
    "COLOMBIA": "CO",
    "CHILE": "CL",
    "AUSTRALIA": "AU",
    "NEW ZEALAND": "NZ",
    "JAPAN": "JP",
    "CHINA": "CN",
    "KOREA": "KR",
    "SOUTH KOREA": "KR",
    "SINGAPORE": "SG",
    "MALAYSIA": "MY",
    "INDONESIA": "ID",
    "VIETNAM": "VN",
    "THAILAND": "TH",
    "TURKEY": "TR",
    "EGYPT": "EG",
    "KENYA": "KE",
    "SOUTH AFRICA": "ZA",
    "MOROCCO": "MA",
    "UKRAINE": "UA",
    "POLAND": "PL",
    "NETHERLANDS": "NL",
    "BELGIUM": "BE",
    "SWEDEN": "SE",
    "NORWAY": "NO",
    "DENMARK": "DK",
    "FINLAND": "FI",
    "IRELAND": "IE",
    "PORTUGAL": "PT",
    "SWITZERLAND": "CH",
    "AUSTRIA": "AT",
    "ISRAEL": "IL",
    "UAE": "AE",
    "UNITED ARAB EMIRATES": "AE",
    "SAUDI ARABIA": "SA",
    "RUSSIA": "RU",
    "ROMANIA": "RO",
    "GREECE": "GR",
    "CZECH REPUBLIC": "CZ",
    "HUNGARY": "HU",
    "ALGERIA": "DZ",
    "QATAR": "QA",
}

#: `tolerance_hours` default in `countries_within_tz_tolerance` / `tz_matches_country`.
TZ_TOLERANCE_HOURS = 1.0

# ───────────────────────────────────────────────────────────────────────────
# Intl.DateTimeFormat `timeZone` resolution, on top of zoneinfo
# ───────────────────────────────────────────────────────────────────────────

#: Zone ids ICU (and therefore `Intl.DateTimeFormat` under Node) accepts that
#: are NOT in the IANA database: the legacy three-letter ids it inherited from
#: Java, and two links IANA has since retired. Each is a plain alias of an
#: IANA zone. Kept so "known zone" means the same thing as in the TS build.
#: (ICU's `SystemV/*` ids — dropped from IANA in 2020 and carrying their own
#: DST rules — are not reproduced: they read as unknown here.)
_ICU_LEGACY_ZONE_ALIASES: dict[str, str] = {
    "ACT": "Australia/Darwin",
    "AET": "Australia/Sydney",
    "AGT": "America/Argentina/Buenos_Aires",
    "ART": "Africa/Cairo",
    "AST": "America/Anchorage",
    "BET": "America/Sao_Paulo",
    "BST": "Asia/Dhaka",
    "CAT": "Africa/Maputo",
    "CNT": "America/St_Johns",
    "CST": "America/Chicago",
    "CTT": "Asia/Shanghai",
    "EAT": "Africa/Nairobi",
    "ECT": "Europe/Paris",
    "IET": "America/Indiana/Indianapolis",
    "IST": "Asia/Kolkata",
    "JST": "Asia/Tokyo",
    "MIT": "Pacific/Apia",
    "NET": "Asia/Yerevan",
    "NST": "Pacific/Auckland",
    "PLT": "Asia/Karachi",
    "PNT": "America/Phoenix",
    "PRT": "America/Puerto_Rico",
    "PST": "America/Los_Angeles",
    "SST": "Pacific/Guadalcanal",
    "VST": "Asia/Ho_Chi_Minh",
    "US/Pacific-New": "America/Los_Angeles",  # retired by IANA in 2020b
    "Canada/East-Saskatchewan": "America/Regina",  # retired by IANA in 2017c
}

#: Files a zoneinfo directory may carry that are not zone ids (and that ICU
#: rejects): the machine's own zone and the POSIX-rules template.
_NON_ZONE_FILES = frozenset({"localtime", "posixrules"})

_zone_keys: Optional[dict[str, str]] = None
_zone_keys_lock = threading.Lock()


def _zone_key_index() -> dict[str, str]:
    """lower-cased zone id → the key `zoneinfo.ZoneInfo` wants.

    `Intl.DateTimeFormat` matches zone ids ASCII case-insensitively
    ("asia/kolkata" is Asia/Kolkata); `ZoneInfo` is a file lookup, which is
    case-sensitive on Linux and accidentally case-insensitive on macOS. Going
    through this index makes it the former everywhere, and keeps path-shaped
    junk away from the filesystem.
    """
    global _zone_keys
    if _zone_keys is None:
        with _zone_keys_lock:
            if _zone_keys is None:
                keys: dict[str, str] = {}
                for name in zoneinfo.available_timezones():
                    if name.rsplit("/", 1)[-1] in _NON_ZONE_FILES:
                        continue
                    keys[name.lower()] = name
                if not keys:
                    # Node always has ICU's zones; Python only has what the OS (or
                    # the `tzdata` package) provides. Without it every zone reads
                    # as unknown and the browser-timezone signal is silently lost.
                    logger.warning(
                        "[LocationV2] no IANA timezone database found (install the `tzdata` package); "
                        "every browser timezone will read as unknown"
                    )
                for alias, target in _ICU_LEGACY_ZONE_ALIASES.items():
                    resolved = keys.get(target.lower())
                    if resolved is not None:
                        keys.setdefault(alias.lower(), resolved)
                _zone_keys = keys
    return _zone_keys


def _resolve_zone(tz_name: str) -> Optional[zoneinfo.ZoneInfo]:
    """The zone `new Intl.DateTimeFormat('en-US', { timeZone })` would use, or
    None where it throws its RangeError."""
    if not tz_name.isascii():
        return None  # "K".lower() == "k" (the Kelvin sign) must not match
    key = _zone_key_index().get(tz_name.lower())
    if key is None:
        return None
    try:
        return zoneinfo.ZoneInfo(key)
    except Exception:  # noqa: BLE001 — unreadable / corrupt entry: not a usable zone
        return None


def _now() -> datetime:
    """`new Date()` — the default `when`. A module-level seam so tests can pin the clock."""
    return datetime.now(timezone.utc)


def _js_length(s: str) -> int:
    """`String.prototype.length` — UTF-16 code units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def _null(v: Any) -> str:
    """Template-literal interpolation of a `string | null`."""
    return "null" if v is None else js_string(v)


# ───────────────────────────────────────────────────────────────────────────
# tz_tolerance.py
# ───────────────────────────────────────────────────────────────────────────


def utc_offset_hours(tz_name: Optional[str], when: Optional[datetime] = None) -> Optional[float]:
    """UTC offset in hours of an IANA zone at `when` (default: now) — the port of
    `ZoneInfo(tz).utcoffset(ref)`. The TS implements it with `Intl` (wall clock
    in the zone minus the instant, whole seconds only); here it is `zoneinfo`
    directly, which is the same number. Aliases such as `Asia/Calcutta`
    resolve like their canonical names. Unknown zone → None.

    `when` is a `datetime`; a naive one is read as UTC (the project's
    `utc_now()` convention).
    """
    if not js_truthy(tz_name):
        return None
    # `timeZone: tzName` — Intl stringifies whatever it is given.
    zone = _resolve_zone(tz_name if isinstance(tz_name, str) else js_string(tz_name))
    if zone is None:
        return None  # RangeError: not a valid IANA zone
    instant = when if when is not None else _now()
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    offset = instant.astimezone(zone).utcoffset()
    if offset is None:
        return None
    # Whole seconds only: zone offsets carry no sub-second part.
    return offset.total_seconds() / 3600


def tz_for_country(country_iso: Optional[str]) -> Optional[str]:
    if not js_truthy(country_iso):
        return None
    return COUNTRY_TZ_PRIMARY.get(country_iso.upper())  # type: ignore[union-attr]


def countries_within_tz_tolerance(
    country_a: Optional[str],
    country_b: Optional[str],
    tolerance_hours: float = TZ_TOLERANCE_HOURS,
) -> bool:
    """True when the canonical zones of two countries are within the tolerance —
    used to suppress a mismatch when the candidate says country A but the
    device says B and both sit in essentially the same timezone.
    """
    tz_a = tz_for_country(country_a)
    tz_b = tz_for_country(country_b)
    if not tz_a or not tz_b:
        return False
    off_a = utc_offset_hours(tz_a)
    off_b = utc_offset_hours(tz_b)
    if off_a is None or off_b is None:
        return False
    return abs(off_a - off_b) <= tolerance_hours


def tz_matches_country(
    browser_tz: Optional[str],
    country_iso: Optional[str],
    tolerance_hours: float = TZ_TOLERANCE_HOURS,
) -> bool:
    """True when the browser zone's offset matches the country's canonical zone within the tolerance."""
    if not js_truthy(browser_tz) or not js_truthy(country_iso):
        return False
    expected_tz = tz_for_country(country_iso)
    if not expected_tz:
        return False
    off_browser = utc_offset_hours(browser_tz)
    off_country = utc_offset_hours(expected_tz)
    if off_browser is None or off_country is None:
        return False
    return abs(off_browser - off_country) <= tolerance_hours


def guess_country_from_tz(browser_tz: Optional[str]) -> Optional[str]:
    """Best-effort reverse lookup, browser zone → ISO country: an exact inverse
    hit first, else the FIRST table country whose canonical offset is within
    half an hour (table order matters and is the reference's).
    """
    if not js_truthy(browser_tz):
        return None
    for cc, tz in COUNTRY_TZ_PRIMARY.items():
        if tz == browser_tz:
            return cc
    off = utc_offset_hours(browser_tz)
    if off is None:
        return None
    for cc, tz in COUNTRY_TZ_PRIMARY.items():
        c_off = utc_offset_hours(tz)
        if c_off is not None and abs(c_off - off) < 0.5:
            return cc
    return None


# ───────────────────────────────────────────────────────────────────────────
# classifier.py
# ───────────────────────────────────────────────────────────────────────────


def normalise_location_v2_country(c: Optional[str]) -> Optional[str]:
    """`_norm`: any country value → ISO-3166 alpha-2. Accepts ISO codes (any
    two-letter value passes through upper-cased) or the full names in the
    table; anything else is None (no signal).
    """
    if not js_truthy(c):
        return None
    up = js_trim(c).upper()  # type: ignore[arg-type]
    if not up:
        return None
    if _js_length(up) == 2:
        return up
    return COUNTRY_NAME_TO_ISO.get(up)


class ProfileCountryColumns(TypedDict):
    """The profile-country columns `DeveloperDetailRepository.get_profile_country_by_user_id` returns."""

    country: Optional[str]
    countryCode: Optional[str]
    countryName: Optional[str]


ProfileCountrySource = Literal["developer_detail.country", "developer_detail.country_id"]


class ProfileCountry(TypedDict):
    """Return shape of `profile_country_from_developer_detail` (an inline type in the TS)."""

    country: Optional[str]
    source: Optional[ProfileCountrySource]


def profile_country_from_developer_detail(detail: Optional[dict[str, Any]]) -> ProfileCountry:
    """The profile country the classifier reads. `developer_detail.country` is
    the source of truth behind the brain's `phase1_dev_level_data.country`
    (brain team, Nov 12 2026), with a fallback to the other profile-country
    column the platform maintains when it is empty — `country_id` →
    `tpm_countries` (ISO code, then name), which onboarding writes and which
    `DeveloperDetailRepository.getDeveloperRegion` already joins. A value the
    classifier cannot normalise counts as empty: an unrecognised free-text
    country must not hide a perfectly good ISO code behind it.
    """
    if not detail:
        return {"country": None, "source": None}
    candidates: list[tuple[Optional[str], ProfileCountrySource]] = [
        (detail.get("country"), "developer_detail.country"),
        (detail.get("countryCode"), "developer_detail.country_id"),
        (detail.get("countryName"), "developer_detail.country_id"),
    ]
    for value, source in candidates:
        if normalise_location_v2_country(value) is not None:
            return {"country": js_trim(value), "source": source}  # type: ignore[arg-type]
    return {"country": None, "source": None}


class LocationV2Inputs(TypedDict):
    #: The Turing profile country — see `profile_country_from_developer_detail`.
    profileCountry: Optional[str]
    #: The LLM extractor's answer: an ISO code, or `BLANK`.
    candidateSaidCountry: Optional[str]
    #: Consent-time IP geolocation, ISO-2.
    deviceCountry: Optional[str]
    #: IANA zone the candidate UI sent at session creation.
    browserTimezone: Optional[str]


class LocationV2Result(TypedDict):
    profileCountry: Optional[str]
    #: The raw said value, upper-cased (`IN`, `BLANK`, …) — what `to_dict()` emits.
    candidateSaidCountry: Optional[str]
    deviceCountry: Optional[str]
    browserTimezone: Optional[str]
    browserTzCountryGuess: Optional[str]
    utcOffsetTolerant: bool
    problem: Optional[LocationV2Problem]
    narrative: str


def classify_location_v2(inp: dict[str, Any]) -> LocationV2Result:
    """Port of `classify_location`. Precedence P2 → P5 → P3 → P4 → P1 → clean."""
    profile = normalise_location_v2_country(inp.get("profileCountry"))
    said_raw = inp.get("candidateSaidCountry")
    said: Optional[str] = js_trim(said_raw.upper()) if js_truthy(said_raw) else None
    said_cc = None if said == "BLANK" else normalise_location_v2_country(said)
    device = normalise_location_v2_country(inp.get("deviceCountry"))
    tz = inp.get("browserTimezone")
    tz_cc = guess_country_from_tz(tz)

    # UTC-tolerance pre-check: said and device in the same timezone (±1 h)
    # suppresses PROBLEM_1 and PROBLEM_3.
    tolerant = False
    if said_cc and device and said_cc != device:
        tolerant = countries_within_tz_tolerance(said_cc, device)

    def result(problem: Optional[LocationV2Problem], narrative: str) -> LocationV2Result:
        return {
            "profileCountry": profile,
            "candidateSaidCountry": said,
            "deviceCountry": device,
            "browserTimezone": tz,
            "browserTzCountryGuess": tz_cc,
            "utcOffsetTolerant": tolerant,
            "problem": problem,
            "narrative": narrative,
        }

    # PROBLEM_2: candidate never stated.
    # Local addition (improved mode): an unstated city is missing data, not a
    # mismatch, when the device and the browser timezone both agree with the
    # profile country. The ported rule made the verdict depend on whether the
    # opening city question happened to get answered.
    from buddy.config import get_properties

    if (
        said_cc is None and said == "BLANK" and get_properties().improved and profile
        and (device is None or device == profile) and (tz_cc is None or tz_cc == profile or tz_matches_country(tz, profile))
        and (device is not None or tz_cc is not None)
    ):
        return result(
            None,
            "Candidate did not state a location, but the device and browser timezone both match the profile "
            "country, so there is nothing to cross-check against.",
        )
    if said_cc is None and said == "BLANK":
        return result(
            "PROBLEM_2",
            "Candidate did not state a location in the opening turns. We cannot "
            "cross-check their stated country against device signals, which removes "
            "a key verification anchor.",
        )

    # PROBLEM_5: device_country == US and browser_tz != US.
    if device == "US" and tz_cc and tz_cc != "US" and not tz_matches_country(tz, "US"):
        return result(
            "PROBLEM_5",
            f"Device IP resolves to United States but browser timezone is {_null(tz)} "
            f"(likely {tz_cc}). Candidate browser indicates a different location "
            "compared to their profile — US-impersonation pattern.",
        )

    # PROBLEM_3: all three different.
    if said_cc and device and tz_cc and len({said_cc, device, tz_cc}) == 3 and not tolerant:
        return result(
            "PROBLEM_3",
            "Three location signals all point to different countries: candidate said "
            f"{said_cc}, device IP {device}, browser timezone {_null(tz)} ({tz_cc}). "
            "Live location not the same as profile or stated location.",
        )

    # PROBLEM_4: said == device, != browser, browser outside US.
    if (
        said_cc
        and device
        and said_cc == device
        and tz_cc
        and tz_cc != said_cc
        and tz_cc != "US"
        and not tz_matches_country(tz, said_cc)
    ):
        return result(
            "PROBLEM_4",
            f"Candidate and device agree on {said_cc}, but browser timezone is "
            f"{_null(tz)} ({tz_cc}) — outside the US and outside the expected zone. "
            "Live location from browser contradicts profile or stated location.",
        )

    # PROBLEM_1: said ≠ profile (catch-all, lowest priority).
    if said_cc and profile and said_cc != profile and not tolerant:
        return result(
            "PROBLEM_1",
            f"Candidate said they are in {said_cc} but their Turing profile country is "
            f"{profile}. loc_candidate_said doesn't match loc_profile — direct "
            "contradiction between onboarding and interview declarations.",
        )

    # Clean.
    narrative = (
        "Location signals are consistent"
        + (
            f" (said={_null(said_cc)}, device={_null(device)}, tz={_null(tz_cc)})"
            if said_cc or device or tz_cc
            else ""
        )
        + "."
        + (" Same-timezone tolerance applied." if tolerant else "")
    )
    return result(None, narrative)


def to_location_v2_block(result: dict[str, Any], said: dict[str, Any]) -> LocationV2Block:
    """`LocationResult.to_dict()` plus the extractor's city / verbatim — the M5 input block.

    `said` is `{city, verbatim}` (the extractor's `CandidateSaidCountry` fits as is).
    """
    return {
        "profileCountry": result.get("profileCountry"),
        "candidateSaidCountry": result.get("candidateSaidCountry"),
        "deviceCountry": result.get("deviceCountry"),
        "browserTimezone": result.get("browserTimezone"),
        "browserTzCountryGuess": result.get("browserTzCountryGuess"),
        "utcOffsetTolerant": result.get("utcOffsetTolerant"),
        "problem": result.get("problem"),
        "narrative": result.get("narrative"),
        "candidateSaidCity": said.get("city"),
        "candidateSaidVerbatim": said.get("verbatim"),
    }  # type: ignore[typeddict-item]


__all__ = [
    "COUNTRY_TZ_PRIMARY",
    "COUNTRY_NAME_TO_ISO",
    "TZ_TOLERANCE_HOURS",
    "utc_offset_hours",
    "tz_for_country",
    "countries_within_tz_tolerance",
    "tz_matches_country",
    "guess_country_from_tz",
    "normalise_location_v2_country",
    "ProfileCountryColumns",
    "ProfileCountrySource",
    "ProfileCountry",
    "profile_country_from_developer_detail",
    "LocationV2Inputs",
    "LocationV2Result",
    "classify_location_v2",
    "to_location_v2_block",
]
