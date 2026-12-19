"""`classification_status` on inbound thread items: the UI relies on it to
stop showing "Classifying reply…" once the AI job has given up."""

from types import SimpleNamespace

import pytest

from app.schemas.inbox_serializers import classification_status


def _message(label: str | None) -> SimpleNamespace:
    return SimpleNamespace(reply_classification=label)


@pytest.mark.parametrize(
    ("label", "job_status", "expected"),
    [
        ("interested", None, "classified"),
        ("interested", "failed", "classified"),  # a person's label wins over a failed job
        (None, None, "none"),
        (None, "pending", "pending"),
        (None, "running", "pending"),
        (None, "retrying", "pending"),
        (None, "failed", "failed"),
        (None, "cancelled", "failed"),
        (None, "completed", "failed"),  # completed but produced no usable label
    ],
)
def test_classification_status(label, job_status, expected):
    assert classification_status(_message(label), job_status) == expected
