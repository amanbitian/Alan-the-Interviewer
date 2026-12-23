"""Port of `test/server/unit/services/alan/RealtimeTokenMint.test.ts`.

Upstream mocks `axios.post` (the Cartesia `/access-token` call). The local
`RealtimeTokenService` makes no network call — its single token-issuing
attempt is `_request_access_token` — so that method is what gets mocked here;
the retry loop, the audit trail, the metrics and the log line around it are
the ported code under test. Not portable (no local equivalent): the keep-alive
`https.Agent` and the 5 s axios timeout asserted by the first TS case.
"""
from __future__ import annotations

import logging
import threading
from unittest import mock

import pytest

from buddy.container import Container
from buddy.services.buddy import realtime_token_service as rts
from buddy.services.buddy.audit_log_service import AuditLogService
from buddy.services.buddy.realtime_token_service import (
    STT_TOKEN_MINT_FAILED_ACTION,
    STT_TOKEN_MINT_RETRIED_ACTION,
    RealtimeTokenService,
)
from buddy.services.buddy.speech_to_text_service import SpeechToTextService
from buddy.services.buddy.stt_token_retry import STT_TOKEN_MINT_RETRY_DELAY_MS

SESSION_ID = "6d39ecbf-1e77-4342-b85e-8f4fa63cbb90"


class _Timeout(Exception):
    """axios `Object.assign(new Error('timeout of 5000ms exceeded'), {code: 'ECONNABORTED'})`."""

    code = "ECONNABORTED"


TIMEOUT = _Timeout("timeout of 5000ms exceeded")


class _Unauthorized(Exception):
    def __init__(self) -> None:
        super().__init__("Request failed with status code 401")
        self.response = {"status": 401, "data": {"error": "invalid key"}}


def _ok(token: str) -> dict:
    return {"data": {"token": token}}


def flush() -> None:
    """The audit write is fire-and-forget (a daemon thread); let it settle."""
    for t in list(threading.enumerate()):
        if t.name == "buddy-stt-token-audit":
            t.join(timeout=5)


class _Stt:
    def provider(self) -> str:
        return "browser"


@pytest.fixture()
def ctx(monkeypatch):
    saved = dict(Container._instances)
    Container.reset()
    audit_log = mock.Mock()
    audit_log.append = mock.Mock(return_value=None)
    Container.set(AuditLogService, audit_log)
    Container.set(SpeechToTextService, _Stt())
    media_failure = mock.Mock()
    token_mint = mock.Mock()
    sleep = mock.Mock()
    monkeypatch.setattr(rts, "record_media_failure", media_failure)
    monkeypatch.setattr(rts, "record_stt_token_mint", token_mint)
    monkeypatch.setattr(rts.time, "sleep", sleep)
    service = RealtimeTokenService()
    request = mock.Mock()
    monkeypatch.setattr(service, "_request_access_token", request)
    try:
        yield mock.Mock(
            service=service, request=request, audit=audit_log.append, media_failure=media_failure,
            token_mint=token_mint, sleep=sleep,
        )
    finally:
        flush()
        Container.reset()
        Container._instances.update(saved)


def test_action_names_are_the_upstream_ones():
    assert STT_TOKEN_MINT_RETRIED_ACTION == "session.stt_token_mint_retried"
    assert STT_TOKEN_MINT_FAILED_ACTION == "session.stt_token_mint_failed"


def test_mints_on_the_first_attempt_and_records_a_success(ctx, caplog):
    ctx.request.side_effect = [_ok("tok-1")]

    with caplog.at_level(logging.INFO, logger="buddy.realtime_token_service"):
        result = ctx.service.mint_token(SESSION_ID)
    flush()

    assert result["accessToken"] == "tok-1"
    assert ctx.request.call_count == 1
    assert ctx.token_mint.call_count == 1
    assert ctx.token_mint.call_args.kwargs["outcome"] == "success"
    assert isinstance(ctx.token_mint.call_args.kwargs["latencyMs"], int)
    ctx.audit.assert_not_called()
    ctx.media_failure.assert_not_called()
    ctx.sleep.assert_not_called()
    assert "'attempts': 1" in caplog.text
    # The live credential is never logged.
    assert "tok-1" not in caplog.text
    # The local response keys are unchanged by the retry work.
    assert set(result) == {
        "accessToken", "expiresAt", "model", "sampleRate", "encoding", "apiVersion", "turnDetection",
        "continuation", "provider",
    }


def test_retries_once_after_a_timeout_succeeds_and_leaves_a_retried_audit_row(ctx, caplog):
    ctx.request.side_effect = [TIMEOUT, _ok("tok-2")]

    with caplog.at_level(logging.INFO, logger="buddy.realtime_token_service"):
        result = ctx.service.mint_token(SESSION_ID)
    flush()

    assert result["accessToken"] == "tok-2"
    assert ctx.request.call_count == 2
    # One quick in-process retry, after the fixed delay.
    ctx.sleep.assert_called_once_with(STT_TOKEN_MINT_RETRY_DELAY_MS / 1000)
    assert ctx.audit.call_count == 1
    args = ctx.audit.call_args.args
    assert args[:4] == (SESSION_ID, "system", None, STT_TOKEN_MINT_RETRIED_ACTION)
    assert args[4]["attempt"] == 1 and args[4]["code"] == "ECONNABORTED"
    assert args[4]["status"] is None and args[4]["message"] == "timeout of 5000ms exceeded"
    assert set(args[4]) == {"attempt", "code", "status", "message", "latency_ms"}
    ctx.media_failure.assert_not_called()
    assert ctx.token_mint.call_args.kwargs["outcome"] == "success"
    assert "'attempts': 2" in caplog.text and "[BuddySttToken] minted" in caplog.text
    assert "failed transiently; retrying once" in caplog.text


