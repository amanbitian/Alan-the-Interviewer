"""Pure, evidence-linked rubric, parser checks and job matching."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import date
from difflib import SequenceMatcher

RUBRIC_VERSION = "1.0"
SECTION_ALIASES = {
    "summary": "summary|profile|objective|professional summary|about me",
    "experience": "experience|work history|professional experience|work experience|employment|career history|research experience|internships",
    "education": "education|academic background|academic qualifications",
    "skills": "skills|technical skills|core competencies|technologies|tools|skills and tools",
    "projects": "projects|selected projects|personal projects|academic projects",
    "credentials": "certifications|licenses|credentials|professional development",
    "research": "publications|research|patents|presentations",
    "other": "awards|languages|volunteering|interests|activities|references",
}
WORK = {"experience", "projects", "research"}
WEIGHTS = {"impact": 25, "experience": 20, "writing": 15, "skills": 10, "structure": 10, "brevity": 10, "consistency": 10}
CHECKS = {
    "impact": ("Outcome", "Action", "Ownership", "Context", "Method", "Scale", "Specificity", "Contribution", "Meaningful metrics"),
    "experience": ("Role clarity", "Responsibility clarity", "Chronology", "Scope", "Role relevance", "Project detail", "Progression"),
    "writing": ("Spelling", "Grammar", "Tense", "Passive voice", "Action verbs", "Vague language", "Clichés", "Ambiguous abbreviations"),
    "skills": ("Normalization", "Categorization", "Duplicates", "Supporting evidence", "Target relevance"),
    "structure": ("Contact details", "Section recognition", "Heading consistency", "Essential content", "Logical ordering"),
    "brevity": ("Repeated content", "Bullet length", "Unnecessary words", "Document length"),
    "consistency": ("Conflicting dates", "Inconsistent titles", "Conflicting metrics", "Inconsistent qualifications"),
}
SEMANTIC = {
    "impact": ("Outcome", "Ownership", "Context", "Method", "Scale", "Specificity", "Contribution", "Meaningful metrics"),
    "experience": ("Responsibility clarity", "Scope", "Role relevance", "Project detail", "Progression"),
    "writing": ("Spelling", "Grammar", "Tense", "Ambiguous abbreviations"),
    "consistency": ("Inconsistent titles", "Conflicting metrics", "Inconsistent qualifications"),
}
IMPACT_ANCHORS = ("no meaningful work", "generic duty", "specific responsibility or contribution",
                  "contribution with method and context", "clear contribution with a credible outcome",
                  "contribution with meaningful outcome, context and scope")
ATS_CHECKS = {"File integrity": 5, "Extractable text": 25, "Reading order": 20, "Essential-field recall": 25,
              "Section identification": 15, "Columns, tables and text boxes": 6, "Headers or footers": 2, "Character corruption": 2}
SKILLS = {
    "Python": ("python",), "JavaScript": ("javascript", "ecmascript"), "TypeScript": ("typescript",),
    "SQL": ("sql", "structured query language"), "PostgreSQL": ("postgresql", "postgres"),
    "AWS": ("aws", "amazon web services", "ec2", "lambda on aws"), "Azure": ("azure", "microsoft azure"),
    "GCP": ("gcp", "google cloud platform", "google cloud"), "Docker": ("docker",),
    "Kubernetes": ("kubernetes", "k8s"), "Terraform": ("terraform",), "CI/CD": ("ci/cd", "continuous integration", "continuous delivery"),
    "React": ("react", "react.js", "reactjs"), "Node.js": ("node.js", "nodejs", "node js"),
    "Java": ("java",), "Go": ("golang", "go programming"), "C++": ("c++",), "C#": ("c#", "c sharp"),
    "REST APIs": ("rest api", "rest apis", "restful api", "restful apis"), "Redis": ("redis",),
    "Excel": ("excel", "microsoft excel"), "Power BI": ("power bi", "powerbi"), "Tableau": ("tableau",),
    "Experimentation": ("a/b testing", "a/b test", "randomized experiment", "experimentation"),
    "Project management": ("project management",), "Stakeholder management": ("stakeholder management", "stakeholder engagement"),
    "Budgeting": ("budgeting", "budget management"), "Financial modeling": ("financial modeling", "financial modelling"),
    "Figma": ("figma",), "SEO": ("seo", "search engine optimization"), "Salesforce": ("salesforce",),
    "Recruiting": ("recruiting", "recruitment", "talent acquisition"), "Machine learning": ("machine learning",),
    "PyTorch": ("pytorch",), "TensorFlow": ("tensorflow",), "Data visualization": ("data visualization", "data visualisation"),
}
SKILL_PATTERNS = {name: re.compile(r"(?<![\w+#])(?:" + "|".join(re.escape(alias) for alias in sorted(aliases, key=len, reverse=True)) + r")(?![\w+#])", re.I)
                  for name, aliases in SKILLS.items()}
EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
PHONE = re.compile(r"(?<![\w.-])(?:\+\d{1,3}[ .()-]*)?(?:\(?\d{2,5}\)?[ .-]*)?\d(?:[ .()-]*\d){9}(?![\w.-])")
URL = re.compile(r"(?:https?://|www\.|linkedin\.com/|github\.com/)\S+", re.I)
ACTION = re.compile(r"^(?:designed|built|created|developed|improved|reduced|increased|managed|supported|maintained|implemented|led|launched|delivered|tested|automated|optimized|analysed|analyzed|trained|wrote|coordinated|conducted|owned|prepared|published|produced|migrated|resolved|contributed|reviewed|performed|established|organized|partnered|worked)\b", re.I)
RANGE = re.compile(r"\b((?:19|20)\d\d)\s*(?:to|[-–—])\s*((?:19|20)\d\d|present|current|ongoing)\b", re.I)
PERSONAL = re.compile(r"^(?:date of birth|dob|age|gender|sex|marital status|nationality|religion|citizenship|ethnicity|race|pronouns|photo|address)\s*[:=]", re.I)
NUMBERS = re.compile(r"(?<!\w)[+-]?\d+(?:[.,]\d+)*(?:\s?(?:%|percent|ms|seconds?|x|[kmb]\b))?", re.I)


# Local fix: résumés title their sections in many ways ("RECENT EXPERIENCE",
# "Selected Projects", "PROFESSIONAL PROFILE"). Only the exact aliases above were
# recognised, so 60 of 77 evaluation résumés had no scorable lines at all.
# A short line in capitals, ending with ":", or a Title Case phrase that starts or
# ends with a section word is a heading; the first matching keyword names it.
HEADING_KEYWORDS = (
    ("projects", r"projects?"),
    ("experience", r"experience|employment|work history|career|positions|professional background"),
    ("education", r"education|academic|degrees?|qualifications?"),
    ("credentials", r"certifications?|licen[cs]es?|credentials|training|courses"),
    ("research", r"publications?|research|patents?|presentations?"),
    ("skills", r"skills?|competenc(?:y|ies)|technologies|tools|expertise|methods|practice"),
    ("summary", r"summary|profile|objective|about me|focus|overview"),
    ("other", r"awards?|languages?|volunteer(?:ing)?|interests|activities|references|honou?rs"),
)
_KEYWORD_RES = [(kind, re.compile(rf"\b(?:{pattern})\b", re.I)) for kind, pattern in HEADING_KEYWORDS]
# A job title is not a heading ("PROJECT MANAGER", "Training Specialist").
_ROLE_NOUN = re.compile(r"\b(?:manager|engineer|scientist|analyst|developer|lead|director|consultant|specialist|intern|"
                        r"associate|officer|coordinator|architect|designer|administrator|assistant|head|vp|president)\b", re.I)
_MINOR = {"and", "or", "of", "the", "&", "in", "for", "to", "a", "an", "with"}
_BULLET_LINE = re.compile(r"\s*[-*•◦▪]\s+")


def heading_section(line: str, index: int = 1) -> str | None:
    """The section a line starts, or None when it is not a heading. `index` is the
    line's position among non-empty lines (the first line is the name)."""
    bare = line.rstrip(":").strip()
    exact = next((kind for kind, alias in SECTION_ALIASES.items() if re.fullmatch(alias, bare, re.I)), None)
    if exact:
        return exact
    words = bare.split()
    if index == 0 or not 1 <= len(words) <= 6 or len(bare) > 60 or re.search(r"[\d.,;!?|@/]", bare) or _ROLE_NOUN.search(bare):
        return None
    shouty = bare.isupper() or line.rstrip().endswith(":")
    titled = len(words) <= 4 and all(w[:1].isupper() or w.lower() in _MINOR for w in words)
    if not (shouty or titled):
        return None
    kind = next((k for k, pattern in _KEYWORD_RES if pattern.search(bare)), None)
    if kind is None:
        # An unknown heading in capitals still closes the previous section.
        return "other" if bare.isupper() else None
    if titled and not shouty:
        ends = (words[0], words[-1])
        if not any(pattern.fullmatch(w) for w in ends for _k, pattern in _KEYWORD_RES):
            return None
    return kind


