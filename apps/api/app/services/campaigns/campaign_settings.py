"""
`Campaign.settings` JSONB packing for fields with no dedicated column — same
reasoning as `sequence_service.py`'s `content_source`-inside-`condition`
packing: V1 reuses the existing schema only, no migration. This is the only
place that packs/unpacks these keys; every other caller sees
`requires_approval` as a plain, explicit field.
"""

from app.models.campaigns.models import Campaign

_REQUIRES_APPROVAL_KEY = "requires_approval"


def get_requires_approval(campaign: Campaign) -> bool:
    return bool((campaign.settings or {}).get(_REQUIRES_APPROVAL_KEY, True))


def pack_requires_approval(settings: dict | None, requires_approval: bool) -> dict:
    merged = dict(settings or {})
    merged[_REQUIRES_APPROVAL_KEY] = requires_approval
    return merged


# ─── Audience rules (M3) ─────────────────────────────────────────────────────────
# Who may receive this campaign's email: verification, recency, role
# addresses. Stored as a dict under one key; `audience_rules.py` owns the
# meaning of each field. A campaign with no stored rules predates them and
# gets no send-time verification gate (only the suppression checks every
# email gets), so existing campaigns keep behaving as they did.

_AUDIENCE_RULES_KEY = "audience_rules"


def get_audience_rules_dict(campaign: Campaign) -> dict | None:
    value = (campaign.settings or {}).get(_AUDIENCE_RULES_KEY)
    return dict(value) if isinstance(value, dict) else None


def pack_audience_rules(settings: dict | None, rules: dict) -> dict:
    merged = dict(settings or {})
    merged[_AUDIENCE_RULES_KEY] = dict(rules)
    return merged
