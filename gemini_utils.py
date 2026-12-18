"""Shared Google GenAI request and response handling."""

import copy
import json
import logging
import os
import re
import time
import httpx

from dotenv import load_dotenv
from google import genai
from google.genai import types


load_dotenv()
logger = logging.getLogger(__name__)

PRIMARY_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
REQUEST_TIMEOUT_MS = min(60_000, max(1_000, int(os.getenv("GEMINI_TIMEOUT_MS", "45000"))))
MAX_ATTEMPTS = min(3, max(1, int(os.getenv("GEMINI_MAX_ATTEMPTS", "3"))))
INITIAL_RETRY_DELAY_SECONDS = 1


class GeminiAPIKeyMissing(Exception):
    """Raised when GEMINI_API_KEY is not configured."""


class GeminiTemporarilyUnavailable(Exception):
    """Raised after bounded retries for a transient Gemini 503."""


class GeminiQuotaExceeded(Exception):
    """Raised when the Gemini project or model quota has been exhausted."""

    def __init__(self, message, retry_after_seconds=None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class GeminiTimedOut(Exception):
    """Raised when a Gemini request exceeds the configured request timeout."""


class GeminiResponseError(Exception):
    """Raised when Gemini does not return a usable JSON object."""

    def __init__(self, message, raw_response=None):
        super().__init__(message)
        self.raw_response = raw_response


def _is_service_unavailable(error):
    """Recognize the GenAI SDK's HTTP 503 / UNAVAILABLE errors."""
    code = getattr(error, "code", None)
    status = getattr(error, "status", None)
    return str(code) in {"500", "502", "503", "504"} or str(status).upper() == "UNAVAILABLE" or isinstance(error, (ConnectionError, httpx.NetworkError))


def _is_quota_exceeded(error):
    """Recognize Gemini quota exhaustion without retrying the request."""
    code = getattr(error, "code", None)
    status = str(getattr(error, "status", "")).upper()
    message = " ".join(
        str(value or "")
        for value in (getattr(error, "message", None), error)
    ).lower()
    quota_message = any(
        marker in message
        for marker in ("quota", "resource_exhausted", "resource exhausted", "rate limit")
    )
    return (
        status == "RESOURCE_EXHAUSTED"
        or str(code).upper() in {"8", "429", "RESOURCE_EXHAUSTED"}
        or quota_message
    )


def _is_timeout(error):
    return isinstance(error, TimeoutError) or "timeout" in type(error).__name__.lower()


def _retry_after_seconds(error):
    """Read retry delay metadata when the SDK exposes it; never retry a 429 here."""
    direct = getattr(error, "retry_after_seconds", None)
    if direct is not None:
        try:
            return max(0, int(float(direct)))
        except (TypeError, ValueError):
            pass
    for detail in getattr(error, "details", ()) or ():
        retry_delay = getattr(detail, "retry_delay", None)
        seconds = getattr(retry_delay, "seconds", None)
        if seconds is not None:
            try:
                return max(0, int(float(seconds)))
            except (TypeError, ValueError):
                pass
        if isinstance(detail, dict):
            value = detail.get("retryDelay") or detail.get("retry_after")
            if value:
                try:
                    return max(0, int(float(str(value).rstrip("s"))))
                except (TypeError, ValueError):
                    pass
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", {}) or {}
    retry_after = headers.get("retry-after") if hasattr(headers, "get") else None
    if retry_after:
        try:
            return max(0, int(float(retry_after)))
        except (TypeError, ValueError):
            pass
    return None


def _parse_json_response(raw_response):
    if not isinstance(raw_response, str) or not raw_response.strip():
        raise GeminiResponseError("Gemini returned an empty response.", raw_response)

    cleaned = raw_response.strip()
    # Accept accidental ```json ... ``` or ``` ... ``` wrappers.
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        result = json.loads(cleaned, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("Non-finite JSON number")))
    except ValueError as error:
        raise GeminiResponseError(
            "Gemini returned an invalid JSON response.", raw_response
        ) from error

    if not isinstance(result, dict):
        raise GeminiResponseError(
            "Gemini returned JSON in an unexpected format.", raw_response
        )
    return result