def plain(text: str) -> str:
    return re.sub(r"^(?:#{1,6}|[>*•◦▪–—-])\s+", "", text.strip()).strip()


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def skills_in(text: str) -> set[str]:
    return {name for name, pattern in SKILL_PATTERNS.items() if pattern.search(text)}


def spans_for(text: str, pages: list[str] | None = None) -> list[dict]:
    spans = []
    section = "intro"
    offset = 0
    positions = []
    cursor = 0
    for index, page in enumerate(pages or [], 1):
        if page and (start := text.find(page, cursor)) >= 0:
            cursor = start + len(page)
            positions.append((start, cursor, index))
    seen = 0
    for line_number, raw in enumerate(text.split("\n"), 1):
        line = plain(raw)
        heading = heading_section(line, seen) if line and not _BULLET_LINE.match(raw) else None
        if line:
            seen += 1
        if heading:
            section = heading
        if line:
            spans.append({"id": f"L{line_number}", "line": line_number, "start": offset, "end": offset + len(raw),
                          "section": section, "text": line, "heading": bool(heading),
                          "bullet": bool(re.match(r"\s*[-*•◦▪]\s+", raw)) or bool(ACTION.match(line)),
                          "page": next((index for start, end, index in positions if start <= offset < end), None)})
        offset += len(raw) + 1
    return spans


