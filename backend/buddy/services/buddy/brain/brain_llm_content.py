"""Port of server/services/alan/brain/BrainLlmContent.ts.

Multimodal user content for `BrainLlmClient` — the Tier 4 deep-media
pipelines send one or two JPEG/PNG frames per call alongside a line of
text, and both hosted providers want those as typed content parts.

Kept out of the client itself so the provider mappings and the log
redaction are unit-testable without a network.

Per PORTING.md rule 5 a content part is a plain dict with the TS keys:
`{"type": "text", "text": str}` or
`{"type": "image", "mediaType": "image/jpeg" | "image/png" | "image/webp", "data": <base64 str>}`.

The section at the bottom ("local provider mappings") has no TS twin: the
local build talks to an OpenAI-compatible chat-completions server or to
Ollama's native `/api/chat`, which carry images differently from the two
hosted APIs, and the trace redaction has to know those shapes too.
"""
from __future__ import annotations

import base64
import re
from typing import Any, List, Literal, Optional, TypedDict, Union

from buddy.services.buddy.brain._js_compat import UNDEFINED, js_object_keys, js_str, js_trim, utf16_len

BrainImageMediaType = Literal["image/jpeg", "image/png", "image/webp"]


class BrainUserContentPart(TypedDict, total=False):
    """`{type: 'text', text}` | `{type: 'image', mediaType, data}` (documentation only)."""

    type: str
    text: str
    mediaType: str
    data: str


BrainUserContent = Union[str, List[BrainUserContentPart]]


def image_part(bytes_: bytes, media_type: Optional[str]) -> dict:
    """A buffer → base64 image part. Unknown types fall back to JPEG (the webcam default)."""
    return {
        "type": "image",
        "mediaType": normalise_image_media_type(media_type),
        "data": base64.b64encode(bytes(bytes_)).decode("ascii"),
    }


def text_part(text: str) -> dict:
    return {"type": "text", "text": text}


def normalise_image_media_type(media_type: Optional[str]) -> str:
    m = js_trim((media_type if media_type is not None else "").lower().split(";")[0])
    if m == "image/png":
        return "image/png"
    if m == "image/webp":
        return "image/webp"
    return "image/jpeg"


def image_media_type_from_path(path_or_url: Optional[str]) -> Optional[str]:
    """Media type from an object key / URL path extension; None when there is none."""
    if not path_or_url:
        return None
    clean = path_or_url.split("?")[0].split("#")[0].lower()
    if clean.endswith(".png"):
        return "image/png"
    if clean.endswith(".webp"):
        return "image/webp"
    if clean.endswith(".jpg") or clean.endswith(".jpeg"):
        return "image/jpeg"
    return None


def _data_uri(part: dict) -> str:
    """`data:${part.mediaType};base64,${part.data}` (template-literal semantics)."""
    # Routed through `js_str` so a malformed part prints "undefined" as in JS.
    media_type = part.get("mediaType", UNDEFINED)
    data = part.get("data", UNDEFINED)
    return f"data:{js_str(media_type)};base64,{js_str(data)}"


def _with_optional(base: dict, key: str, part: dict, source_key: str) -> dict:
    """`{...base, [key]: part[sourceKey]}` where an absent (undefined) source
    property leaves the key off the wire, exactly as JSON.stringify does."""
    if source_key in part:
        base[key] = part[source_key]
    return base


def to_open_ai_input(user: Any) -> Any:
    """OpenAI Responses API `input`. A plain string stays a string (today's
    contract for every text call); parts become one user message of
    `input_text` / `input_image` blocks with inline data URIs — the shape the
    brain team's `image_url` chat-completions calls carry, in the Responses
    API spelling."""
    if isinstance(user, str) or user is None:
        return user
    return [
        {
            "role": "user",
            "content": [
                _with_optional({"type": "input_text"}, "text", part, "text")
                if part.get("type") == "text"
                else {"type": "input_image", "image_url": _data_uri(part)}
                for part in user
            ],
        }
    ]


def to_anthropic_user_content(user: Any) -> Any:
    """Anthropic Messages `content` for the user turn (base64 image sources)."""
    if isinstance(user, str) or user is None:
        return user
    out: list = []
    for part in user:
        if part.get("type") == "text":
            out.append(_with_optional({"type": "text"}, "text", part, "text"))
        else:
            source: dict = {"type": "base64"}
            _with_optional(source, "media_type", part, "mediaType")
            _with_optional(source, "data", part, "data")
            out.append({"type": "image", "source": source})
    return out


