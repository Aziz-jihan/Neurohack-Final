"""Row normalization and validation. Pure functions: no database access.

Each raw row (CSV strings or JSON values) goes through:
  1. coerce_row  - types driven by the source's JSON schema: "" and "null" -> None,
                   numbers parsed, pipe strings -> arrays, timestamps -> UTC ISO.
  2. validate_row - JSON-schema validation plus the coercion errors.
Reasons are short, human-readable strings that end up in ingest_rejections.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

NULL_TOKENS = {"", "null", "none", "nan"}


def parse_ts(value: str) -> datetime:
    """Parse an ISO-8601 timestamp to an aware UTC datetime. Naive values are taken as UTC
    (the Data_Pack README says all ts are UTC). Raises ValueError when unparseable."""
    s = value.strip()
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _types(prop: dict) -> set[str]:
    t = prop.get("type")
    if t is None:
        return set()
    return {t} if isinstance(t, str) else set(t)


@lru_cache(maxsize=None)
def load_schema(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def coerce_row(raw: dict[str, Any], schema: dict) -> tuple[dict[str, Any], list[str]]:
    """Return (row, errors). Fields not in the schema are kept as-is (stripped)."""
    props: dict = schema.get("properties", {})
    out: dict[str, Any] = {}
    errors: list[str] = []
    for key, value in raw.items():
        if key is None:  # extra CSV cells beyond the header
            errors.append("row has more columns than the header")
            continue
        key = key.strip()
        prop = props.get(key, {})
        types = _types(prop)
        if isinstance(value, str):
            value = value.strip()
            if value.lower() in NULL_TOKENS:
                value = None
        if value is None:
            # Drop nulls the schema does not allow, so "required" errors read clearly.
            if not types or "null" in types:
                out[key] = None
            continue
        try:
            if "array" in types and isinstance(value, str):
                value = [tok.strip() for tok in value.split("|") if tok.strip()]
            elif "integer" in types and isinstance(value, str):
                value = int(value)
            elif "number" in types and isinstance(value, str):
                value = float(value)
            elif prop.get("format") == "date-time" and isinstance(value, str):
                value = to_iso(parse_ts(value))
        except ValueError:
            kind = "timestamp" if prop.get("format") == "date-time" else ("integer" if "integer" in types else "number")
            errors.append(f"{key}: invalid {kind} {value!r}")
            continue
        out[key] = value
    return out, errors


def validate_row(row: dict[str, Any], schema: dict) -> list[str]:
    validator = Draft202012Validator(schema)
    reasons = []
    for err in sorted(validator.iter_errors(row), key=lambda e: list(e.path)):
        field = ".".join(str(p) for p in err.path) or "row"
        msg = err.message
        if err.validator == "required":
            missing = msg.split("'")[1] if "'" in msg else msg
            field, msg = missing, "required field missing"
        elif err.validator == "enum":
            msg = f"{err.instance!r} is not an allowed value"
        reasons.append(f"{field}: {msg}"[:200])
    return reasons


_PHONE = re.compile(r"[+]?[0-9০-৯][0-9০-৯\s\-]{6,}[0-9০-৯]")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


FREE_TEXT_FIELDS = {"text", "notes", "landmark"}


def redact_text(value: str) -> str:
    return _EMAIL.sub("[email]", _PHONE.sub("[phone]", value))


def redact_row(row: dict[str, Any]) -> dict[str, Any]:
    """Mask phone numbers and e-mail addresses in free-text fields before a raw row is
    logged or stored. Structured fields (ids, timestamps, numbers) are kept for debugging."""
    return {
        str(k): (redact_text(v) if isinstance(v, str) and str(k) in FREE_TEXT_FIELDS else v)
        for k, v in row.items()
    }