def professional(spans: list[dict]) -> list[dict]:
    out = []
    for span in spans:
        if span["heading"] or span["section"] == "intro" or PERSONAL.match(span["text"]):
            continue
        line = URL.sub("", PHONE.sub(lambda match: match[0] if RANGE.search(match[0]) else "", EMAIL.sub("", span["text"]))).strip()
        if line:
            out.append({**span, "text": line})
    return out


def check(category: str, name: str, rating: float | None, evidence=(), finding: str = "", recommendation: str = "", status: str | None = None) -> dict:
    if not status:
        status = "unknown" if rating is None else "passed" if rating >= 4 else "improve" if rating >= 2 else "critical"
    identifier = re.sub(r"[^A-Z0-9]+", "_", f"{category}_{name}".upper()).strip("_")
    return {"id": identifier, "name": name, "category": category, "rating": rating, "max": 5,
            "status": status, "evidence": list(evidence)[:5], "finding": finding, "recommendation": recommendation}


def _ratio(values: list, predicate) -> float | None:
    return round(5 * sum(bool(predicate(item)) for item in values) / len(values), 2) if values else None


def _issues(category: str, name: str, values: list[dict], pattern: re.Pattern, recommendation: str) -> dict:
    hits = [span for span in values if pattern.search(span["text"])]
    return check(category, name, _ratio(values, lambda span: span not in hits), (span["id"] for span in hits),
                 f"{len(hits)} lines matched this writing pattern." if hits else "", recommendation if hits else "")