def test_gives_up_after_two_timeouts_failed_audit_row_failure_counter_error_metric(ctx):
    ctx.request.side_effect = [TIMEOUT, TIMEOUT]

    with pytest.raises(_Timeout) as raised:
        ctx.service.mint_token(SESSION_ID)
    flush()

    assert raised.value is TIMEOUT  # re-raised unchanged
    assert ctx.request.call_count == 2
    assert ctx.sleep.call_count == 1
    assert ctx.audit.call_count == 2
    actions = sorted(call.args[3] for call in ctx.audit.call_args_list)
    assert actions == sorted([STT_TOKEN_MINT_RETRIED_ACTION, STT_TOKEN_MINT_FAILED_ACTION])
    failed = next(c.args for c in ctx.audit.call_args_list if c.args[3] == STT_TOKEN_MINT_FAILED_ACTION)
    assert failed[:3] == (SESSION_ID, "system", None)
    assert failed[4]["attempts"] == 2 and failed[4]["code"] == "ECONNABORTED"
    assert set(failed[4]) == {"attempts", "code", "status", "message", "latency_ms"}
    # Hosted labels the provider `cartesia`; locally it is the local STT provider.
    ctx.media_failure.assert_called_once_with(component="stt_token", stage="mint", provider="browser")
    assert ctx.token_mint.call_count == 1
    assert ctx.token_mint.call_args.kwargs["outcome"] == "error"


def test_does_not_retry_a_deterministic_401_and_still_writes_the_failed_row(ctx):
    unauthorized = _Unauthorized()
    ctx.request.side_effect = [unauthorized]

    with pytest.raises(_Unauthorized) as raised:
        ctx.service.mint_token(SESSION_ID)
    flush()

    assert raised.value is unauthorized
    assert ctx.request.call_count == 1
    ctx.sleep.assert_not_called()
    assert ctx.audit.call_count == 1
    args = ctx.audit.call_args.args
    assert args[:4] == (SESSION_ID, "system", None, STT_TOKEN_MINT_FAILED_ACTION)
    assert args[4]["attempts"] == 1 and args[4]["status"] == 401 and args[4]["code"] is None


@pytest.mark.parametrize("status,retried", [(500, True), (502, True), (503, True), (429, True), (400, False), (403, False), (404, False)])
def test_retries_only_transient_statuses(ctx, status, retried):
    err = Exception(f"Request failed with status code {status}")
    err.response = {"status": status}  # type: ignore[attr-defined]
    ctx.request.side_effect = [err, _ok("tok")]
    if retried:
        assert ctx.service.mint_token(SESSION_ID)["accessToken"] == "tok"
        assert ctx.request.call_count == 2
    else:
        with pytest.raises(Exception) as raised:
            ctx.service.mint_token(SESSION_ID)
        assert raised.value is err and ctx.request.call_count == 1


def test_never_lets_an_audit_log_failure_escape_the_mint_path(ctx, caplog):
    ctx.audit.side_effect = [RuntimeError("db down")]
    ctx.request.side_effect = [TIMEOUT, _ok("tok-3")]

    with caplog.at_level(logging.WARNING, logger="buddy.realtime_token_service"):
        result = ctx.service.mint_token(SESSION_ID)
        flush()

    assert result["accessToken"] == "tok-3"
    assert "[BuddySttToken] could not write the mint audit row" in caplog.text
    assert STT_TOKEN_MINT_RETRIED_ACTION in caplog.text


def test_the_real_local_issuer_needs_no_retry(monkeypatch):
    """Unmocked: the local build issues an opaque id in-process — one attempt,
    no audit row, a success observation."""
    saved = dict(Container._instances)
    Container.reset()
    audit_log = mock.Mock()
    Container.set(AuditLogService, audit_log)
    Container.set(SpeechToTextService, _Stt())
    token_mint = mock.Mock()
    monkeypatch.setattr(rts, "record_stt_token_mint", token_mint)
    try:
        service = RealtimeTokenService()
        a = service.mint_token(SESSION_ID, 1)
        b = service.mint_token(SESSION_ID, 1)
        flush()
    finally:
        Container.reset()
        Container._instances.update(saved)
    assert a["accessToken"].startswith("local-") and a["accessToken"] != b["accessToken"]
    assert a["provider"] == "browser" and a["apiVersion"] == "local" and a["continuation"] == {"enabled": True}
    audit_log.append.assert_not_called()
    assert [c.kwargs["outcome"] for c in token_mint.call_args_list] == ["success", "success"]
