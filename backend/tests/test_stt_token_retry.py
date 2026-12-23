"""Port of `test/server/unit/services/alan/SttTokenRetry.test.ts`."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from buddy.services.buddy.stt_token_retry import (
    STT_TOKEN_MINT_ATTEMPTS,
    STT_TOKEN_MINT_RETRY_DELAY_MS,
    is_transient_stt_token_mint_error,
    stt_token_mint_error_status,
)


def test_retries_exactly_once_quickly():
    assert STT_TOKEN_MINT_ATTEMPTS == 2
    assert STT_TOKEN_MINT_RETRY_DELAY_MS <= 1000


@pytest.mark.parametrize(
    "err",
    [
        pytest.param({"code": "ECONNABORTED", "message": "timeout of 5000ms exceeded"}, id="axios timeout"),
        pytest.param({"code": "ECONNRESET", "message": "read ECONNRESET"}, id="connection reset"),
        pytest.param(Exception("socket hang up"), id="plain error"),
        pytest.param({"response": {"status": 502}}, id="502"),
        pytest.param({"response": {"status": 503}}, id="503"),
        pytest.param({"response": {"status": 429}}, id="429"),
        pytest.param(None, id="undefined"),
    ],
)
def test_treats_as_transient(err):
    assert is_transient_stt_token_mint_error(err) is True


@pytest.mark.parametrize(
    "err",
    [
        pytest.param({"response": {"status": 401}}, id="401 (revoked key)"),
        pytest.param({"response": {"status": 403}}, id="403"),
        pytest.param({"response": {"status": 400}}, id="400"),
        pytest.param({"response": {"status": 404}}, id="404"),
    ],
)
def test_does_not_retry_a_deterministic(err):
    assert is_transient_stt_token_mint_error(err) is False


# ── Python error shapes (no TS counterpart: axios errors are plain objects) ──
def _http_error(response) -> Exception:
    err = Exception("Request failed")
    err.response = response  # type: ignore[attr-defined]
    return err


def test_exception_objects_carry_the_status_like_an_axios_error():
    assert is_transient_stt_token_mint_error(_http_error(SimpleNamespace(status=503))) is True
    assert is_transient_stt_token_mint_error(_http_error(SimpleNamespace(status=401))) is False
    assert is_transient_stt_token_mint_error(_http_error({"status": 429})) is True
    # httpx / requests spell it `status_code` on the response object.
    assert is_transient_stt_token_mint_error(_http_error(SimpleNamespace(status_code=500))) is True
    assert is_transient_stt_token_mint_error(_http_error(SimpleNamespace(status_code=403))) is False
    assert stt_token_mint_error_status(_http_error(SimpleNamespace(status_code=403))) == 403
    # No response at all (timeout, connection reset, DNS) → transient.
    assert is_transient_stt_token_mint_error(_http_error(None)) is True
    assert stt_token_mint_error_status(TimeoutError("timed out")) is None


def test_a_non_numeric_status_is_treated_as_no_status():
    # `typeof status !== 'number'` — strings and booleans are not statuses.
    assert is_transient_stt_token_mint_error({"response": {"status": "401"}}) is True
    assert is_transient_stt_token_mint_error({"response": {"status": True}}) is True
    assert is_transient_stt_token_mint_error({"response": {"status": float("nan")}}) is False
