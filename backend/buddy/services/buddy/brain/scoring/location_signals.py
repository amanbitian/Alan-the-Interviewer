"""Port of server/services/alan/brain/scoring/LocationSignals.ts.

M5 v3 input-gathering helpers — pure code, no DB, no LLM.

Port of the brain team's `m5_scoring/buddy_m5/fetchers.py` (branch
`m5-final-package-1016`, Oct 2026): the normalisers that turn what we hold
about a session into the `locationSignals` block, the `openingTurns` string
and the behavioural counts that both the Tier 2 classifier and the Tier 3
scorer read. The brain team ported these verbatim from their eval harness
and asked that they stay in lockstep with it, so the reference tables below
are theirs, not ours — do not "improve" them without a matching change on
their side.

What we can and cannot populate (see `build_tiered_location_signals`):
  resume_country    the supply-flow résumé parser's `country` (ISO-3166
                    alpha-2), then its `country_full_name`, then the last
                    segment of the M0 claims' `identity.currentLocation`
  phone_country     the same parser's `phone_country_code`, falling back to
                    the dialling prefix of `personal_numbers[0]` — the
                    brain's `phone_country_code_raw` / `phone_numbers[0]`
                    pair under our field names. Only the ISO code is ever
                    derived; the number itself never leaves this module.
  linkedin_country  NOT AVAILABLE — we hold a LinkedIn URL, never a
                    LinkedIn-derived country. Always None (brain team, Oct
                    20: "pass null, the rule still works with 4 signals").
  device_country    consent-time IP geolocation, country only (VE-5061)
  browser_timezone  IANA zone the candidate UI sends at session creation
The prompts treat null as "no signal" and need at least two non-null
signals before they will call a mismatch, so sparse data degrades to
"no finding", never to a false mismatch.
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable, Optional, TypedDict

from buddy.services.buddy.brain.scoring.m5_aggregator import JS_WS, js_number, js_string, js_trim, js_truthy

# ---------------------------------------------------------------------------
# Reference tables — ported verbatim from fetchers.py / pre_m5_gate.py.
# ---------------------------------------------------------------------------

COUNTRY_NAMES: dict[str, str] = {
    "united states": "US",
    "usa": "US",
    "us": "US",
    "america": "US",
    "united states of america": "US",
    "united kingdom": "GB",
    "uk": "GB",
    "britain": "GB",
    "england": "GB",
    "great britain": "GB",
    "india": "IN",
    "canada": "CA",
    "australia": "AU",
    "new zealand": "NZ",
    "germany": "DE",
    "france": "FR",
    "italy": "IT",
    "spain": "ES",
    "netherlands": "NL",
    "nigeria": "NG",
    "kenya": "KE",
    "south africa": "ZA",
    "china": "CN",
    "japan": "JP",
    "south korea": "KR",
    "korea": "KR",
    "vietnam": "VN",
    "thailand": "TH",
    "indonesia": "ID",
    "malaysia": "MY",
    "philippines": "PH",
    "singapore": "SG",
    "hong kong": "HK",
    "pakistan": "PK",
    "bangladesh": "BD",
    "saudi arabia": "SA",
    "uae": "AE",
    "united arab emirates": "AE",
    "israel": "IL",
    "turkey": "TR",
    "poland": "PL",
    "ireland": "IE",
    "sweden": "SE",
    "portugal": "PT",
    "greece": "GR",
    "russia": "RU",
    "ukraine": "UA",
    "brazil": "BR",
    "mexico": "MX",
    "argentina": "AR",
    "colombia": "CO",
    "peru": "PE",
    "chile": "CL",
    "egypt": "EG",
    "ghana": "GH",
    "uganda": "UG",
    "morocco": "MA",
    "algeria": "DZ",
    "tunisia": "TN",
    "ethiopia": "ET",
    "tanzania": "TZ",
    "barbados": "BB",
    "jamaica": "JM",
    "trinidad": "TT",
    "dominican republic": "DO",
    "switzerland": "CH",
    "austria": "AT",
    "belgium": "BE",
    "denmark": "DK",
    "finland": "FI",
    "norway": "NO",
    "czech republic": "CZ",
    "hungary": "HU",
    "romania": "RO",
    "bulgaria": "BG",
}

US_STATES: frozenset[str] = frozenset(
    [
        "alabama",
        "alaska",
        "arizona",
        "arkansas",
        "california",
        "colorado",
        "connecticut",
        "delaware",
        "florida",
        "georgia",
        "hawaii",
        "idaho",
        "illinois",
        "indiana",
        "iowa",
        "kansas",
        "kentucky",
        "louisiana",
        "maine",
        "maryland",
        "massachusetts",
        "michigan",
        "minnesota",
        "mississippi",
        "missouri",
        "montana",
        "nebraska",
        "nevada",
        "new hampshire",
        "new jersey",
        "new mexico",
        "new york",
        "north carolina",
        "north dakota",
        "ohio",
        "oklahoma",
        "oregon",
        "pennsylvania",
        "rhode island",
        "south carolina",
        "south dakota",
        "tennessee",
        "texas",
        "utah",
        "vermont",
        "virginia",
        "washington",
        "west virginia",
        "wisconsin",
        "wyoming",
    ]
)

PHONE_CC_TO_ISO: dict[str, str] = {
    "1": "US",
    "44": "GB",
    "91": "IN",
    "92": "PK",
    "880": "BD",
    "234": "NG",
    "254": "KE",
    "27": "ZA",
    "20": "EG",
    "49": "DE",
    "33": "FR",
    "39": "IT",
    "34": "ES",
    "31": "NL",
    "86": "CN",
    "81": "JP",
    "82": "KR",
    "84": "VN",
    "66": "TH",
    "62": "ID",
    "60": "MY",
    "63": "PH",
    "65": "SG",
    "852": "HK",
    "886": "TW",
    "52": "MX",
    "55": "BR",
    "54": "AR",
    "56": "CL",
    "57": "CO",
    "51": "PE",
    "90": "TR",
    "48": "PL",
    "353": "IE",
    "46": "SE",
    "351": "PT",
    "30": "GR",
    "7": "RU",
    "380": "UA",
    "971": "AE",
    "966": "SA",
    "972": "IL",
    "61": "AU",
    "64": "NZ",
    "1246": "BB",
    "1876": "JM",
    "41": "CH",
    "43": "AT",
    "32": "BE",
    "45": "DK",
    "358": "FI",
    "47": "NO",
    "420": "CZ",
    "36": "HU",
    "40": "RO",
    "359": "BG",
    "233": "GH",
    "256": "UG",
    "255": "TZ",
    "251": "ET",
    "212": "MA",
    "213": "DZ",
    "216": "TN",
}

ISO_NUMERIC: dict[str, str] = {
    "840": "US",
    "826": "GB",
    "356": "IN",
    "586": "PK",
    "566": "NG",
}

# JS `\d` is ASCII-only; Python's `\d` is Unicode, so spell the class out.
_DIGITS_RE = re.compile(r"^[0-9]+\Z")
_ALPHA2_RE = re.compile(r"^[A-Za-z]{2}\Z")
# JS `\s` (JS_WS), not Python's unicode `\s`; `\Z` because Python's `$` also
# matches before a trailing newline.
_TRAILING_ALPHA2_RE = re.compile(r",\s*([A-Za-z]{2})\s*\Z".replace(r"\s", JS_WS))

# ---------------------------------------------------------------------------
# Normalisers
# ---------------------------------------------------------------------------


def normalize_country(raw: Any) -> Optional[str]:
    """Any country representation → ISO-3166 alpha-2 (upper-case), or None for
    empty input. Accepts "india", "IN", "356" (numeric), "USA", …

    Exact port, INCLUDING the fall-through: an unrecognised string comes back
    upper-cased as-is ("Deutschland" → "DEUTSCHLAND") rather than None. That is
    deliberate on the brain side — the prompts are told to normalise endonyms
    themselves, so passing the raw spelling through loses nothing, whereas
    dropping it would silently remove a signal. Callers that want strictness
    use `strict_country_code`.
    """
    if raw is None or raw is False:
        return None
    s = js_trim(js_string(raw))
    if not s:
        return None
    low = s.lower()
    by_name = COUNTRY_NAMES.get(low)
    if by_name:
        return by_name
    if _DIGITS_RE.match(s) and ISO_NUMERIC.get(s):
        return ISO_NUMERIC[s]
    if len(s) == 2 and _ALPHA2_RE.match(s):
        return s.upper()
    return s.upper()


def strict_country_code(raw: Any) -> Optional[str]:
    """Strict variant: only a table hit, an alpha-2 code, a numeric code or a US
    state name resolves; anything else is None. Used where the source field is
    a free-text "City, Region, Country" and the last segment may be a region
    ("Karnataka") that must not be passed off as a country.
    """
    if raw is None:
        return None
    s = js_trim(js_string(raw))
    if not s:
        return None
    low = s.lower()
    by_name = COUNTRY_NAMES.get(low)
    if by_name:
        return by_name
    if low in US_STATES:
        return "US"
    if _DIGITS_RE.match(s) and ISO_NUMERIC.get(s):
        return ISO_NUMERIC[s]
    if _ALPHA2_RE.match(s):
        return s.upper()
    return None


def country_from_ip_location(raw: Optional[str]) -> Optional[str]:
    """`alan_interview_sessions.consent_ip_location` ("Austin, TX, US", "Lahore,
    Pakistan", "IN") → ISO alpha-2. A trailing two-letter segment wins; else the
    last comma segment goes through `normalize_country`.
    """
    if not js_truthy(raw):
        return None
    s = js_trim(js_string(raw))
    if not s:
        return None
    m = _TRAILING_ALPHA2_RE.search(s)
    if m:
        return m.group(1).upper()
    parts = [p for p in (js_trim(p) for p in s.split(",")) if p]
    if len(parts) == 0:
        return None
    return normalize_country(parts[-1])


_LEADING_PLUS_RE = re.compile(r"^\++")
_LEADING_ZERO_RE = re.compile(r"^0+")


def parse_phone_country_code(phone_raw: Any) -> Optional[str]:
    """Phone string ("+919876543210", "+1-555-…", "0091…") → ISO alpha-2 via the
    dialling-code prefix, longest prefix first (4, 3, 2, 1 digits). Only ever
    returns a COUNTRY CODE — the number itself never leaves this function.
    """
    if phone_raw is None:
        return None
    s = js_trim(js_string(phone_raw))
    s = _LEADING_PLUS_RE.sub("", s, count=1)
    s = _LEADING_ZERO_RE.sub("", s, count=1)
    s = s.replace("-", "").replace(" ", "")
    if not s:
        return None
    for n in (4, 3, 2, 1):
        prefix = s[:n]
        iso = PHONE_CC_TO_ISO.get(prefix)
        if iso:
            return iso
    return None


# ---------------------------------------------------------------------------
# Transcript helpers
# ---------------------------------------------------------------------------

#: The separator both prompts are written against. A HARD CONTRACT with the
#: prompt text ("joined by ` <|turn|> `") — change it only with the prompts.
TURN_SEP = " <|turn|> "

#: How many opening candidate turns the prompts expect ("first ~6").
OPENING_TURN_COUNT = 6


def _keep_turns(turns: list[Any]) -> list[str]:
    return [js_trim(t) for t in turns if isinstance(t, str) and len(js_trim(t)) > 0]


def build_opening_turns(candidate_turns: Iterable[Optional[str]], n: int = OPENING_TURN_COUNT) -> str:
    """The first N candidate turns, trimmed, joined with the separator. Empty
    turns are dropped (as in the reference). '' when there are none.
    """
    taken = list(candidate_turns)[:n]
    return TURN_SEP.join(_keep_turns(taken))


def build_closing_turns(interviewer_turns: Iterable[Optional[str]], n: int = OPENING_TURN_COUNT) -> str:
    """The LAST N interviewer (Buddy) turns, trimmed, joined with the separator —
    what Tier 2 reads to decide whether the interview reached a natural
    wrap-up or was cut off mid-topic (brain commit 6ec3a6e, `build_closing_turns`).
    Input is Buddy's turns in chronological order; '' when there are none, which
    the prompt is told to read as `cut_off`.
    """
    all_turns = list(interviewer_turns)
    taken = all_turns[len(all_turns) - n:] if len(all_turns) > n else all_turns
    return TURN_SEP.join(_keep_turns(taken))


# ---------------------------------------------------------------------------
# Session metadata helpers
# ---------------------------------------------------------------------------


class BehavioralSignals(TypedDict):
    """Browser-event counts in the shape the rule table reads."""

    tabSwitchCount: int
    fullscreenExitCount: int
    externalScreenCount: int
    #: Any of the three >= 1 — rule D5's trigger.
    suspiciousActivity: bool


def build_behavioral_signals(counts: Optional[dict[str, Any]]) -> BehavioralSignals:
    def _int(v: Any) -> int:
        n = js_number(v if v is not None else 0)
        if not (math.isfinite(n) and n > 0):
            return 0
        t = math.trunc(n)
        return t if t < 2**53 else float(t)  # stay a JS double above 2^53

    c = counts or {}
    out = {
        "tabSwitchCount": _int(c.get("tabSwitchCount")),
        "fullscreenExitCount": _int(c.get("fullscreenExitCount")),
        "externalScreenCount": _int(c.get("externalScreenCount")),
    }
    return {
        **out,  # type: ignore[typeddict-item]
        "suspiciousActivity": (
            out["tabSwitchCount"] >= 1 or out["fullscreenExitCount"] >= 1 or out["externalScreenCount"] >= 1
        ),
    }


class TieredLocationSignals(TypedDict):
    """The `locationSignals` block, VERBATIM in the wire shape both prompts
    declare (snake_case keys — this is a prompt-authored contract, not one of
    the brain layer's own camelCase types, and it is passed through
    JSON.stringify untouched)."""

    resume_country: Optional[str]
    phone_country: Optional[str]
    linkedin_country: Optional[str]
    device_country: Optional[str]
    browser_timezone: Optional[str]


class ParsedResumeLocationFields(TypedDict, total=False):
    """The subset of the supply-flow résumé-parser output (`developer_detail.
    parsed_resume_data`, forwarded as `raw_profile.parsedResume`) that carries
    location signals. Field names are the parser's own (resume-parser/schema.js).
    """

    #: ISO-3166 alpha-2 per the parser prompt ("GB", "IN", …).
    country: Any
    #: Full English country name agreeing with `country`.
    country_full_name: Any
    #: The parser's phone country code; dialling prefix or ISO code.
    phone_country_code: Any
    #: Raw phone strings (or `{number}` objects); only the prefix is read.
    personal_numbers: Any


def resume_country_from_profile(
    parsed_resume: Optional[dict[str, Any]], current_location: Optional[str]
) -> Optional[str]:
    """The résumé's country. The parser's `country` is already an ISO code; its
    `country_full_name` is a country field and goes through the lenient
    normaliser (so an endonym reaches the prompt as-is for it to resolve). The
    M0 claims' `identity.currentLocation` is a joined "City, State, Country"
    string, so only its LAST segment is read, and strictly — a state or city
    must not be passed off as a country.
    """
    pr = parsed_resume if isinstance(parsed_resume, dict) else None
    from_code = strict_country_code(pr.get("country") if pr else None)
    if from_code:
        return from_code
    from_parser = normalize_country(pr.get("country_full_name") if pr else None)
    if from_parser:
        return from_parser
    if not js_truthy(current_location):
        return None
    parts = [p for p in (js_trim(p) for p in js_string(current_location).split(",")) if p]
    if len(parts) == 0:
        return None
    return strict_country_code(parts[-1])


def phone_country_from_profile(parsed_resume: Optional[dict[str, Any]]) -> Optional[str]:
    """The phone's country. Port of the brain's `parse_resume_country` phone half:
    a two-letter `phone_country_code` is taken as the ISO code; any other value
    ("+91", "91", "0091") is read as a dialling prefix; failing both, the first
    entry of `personal_numbers` (a string, or an object with `number`) is read
    for its prefix. None when nothing resolves.
    """
    if not js_truthy(parsed_resume):
        return None
    if not isinstance(parsed_resume, dict):
        return None  # e.g. a string: `"x".phone_country_code` is undefined in JS
    pcc = parsed_resume.get("phone_country_code")
    if isinstance(pcc, str) and js_trim(pcc):
        t = js_trim(pcc)
        if _ALPHA2_RE.match(t):
            return t.upper()
        from_prefix = parse_phone_country_code(t)
        if from_prefix:
            return from_prefix
    numbers = parsed_resume.get("personal_numbers")
    if isinstance(numbers, list) and len(numbers) > 0:
        first = numbers[0]
        if isinstance(first, str):
            raw: Any = first
        elif first and isinstance(first, (dict, list)):
            raw = first.get("number") if isinstance(first, dict) else None
        else:
            raw = None
        if isinstance(raw, str):
            return parse_phone_country_code(raw)
    return None


def build_tiered_location_signals(args: dict[str, Any]) -> TieredLocationSignals:
    """Args (TS keys):
      parsedResume           `raw_profile.parsedResume` off the profile snapshot.
      resumeCurrentLocation  `claims.identity.currentLocation` from the M0 claims dict.
      consentIpLocation      `alan_interview_sessions.consent_ip_location`.
      browserTimezone        `alan_interview_sessions.browser_metadata.browserTimezone`.
      linkedinCountryRaw     A LinkedIn-derived country IF a source ever exists; none does today.
    """
    browser_tz = args.get("browserTimezone")
    tz = js_trim(browser_tz) if isinstance(browser_tz, str) else ""
    linkedin_raw = args.get("linkedinCountryRaw")
    return {
        "resume_country": resume_country_from_profile(args.get("parsedResume"), args.get("resumeCurrentLocation")),
        "phone_country": phone_country_from_profile(args.get("parsedResume")),
        "linkedin_country": normalize_country(linkedin_raw) if js_truthy(linkedin_raw) else None,
        "device_country": country_from_ip_location(args.get("consentIpLocation")),
        "browser_timezone": tz or None,
    }


__all__ = [
    "COUNTRY_NAMES",
    "US_STATES",
    "PHONE_CC_TO_ISO",
    "ISO_NUMERIC",
    "normalize_country",
    "strict_country_code",
    "country_from_ip_location",
    "parse_phone_country_code",
    "TURN_SEP",
    "OPENING_TURN_COUNT",
    "build_opening_turns",
    "build_closing_turns",
    "BehavioralSignals",
    "build_behavioral_signals",
    "TieredLocationSignals",
    "ParsedResumeLocationFields",
    "resume_country_from_profile",
    "phone_country_from_profile",
    "build_tiered_location_signals",
]