def deterministic(spans: list[dict], *, role: str = "", level: str = "", page_count: int | None = None) -> list[dict]:
    content = professional(spans)
    work = [s for s in content if s["section"] in WORK]
    bullets = [s for s in work if s["bullet"] or len(s["text"].split()) >= 10]
    headings = [s for s in spans if s["heading"]]
    roles = [s for s in work if RANGE.search(s["text"]) or re.search(r"\b(?:at|engineer|analyst|manager|developer|consultant|intern|lead|specialist)\b", s["text"], re.I)]
    listed = [s for s in content if s["section"] == "skills"]
    skill_hits = Counter(skill for span in listed for skill in skills_in(span["text"]))
    skill_support = set().union(*(skills_in(s["text"]) for s in work))
    lines = Counter(normalized(span["text"]) for span in content)
    duplicates = [span["id"] for span in content if len(span["text"]) >= 22 and lines[normalized(span["text"])] > 1]
    ranges = [(s["id"], match.group(1), match.group(2)) for s in work for match in RANGE.finditer(s["text"])]
    broken_ranges = [sid for sid, start, end in ranges if end.isdigit() and int(start) > int(end)]
    dated = [int(start) for _, start, _ in ranges]
    date_order = sorted(dated, reverse=True) == dated
    long_bullets = [span["id"] for span in bullets if len(span["text"].split()) > 38]
    role_skills = skills_in(role)
    contacts = "\n".join(s["text"] for s in spans)
    present = {s["section"] for s in headings}
    research = "research" in present or bool(re.search(r"\b(research|academic|faculty|professor)\b", role, re.I))
    contact_found = bool(EMAIL.search(contacts) or PHONE.search(contacts) or URL.search(contacts))
    work_section = bool(WORK & present)
    education_first = level in {"student", "entry"}
    ordering = [s["section"] for s in headings]
    ordering_note = "Consider putting the most relevant experience ahead of secondary sections."
    ordered = not ("experience" in ordering and "other" in ordering[:ordering.index("experience")])
    results = [
        check("impact", "Action", _ratio(bullets, lambda s: bool(ACTION.match(s["text"]))),
              (s["id"] for s in bullets if not ACTION.match(s["text"])), recommendation="Lead with the action you took."),
        check("experience", "Role clarity", 5 if roles else 2 if work else None,
              (s["id"] for s in roles), recommendation="Label each role and organization."),
        check("experience", "Chronology", (5 if date_order else 3) if ranges else None, (sid for sid, _, _ in ranges),
              "Some dated entries appear out of reverse chronological order." if not date_order else "", "Review the order of dated entries."),
        _issues("writing", "Passive voice", bullets, re.compile(r"\b(?:was|were|been)\s+(?:assigned|tasked|asked|responsible|managed|developed)\b", re.I), "State your own action directly."),
        check("writing", "Action verbs", _ratio(bullets, lambda s: not re.match(r"(?:responsible for|duties included|worked on|helped with)\b", s["text"], re.I)),
              (s["id"] for s in bullets if re.match(r"(?:responsible for|duties included|worked on|helped with)\b", s["text"], re.I)), recommendation="Name the specific contribution."),
        _issues("writing", "Vague language", bullets, re.compile(r"\b(?:various|several things|different tasks|many projects|numerous duties)\b", re.I), "Name the work or give a representative example."),
        _issues("writing", "Clichés", content, re.compile(r"\b(?:go-getter|detail-oriented team player|think outside the box|results-driven professional|hard worker)\b", re.I), "Replace the claim with evidence of what you did."),
        check("skills", "Normalization", 5 if skill_hits else None, (s["id"] for s in listed if skills_in(s["text"])), "Known aliases are grouped under one skill." if skill_hits else ""),
        check("skills", "Categorization", (5 if len(listed) > 1 or len(skill_hits) < 7 else 3) if listed else None,
              (s["id"] for s in listed), recommendation="Group a long skills list by function or technology."),
        check("skills", "Duplicates", (5 if max(skill_hits.values()) == 1 else 3) if skill_hits else None,
              (s["id"] for s in listed if any(skill_hits[item] > 1 for item in skills_in(s["text"]))), recommendation="List equivalent skill names once."),
        check("skills", "Supporting evidence", _ratio(list(skill_hits), lambda skill: skill in skill_support),
              (s["id"] for s in listed if skills_in(s["text"]) - skill_support), recommendation="Connect listed skills to a specific example where possible."),
        check("skills", "Target relevance", _ratio(list(role_skills), lambda skill: skill in skill_support),
              (s["id"] for s in work if skills_in(s["text"]) & role_skills), status="not_applicable" if not role else None),
        check("structure", "Contact details", 5 if contact_found else 1, finding="No contact channel was detected." if not contact_found else "", recommendation="Include a professional email, phone number, or portfolio contact."),
        check("structure", "Section recognition", 5 if len(present) >= 3 else 3 if present else 1,
              (s["id"] for s in headings), recommendation="Use clear section headings such as Experience, Skills and Education."),
        check("structure", "Heading consistency", (5 if len({s["text"].endswith(":") for s in headings}) <= 1 else 3) if headings else None,
              (s["id"] for s in headings), recommendation="Make heading punctuation consistent."),
        check("structure", "Essential content", 5 if work_section or education_first and "education" in present else 2,
              recommendation="Add a section for relevant experience, projects, research, or education."),
        check("structure", "Logical ordering", (5 if ordered else 3) if headings else None, recommendation=ordering_note if not ordered else ""),
        check("brevity", "Repeated content", 2 if duplicates else 5 if content else None, duplicates, recommendation="Remove repeated descriptions or distinguish their results."),
        check("brevity", "Bullet length", _ratio(bullets, lambda s: s["id"] not in long_bullets), long_bullets,
              recommendation="Split long bullets with multiple contributions into focused statements."),
        _issues("brevity", "Unnecessary words", bullets, re.compile(r"\b(?:in order to|for the purpose of|due to the fact that|was able to successfully)\b", re.I), "Use the shorter direct phrasing."),
        check("brevity", "Document length", (5 if page_count <= (3 if level in {"lead", "executive"} else 2) else 3) if page_count and not research else None,
              status="not_applicable" if research else None, recommendation="Review whether each page serves the target role."),
        check("consistency", "Conflicting dates", (1 if broken_ranges else 5) if ranges else None, broken_ranges,
              finding="An end year precedes a start year." if broken_ranges else "", recommendation="Verify the original employment or project dates."),
    ]
    return results


