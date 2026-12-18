import json
from types import SimpleNamespace

import pytest

import gemini_utils
from gemini_utils import GeminiQuotaExceeded, GeminiResponseError, GeminiTemporarilyUnavailable, GeminiTimedOut


SCHEMA = {
    "type": "object",
    "properties": {"message": {"type": "string"}},
    "required": ["message"],
}


def test_json_parser_accepts_markdown_fence_and_rejects_empty_or_invalid():
    assert gemini_utils._parse_json_response('```json\n{"message":"ok"}\n```') == {"message": "ok"}
    with pytest.raises(GeminiResponseError, match="empty"):
        gemini_utils._parse_json_response("  ")
    with pytest.raises(GeminiResponseError, match="invalid JSON"):
        gemini_utils._parse_json_response("not-json")


def test_json_schema_validation_requires_fields():
    with pytest.raises(GeminiResponseError, match="incomplete"):
        gemini_utils._validate_schema({}, gemini_utils._strict_schema(SCHEMA))


def _install_client(monkeypatch, generate):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-key")
    calls = []

    def wrapped(**kwargs):
        calls.append(kwargs)
        return generate(**kwargs)

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=wrapped))
    monkeypatch.setattr(gemini_utils.genai, "Client", lambda **kwargs: fake_client)
    return calls


def test_success_uses_configured_model_and_schema(monkeypatch):
    calls = _install_client(monkeypatch, lambda **_kwargs: SimpleNamespace(text='{"message":"ready"}'))
    assert gemini_utils.generate_json_analysis("prompt", SCHEMA) == {"message": "ready"}
    assert calls[0]["model"] == gemini_utils.PRIMARY_MODEL
    assert calls[0]["config"]["response_mime_type"] == "application/json"


def test_429_is_not_retried_and_retry_information_is_retained(monkeypatch):
    class QuotaError(Exception):
        status = "RESOURCE_EXHAUSTED"
        code = 429
        details = [{"retryDelay": "31s"}]

    calls = _install_client(monkeypatch, lambda **_kwargs: (_ for _ in ()).throw(QuotaError("quota")))
    with pytest.raises(GeminiQuotaExceeded) as error:
        gemini_utils.generate_json_analysis("prompt", SCHEMA)
    assert len(calls) == 1
    assert error.value.retry_after_seconds == 31


def test_503_uses_bounded_exponential_retry(monkeypatch):
    class UnavailableError(Exception):
        status = "UNAVAILABLE"
        code = 503

    calls = _install_client(monkeypatch, lambda **_kwargs: (_ for _ in ()).throw(UnavailableError("down")))
    delays = []
    monkeypatch.setattr(gemini_utils.time, "sleep", delays.append)
    with pytest.raises(GeminiTemporarilyUnavailable):
        gemini_utils.generate_json_analysis("prompt", SCHEMA)
    assert len(calls) == gemini_utils.MAX_ATTEMPTS
    assert delays == [1, 2]


def test_timeout_is_reported_without_retry(monkeypatch):
    class FakeTimeout(Exception):
        pass

    calls = _install_client(monkeypatch, lambda **_kwargs: (_ for _ in ()).throw(FakeTimeout("slow")))
    with pytest.raises(GeminiTimedOut):
        gemini_utils.generate_json_analysis("prompt", SCHEMA)
    assert len(calls) == 1

