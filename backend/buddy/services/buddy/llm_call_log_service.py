"""Port of LlmCallLogService.ts — best-effort trace of every LLM call into
`alan_llm_calls` (fire-and-forget, never fails the caller)."""
from __future__ import annotations

import json
import logging
import queue
import threading
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from buddy.db import db_session

logger = logging.getLogger("buddy.llm_call_log")


@dataclass
class LlmCallLogInput:
    sessionId: str | None
    callType: str
    provider: str
    model: str
    request: Any
    rawResponse: Any
    latencyMs: int
    isError: bool
    promptId: str | None = None
    usage: dict | None = None
    err: BaseException | None = None
    queueMs: int | None = None


class LlmCallLogService:
    """Local fix: one background writer fed by a bounded queue (was: a new
    thread per LLM call, ~40 per interview, each a separate SQLite writer).
    When the queue is full the trace row is dropped, never the call."""

    QUEUE_SIZE = 2000

    def __init__(self) -> None:
        self._model_id_cache: dict[str, int | None] = {}
        self._queue: "queue.Queue[LlmCallLogInput]" = queue.Queue(maxsize=self.QUEUE_SIZE)
        self._writer: threading.Thread | None = None
        self._writer_lock = threading.Lock()
        self._dropped = 0

    def record(self, data: LlmCallLogInput) -> None:
        self._ensure_writer()
        try:
            self._queue.put_nowait(data)
        except queue.Full:
            self._dropped += 1
            if self._dropped % 100 == 1:
                logger.warning("[LlmCallLog] trace queue full; %s rows dropped so far", self._dropped)

    def _ensure_writer(self) -> None:
        if self._writer is not None and self._writer.is_alive():
            return
        with self._writer_lock:
            if self._writer is None or not self._writer.is_alive():
                self._writer = threading.Thread(target=self._drain, name="buddy-llm-call-log", daemon=True)
                self._writer.start()

    def _drain(self) -> None:
        while True:
            data = self._queue.get()
            try:
                self._persist(data)
            finally:
                self._queue.task_done()

    def flush(self, timeout: float = 5.0) -> None:
        """Wait (bounded) until queued trace rows are written (tests, shutdown)."""
        import time as _time

        deadline = _time.time() + timeout
        while self._queue.unfinished_tasks and _time.time() < deadline:
            _time.sleep(0.02)

    def _persist(self, data: LlmCallLogInput) -> None:
        from buddy.models.buddy import BuddyLlmCall

        try:
            usage = data.usage or {}
            with db_session() as s:
                s.add(
                    BuddyLlmCall(
                        session_id=data.sessionId,
                        call_type=data.callType,
                        provider=data.provider,
                        model=data.model,
                        model_id=self._resolve_model_id(data.model),
                        prompt_id=data.promptId,
                        request=self._to_plain_json(data.request),
                        response=None if data.rawResponse is None else self._to_plain_json(data.rawResponse),
                        input_tokens=usage.get("inputTokens"),
                        output_tokens=usage.get("outputTokens"),
                        cache_read_input_tokens=usage.get("cacheReadInputTokens"),
                        cache_creation_input_tokens=usage.get("cacheCreationInputTokens"),
                        latency_ms=data.latencyMs,
                        queue_ms=data.queueMs,
                        is_error=1 if data.isError else 0,
                        error_name=type(data.err).__name__ if data.err else None,
                        error_message=str(data.err)[:2000] if data.err else None,
                    )
                )
        except Exception as persist_err:  # noqa: BLE001
            logger.warning("[LlmCallLog] failed to persist LLM call trace: %s", persist_err)

    def _resolve_model_id(self, model: str) -> int | None:
        from buddy.models.buddy import BuddyAiModel

        if not model:
            return None
        if model in self._model_id_cache:
            return self._model_id_cache[model]
        try:
            with db_session() as s:
                row = s.execute(select(BuddyAiModel).where(BuddyAiModel.model_name == model)).scalar_one_or_none()
                model_id = row.id if row else None
        except Exception:  # noqa: BLE001
            model_id = None
        self._model_id_cache[model] = model_id
        return model_id

    @staticmethod
    def _to_plain_json(value: Any) -> Any:
        try:
            return json.loads(json.dumps(value, default=str))
        except Exception:  # noqa: BLE001
            return {"unserializable": True}


def purge_old_call_bodies(retention_days: int | None = None) -> int:
    """Local fix: LLM call traces keep full prompts and responses (résumés,
    transcripts). After `BUDDY_LLM_LOG_RETENTION_DAYS` (default 30; 0 keeps them
    forever) the bodies are cleared; the metadata (type, model, tokens,
    latency, errors) stays for cost and latency reports. Returns rows cleared."""
    import os
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import update

    from buddy.models.buddy import BuddyLlmCall

    days = retention_days if retention_days is not None else int(os.environ.get("BUDDY_LLM_LOG_RETENTION_DAYS", "30"))
    if days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    try:
        with db_session() as s:
            res = s.execute(
                update(BuddyLlmCall)
                .where(BuddyLlmCall.created_at < cutoff,
                       (BuddyLlmCall.response.is_not(None)) | (BuddyLlmCall.is_error == 1))
                .values(request={"purged": True}, response=None)
                .execution_options(synchronize_session=False)
            )
            cleared = res.rowcount or 0
        if cleared:
            logger.info("[LlmCallLog] cleared prompt/response bodies of %s calls older than %s days", cleared, days)
        return cleared
    except Exception as err:  # noqa: BLE001 - housekeeping never blocks the app
        logger.warning("[LlmCallLog] retention purge failed: %s", err)
        return 0
