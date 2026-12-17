"""
Pure normalization helpers shared by every ingestion path (PRD 5.2, DQ-01).

Each function takes a raw user/source value and returns either a cleaned
value or None when nothing usable is left. They never raise, so callers decide
whether a missing/invalid value is an error. The raw value is kept separately
(`import_rows.raw`) for audit and troubleshooting (DQ-05).
"""

import re
from urllib.parse import urlsplit

from email_validator import EmailNotValidError, validate_email

_WHITESPACE = re.compile(r"\s+")


def clean_text(value: object) -> str | None:
    """Trim and collapse inner whitespace; empty -> None."""
    if value is None:
        return None
    text = _WHITESPACE.sub(" ", str(value)).strip()
    return text or None


def normalize_email(value: object) -> str | None:
    """Lower-cased, trimmed email used as the duplicate-match key.

    Strips a `mailto:` prefix and surrounding angle brackets that spreadsheet
    exports and copy-paste commonly add. Does not validate — see `is_valid_email`.
    """
    text = clean_text(value)
    if text is None:
        return None
    text = text.strip("<>").strip()
    if text.lower().startswith("mailto:"):
        text = text[7:]
    text = text.replace(" ", "").lower()
    return text or None


def is_valid_email(value: str) -> bool:
    """Syntax-only check (no DNS): deliverability is Phase 2's job."""
    try:
        validate_email(value, check_deliverability=False)
    except EmailNotValidError:
        return False
    return True


def normalize_phone(value: object) -> str | None:
    """Best-effort E.164-style phone: '+<digits>' when an international prefix
    is present, otherwise bare digits. Returns None outside 7–15 digits."""
    text = clean_text(value)
    if text is None:
        return None
    has_plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)
    if not has_plus and digits.startswith("00"):
        digits, has_plus = digits[2:], True
    if not 7 <= len(digits) <= 15:
        return None
    return f"+{digits}" if has_plus else digits


# Upper bound of each company-size bucket the CRM accepts (schemas/leads.py).
_COMPANY_SIZE_BUCKETS: list[tuple[int, str]] = [
    (1, "1"), (10, "2-10"), (50, "11-50"), (200, "51-200"), (1000, "201-1000"), (5000, "1001-5000"),
]
_SIZE_RANGE_RE = re.compile(r"^(\d+)\s*(?:-|–|to)\s*(\d+)$")
_SIZE_PLUS_RE = re.compile(r"^(\d+)\s*\+$")


def _bucket_for(count: int) -> str:
    for upper, bucket in _COMPANY_SIZE_BUCKETS:
        if count <= upper:
            return bucket
    return "5000+"


def normalize_company_size(value: object) -> str | None:
    """Map common size labels from spreadsheets and other CRMs onto the CRM's buckets.

    '1-10' -> '2-10', '201-500' and '501-1000' -> '201-1000', '10,000+' -> '5000+',
    '250' -> '201-1000'. A range goes to the bucket holding its upper end and 'N+'
    to the bucket holding N. Returns None when the value can't be read.
    """
    text = clean_text(value)
    if text is None:
        return None
    text = text.lower().replace(",", "").replace("employees", "").strip()
    if text in {bucket for _, bucket in _COMPANY_SIZE_BUCKETS} | {"5000+"}:
        return text
    if match := _SIZE_RANGE_RE.match(text):
        low, high = int(match.group(1)), int(match.group(2))
        return _bucket_for(max(low, high)) if max(low, high) > 0 else None
    if match := _SIZE_PLUS_RE.match(text):
        return _bucket_for(int(match.group(1)))
    if text.isdigit() and int(text) > 0:
        return _bucket_for(int(text))
    return None


def normalize_domain(value: object) -> str | None:
    """'https://www.Acme.com/about' -> 'acme.com'."""
    text = clean_text(value)
    if text is None:
        return None
    if "://" not in text:
        text = f"http://{text}"
    host = (urlsplit(text).hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if "." in host else None