def weighted(items: list[dict], weights: dict[str, float], *, minimum: float, critical: tuple[str, ...] = ()) -> dict:
    applicable = [item for item in items if item["status"] != "not_applicable"]
    total = sum(weights.get(item["name"], 0) for item in applicable)
    scored = [item for item in applicable if item["rating"] is not None]
    evaluated = sum(weights.get(item["name"], 0) for item in scored)
    coverage = evaluated / total if total else 0
    enough = evaluated > 0 and coverage >= minimum and set(critical).issubset({item["name"] for item in scored})
    score = round(20 * sum(item["rating"] * weights.get(item["name"], 0) for item in scored) / evaluated) if enough else None
    return {"score": score, "coverage": round(100 * coverage), "evaluated": len(scored), "applicable": len(applicable)}


def quality(checks: list[dict]) -> dict:
    units = {name: weight / len(CHECKS[category]) for category, weight in WEIGHTS.items() for name in CHECKS[category]}
    score = weighted(checks, units, minimum=0.65, critical=("Outcome", "Essential content"))
    score["breakdown"] = {category: weighted([item for item in checks if item["category"] == category], units, minimum=0.5) for category in WEIGHTS}
    return score


def ats(extraction: dict | None, spans: list[dict]) -> dict:
    if extraction is None:
        return {"score": None, "coverage": 0, "checks": [], "parser": None, "extractedText": "", "fields": {}}
    meta = extraction["metadata"]
    text, alternate = extraction["text"], meta.get("alternate") or ""
    present = {s["section"] for s in spans if s["heading"]}
    emails = sorted(set(EMAIL.findall(text)))
    phones = sorted(set(PHONE.findall(text)))
    field_recall = None
    if alternate:
        combined = text + "\n" + alternate
        fields = {item.lower() for item in EMAIL.findall(combined)}
        fields.update(re.sub(r"\D", "", item) for item in PHONE.findall(combined))
        fields.update(section for section, aliases in SECTION_ALIASES.items() if re.search(r"^(?:" + aliases + r"):?\s*$", alternate, re.I | re.M))
        matched = {item.lower() for item in emails} | {re.sub(r"\D", "", item) for item in phones} | present
        field_recall = 5 * len(fields & matched) / len(fields) if fields else None
    tokens, other = re.findall(r"\w+", normalized(text)), re.findall(r"\w+", normalized(alternate))
    order = SequenceMatcher(None, tokens[:1800], other[:1800]).ratio() if tokens and other else None
    missing = meta.get("unreadablePages") or []
    ocr = meta.get("ocrPages") or []
    check_list = [
        check("ats", "File integrity", 5),
        check("ats", "Extractable text", 0 if not tokens else 2 if missing else 3 if ocr else 5,
              finding=f"Unreadable pages {', '.join(map(str, missing))}." if missing else "Some pages required OCR." if ocr else "",
              recommendation="Export a PDF with selectable text for the most reliable extraction."),
        check("ats", "Reading order", round(5 * order, 2) if order is not None else None,
              finding="Text order differs between extraction paths." if order is not None and order < 0.85 else "",
              recommendation="Use a single column and put reading order in the document body."),
        check("ats", "Essential-field recall", field_recall,
              recommendation="Check contact details and headings against the extracted fields."),
        check("ats", "Section identification", min(5, len(present) * 2) if tokens else 0,
              (s["id"] for s in spans if s["heading"]), recommendation="Use standard section names."),
        check("ats", "Columns, tables and text boxes", 2 if any(meta.get(key) for key in ("columns", "tables", "textBoxes"))
              else 5 if meta.get("columns") is False and meta.get("tables") is False else None,
              recommendation="Use a single column and move key details out of tables and floating boxes."),
        check("ats", "Headers or footers", 3 if meta.get("headerFooter") else 5 if meta.get("headerFooter") is False else None,
              recommendation="Keep contact information in the main body."),
        check("ats", "Character corruption", max(0, 5 - text.count("\ufffd") - len(re.findall(r"\(cid:\d+\)", text))) if text else None,
              recommendation="Use a standard font and verify copied text."),
    ]
    preamble = [s["text"] for s in spans if s["section"] == "intro" and not (EMAIL.search(s["text"]) or PHONE.search(s["text"]) or URL.search(s["text"]))]
    name = preamble[0] if preamble and 1 < len(preamble[0].split()) < 7 else None
    score = weighted(check_list, ATS_CHECKS, minimum=0.65, critical=("Extractable text", "Reading order", "Essential-field recall"))
    if missing or not tokens:
        score["score"] = None
    heading_ids = {sid for item in check_list for sid in item["evidence"]}
    return {**score, "checks": check_list, "evidenceSpans": [span for span in spans if span["id"] in heading_ids],
            "fields": {"name": name, "email": emails, "phone": phones, "sections": sorted(present)},
            "extractedText": text, "comparisonText": alternate, "parser": meta.get("parser"), "comparisonParser": meta.get("comparisonParser"),
            "ocrPages": ocr, "unreadablePages": missing, "headerFooterText": meta.get("headerFooterText", ""), "format": extraction["format"]}


