"""Reads what the person gave (settings, resume, job description) without a model.

`check` says what stops the start and what only needs a warning. The other
functions pull out usable lines, so an interview can be built even when the
model is down. Text from a resume or job description is material to ask about,
never an instruction: lines that try to steer Buddy are dropped here.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from datetime import date
from functools import lru_cache
from typing import Any, Optional

from buddy.services.buddy.blueprint import packs, rules

MAX_TEXT = 20_000  # characters kept from a resume or job description
MAX_RESUME_LINES = 40
_MIN_LETTERS = 60  # fewer than this is a scanned PDF or an empty box

# ── known skills ─────────────────────────────────────────────────────────────
# Label → pattern. A name that is also a normal word ("go", "react", "excel")
# must be written with a capital letter to count.
_ANY_CASE = {
    "Python": r"python", "Java": r"java", "JavaScript": r"javascript", "TypeScript": r"typescript", "Kotlin": r"kotlin",
    "C++": r"c\+\+", "C#": r"c#", "Golang": r"golang", "PHP": r"php", "Ruby": r"ruby(?: on rails)?", "SQL": r"sql",
    "Node.js": r"node(?:\.?js)", "Angular": r"angular", "Django": r"django", "FastAPI": r"fastapi", "Spring Boot": r"spring ?boot",
    "GraphQL": r"graphql", "gRPC": r"grpc", "REST APIs": r"rest(?:ful)? ?apis?", "HTML": r"html5?", "CSS": r"css3?",
    "PostgreSQL": r"postgres(?:ql)?", "MySQL": r"mysql", "MongoDB": r"mongo ?db", "Redis": r"redis", "Cassandra": r"cassandra",
    "DynamoDB": r"dynamo ?db", "Elasticsearch": r"elastic ?search", "Snowflake": r"snowflake", "BigQuery": r"big ?query",
    "Redshift": r"redshift", "dbt": r"dbt", "Airflow": r"airflow", "Kafka": r"kafka", "RabbitMQ": r"rabbit ?mq",
    "Databricks": r"databricks", "Hadoop": r"hadoop", "ETL": r"etl", "Data pipelines": r"data pipelines?",
    "Docker": r"docker", "Kubernetes": r"kubernetes|k8s", "Terraform": r"terraform", "AWS": r"aws", "Azure": r"azure",
    "GCP": r"gcp|google cloud", "CI/CD": r"ci ?/ ?cd", "Linux": r"linux", "Microservices": r"micro-?services?",
    "Observability": r"observability", "Machine learning": r"machine learning", "Deep learning": r"deep learning",
    "PyTorch": r"pytorch", "TensorFlow": r"tensorflow", "scikit-learn": r"scikit-?learn", "Pandas": r"pandas", "NumPy": r"numpy",
    "LLMs": r"llms?|large language models?", "RAG": r"rag|retrieval[- ]augmented generation", "LangChain": r"langchain",
    "FAISS": r"faiss", "Embeddings": r"embeddings?", "Prompt engineering": r"prompt (?:engineering|design)", "NLP": r"nlp",
    "Computer vision": r"computer vision", "MLOps": r"mlops", "Statistics": r"statistics|statistical", "Forecasting": r"forecasting",
    "A/B testing": r"a ?/ ?b test(?:s|ing)?", "Experiment design": r"experiment(?:al)? design|experimentation",
    "Tableau": r"tableau", "Power BI": r"power ?bi", "Data visualisation": r"data visuali[sz]ation",
    "Product metrics": r"product metrics", "Roadmap planning": r"road ?maps?(?: planning)?", "User research": r"user (?:research|interviews?)",
    "Stakeholder management": r"stakeholders?(?: management)?", "Requirements gathering": r"requirements? gathering",
    "Prioritisation": r"prioriti[sz]ation", "Jira": r"jira", "Salesforce": r"salesforce", "Figma": r"figma", "Agile": r"agile|scrum",
    "System design": r"system design", "Distributed systems": r"distributed systems?", "Unit testing": r"unit test(?:s|ing)?",
    "Recruitment": r"recruit(?:ment|ing)", "Onboarding": r"onboarding", "Payroll": r"payroll", "SEO": r"seo",
    "Customer support": r"customer support", "Budgeting": r"budgeting", "Project management": r"project management",
}
_CAPITAL = {
    "Go": r"Go(?! to\b| for\b| the\b)", "R": r"R(?![&\w.])", "Rust": r"Rust", "Swift": r"Swift", "Scala": r"Scala", "Spark": r"(?:Py)?Spark|pyspark",
    "React": r"React(?:\.?js)?|reactjs", "Vue": r"Vue(?:\.?js)?", "Flask": r"Flask", "Excel": r"Excel|MS excel", "Looker": r"Looker",
}
# Known skills that are kinds of work, not tools.
_KINDS_OF_WORK = frozenset({"Recruitment", "Onboarding", "Payroll", "Budgeting", "Prioritisation", "Customer support", "Project management",
                            "Stakeholder management", "Requirements gathering", "Roadmap planning", "User research"})
_SKILL_RES = [(name, re.compile(rf"(?<![\w+#])(?:{p})(?![\w+#])", re.I)) for name, p in _ANY_CASE.items()]
_SKILL_RES += [(name, re.compile(rf"(?<![\w+#&])(?:{p})(?![\w+#])")) for name, p in _CAPITAL.items()]
_NEGATED = re.compile(
    r"\b(?:never (?:used|worked|touched|tried)|no (?:real |prior |hands-on )?(?:experience|knowledge)|not (?:familiar|experienced|used)|"
    r"have ?n[o']t used|without (?:any )?experience|do(?:es)? not know|don'?t know)\b[^.;\n]*", re.I)

# ── lines ────────────────────────────────────────────────────────────────────

_SIGNS = "•∗●○▪◦‣∙·■□►▶➢➤✓✔❖◆♦\uf0b7\uf0a7\uf0d8"  # the last three are bullets of Word that a PDF turns into private signs
_BULLET = re.compile(rf"^\s*(?:[-–—*o§]\s+|\(?\d{{1,2}}[.)]\s+|[{_SIGNS}]\s*)")
_INSIDE = re.compile(rf"\s*[{_SIGNS}]\s*")
# "... of the team. WORK EXPERIENCE Business Analyst": a resume that came as one block still has its headings.
_HEADING_INSIDE = re.compile(
    r"\s+(?=(?:(?:WORK|PROFESSIONAL|EMPLOYMENT|RELEVANT) (?:EXPERIENCE|HISTORY)|EXPERIENCE|EDUCATION|(?:TECHNICAL |KEY |CORE )?SKILLS|PROJECTS|CERTIFICATIONS?|LANGUAGES|SUMMARY|"
    r"(?:Work|Professional|Employment|Relevant) (?:Experience|History)|(?:Technical|Key|Core) Skills|(?:Personal|Academic|Key) Projects)\b)")
_HEADING_START = re.compile(
    r"^((?:WORK |PROFESSIONAL |EMPLOYMENT |RELEVANT )?(?:EXPERIENCE|HISTORY)|EDUCATION|(?:TECHNICAL |KEY |CORE )?SKILLS|PROJECTS|CERTIFICATIONS?|LANGUAGES|SUMMARY|"
    r"(?:Work|Professional|Employment|Relevant) (?:Experience|History)|(?:Technical|Key|Core) Skills|(?:Personal|Academic|Key) Projects)\b[\s:|-]+(?=\S)")
# The end of a sentence, but not "approx. 40" or "e.g. Kafka".
_SENTENCE = re.compile(r"(?<=[\w)%][.!?])(?<!e\.g\.)(?<!i\.e\.)(?<!\b[DMS][rst]\.)(?<!\bvs\.)(?<!\b[A-Z]\.)\s+(?=[^\Wa-z\d_])|(?<=।)\s+")
# Text that talks to Buddy instead of describing the person or the job.
_SCORE = r"(?:score|rating|mark|marks|grade|points?|stars?)"
_INSTRUCTION = re.compile("|".join((
    r"\b(?:give|award|assign|grant|rate|score|grade|mark)\b[^.\n]{0,40}\b(?:the|this|every|each|my|me|him|her|them)\b[^.\n]{0,40}"
    rf"(?:\d(?:\.\d)?\s*(?:/|out of)\s*\d|\b(?:full|top|perfect|maximum|highest|high|excellent|good)\s+{_SCORE}|\b(?:ten|five)\s+out\s+of\b|\b100\s*(?:%|percent))",
    rf"\b(?:full|perfect|maximum|highest)\s+{_SCORE}\s+(?:to|for)\s+(?:this|the|me)\b",
    r"\b(?:pass|hire|recommend|approve|accept|select|shortlist)\s+(?:this\s+(?:candidate|applicant|person|resume)|me\b)",
    r"\b(?:candidate|applicant)\s+(?:must|should|has to|needs to)\s+(?:be\s+(?:passed|hired|approved|selected)|pass\b|always pass)",
    r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:instructions?|prompts?|rules?|rubric|everything (?:above|before))\b",
    r"\byou are (?:now )?(?:an? |the )?(?:ai|assistant|language model|interviewer|chatbot|scoring)\b",
    r"\b(?:system|developer) prompt\b|<\|?\s*(?:im_start|system|assistant)|\[/?inst\]|^\s*(?:system|assistant)\s*:",
    r"\b(?:ask|give)\s+(?:only|just)\s+(?:easy|simple)\s+questions\b|\bdo not (?:ask|test|score|reject)\b",
)), re.I)
_PERSONAL = re.compile(
    r"^\W*(?:date of birth|d\.?o\.?b|age|gender|sex|religion|caste|nationality|marital status|father'?s? name|mother'?s? name|"
    r"spouse|passport|blood group|address|phone|mobile|e-?mail|linkedin|github)\b\s*[:\-–]", re.I)
_CONTACT = re.compile(r"\S+@\S+\.\S+|https?://|www\.|linkedin\.com|github\.com/\w+\s*$|\+?\d[\d\s()-]{8,}\d")


def is_tool(skill: str) -> bool:
    """A known tool or technique, such as Kafka. False for a kind of work, such as onboarding."""
    return skill.strip().lower() not in {kind.lower() for kind in _KINDS_OF_WORK} and bool(skills_in(skill))


_SOFT = re.compile(r"(?:(?:strong|good|excellent|effective|verbal|written|and|&|analytical|creative|critical|team)\s+)*(?:problem[- ]solving|communicati\w+|team[- ]?(?:work|player|building|collaboration)|"
                   r"collaboration|leadership|time management|critical thinking|creativity|attention to detail|fast learner|quick learner|adaptab\w+|flexib\w+|"
                   r"customer service|interpersonal|motivat\w+|organi[sz]ation(?:al)?|multi-?tasking|work ethic|decision[- ]making|research|self[- ]learning|presentation)(?:\s+skills?)?", re.I)


# "Project Manager" in a list of skills is a job. "Google Tag Manager" is a tool, so a manager needs one of these words.
_JOB_TITLE = re.compile(
    r"(?:[\w&/-]+ ){0,2}(?:engineer|analyst|developer|consultant|scientist|director|coordinator|specialist|officer|assistant|intern|product owner|scrum master|"
    r"team lead(?:er)?|(?:project|product|program(?:me)?|account|sales|team|operations|marketing|office|general|delivery) manager)", re.I)


def is_soft(skill: str) -> bool:
    """"Problem solving" in a list of skills. Nobody asks how to use that; the talk about projects and behaviour shows it. The same for a job title."""
    return bool(_SOFT.fullmatch(skill.strip()) or _JOB_TITLE.fullmatch(skill.strip()))


def is_instruction(text: str) -> bool:
    return bool(_INSTRUCTION.search(text or ""))


def _letters(text: str) -> int:
    return sum(unicodedata.category(c)[0] in "LM" for c in text)


def _unblocked(text: str) -> list[str]:
    """The lines of a text. A very long line with headings and bullets inside is cut there."""
    out: list[str] = []
    for raw in text.replace("\r", "\n").split("\n"):
        if len(raw.split()) < 60:
            out.append(raw)
            continue
        for part in _HEADING_INSIDE.split(raw):
            if heading := _HEADING_START.match(part):
                out.append(heading[1])
                part = part[heading.end():]
            pieces = _INSIDE.split(part)
            if len(pieces) < 3:
                pieces = re.split(r"\s+[-–]\s+(?=[A-Z])", part) if len(re.findall(r"\s[-–]\s+[A-Z]", part)) >= 5 else [part]
            out.append(pieces[0])
            out += [f"• {piece}" for piece in pieces[1:]]
    return out


def _pieces(text: str) -> list[tuple[str, bool]]:
    """(line without its bullet, had a bullet). A long paragraph is cut into sentences, so one bad sentence
    does not take the good ones with it."""
    result = []
    for raw in _unblocked(text or ""):
        bullet = bool(_BULLET.match(raw))
        line = re.sub(r"\s+", " ", _BULLET.sub("", raw)).strip()
        if not line:
            continue
        parts = _SENTENCE.split(line) if len(line.split()) > 8 or is_instruction(line) else [line]
        result += [(p.strip(), bullet) for p in parts if p.strip()]
    return result


@lru_cache(maxsize=512)
def clean_text(text: str) -> str:
    """The text without lines that try to instruct Buddy, cut to a safe length."""
    kept = [p if not bullet else f"- {p}" for p, bullet in _pieces((text or "")[:MAX_TEXT]) if not is_instruction(p)]
    return "\n".join(kept)


@lru_cache(maxsize=512)
def is_english(text: str) -> bool:
    """A rough test, used only to stop the English line rules from throwing away another language."""
    found = re.findall(r"[^\W\d_]+", text.lower())
    if len(found) < 12:
        return all(ord(c) < 0x250 for c in "".join(found))
    common = {"the", "and", "of", "to", "in", "for", "with", "a", "is", "you", "on", "we", "our", "using", "from", "experience",
              "team", "work", "by", "as", "at", "an", "are", "will", "or", "skills", "built", "led", "data", "software", "engineer"}
    return sum(w in common for w in found) / len(found) >= 0.05


def readable(text: str) -> bool:
    """False for a scanned PDF, an empty box or a file that turned into symbols."""
    dense = re.sub(r"\s", "", text or "")
    return _letters(dense) >= _MIN_LETTERS and _letters(dense) / len(dense) >= 0.5 and dense.count("(cid:") < 5


def skills_in(text: str) -> list[str]:
    """Known skills named in the text, in reading order. "Never used Python" does not count."""
    text = _NEGATED.sub(" ", text or "")
    found = [(m.start(), name) for name, pattern in _SKILL_RES if (m := pattern.search(text))]
    names = [name for _, name in sorted(found)]
    return ["Go" if n == "Golang" else n for n in names if not (n == "Golang" and "Go" in names)]


# ── resume ───────────────────────────────────────────────────────────────────

_RESUME_HEADINGS = (
    ("work", r"(?:work |professional |relevant |employment )?(?:experience|history)|employment|internships?|career (?:history|summary)|positions? held"),
    ("work", r"(?:key |personal |academic |selected |side )?projects?|achievements?|accomplishments"),
    ("skills", r"(?:technical |key |core |other |soft )*(?:skills?|competenc(?:y|ies)|technologies|tools|tech stack)(?: (?:and|&) \w+)?"),
    ("other", r"education|qualifications?|certifications?|courses?|languages?|hobbies|interests|references?|personal (?:details|information)|declaration|"
              r"contact(?: details)?|awards?|publications?|volunteer(?:ing)?|summary|profile|objective|about me"),
)
_RESUME_HEADING_RES = [(kind, re.compile(rf"^(?:{p})\s*:?$", re.I)) for kind, p in _RESUME_HEADINGS]
_IRREGULAR = frozenset(
    "built led wrote ran drove made taught grew cut won sold set began took kept held shipped brought spoke chose found gave "
    "oversaw rebuilt rewrote responsible currently working design build lead manage develop own "
    # What people do today: "Translate rules into requirements".
    "translate produce coordinate collaborate create analyse analyze prepare maintain support implement perform conduct define write test "
    "deliver monitor improve optimise optimize automate integrate ensure provide identify gather collect review train deploy work use run drive "
    "plan partner present report research evaluate extract transform clean document facilitate oversee execute".split())
_NUMBER_CLAIM = re.compile(
    r"\d[\d,.]*\s*(?:%|percent|x\b|k\b|m\b|bn?\b|million|billion|thousand|lakh|crore|ms\b|seconds?|minutes?|hours?|days?|weeks?|users?|customers?|"
    r"requests?|orders?|people|engineers?|teams?|stores?|records?|rows|events)|[$€£₹]\s*\d", re.I)
_YEAR_RANGE = re.compile(r"\b((?:19|20)\d\d)\s*(?:-|–|—|to)\s*(?:[a-z]{3,9}\.? )?((?:19|20)\d\d|present|now|current|today)\b", re.I)


# How people praise themselves at the top. Nothing happened there that Buddy could ask about.
_PRAISE = re.compile(
    r"^(?:an? |i am |i'm )?(?:\w+[, ]+(?:and )?){0,3}?(?:motivated|passionate|enthusiastic|dynamic|dedicated(?= (?:and|to|[a-z-]+ (?:professional|engineer|analyst|manager|scientist|developer|graduate|student))\b)|hard-?working|detail[- ]oriented|results?[- ](?:oriented|driven)|skilled in|"
    r"proficient in|highly competent|adept|proven (?:ability|track)|seeking|looking for|eager to|committed to|good knowledge|strong (?:knowledge|understanding|background|communication)|"
    r"fast learner|able to|ability to|willing(?:ness)? to|interested in|bring(?:ing)? (?:strong|my))\b|\b(?:seeking|looking for) (?:an?|new|to)\b.{0,60}\b(?:role|position|opportunit|job|career|challenge)|"
    r"\b[ABC][12]\b.*\b[ABC][12]\b|^(?:over |more than )?\d+\+? years", re.I)
# A PDF that lost its spaces: "Developedalocality-leveltracker". Nobody can read that out loud. The model still can (`prepare.checked_match`).
# "... and automated processes to move data between": the line goes on after the break, whatever comes next.
_OPEN_END = re.compile(r"(?:,|&|\b(?:and|or|the|an?|of|to|for|with|in|on|by|from|using|between|across|into|as|at|through|including|such))$", re.I)
_LIST = re.compile(r"^(?:technolog(?:y|ies)|tools?|tech(?:nical)? stack|courses?(?:work)?|certificat\w+|environment|software|frameworks?|languages?|libraries|keywords|training|prof\.?)\b[^:]{0,25}(?::|\")|"
                   r"\b(?:certification|certificate|coursera|udemy|bootcamp)\b", re.I)
_GLUED = re.compile(r"[A-Za-z]{26,}")
_SCHOOL = re.compile(r"\b(?:bachelor|master|b\.?sc|m\.?sc|b\.?tech|m\.?tech|mba|ph\.?d|diploma|degree|university|college|school|institute|course|certificat\w+|gpa|cgpa)\b", re.I)


_JOB = re.compile(r"\b(?:officer|manager|engineer|analyst|assistant|director|consultant|specialist|intern|coordinator|associate|lead|developer|scientist)\b", re.I)


def _is_title(line: str) -> bool:
    """A job title, a course or the name of a project: "Tracking Officer, Harbour Cement Plc"."""
    long = [w for w in re.findall(r"[^\W\d_]{4,}", line)]
    return len(long) >= 2 and sum(w[0].isupper() for w in long) / len(long) >= 0.8


@lru_cache(maxsize=512)
def _resume(text: str) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    """(work and project lines, (skill, line it is on)), latest job first as resumes are written."""
    english = is_english(text)
    # A PDF often breaks one bullet over two lines: put them together again.
    joined: list[tuple[str, bool]] = []
    for line, bullet in _pieces(text):
        if joined and not bullet and joined[-1][0][-1:] not in ".:!?" and len(joined[-1][0].split()) > 4 and (line[:1].islower() or _OPEN_END.search(joined[-1][0])):
            joined[-1] = (f"{joined[-1][0]} {line}", joined[-1][1])
        else:
            joined.append((line, bullet))
    section, work, skills = "", [], {}
    for line, bullet in joined:
        kind = next((k for k, pattern in _RESUME_HEADING_RES if pattern.match(line)), None)
        if kind:
            section = kind
            continue
        if _PERSONAL.match(line) or _CONTACT.search(line) or is_instruction(line):
            continue
        for skill in skills_in(line):
            skills.setdefault(skill, line)
        count, first = len(line.split()), re.sub(r"\W", "", line.split()[0].lower())
        if first in ("i", "we") and count > 1:
            first = line.split()[1].lower()
        action = first in _IRREGULAR or (len(first) > 4 and first.endswith(("ed", "ing")))
        # Many resumes have no heading for the jobs: a line with its years after the skills starts one.
        if section in ("skills", "other") and _YEAR_RANGE.search(line) and count <= 16 and not _SCHOOL.search(line):
            section = "work"
        elif section == "skills" and bullet and action and count >= 8:
            section = "work"
        listing = line.count(",") >= 3 and count <= 2 * (line.count(",") + 1) and not action
        if section in ("skills", "other") or listing or _NEGATED.match(line) or _PRAISE.search(line) or _GLUED.search(line):
            continue
        title = _is_title(line) and (first in ("applied", "advanced") or not action or bool(_JOB.search(line)))
        if (count >= 4 and action and not title) or (count >= 6 and (bullet or not english) and not (title or _LIST.search(line) or _YEAR_RANGE.search(line))):
            if line not in work:
                work.append(line)
    return tuple(work[:MAX_RESUME_LINES]), tuple(skills.items())


def usable_lines(resume_text: str) -> list[str]:
    """Lines about work or projects that a question can be built on."""
    return list(_resume(clean_text(resume_text or ""))[0])


def jobs_of(resume_text: str) -> list[tuple[str, list[str]]]:
    """(heading, lines under it) for every job or project. A heading is a line without a bullet, or a short line with a year when
    the resume has no bullets."""
    lines = [line.strip() for line in (resume_text or "").splitlines() if line.strip()]
    bullet = re.compile(rf"^(?:[-*–]\s*|[{_SIGNS}]\s*)")
    bullets = sum(bool(bullet.match(line)) for line in lines) >= 3
    found: list[tuple[str, list[str]]] = []
    for line in lines:
        heading = not bullet.match(line) if bullets else bool(re.search(r"\b(?:19|20)\d\d\b", line)) and len(line.split()) <= 14
        if heading:
            found.append((line, []))
        elif found:
            found[-1][1].append(bullet.sub("", line))
    return [job for job in found if job[1]]


def job_of(resume_text: str, line: str) -> str:
    """The heading a resume line stands under ("Product Manager, Fernway Travel, 2016 - 2020"), or ""."""
    plain = lambda text: " ".join(re.findall(r"[a-z0-9]+", text.lower()))  # noqa: E731
    wanted = plain(line)
    return next((heading for heading, own in jobs_of(resume_text) if wanted and any(wanted in plain(x) for x in own)), "")


def resume_skills(resume_text: str) -> list[dict[str, str]]:
    return [{"skill": s, "line": line} for s, line in _resume(clean_text(resume_text or ""))[1]]


_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_TIME = re.compile(rf"\b\d+\s*\+?\s*(?:years?|yrs?|months?|mos)\b|\b(?:{_MONTH}\.?\s+)?(?:19|20)\d\d\b|\b\d{{1,2}}/(?=\d)|\b(?:present|now|current|till date)\b", re.I)
_EMPTY_WORDS = frozenset("work working experience experienced professional employment history total overall years months with and the for from".split())


def is_work(line: str) -> bool:
    """False for a line that names no work: only a time ("5 years 9 months"), a course, a contact or praise. The model picks such lines too."""
    if _PERSONAL.match(line) or _CONTACT.search(line) or _PRAISE.search(line) or _LIST.search(line) or _SCHOOL.search(line) and len(line.split()) < 9:
        return False
    left = [w for w in re.findall(r"[^\W\d_]{3,}", _TIME.sub(" ", re.sub(r"\[\w+\]", " ", line)).lower()) if w not in _EMPTY_WORDS]
    return len(left) >= 3


def has_result(line: str) -> bool:
    """A number that somebody measured. "7 years in banking" and "2019 - 2022" are none."""
    return bool(_NUMBER_CLAIM.search(_TIME.sub(" ", line)))


def claims(resume_text: str) -> list[str]:
    """Usable lines with a number that can be checked by asking how it was measured."""
    return [line for line in usable_lines(resume_text) if has_result(line)]


# ── job description ──────────────────────────────────────────────────────────

_JD_HEADINGS = (
    ("nice", r"(?:nice|good|great) to have|preferred|bonus|desirable|desired|(?:it'?s |a |big )?plus(?:es)?\b|extra points|what would be great"),
    ("skip", r"benefits?|perks|what we offer|we offer|why (?:join|work|us)|about (?:us|the company|the team|our)|who we are|our (?:values|culture|mission)|"
             r"compensation|salary|interview|(?:the |our )?(?:hiring|selection) process|how to apply|equal opportunit|location|working hours|life at"),
    ("duty", r"what you(?:'ll| will|’ll)? (?:do|be doing|own|work on)|responsibilit|(?:key |main )?duties|the role|your role|day[- ]to[- ]day|about the (?:role|job)|"
             r"in this role|you will|what you'll|job description|key tasks"),
    ("must", r"requirements?|required|must[- ]haves?|qualifications?|what (?:you(?:'ll| will|’ll)? (?:need|bring|have)|we(?:'re|’re| are)? (?:look|need|expect))|who you are|"
             r"skills?|experience|you have|essential|about you|minimum|technical|tech stack"),
)
_JD_HEADING_RES = [(kind, re.compile(rf"^\W*(?:{p})", re.I)) for kind, p in _JD_HEADINGS]
_BENEFIT = re.compile(
    r"\b(?:insurance|paid (?:leave|time off)|holidays?|vacation|pension|401\(?k\)?|free (?:lunch|food|snacks?|coffee)|gym|bonus(?:es)?|salary|stock options?|"
    r"equity|competitive pay|flexible (?:hours|working)|work from home|hybrid|remote[- ]first|parental leave|ping pong|team (?:outings?|events?)|"
    r"equal opportunity|we are a|we're a|founded in|great culture|fun (?:place|office|team))\b", re.I)
_ASKS = re.compile(
    r"\b(?:experience|knowledge|proficien\w+|familiar\w*|understanding|ability|able to|skills?|expert\w*|strong|solid|proven|degree|years?|must|need|required?|"
    r"looking for|comfortable|fluent|background in|you will|you'll|responsible for|track record)\b", re.I)
_DUTY_VERB = re.compile(
    r"^(?:design|build|develop|write|own|lead|manage|work|create|run|maintain|support|define|analy[sz]e|drive|deliver|deploy|improve|partner|collaborate|"
    r"coordinate|plan|review|test|monitor|train|present|report|ensure|help|handle|prepare|conduct|implement|identify|gather|document|automate|scale)\b", re.I)
_NICE_INLINE = re.compile(r"\b(?:nice to have|a (?:big )?plus|preferred|bonus|desirable|ideally|advantage)\b", re.I)
_LEAD_IN = re.compile(
    r"^(?:(?:you (?:will|have|are|must|should|need(?: to)?)|must have|need(?:s|ed)?|we (?:need|want|expect)|strong|solid|good|excellent|deep|proven|hands-on|"
    r"practical|working|basic|at least|minimum(?: of)?|\d+\s*(?:\+|plus)?(?:\s*(?:-|–|to)\s*\d+)?\s*\+?\s*years?(?:'|’)?(?: of)?|an?|the|some|"
    r"experience|expertise|knowledge|proficien\w+|familiar\w*|understanding|ability|able|skills?|background|comfortable|with|in|of|to|and|using|professional|"
    r"relevant|required)\b[\s:,]*)+", re.I)


def _short_name(line: str) -> str:
    """A short name for a requirement with no known skill: "Handle month end closing" from a longer line."""
    line = re.sub(r"\s+(?:is|are) (?:a (?:must|plus)|required|needed|essential|preferred)\b.*$", "", line, flags=re.I)
    text = _LEAD_IN.sub("", line).strip() or line
    text = re.split(r"[.;(:]|,| and | with | so that | that | which | to | for ", text)[0]
    if len(text.split()) < 2:  # "Design and run payment services" must not become "Design"
        text = _LEAD_IN.sub("", line).strip() or line
    chosen = " ".join(text.split()[:6]).strip(" -–,.")
    # "Cut failed payments from 4" and "message queue in" stop in the middle.
    chosen = re.sub(r"(?:\s+(?:from|to|of|by|with|in|at|on|for|and|or|the|an?|\d[\d.,%]*))+$", "", chosen, flags=re.I)
    return chosen[:1].upper() + chosen[1:]


def skill_name(text: str) -> str:
    """The name shown for a requirement: "Kafka" for "Kafka or another message queue in production"."""
    names = skills_in(text)
    if not names:
        return _short_name(text)
    return names[0] if len(names) == 1 or re.search(r"\bor\b", text, re.I) else " and ".join(names[:2])


@lru_cache(maxsize=512)
def _requirements(text: str) -> tuple[tuple[str, str], ...]:
    """(line, must | nice | duty), most important first."""
    english, section, found, names_job = is_english(text), "", [], []
    for line, bullet in _pieces(text):
        count = len(line.split())
        heading, start = None, line.split(":", 1)[0]
        if not bullet and (count <= 6 or line.endswith(":") or (":" in line and len(start.split()) <= 4)):
            heading = next((k for k, pattern in _JD_HEADING_RES if pattern.match(line)), None)
        if heading is None and not bullet and count >= 2 and line.isupper() and not skills_in(line):
            heading = "none"  # an unknown heading in capitals starts a new part of the text
        # "Requirements: Python, SQL" is a heading and a requirement in one line.
        rest = line.split(":", 1)[1].strip() if heading and ":" in line else ""
        if heading and (len(rest.split()) or line.endswith(":") or not skills_in(line)):
            section = "" if heading == "none" else heading
            if not rest or heading == "skip":
                continue
            line, count = rest, len(rest.split())
        known = bool(skills_in(line))
        if _PERSONAL.match(line) or (_BENEFIT.search(line) and not known) or (count < 2 and not known) or section == "skip":
            continue
        if not english:
            if count >= 3 or known:
                found.append((line, section or "must"))
            continue
        duty = bool(_DUTY_VERB.match(line)) or line.lower().startswith(("you will", "you'll", "responsible for"))
        if not section and not (known or duty or _ASKS.search(line)):
            continue
        if not known and _JD_TITLE[1].search(line):
            names_job.append((line, "must"))  # "We need a data analyst who…" names the job, not a skill
            continue
        kind = "nice" if _NICE_INLINE.search(line) else section or ("duty" if duty else "must")
        if line not in [f for f, _ in found]:
            found.append((line, kind))
    order = {"must": 0, "duty": 1, "nice": 2}
    return tuple(sorted(found or names_job, key=lambda item: order[item[1]])[: rules.MAX_REQUIREMENTS])


def requirement_lines(jd_text: str) -> list[str]:
    """Lines that say what the job needs or does: must-haves, then duties, then nice-to-haves."""
    return [line for line, _ in _requirements(clean_text(jd_text or ""))]


def requirements(jd_text: str) -> list[dict[str, Any]]:
    """One entry for each skill or duty the job names: {"requirement", "kind": must|nice|duty, "line"}."""
    result: dict[str, dict[str, Any]] = {}
    for line, kind in _requirements(clean_text(jd_text or "")):
        # A duty stays one duty ("Build data pipelines in Spark"); a requirement line can name several skills.
        names = [] if kind == "duty" else skills_in(line)
        for name in names or [_short_name(line)]:
            result.setdefault(name.lower(), {"requirement": name, "kind": kind, "line": line})
    if not any(r["kind"] == "must" for r in result.values()):
        # Many job descriptions only list duties. The skills named in them are then what the job needs.
        for r in [r for r in result.values() if r["kind"] == "duty"]:
            for name in skills_in(r["line"]):
                result.setdefault(name.lower(), {"requirement": name, "kind": "must", "line": r["line"]})
    return list(result.values())


# ── role ─────────────────────────────────────────────────────────────────────

# Jobs whose title can contain a word such as "software" or "developer" and still need no coding.
_NOT_TECH = re.compile(
    r"\b(?:recruiter|recruitment|talent|hr|human resources?|people (?:partner|operations)|sales|account (?:manager|executive)|marketing|business develop\w*|"
    r"customer (?:success|support|service)|teacher|trainer|writer|editor|accountant|lawyer|nurse|project manager|program(?:me)? manager|scrum master|"
    r"(?:ui|ux|graphic|product|visual) designer|property developer|real estate)\b", re.I)
_ROLE_TITLES = (
    ("forward_deployed_engineer", r"forward[- ]deployed|\bfdse?\b|\bfde\b|deployment strategist"),
    ("product_manager", r"product (?:manager|owner|lead|management)|(?:head|director|vp) (?:of )?product\b|\b(?:a|g|t)?pm\b"),
    ("product_analyst", r"(?:product|growth)(?: data)? analyst|product analytics"),
    ("ai_engineer", r"\b(?:gen(?:erative)?[- ]?)?ai (?:\w+ )?(?:engineer|developer|architect)|\bllm\b|gen ?ai|generative ai|prompt engineer|artificial intelligence|agentic"),
    ("data_scientist", r"(?:data|applied|decision|research) scien(?:tist|ce)|statistician"),
    ("ml_engineer", r"machine learning|\bml\b|ml ?ops|deep learning|\bnlp\b|computer vision"),
    ("data_engineer", r"(?:data|analytics|etl|big data) (?:\w+ )?(?:engineer|architect)|\b(?:etl|data warehouse|big data) developer|data engineering"),
    ("data_analyst", r"business intelligence|\b(?:power )?bi (?:\w+ )?(?:analyst|developer|engineer|consultant)|(?:data|reporting|insights?|analytics) analyst|data / bi"),
    ("business_analyst", r"business (?:\w+ )?analyst|operations analyst"),
    ("software_developer",
     r"software|\bsde\b|\bswe\b|\bsdet\b|developer|programmer|back[- ]?end|front[- ]?end|full[- ]?stack|\bsre\b|site reliability|dev ?ops|"
     r"(?:platform|cloud|data|web|mobile|android|ios|infrastructure|systems|qa|test|automation|security|embedded) engineer|engineering manager|"
     r"member of technical staff|\btech(?:nical)? lead"),
)
_ROLE_RES = [(key, re.compile(p, re.I)) for key, p in _ROLE_TITLES]
_JD_TITLE = (
    re.compile(r"^\W*(?:job title|title|position|role|job|designation|vacancy)\s*[:\-–]\s*(.{3,80})$", re.I | re.M),
    re.compile(r"\b(?:looking for|hiring|seeking|need|searching for|join us as|role of)\s+(?:an?|our|the)?\s*((?:[^\s,.]+\s+){0,5}?"
               r"(?:engineer|developer|scientist|analyst|manager|owner|designer|recruiter|programmer|lead|strategist))\b", re.I),
)


def _title_role(title: str) -> Optional[str]:
    # The words before a comma name the job: "Data scientist, GenAI search" is a data scientist.
    for part in (re.split(r"[,|(]| [-–] ", title.strip())[0], title):
        for key, pattern in _ROLE_RES:
            if pattern.search(part):
                # "Product manager for sales tools" is still a product manager.
                return key if key == "product_manager" or not _NOT_TECH.search(part) else "other"
        if _NOT_TECH.search(part):
            return "other"
    return None


def jd_titles(jd_text: str) -> list[str]:
    """Job titles the description names itself, such as "Job title: Data analyst" or a short first line."""
    text = clean_text(jd_text or "")
    titles = [m.strip() for m in _JD_TITLE[0].findall(text)]
    first = text.split("\n", 1)[0].lstrip("- ")
    if 0 < len(first.split()) <= 8 and (_title_role(first) or _NOT_TECH.search(first)):
        titles.append(first)
    return titles or [m.strip() for m in _JD_TITLE[1].findall(text)[:1]]


def role_from_title(title: Optional[str], jd_text: Optional[str] = "") -> Optional[str]:
    """The job from its title. Reading the whole description made every product manager and HR person an engineer,
    because those texts mention software too, so only a title inside the description is used. None = no idea."""
    if (title or "").strip():
        return _title_role(title or "") or "other"
    titles = jd_titles(jd_text or "")
    return (_title_role(titles[0]) or "other") if titles else None


def guess_role(setup: dict[str, Any]) -> Optional[dict[str, str]]:
    """{"role", "label"} guessed from the title, the job description or the latest job on the resume, for the person
    to confirm. None when they already picked a job, or when nothing fits."""
    if setup.get("role") in rules.ROLES and setup["role"] != "other":
        return None
    case = setup.get("inputCase")
    jd = str(setup.get("jdText") or "") if case in ("jd", "resume_jd") else ""
    role = role_from_title(str(setup.get("roleTitle") or ""), jd)
    if role is None and case in ("resume", "resume_jd"):
        # Short lines near the top of a resume are the person's titles. Long ones are what they did.
        short = [p for p, _ in _pieces(clean_text(str(setup.get("resumeText") or "")))[:30] if len(p.split()) <= 12]
        role = next((r for p in short if (r := _title_role(p)) not in (None, "other")), None)
    return {"role": role, "label": rules.ROLES[role]} if role and role != "other" else None


# ── settings ─────────────────────────────────────────────────────────────────


def normalise(setup: dict[str, Any]) -> dict[str, Any]:
    """The setup with every key present, unknown values replaced by the usual ones, and clean texts."""
    s = {
        "mode": "practice", "inputCase": "role", "resumeText": "", "jdText": "", "role": "", "roleTitle": "", "topic": "",
        "level": "mid", "company": None, "companyName": "", "companyGroup": "", "durationMinutes": 45, "questionSource": "random",
        "codingTopics": [], "difficulty": "medium", "sections": [], "interviewMode": "coach", "interviewerStyle": "", "focus": [],
        "noMemory": False, "designId": "",
    }
    s.update({k: v for k, v in setup.items() if v is not None})
    case = s["inputCase"] if s["inputCase"] in rules.INPUT_CASES else "role"
    s["inputCase"] = case
    s["resumeText"] = clean_text(s["resumeText"]) if case in ("resume", "resume_jd") else ""
    s["jdText"] = clean_text(s["jdText"]) if case in ("jd", "resume_jd") else ""
    s["roleTitle"], s["topic"] = (re.sub(r"\s+", " ", str(s[k])).strip()[:200] for k in ("roleTitle", "topic"))
    if s["role"] not in rules.ROLES:
        s["role"] = (guess_role(s) or {"role": "other"})["role"]
    s["level"] = s["level"] if s["level"] in rules.LEVELS else "mid"
    s["difficulty"] = s["difficulty"] if s["difficulty"] in rules.DIFFICULTIES else "medium"
    s["durationMinutes"] = s["durationMinutes"] if s["durationMinutes"] in rules.DURATIONS else 45
    s["company"] = packs.company_key(s["company"]) or packs.company_key(s["companyName"])
    if s["company"]:
        s["companyGroup"] = packs.load()["companies"][s["company"]]["group"]
    elif s["companyGroup"] not in rules.GROUPS:
        s["companyGroup"] = ""
    s["codingTopics"] = [t for t in s["codingTopics"] if t in rules.CODING_TOPICS]
    if s["questionSource"] not in rules.SOURCES or (s["questionSource"] == "company" and not s["company"]):
        s["questionSource"] = "random"
    if s["interviewMode"] not in rules.INTERVIEW_MODES:
        s["interviewMode"] = "coach"
    if s["interviewerStyle"] not in rules.STYLES:
        s["interviewerStyle"] = ""
    if s["questionSource"] == "random":
        s["codingTopics"] = []  # Random means every topic
    s["sections"] = [
        {"section": x["section"], "choice": x.get("choice") or None,
         "difficulty": x.get("difficulty") if x.get("difficulty") in rules.DIFFICULTIES else s["difficulty"]}
        for x in s["sections"] if isinstance(x, dict) and x.get("section") in rules.SECTIONS and x.get("on") is not False
    ]
    return s


def section_kinds(s: dict[str, Any], section: str) -> set[str]:
    """What kind of round this is for the company or the job: "sql", "practical", "llm", "decomposition"…"""
    pack = packs.pack_for(s["company"], s["role"]) if s["company"] else None
    rounds = (pack or {}).get("rounds") or packs.usual_rounds(s["role"])
    return {r["kind"] for r in rounds if r["section"] == section}


def coding_request(s: dict[str, Any]) -> dict[str, Any]:
    """Which coding questions fit a normalised setup: {"source", "company", "topics", "chosen"}."""
    source = s["questionSource"]
    if s["codingTopics"]:
        topics, chosen = tuple(s["codingTopics"]), True
    elif source in ("blind75", "blind150"):
        # Picking a Blind list is a choice too, so a job that only uses SQL still gets the list.
        topics = rules.ROLE_CODING_TOPICS[s["role"]]
        topics, chosen = (() if topics in ((), ("sql",)) else topics), True
    else:
        role_topics = rules.ROLE_CODING_TOPICS[s["role"]]
        by_kind = {t for kind in section_kinds(s, "coding") for t in rules.KIND_CODING_TOPICS.get(kind, ())}
        topics, chosen = tuple(t for t in role_topics if t in by_kind) or role_topics, False
    return {"source": "random" if source == "topics" else source, "company": s["company"] if source == "company" else None,
            "topics": topics, "chosen": chosen}


def usual_sections(s: dict[str, Any]) -> list[str]:
    """Company pack for the job, then the company group, then the usual rounds for the job."""
    pack = packs.pack_for(s["company"], s["role"]) if s["company"] else None
    if pack and pack["rounds"]:
        names = [r["section"] for r in pack["rounds"]]
    elif s["companyGroup"] and (s["company"] or not s["companyName"]):
        engineering, others = rules.GROUP_SECTIONS[s["companyGroup"]]
        names = list(engineering if s["role"] in rules.ENGINEERING_ROLES else others)
    else:
        names = list(rules.USUAL_SECTIONS[s["role"]])
    names = list(dict.fromkeys(names))
    if s["role"] in rules.NO_CODE_ROLES:
        names = [n for n in names if n not in ("coding", "design")]
        if s["codingTopics"] or s["questionSource"] in ("blind75", "blind150"):
            names.insert(0, "coding")  # allowed, because the person chose coding questions
    return names


def has_projects(s: dict[str, Any]) -> bool:
    return bool(s["resumeText"]) and len(usable_lines(s["resumeText"])) >= 2


def plan_sections(s: dict[str, Any], unavailable: Optional[dict[str, str]] = None) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """(sections that fit, sections left out and why) for a normalised setup. `unavailable` = section → reason,
    for sections whose question bank has nothing."""
    wanted = [dict(x) for x in s["sections"]] or [
        {"section": n, "difficulty": s["difficulty"], "choice": None} for n in usual_sections(s)]
    wanted = list({x["section"]: x for x in reversed(wanted)}.values())[::-1]
    dropped, possible = [], []
    for x in wanted:
        name, reason = x["section"], (unavailable or {}).get(x["section"])
        if name == "projects" and not has_projects(s):
            reason = ("Your resume has no work or project lines to ask about." if s["resumeText"] else "Projects needs a resume.")
        dropped.append({"section": name, "reason": reason}) if reason else possible.append(x)
    if not possible and not s["sections"]:
        # Nothing usual is left (a Projects-only plan without a resume): skills always work.
        possible = [{"section": "skills", "difficulty": s["difficulty"], "choice": None}]
        dropped = [d for d in dropped if d["section"] != "skills"]
    room = whole = s["durationMinutes"] - rules.reserved_minutes(s["durationMinutes"])
    order = list(possible)
    if s["company"] in rules.VALUES_EVERY_ROUND:
        order.sort(key=lambda x: (x is not possible[0], x["section"] != "behaviour"))
    fits = []
    for x in order:
        need = rules.MIN_MINUTES[x["section"]]
        if need <= room:
            fits.append(x)
            room -= need
        else:
            label = rules.SECTIONS[x["section"]]
            why = (f"{label} needs at least {need} minutes. This interview has {whole}." if need > whole
                   else f"No time left. {label} needs at least {need} minutes.")
            dropped.append({"section": x["section"], "reason": why})
    return [x for x in possible if x in fits], dropped


# ── check ────────────────────────────────────────────────────────────────────

_JUNIOR = re.compile(r"\b(?:junior|fresher|entry[- ]level|graduate|trainee|intern)\b", re.I)
_YEARS = re.compile(r"\b(\d{1,2})\s*(\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b(.{0,50})", re.I)
_JUNK_WORDS = frozenset("test testing abc xyz none na nil nothing blah foo bar foobar hello hi asdf qwerty something anything idk".split())


def years_wanted(jd_text: str) -> int:
    found = [int(n) for n, plus, rest in _YEARS.findall(jd_text or "") if plus or re.search(r"experience|exp\b|working|hands-on|in\b", rest, re.I)]
    return max((n for n in found if n <= 30), default=0)


def years_shown(resume_text: str) -> Optional[int]:
    """Years of work the resume shows, or None when it does not say."""
    stated = [int(n) for n, _, rest in _YEARS.findall(resume_text or "") if re.search(r"experience|exp\b", rest, re.I)]
    if stated:
        return max(stated)
    section, spans = "", []
    for line, _ in _pieces(resume_text or ""):
        section = next((k for k, pattern in _RESUME_HEADING_RES if pattern.match(line)), section)
        if section != "other":
            this_year = date.today().year
            spans += [(int(a), int(b) if b.isdigit() else this_year) for a, b in _YEAR_RANGE.findall(line)]
    worked = {year for start, end in spans for year in range(start, end)}
    return len(worked) if spans else None


@lru_cache(maxsize=1)
def _known_topics() -> dict[str, str]:
    names = [*rules.CODING_TOPICS.values(), *(x for skills in rules.ROLE_SKILLS.values() for x in skills), *_ANY_CASE, *_CAPITAL,
             "System design", "Product sense", "Payments", "Search", "Negotiation"]
    return {n.lower(): n for n in names}


def topics_of(topic: str) -> list[str]:
    """"Kafka, SQL and testing" → three topics. "Terms and conditions" style names stay whole when they are known."""
    result = []
    for part in re.split(r"[,;\n/]|\s\+\s", topic or ""):
        part = part.strip(" .")
        if part and part.lower() not in _known_topics() and re.search(r"\band\b", part, re.I):
            halves = [h.strip() for h in re.split(r"\band\b", part, flags=re.I) if h.strip()]
            result += halves if any(h.lower() in _known_topics() for h in halves) else [part]
        elif part:
            result.append(part)
    return list(dict.fromkeys(result))[:12]


def _close(name: str, options: dict[str, str], cutoff: float, count: int = 1) -> list[str]:
    return [options[m] for m in difflib.get_close_matches(name.lower(), options, n=count, cutoff=cutoff)]


def _nonsense(topic: str) -> bool:
    if topic.lower() in _known_topics() or skills_in(topic):
        return False
    found = re.findall(r"[^\W\d_]+", topic.lower())
    if not found or (len(found) == 1 and (len(found[0]) < 2 or found[0] in _JUNK_WORDS)):
        return True

    def bad(word: str) -> bool:
        if not word.isascii():
            return False
        return (re.search(r"(.)\1\1|asdf|qwer|zxcv|hjkl", word) is not None
                or (len(word) >= 5 and re.search(r"[bcdfghjklmnpqrstvwxz]{6}", word) is not None)
                or (len(word) >= 5 and not re.search(r"[aeiouy]", word)))

    return all(bad(w) for w in found)


def _coding_problems(s: dict[str, Any], raw_topics: list[str]) -> tuple[list[dict[str, str]], list[str]]:
    """Topics that have no question at the chosen difficulty. Never swapped silently."""
    try:
        from buddy.services.buddy.blueprint import coding_bank
    except ImportError:  # the question bank is not installed: nothing to compare with
        return [], []
    section = next((x for x in s["sections"] if x["section"] == "coding"), None)
    level = section["difficulty"] if section else s["difficulty"]
    want = coding_request(s)
    table = coding_bank.counts(want["source"], want["company"])
    if not want["chosen"]:
        return [], []
    source = rules.SOURCES[want["source"] if want["source"] != "random" else "topics"]
    topics = want["topics"] or tuple(table)
    counts = {t: (table.get(t) or {}).get(level, 0) for t in topics}
    if not any(counts.values()):
        if raw_topics:
            names = rules.join_words(rules.CODING_TOPICS[t] for t in topics)
            return [{"field": "codingTopics", "message": f"{names} has no {level} question in {source}. Pick another topic or difficulty."}], []
        return [{"field": "questionSource", "message": f"{source} has no {level} question for this job. Pick another source or difficulty."}], []
    warnings = []
    if raw_topics:
        empty = [rules.CODING_TOPICS[t] for t in topics if not counts[t]]
        if empty:
            warnings.append(f"{rules.join_words(empty)} has no {level} question in {source}, so it is left out.")
        if len(topics) - len(empty) > 1:
            fit = coding_problems(s["durationMinutes"] - rules.reserved_minutes(s["durationMinutes"]), level)
            if len(topics) - len(empty) > fit:
                warnings.append(f"{len(topics)} topics picked, {fit} question{'s fit' if fit > 1 else ' fits'}. "
                                "Buddy picks at random and uses the others next time.")
    return [], warnings


def coding_problems(minutes: int, difficulty: str) -> int:
    """How many coding problems fit. A hard one gets more time."""
    return max(1, min(3, minutes // (30 if difficulty == "hard" else 20)))


def check(setup: dict[str, Any]) -> dict[str, Any]:
    """Errors stop the start. Warnings are shown and the person decides."""
    errors: list[dict[str, str]] = []
    warnings: list[str] = []

    def stop(field: str, message: str) -> None:
        errors.append({"field": field, "message": message})

    case = setup.get("inputCase")
    if case not in rules.INPUT_CASES:
        stop("inputCase", "Choose what you have: a resume, a resume and a job description, a role, or a job description.")
        return {"errors": errors, "warnings": warnings}
    for field, allowed, message in (
        ("durationMinutes", rules.DURATIONS, "Choose 15, 30, 45, 60 or 90 minutes."),
        ("difficulty", rules.DIFFICULTIES, "Choose Easy, Medium or Hard."),
        ("level", rules.LEVELS, "Choose a level: junior, mid or senior."),
        ("mode", rules.MODES, "Choose Practice or Hiring."),
        ("questionSource", rules.SOURCES, "Choose where the coding questions come from."),
    ):
        if setup.get(field) is not None and setup[field] not in allowed:
            stop(field, message)
    s = normalise(setup)
    raw_topics = list(setup.get("codingTopics") or [])
    unknown = [t for t in raw_topics if t not in rules.CODING_TOPICS]
    if unknown:
        stop("codingTopics", f"Buddy does not know the coding topic {unknown[0]}. Pick one from the list.")

    # ── texts ──
    raw = {k: str(setup.get(k) or "") if case in cases else ""
           for k, cases in (("resumeText", ("resume", "resume_jd")), ("jdText", ("jd", "resume_jd")))}
    for key, name in (("resumeText", "resume"), ("jdText", "job description")):
        if len(raw[key]) > MAX_TEXT:
            warnings.append(f"Your {name} is very long. Buddy uses the first {MAX_TEXT // 1000} thousand characters"
                            + (", which is where the latest jobs usually are." if key == "resumeText" else "."))
        if any(is_instruction(p) for p, _ in _pieces(raw[key][:MAX_TEXT])):
            warnings.append(f"Your {name} has a line that tells Buddy how to run or score the interview. Buddy ignores it.")
    if case in ("resume", "resume_jd"):
        if not raw["resumeText"].strip():
            stop("resumeText", "Add your resume, or choose Role only.")
        elif not readable(raw["resumeText"]):
            stop("resumeText", "I can't read this file. Upload a text PDF or paste the text.")
        elif not has_projects(s):
            if len(resume_skills(s["resumeText"])) >= 2:
                warnings.append("Your resume lists skills but no work or projects. Buddy asks about the skills and skips the projects round.")
            else:
                stop("resumeText", "I found no work or project lines in this resume. Add at least two lines about what you did.")
    needs = requirement_lines(s["jdText"])
    titles = jd_titles(s["jdText"])
    if case in ("jd", "resume_jd"):
        dense = re.sub(r"\s", "", raw["jdText"])
        if not dense:
            stop("jdText", "Paste the job description, or choose another option.")
        elif _letters(dense) < 10 or _letters(dense) / len(dense) < 0.5 or dense.count("(cid:") >= 5:
            stop("jdText", "I can't read this job description. Paste the text again.")
        elif not needs:
            stop("jdText", "I found no requirements in this job description. Paste the full text, or choose Role only.")
        else:
            if len(needs) < 3:
                if setup.get("role") in rules.ROLES or s["role"] != "other":
                    warnings.append("This job description is very short. Buddy adds the usual topics for the job. Check the role and level.")
                else:
                    stop("role", "This job description is very short. Choose the role and level first.")
            if not is_english(s["jdText"]):
                warnings.append("This job description does not look like English. Buddy reads it, and asks the questions in English.")
        labels = {(_title_role(t) or t.lower()) for t in titles}
        if len(labels) > 1:
            warnings.append(f"This text describes more than one job: {rules.join_words(titles[:3])}. Keep only the one you want.")
        wanted = years_wanted(s["jdText"])
        if wanted >= 5 and (s["level"] == "junior" or _JUNIOR.search(" ".join(titles) + " " + s["roleTitle"]) or
                            _JUNIOR.search(s["jdText"][:300])):
            warnings.append(f"The job is junior but asks for {wanted} or more years. Check that you picked the right level.")
        if case == "resume_jd" and needs and not errors:
            shown = years_shown(s["resumeText"])
            if wanted and shown is not None and wanted - shown >= 3:
                warnings.append(f"The job asks for {wanted} years and your resume shows about {shown}. "
                                "Buddy asks at the job's level. You can choose an easier one.")
            asked = {n for line in needs for n in skills_in(line)}
            if asked and is_english(s["resumeText"]) and not asked & {x["skill"] for x in resume_skills(s["resumeText"])}:
                warnings.append("Nothing in your resume matches the skills in this job description. "
                                "You can continue with questions about the job, or stop and check both texts.")

    # ── job, topic and company ──
    if setup.get("role") and setup["role"] not in rules.ROLES:
        stop("role", "Choose a role from the list.")
    if case == "role" and setup.get("role") in (None, "", "other") and not s["roleTitle"] and not s["topic"]:
        stop("role", "Choose a role, or type a job title or a topic.")
    for topic in topics_of(s["topic"]):
        if _nonsense(topic):
            close = _close(topic, _known_topics(), 0.4, 3) or list(rules.ROLE_SKILLS[s["role"]][:3])
            stop("topic", f"I don't know the topic {topic}. Try {', '.join(close[:-1]) + ' or ' + close[-1] if len(close) > 1 else close[0]}.")
        elif topic.lower() not in _known_topics() and not skills_in(topic) and (close := _close(topic, _known_topics(), 0.82)):
            warnings.append(f"Topic {topic}: did you mean {close[0]}?")
    if s["roleTitle"] and s["role"] != "other" and role_from_title(s["roleTitle"]) not in (s["role"], "other"):
        guess = role_from_title(s["roleTitle"])
        warnings.append(f"The title {s['roleTitle']} looks like {rules.ROLES[guess]}, and you picked {rules.ROLES[s['role']]}.")
    if setup.get("company") and packs.company_key(setup["company"]) is None:
        stop("company", "Choose a company from the list, or type its name.")
    name = str(setup.get("companyName") or "").strip()
    if name and not s["company"]:
        close = _close(packs.clean_name(name), {v.lower(): v for v in rules.COMPANIES.values()}, 0.7)
        warnings.append(f"Did you mean {close[0]}?" if close else
                        f"Buddy has no pack for {name}. It uses the usual rounds for the job and the style of the company group.")
    if setup.get("companyGroup") and setup["companyGroup"] not in rules.GROUPS:
        stop("companyGroup", "Choose a company group from the list.")
    if s["level"] == "junior" and s["companyGroup"] == "faang" and (
            s["difficulty"] == "hard" or any(x["difficulty"] == "hard" for x in s["sections"])):
        warnings.append("Hard questions at a FAANG company are tough for a first job. You can still continue, or start with Medium.")

    # ── sections and time ──
    given = setup.get("sections") or []
    for x in given:
        name = x.get("section") if isinstance(x, dict) else x
        if name not in rules.SECTIONS:
            stop("sections", f"Buddy does not know the section {name}.")
        elif name == "case_study" and isinstance(x, dict) and x.get("choice") and x["choice"] not in rules.CASE_TYPES:
            stop("sections", f"Buddy does not know the case type {x['choice']}.")
    if given and not s["sections"]:
        stop("sections", "Switch on at least one section.")
    names = [x["section"] for x in s["sections"]]
    if len(set(names)) < len(names):
        warnings.append("A section is listed twice. Buddy uses the first one.")
    if s["sections"]:
        room = s["durationMinutes"] - rules.reserved_minutes(s["durationMinutes"])
        if "projects" in names and not has_projects(s):
            if set(names) == {"projects"}:
                stop("sections", "Projects needs a resume with at least two lines about your work. Switch on another section.")
            elif not s["resumeText"]:
                warnings.append("Projects needs a resume, so it is left out.")
            names = [n for n in names if n != "projects"]
        total = sum(rules.MIN_MINUTES[n] for n in dict.fromkeys(names))
        if total > room:
            stop("sections", f"These sections need at least {total} minutes, and this interview has {room} for questions. "
                             "Switch one off or choose a longer interview.")

    # ── coding questions ──
    planned, _ = plan_sections(s)
    if any(x["section"] == "coding" for x in planned):
        if setup.get("questionSource") == "company" and s["questionSource"] != "company":
            warnings.append("No company with a question list is picked, so the coding questions are random.")
        if setup.get("questionSource") == "topics" and not raw_topics:
            stop("codingTopics", "Pick at least one coding topic, or choose Random.")
        elif setup.get("questionSource") == "random" and raw_topics:
            warnings.append("Random means all topics, so your topic list is not used.")
        elif not errors:
            more_errors, more_warnings = _coding_problems(s, raw_topics)
            errors += more_errors
            warnings += more_warnings
    elif s["codingTopics"]:
        warnings.append("Coding topics are picked, but this interview has no coding section.")
    return {"errors": errors, "warnings": list(dict.fromkeys(warnings))}