def redact_image_payloads(request: Any) -> Any:
    """The request as persisted to `alan_llm_calls`: identical to what was sent,
    except that inline image payloads are replaced by a size marker. A webcam
    frame is 50-300 KB of base64 and a session makes 10-40 such calls, which
    would otherwise land verbatim in a JSON column per call — for no audit
    value, since the frames are already in the media store."""
    return _walk(request, local=False)


def _walk(value: Any, local: bool) -> Any:
    if isinstance(value, (list, tuple)):
        return [_walk(v, local) for v in value]
    if not isinstance(value, dict):
        # `!value || typeof value !== 'object'` — scalars pass through.
        return value
    obj = value
    if obj.get("type") == "input_image" and isinstance(obj.get("image_url"), str):
        return {**obj, "image_url": _marker(obj["image_url"])}
    if obj.get("type") == "image" and isinstance(obj.get("source"), dict):
        source = obj["source"]
        if isinstance(source.get("data"), str):
            return {**obj, "source": {**source, "data": _marker(source["data"])}}
    if local:
        redacted = _redact_local_shape(obj)
        if redacted is not None:
            return redacted
    # `Object.entries` order: array-index keys ascending, then insertion order.
    return {k: _walk(obj[k], local) for k in js_object_keys(obj)}


_DATA_URI_PREFIX_RE = re.compile(r"^data:[^,]*,")


def _marker(payload: str) -> str:
    base64_text = _DATA_URI_PREFIX_RE.sub("", payload, count=1)
    size = (utf16_len(base64_text) * 3) // 4
    return f"<inline image omitted from log: ~{size} bytes>"


# ───────────────────────────────────────────────────────────────────────────
# Local provider mappings (no TS twin)
# ───────────────────────────────────────────────────────────────────────────


def has_image_parts(user: Any) -> bool:
    """True when the user turn carries at least one image part."""
    if isinstance(user, str) or user is None:
        return False
    return any(isinstance(part, dict) and part.get("type") != "text" for part in user)


def to_chat_completions_user_content(user: Any) -> Any:
    """OpenAI-compatible `/chat/completions` user `content` (LM Studio,
    llama.cpp server, vLLM, Ollama's /v1): a plain string stays a string;
    parts become `text` / `image_url` blocks with inline data URIs — the
    reference pipelines' own call shape."""
    if isinstance(user, str) or user is None:
        return user
    return [
        _with_optional({"type": "text"}, "text", part, "text")
        if part.get("type") == "text"
        else {"type": "image_url", "image_url": {"url": _data_uri(part)}}
        for part in user
    ]


def chat_messages_to_ollama(messages: list) -> list:
    """Chat-completions `messages` → Ollama native `/api/chat` messages.
    Ollama has no typed content parts: a message is `content` (one string)
    plus `images` (a list of bare base64 payloads, in order). Text parts are
    joined with a blank line, in order; a message whose content is already a
    string is passed through untouched (same object), so every text-only call
    is byte-identical to what it was before multimodal content existed."""
    out: list = []
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, (list, tuple)):
            out.append(message)
            continue
        texts: list[str] = []
        images: list[str] = []
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                texts.append(part.get("text") or "")
            elif part.get("type") == "image_url":
                image_url = part.get("image_url")
                url = image_url.get("url") if isinstance(image_url, dict) else image_url
                if isinstance(url, str):
                    images.append(_DATA_URI_PREFIX_RE.sub("", url, count=1))
        converted = {k: v for k, v in message.items() if k != "content"}
        converted["content"] = "\n\n".join(texts)
        if images:
            converted["images"] = images
        out.append(converted)
    return out


def redact_local_image_payloads(request: Any) -> Any:
    """`redact_image_payloads` plus the two shapes only the local provider
    path produces: chat-completions `image_url` parts carrying a data URI and
    Ollama's `images: [<base64>]` message field. A real http(s) image URL is
    not a payload and is kept."""
    return _walk(request, local=True)


def _redact_local_shape(obj: dict) -> Optional[dict]:
    if obj.get("type") == "image_url":
        image_url = obj.get("image_url")
        if isinstance(image_url, dict) and isinstance(image_url.get("url"), str) and image_url["url"].startswith("data:"):
            return {**obj, "image_url": {**image_url, "url": _marker(image_url["url"])}}
        if isinstance(image_url, str) and image_url.startswith("data:"):
            return {**obj, "image_url": _marker(image_url)}
    images = obj.get("images")
    if "role" in obj and isinstance(images, list) and any(isinstance(i, str) for i in images):
        rest = {k: _walk(obj[k], True) for k in js_object_keys(obj) if k != "images"}
        rest["images"] = [_marker(i) if isinstance(i, str) else _walk(i, True) for i in images]
        return rest
    return None
