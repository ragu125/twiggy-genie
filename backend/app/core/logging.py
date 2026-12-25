from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

REDACTED = "[REDACTED]"
SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "jwt_secret",
    "api_key",
    "gemini_api_key",
    "confirmation_id",
    "token_hash",
    "high_value_token",
    "high_value_challenge",
    "hv_challenge",
    "idempotency_key",
    "x-eval-key",
    "invite_code",
    "database_url",
    "secret",
}
_BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_OPAQUE_TOKEN_PATTERN = re.compile(r"\b(cfm_|hv_|rt_|grp_|gcfm_|ghv_)[A-Za-z0-9_-]{8,}")
_DB_URI_PATTERN = re.compile(
    r"((?:postgres(?:ql)?(?:\+[a-z0-9_]+)?|mysql(?:\+[a-z0-9_]+)?|mongodb(?:\+srv)?|redis(?:s)?)://)[^@\s'\"]+:[^@\s'\"]+@",
    re.IGNORECASE,
)
_SECRET_KV_PATTERN = re.compile(
    r"(?i)(password|token|secret|api_key|authorization)\s*[:=]\s*['\"]?[^\s'\",;]+"
)


def redact_value(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: (REDACTED if str(k).lower() in SENSITIVE_KEYS else redact_value(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact_value(item) for item in obj]
    if isinstance(obj, str):
        masked = _DB_URI_PATTERN.sub(r"\1" + REDACTED + "@", obj)
        masked = _BEARER_PATTERN.sub(r"\1" + REDACTED, masked)
        masked = _OPAQUE_TOKEN_PATTERN.sub(r"\1" + REDACTED, masked)
        return _SECRET_KV_PATTERN.sub(lambda m: f"{m.group(1)}={REDACTED}", masked)
    return obj


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_value(record.getMessage()),
        }
        extra = getattr(record, "structured", None)
        if isinstance(extra, dict):
            payload["data"] = redact_value(extra)
        if record.exc_info:
            payload["exception"] = redact_value(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def _install_redacting_excepthook() -> None:
    """Prevent DB URIs or tokens from leaking via unhandled exception messages."""
    import sys

    orig = sys.excepthook

    def _safe_hook(exc_type, exc_value, exc_tb):
        if exc_value is not None and isinstance(exc_value, Exception) and exc_value.args:
            redacted_args = tuple(redact_value(a) for a in exc_value.args)
            try:
                exc_value.args = redacted_args
            except Exception:
                pass
        orig(exc_type, exc_value, exc_tb)

    sys.excepthook = _safe_hook


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root.handlers.clear()
    root.addHandler(handler)
    _install_redacting_excepthook()
