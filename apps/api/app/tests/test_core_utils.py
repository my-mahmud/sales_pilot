"""`json_safe` regression tests.

Audit-log `changes` is a JSONB column written in the same flush as the
mutation it records, so any value the driver cannot encode fails the whole
request — a campaign PATCH carrying `scheduled_start_at` used to 500 for
exactly this reason. These assertions pin the conversions down.
"""

import json
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
from enum import Enum

from app.core.utils import json_safe


class _Colour(str, Enum):
    RED = "red"


def test_json_safe_output_is_always_encodable() -> None:
    value = {
        "owner_id": uuid.uuid4(),
        "scheduled_start_at": datetime(2026, 9, 1, 10, 30, 45, tzinfo=timezone.utc),
        "day": date(2026, 9, 1),
        "clock": time(10, 30, 45),
        "amount": Decimal("19.99"),
        "colour": _Colour.RED,
        "send_days": ["monday", {"nested": uuid.uuid4()}],
        "tags": {"a", "b"},
        "plain": [1, 2.5, True, None, "text"],
    }
    # The real assertion: the driver's encoder never raises on the result.
    json.dumps(json_safe(value))


def test_json_safe_conversions() -> None:
    campaign_id = uuid.uuid4()
    start = datetime(2026, 9, 1, 10, 30, 45, tzinfo=timezone.utc)

    assert json_safe(campaign_id) == str(campaign_id)
    assert json_safe(start) == start.isoformat()
    assert json_safe(date(2026, 9, 1)) == "2026-09-01"
    assert json_safe(time(10, 30, 45)) == "10:30:45"
    assert json_safe(Decimal("19.99")) == 19.99
    assert json_safe(_Colour.RED) == "red"
    assert json_safe(("a", "b")) == ["a", "b"]
    assert json_safe({"before": {"scheduled_start_at": start}}) == {
        "before": {"scheduled_start_at": start.isoformat()}
    }


def test_json_safe_leaves_plain_json_types_untouched() -> None:
    value = {"name": "Campaign", "hour": 9, "ratio": 1.5, "on": True, "off": None, "days": ["monday"]}
    assert json_safe(value) == value
