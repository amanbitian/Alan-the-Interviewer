"""How Buddy says names that a voice model reads wrong: "nginx" is said "engine X".

Only the text that goes to the voice is changed (tts/impl/clone_text_to_speech_service.py). What the person reads, the
transcript and the score keep the normal spelling. The words a person added in their settings (`words`: [{write, say}])
come first. Whole words only, and numbers stay as they are.
"""
from __future__ import annotations

import logging
import re
from contextvars import ContextVar
from typing import Any, Iterable, Optional

logger = logging.getLogger("buddy.pronounce")

# Written -> said. Found in any case, because these are never ordinary words.
SAY = {
    "FAISS": "face", "QLoRA": "cue lora", "PostgreSQL": "post gres Q L", "Postgres": "post gres", "pgvector": "P G vector",
    "MySQL": "my S Q L", "NoSQL": "no S Q L", "SQLite": "S Q lite", "SQLAlchemy": "S Q L alchemy", "nginx": "engine X",
    "Kubernetes": "koo ber net eez", "kubectl": "cube control", "K8s": "kates", "GitHub": "git hub", "GitLab": "git lab",
    "JSON": "jay son", "YAML": "yam ul", "OAuth": "oh auth", "OAuth2": "oh auth 2", "Redis": "red iss", "Kafka": "kaff ka",
    "PyTorch": "pie torch", "NumPy": "num pie", "vLLM": "V L L M", "LLM": "L L M", "CUDA": "koo da", "GPU": "G P U",
    "CPU": "C P U", "API": "A P I", "SQL": "S Q L", "HTTP": "H T T P", "HTTPS": "H T T P S", "gRPC": "G R P C", "JWT": "J W T",
    "CI/CD": "C I C D", "BM25": "B M 25", "RLHF": "R L H F", "GraphQL": "graph Q L", "LangGraph": "lang graph",
    "LangChain": "lang chain", "Qdrant": "quadrant", "asyncio": "a sink I O", "GCP": "G C P", "AWS": "A W S",
}
# In small letters these are ordinary words or names ("a rag", "Lora said"), so only this spelling is changed.
SAY_EXACT = {"RAG": "rag", "LoRA": "lora", "MCP": "M C P", "HNSW": "H N S W", "SLO": "S L O", "SLA": "S L A", "KV": "K V"}

MAX_OWN_WORDS = 100
_own: ContextVar[tuple[tuple[str, str], ...]] = ContextVar("buddy_own_words", default=())


def _clean(words: Any) -> tuple[tuple[str, str], ...]:
    """The person's list as saved in their settings; anything that is not a pair of texts is left out."""
    pairs = []
    for item in words if isinstance(words, (list, tuple)) else []:
        write, say = (item.get("write"), item.get("say")) if isinstance(item, dict) else (None, None)
        if isinstance(write, str) and isinstance(say, str) and re.search(r"\w", write) and say.strip():
            pairs.append((write.strip()[:60], " ".join(say.split())[:120]))
    return tuple(pairs[:MAX_OWN_WORDS])


def _exact(write: str) -> bool:
    """A short word in capitals ("IT", "US") may be an ordinary word in small letters."""
    return write.isupper() and len(write) <= 3


def spoken(text: str, own: Any = None) -> str:
    """`text` as it should be said. `own`: the person's words; without it, those of `use_words_of`."""
    mine = _own.get() if own is None else _clean(own)
    taken = {write.lower() for write, _ in mine}
    words = [(write, say, _exact(write)) for write, say in mine]
    for listed, exact in ((SAY, False), (SAY_EXACT, True)):
        words += [(write, say, exact) for write, say in sorted(listed.items(), key=lambda x: -len(x[0])) if write.lower() not in taken]
    # One pass over the text, so what was replaced is not replaced again.
    choices = "|".join(f"(?P<w{i}>{'' if exact else '(?i:'}{re.escape(write)}{'' if exact else ')'})"
                       for i, (write, _, exact) in enumerate(words))
    pattern = re.compile(rf"(?<![A-Za-z0-9_])(?:(?:{choices})(?P<plural>s?)|[pP](?P<percentile>\d{{2,3}}))(?![A-Za-z0-9_])")

    def say_it(match: re.Match) -> str:
        if match["percentile"]:
            return f"P {match['percentile']}"
        said = next(say for i, (_, say, _) in enumerate(words) if match[f"w{i}"] is not None)
        if not match["plural"]:
            return said
        return f"{said}'s" if said[-1].isupper() else f"{said}s"      # "A P I's" is read as "A P eyes"

    return pattern.sub(say_it, text or "")


# ── the person's own words ───────────────────────────────────────────────────
def own_words(user_id: Optional[int]) -> tuple[tuple[str, str], ...]:
    """[(written, said)] from the profile's settings. Never raises: a missing list must not cost the turn."""
    if not user_id:
        return ()
    try:
        from buddy.services.buddy.coach import profiles

        return _clean(profiles.settings(user_id).get("words"))
    except Exception as err:  # noqa: BLE001
        logger.warning("[Pronounce] own words skipped %s", {"userId": user_id, "error": str(err)})
        return ()


def words_of_session(session_id: Optional[str]) -> tuple[tuple[str, str], ...]:
    if not session_id:
        return ()
    try:
        from buddy.db import db_session
        from buddy.models.buddy import BuddyInterviewSession

        with db_session() as s:
            row = s.get(BuddyInterviewSession, session_id)
            user_id = row.user_id if row is not None else None
    except Exception as err:  # noqa: BLE001
        logger.warning("[Pronounce] own words skipped %s", {"sessionId": session_id, "error": str(err)})
        return ()
    return own_words(user_id)


def use_words_of(session_id: Optional[str]) -> None:
    """The voice only gets a text, so the route that knows the interview says whose words count. Holds for this request."""
    _own.set(words_of_session(session_id))


def known_names() -> Iterable[str]:
    """Names that are technical in any case ("nginx", "kubectl"), for speech recognition (speech_vocabulary.py)."""
    return SAY.keys()