def _validate_schema(value, schema):
    """Check the JSON basics locally as a guard against malformed output."""
    expected_type = schema.get("type")
    valid_type = {
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
    }.get(expected_type)
    if valid_type and not valid_type(value):
        raise GeminiResponseError("Gemini returned JSON in an unexpected format.")
    if "enum" in schema and value not in schema["enum"]:
        raise GeminiResponseError("Gemini returned an unsupported classification.")
    if isinstance(value, str) and len(value) > schema.get("maxLength", 12000):
        raise GeminiResponseError("Gemini returned an oversized field.")
    if isinstance(value, list) and len(value) > schema.get("maxItems", 100):
        raise GeminiResponseError("Gemini returned too many items.")

    if expected_type == "object":
        properties = schema.get("properties", {})
        if any(key not in value for key in schema.get("required", [])):
            raise GeminiResponseError("Gemini returned incomplete JSON.")
        if schema.get("additionalProperties") is False and any(
            key not in properties for key in value
        ):
            raise GeminiResponseError("Gemini returned unexpected JSON fields.")
        for key, child_schema in properties.items():
            if key in value:
                _validate_schema(value[key], child_schema)
    elif expected_type == "array" and "items" in schema:
        for item in value:
            _validate_schema(item, schema["items"])
    return value


def _strict_schema(schema):
    schema = copy.deepcopy(schema)
    if schema.get("type") == "object":
        schema["additionalProperties"] = False
        for child in schema.get("properties", {}).values():
            _strict_schema_in_place(child)
    elif schema.get("type") == "array" and "items" in schema:
        _strict_schema_in_place(schema["items"])
    return schema


def _strict_schema_in_place(schema):
    if schema.get("type") == "object":
        schema["additionalProperties"] = False
        for child in schema.get("properties", {}).values():
            _strict_schema_in_place(child)
    elif schema.get("type") == "array" and "items" in schema:
        _strict_schema_in_place(schema["items"])


def _generate_with_client(client, prompt, response_schema):
    """Call the primary model with schema constrained JSON and bounded 503 retry."""
    response_schema = _strict_schema(response_schema)
    logger.info("Sending Gemini request: model=%s", PRIMARY_MODEL)
    for attempt in range(MAX_ATTEMPTS):
        try:
            response = client.models.generate_content(
                model=PRIMARY_MODEL,
                contents=prompt,
                config={
                    "response_mime_type": "application/json",
                    "response_json_schema": response_schema,
                    # This request does not use tools; explicitly turn off the
                    # SDK's automatic function calling for plain generation.
                    "automatic_function_calling": {"disable": True},
                },
            )
            raw_response = response.text
            try:
                parsed = _parse_json_response(raw_response)
                return _validate_schema(parsed, response_schema)
            except GeminiResponseError as error:
                if error.raw_response is None:
                    error.raw_response = raw_response
                raise
        except Exception as error:
            if _is_quota_exceeded(error):
                retry_after = _retry_after_seconds(error)
                retry_hint = f" Retry after about {retry_after} seconds." if retry_after is not None else ""
                raise GeminiQuotaExceeded(
                    "Gemini API quota has been reached. Please wait until the quota resets "
                    "or check your Gemini API usage." + retry_hint,
                    retry_after_seconds=retry_after,
                ) from error
            if _is_timeout(error):
                raise GeminiTimedOut("Gemini request timed out.") from error
            if not _is_service_unavailable(error):
                raise
            if attempt == MAX_ATTEMPTS - 1:
                raise GeminiTemporarilyUnavailable from error
            time.sleep(INITIAL_RETRY_DELAY_SECONDS * (2 ** attempt))


def generate_json_analysis(prompt, response_schema):
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise GeminiAPIKeyMissing
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
        timeout=REQUEST_TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)))
    try:
        return _generate_with_client(client, prompt, response_schema)
    finally:
        close = getattr(client, "close", None)
        if close:
            close()
