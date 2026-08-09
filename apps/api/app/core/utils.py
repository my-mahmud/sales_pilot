"""Small shared helpers used across service modules."""

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Any


def json_safe(value: Any) -> Any:
    """Audit log `changes` is stored as JSONB — UUIDs (e.g. owner_id) and
    datetimes (e.g. scheduled_start_at) aren't natively JSON-serializable, so
    stringify anything that isn't already a plain JSON-compatible type before
    it reaches the DB driver. A value the driver would choke on has to be
    caught here: the audit write happens in the same flush as the mutation
    itself, so a `TypeError` from the JSONB encoder fails the whole request."""
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Enum):
        return json_safe(value.value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {str(json_safe(k)): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(v) for v in value]
    return value