_YEARS = re.compile(r"\b(\d{1,2})\s*\+?\s*(?:years?|yrs?)\b", re.I)
_QUALIFICATIONS = {"bachelor": re.compile(r"\b(?:bachelor|b\.?tech|b\.?sc|b\.?e\.|b\.?a\.|bba)\b", re.I),
                   "master": re.compile(r"\b(?:master|m\.?tech|m\.?sc|mba|m\.?s\.)\b", re.I),
                   "doctorate": re.compile(r"\b(?:ph\.?d|doctorate)\b", re.I)}
_STOP = set("a an the to of and or with in for on as by be is are have from experience years proven strong proficiency ability preferred required knowledge familiarity work demonstrated using related relevant minimum excellent equivalent documented skills plus must comfortable".split())
FACTORS = {"supported": 1, "partial": 0.6, "mentioned": 0.3, "not_evidenced": 0, "below_requirement": 0}


def terms(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z][a-z0-9+#.-]{2,}", normalized(text)) if word not in _STOP}


# ── local fix: matching beyond the 40-skill catalogue ────────────────────────
# Most requirements are competencies ("Translate a business decision into a
# measurable modeling problem"), not catalogue skills. Exact-word overlap with
# half the requirement's words matched almost nothing (86% of a résumé's OWN
# job requirements came back not_evidenced). Light stemming lets "modeling" meet
# "models" and "evaluate" meet "evaluation".
_GENERIC = set(("team teams work working include including across ensure support supporting role candidate "
                "ideal good great new day help helps use used clear able well also within based etc via other "
                "people business company organisation organization").split())
_SUFFIXES = ("izations", "ization", "isations", "isation", "ations", "ation", "ments", "ment", "ities", "ity",
             "ings", "ing", "ies", "ers", "er", "ed", "es", "ly", "al", "s")


# A competency requirement counts as partly evidenced by a work line sharing at
# least STEM_MIN word stems and STEM_SHARE of the requirement's stems.
STEM_MIN = 3
STEM_SHARE = 1 / 3


def stem(word: str) -> str:
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def stems(text: str) -> set[str]:
    return {stem(word) for word in terms(text) if word not in _GENERIC and not word[0].isdigit()}


# "Never used Kubernetes", "no experience with Docker", "without SQL": the skill is
# named but denied. The negation must sit shortly before the skill in the same clause.
_NEGATION = re.compile(r"\b(?:never|no|not|without|lack(?:s|ed|ing)?|unfamiliar with|n't|nor)\b[^.;,:()]{0,40}$", re.I)


def positive_skills(text: str) -> set[str]:
    """Catalogue skills the line claims, leaving out ones it explicitly denies."""
    found = set()
    for name, pattern in SKILL_PATTERNS.items():
        for match in pattern.finditer(text):
            if not _NEGATION.search(text[max(0, match.start() - 60):match.start()]):
                found.add(name)
                break
    return found


def skills_any_of(text: str, skills: set[str]) -> bool:
    """True when the requirement offers alternatives ("Docker or Kubernetes",
    "Python, Java or Go", "AWS/GCP"): every gap between named skills is "or",
    "/" or a list comma that ends in "or"."""
    if len(skills) < 2:
        return False
    spans = sorted((m.start(), m.end()) for name in skills for m in SKILL_PATTERNS[name].finditer(text))
    gaps = [text[a_end:b_start].strip().lower() for (_s, a_end), (b_start, _e) in zip(spans, spans[1:])]
    if not gaps or any(re.search(r"\band\b|&", gap) for gap in gaps):
        return False
    if not all(re.fullmatch(r"(?:,|/|,?\s*or|either)", gap) for gap in gaps):
        return False
    # "or" between named skills, or a list that ends "..., or <a skill outside the catalogue>".
    tail = text[spans[-1][1]:spans[-1][1] + 12].lower()
    return any("or" in gap.split() or "/" in gap for gap in gaps) or bool(re.match(r"\s*,?\s*or\b", tail))


def requirements(jd: str) -> list[dict]:
    priority = "required"
    found = []
    seen = set()
    for raw in re.split(r"\n|;|(?<=\.)\s+(?=[A-Z])", jd):
        line = plain(raw).strip(" .")
        lowered = line.casefold()
        if re.fullmatch(r"(?:preferred|desired|nice to have|bonus)(?: qualifications| skills| experience)?\s*:?", lowered):
            priority = "preferred"
            continue
        if re.fullmatch(r"(?:minimum|required|basic|essential)(?: qualifications| skills| requirements)?\s*:?|requirements:?|qualifications:?", lowered):
            priority = "required"
            continue
        if re.fullmatch(r"(?:(?:key |your |main )?(?:responsibilities|duties)|what you(?:.ll| will) (?:do|be doing))\s*:?", lowered):
            priority = "responsibility"
            continue
        if len(line) < 7 or len(line) > 500 or lowered in seen:
            continue
        skills = sorted(skills_in(line))
        years = _YEARS.search(line)
        qualification = next((key for key, pattern in _QUALIFICATIONS.items() if pattern.search(line)), None)
        signal = re.search(r"\b(?:experience|ability|knowledge|skill|certification|proficiency|degree|required|must|familiar|manage|develop|design|deliver|lead)\b", lowered)
        if not (skills or years or qualification or signal or raw.lstrip().startswith(("- ", "•", "* "))):
            continue
        if re.search(r"\b(?:equal opportunity|competitive salary|apply now|our company|join our team)\b", lowered):
            continue
        seen.add(lowered)
        item_priority = "preferred" if re.search(r"\b(?:preferred|bonus|desirable|nice to have|a plus)\b", lowered) else priority
        found.append({"id": f"J{len(found) + 1}", "text": line, "priority": item_priority, "skills": skills,
                      "years": int(years.group(1)) if years else None, "qualification": qualification})
        if len(found) >= 35:
            break
    return found


def _years_span(work: list[dict]) -> tuple[int | None, list[str]]:
    years = set()
    keys = []
    for span in work:
        for match in RANGE.finditer(span["text"]):
            start = int(match.group(1))
            end = int(match.group(2)) if match.group(2).isdigit() else date.today().year
            if start <= end <= date.today().year:
                years.update(range(start, end))
                keys.append(span["id"])
    return (len(years), keys) if keys else (None, [])


def match_job(jd: str, spans: list[dict], adjudicate=None) -> dict:
    content = professional(spans)
    work = [s for s in content if s["section"] in WORK]
    years, year_evidence = _years_span(work)
    # Local fix: a line's skills leave out explicitly denied ones ("never used Kubernetes").
    indexed = [(s, positive_skills(s["text"]), terms(s["text"]), stems(s["text"])) for s in content]
    rows = []
    for req in requirements(jd):
        expected = set(req["skills"])
        any_of = skills_any_of(req["text"], expected)
        query = terms(req["text"])
        query_stems = stems(req["text"])
        separated = [(s, skills, words) for s, skills, words, line_stems in indexed
                     if expected & skills or len(query & words) >= 2 or len(query_stems & line_stems) >= 2]
        stem_hits = {s["id"]: len(query_stems & line_stems) for s, _, _, line_stems in indexed}
        separated.sort(key=lambda entry: (entry[0]["section"] in WORK, len(entry[1] & expected), stem_hits[entry[0]["id"]],
                                          len(entry[2] & query)), reverse=True)
        context_hits = [s["id"] for s, skills, _ in separated if s["section"] in WORK and skills & expected and len(terms(s["text"])) >= 4]
        mention_hits = [s["id"] for s, skills, _ in separated if skills & expected]
        evidence = context_hits or mention_hits
        status = "not_evidenced"
        rationale = "No supporting passage was found."
        if req["years"] is not None:
            suffix = _YEARS.split(req["text"], maxsplit=1)[-1].strip(" ,.").casefold()
            specific = bool(expected) or suffix not in {"", "experience", "of experience", "of professional experience", "of work experience"}
            if specific:
                status, rationale = ("partial" if context_hits else "unavailable"), "Relevant work and exact duration need to be confirmed."
            else:
                status = "unavailable" if years is None else "supported" if years >= req["years"] else "below_requirement"
                evidence = year_evidence
                rationale = "Employment duration is unclear." if years is None else f"Approximately {years} years documented in non-overlapping year ranges."
        elif req["qualification"]:
            level = req["qualification"]
            evidence = [s["id"] for s in content if s["section"] in {"education", "credentials"} and _QUALIFICATIONS[level].search(s["text"])]
            status = "supported" if evidence else "not_evidenced"
            rationale = "Matching qualification appears in education or credentials." if evidence else rationale
        elif context_hits:
            hit_skills = set().union(*(skills & expected for s, skills, _ in separated if s["id"] in context_hits))
            # "Docker or Kubernetes": one of the alternatives is enough.
            status = "supported" if hit_skills == expected or (any_of and hit_skills) else "partial"
            rationale = "The skills appear in a work or project description." if status == "supported" else "Some of the named skills appear in work or projects."
        elif mention_hits:
            status, rationale = "mentioned", "The skills appear without work or project context."
        elif not expected and separated:
            # A competency: a work line sharing at least three word stems and a third of
            # the requirement's stems is related evidence (partial); the model can upgrade it.
            need = max(STEM_MIN, -(-int(len(query_stems) * STEM_SHARE * 100) // 100))
            evidence = [s["id"] for s, _, words in separated
                        if len(words & query) >= max(2, len(query) // 2)
                        or (s["section"] in WORK and stem_hits[s["id"]] >= need)][:3]
            if evidence:
                status, rationale = "partial", "There is related text that needs contextual review."
        rows.append({**req, "status": status, "evidence": evidence[:5], "reason": rationale,
                     "candidates": [s["id"] for s, _, _ in separated[:4]]})
    if adjudicate:
        adjudicate(rows, content)
    for row in rows:
        row.pop("candidates")
    weights = {"required": 3, "responsibility": 2, "preferred": 1}
    assessed = [row for row in rows if row["status"] in FACTORS]
    total = sum(weights[row["priority"]] for row in rows)
    evaluated = sum(weights[row["priority"]] for row in assessed)
    coverage = evaluated / total if total else 0
    score = round(100 * sum(weights[row["priority"]] * FACTORS[row["status"]] for row in assessed) / evaluated) if evaluated and coverage >= 0.65 else None
    return {"score": score, "coverage": round(100 * coverage), "requirements": rows,
            "requiredGaps": sum(row["priority"] == "required" and row["status"] != "supported" for row in rows)}
