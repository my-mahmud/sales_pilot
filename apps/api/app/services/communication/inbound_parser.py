"""
Inbound-email payload parsing, keyed by provider name — mirrors
`app.services.email.sender_client`'s single-dispatch-point shape exactly:
one `parse_inbound_payload(provider, payload)` function, no branching
outside it, so `InboundEmailService` never has to know which provider sent
a given webhook.

Two concrete shapes are implemented: "generic" (this system's own clean
JSON shape — what a custom forwarding function or a not-yet-integrated ESP
would send) and "postmark" (Postmark's real Inbound Webhook JSON shape,
documented and simple enough to implement exactly rather than
approximately). A real SendGrid Inbound Parse / Mailgun Routes integration
adds its own parser function here, dispatched the same way.
"""

import re
from dataclasses import dataclass, field
from email import message_from_bytes
from email.header import decode_header, make_header
from email.message import Message
from email.utils import getaddresses, parseaddr

from app.exceptions.errors import ValidationError


@dataclass
class ParsedInboundEmail:
    from_email: str
    from_name: str | None
    to_email: str
    subject: str | None
    body_text: str
    body_html: str | None
    external_message_id: str | None
    in_reply_to: str | None
    # Full `References` ancestry, oldest first. `in_reply_to` names only the
    # immediate parent; some clients omit it entirely, and some name a
    # message we never sent, so thread resolution needs the whole chain to
    # fall back through. Defaulted so the existing provider parsers below
    # (and any test constructing this directly) keep working unchanged.
    references: list[str] = field(default_factory=list)
    # Set when the sending side can be identified as an automated bounce or
    # vacation responder rather than the prospect themselves — see
    # `_detect_auto_response`.
    auto_response_type: str | None = None


def _parse_generic(payload: dict) -> ParsedInboundEmail:
    from_email = payload.get("from_email")
    to_email = payload.get("to_email")
    body_text = payload.get("body_text")
    if not from_email or not to_email or not body_text:
        raise ValidationError("Inbound payload missing from_email, to_email, or body_text.")
    return ParsedInboundEmail(
        from_email=from_email, from_name=payload.get("from_name"), to_email=to_email,
        subject=payload.get("subject"), body_text=body_text, body_html=payload.get("body_html"),
        external_message_id=payload.get("message_id"), in_reply_to=payload.get("in_reply_to"),
    )


def _parse_postmark(payload: dict) -> ParsedInboundEmail:
    from_full = payload.get("FromFull") or {}
    to_full = payload.get("ToFull") or []
    body_text = payload.get("TextBody")
    from_email = from_full.get("Email")
    to_email = to_full[0].get("Email") if to_full else None
    if not from_email or not to_email or not body_text:
        raise ValidationError("Postmark inbound payload missing FromFull.Email, ToFull[0].Email, or TextBody.")

    in_reply_to = None
    references: list[str] = []
    for header in payload.get("Headers") or []:
        name = header.get("Name", "").lower()
        if name == "in-reply-to":
            in_reply_to = _first_message_id(header.get("Value"))
        elif name == "references":
            references = _split_message_ids(header.get("Value"))

    return ParsedInboundEmail(
        from_email=from_email, from_name=from_full.get("Name"), to_email=to_email,
        subject=payload.get("Subject"), body_text=body_text, body_html=payload.get("HtmlBody"),
        external_message_id=payload.get("MessageID"), in_reply_to=in_reply_to,
        references=references,
    )


# ─── Raw RFC 5322 (the IMAP path) ────────────────────────────────────────────

_MESSAGE_ID_RE = re.compile(r"<[^<>@\s]+@[^<>\s]+>")

# Lines at which a mail client starts quoting the message being replied to.
# Everything from the first match onward is the prospect quoting *us*, and
# feeding it to the classifier would let our own sales copy dominate the
# text the model reads — an "interested"-sounding original would then make
# every terse "no thanks" look positive.
_QUOTE_BOUNDARY_PATTERNS = (
    re.compile(r"^\s*On .+ wrote:\s*$", re.IGNORECASE),
    re.compile(r"^\s*-{2,}\s*Original Message\s*-{2,}\s*$", re.IGNORECASE),
    re.compile(r"^\s*_{5,}\s*$"),
    re.compile(r"^\s*From:\s.+$", re.IGNORECASE),
    re.compile(r"^\s*Sent from my \w+", re.IGNORECASE),
)

# Headers that identify machine-generated mail. RFC 3834 (`Auto-Submitted`)
# is the standard; the `X-Auto*` family is what Exchange/Google actually
# send for out-of-office replies.
_AUTO_RESPONSE_HEADERS = (
    ("auto-submitted", lambda v: v.lower() != "no"),
    ("x-autoreply", lambda v: True),
    ("x-autorespond", lambda v: True),
    ("precedence", lambda v: v.lower() in {"auto_reply", "bulk", "junk"}),
)


def _decode(raw: str | None) -> str | None:
    """MIME-encoded-word decoding (`=?utf-8?B?...?=`). Subjects and display
    names arrive encoded whenever they contain anything outside ASCII, and
    storing the encoded form would put mojibake in front of both the operator
    and the classifier."""
    if raw is None:
        return None
    try:
        return str(make_header(decode_header(raw)))
    except (UnicodeDecodeError, LookupError, ValueError):
        return raw


def _split_message_ids(raw: str | None) -> list[str]:
    return _MESSAGE_ID_RE.findall(raw) if raw else []


def _first_message_id(raw: str | None) -> str | None:
    found = _split_message_ids(raw)
    return found[0] if found else (raw.strip() if raw else None)


def _decode_part(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def _extract_bodies(message: Message) -> tuple[str, str | None]:
    """(text, html). Attachments are skipped — only inline body parts count.
    Prefers the first text/plain and first text/html part, which is what
    every mail client generates for a reply."""
    text_body = ""
    html_body: str | None = None

    if not message.is_multipart():
        content = _decode_part(message)
        if message.get_content_type() == "text/html":
            return "", content
        return content, None

    for part in message.walk():
        if part.is_multipart():
            continue
        disposition = (part.get("Content-Disposition") or "").lower()
        if "attachment" in disposition:
            continue
        content_type = part.get_content_type()
        if content_type == "text/plain" and not text_body:
            text_body = _decode_part(part)
        elif content_type == "text/html" and html_body is None:
            html_body = _decode_part(part)

    return text_body, html_body


def strip_quoted_reply(body: str) -> str:
    """The prospect's own words, with the quoted original trimmed off."""
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if any(pattern.match(line) for pattern in _QUOTE_BOUNDARY_PATTERNS):
            return "\n".join(lines[:index]).strip()
        # `>`-prefixed quoting only counts once some unquoted text precedes
        # it — a reply that opens with a quote (top-posting into the middle)
        # would otherwise be trimmed to nothing.
        if line.startswith(">") and index > 0:
            return "\n".join(lines[:index]).strip()
    return body.strip()


def _detect_auto_response(message: Message) -> str | None:
    for header_name, is_auto in _AUTO_RESPONSE_HEADERS:
        value = message.get(header_name)
        if value and is_auto(str(value)):
            return str(value).strip().lower()
    # A null Return-Path is how bounce notifications are addressed; treating
    # one as a prospect reply would mark a dead address as engaged.
    if (message.get("Return-Path") or "").strip() in {"<>", ""} and message.get("Return-Path") is not None:
        return "bounce"
    return None


def parse_raw_message(raw: bytes, *, delivered_to: str | None = None) -> ParsedInboundEmail:
    """Parses a full RFC 5322 message as fetched over IMAP.

    `delivered_to` is the mailbox address the poll came from. It is the
    trustworthy answer to "which of our addresses received this", and is
    preferred over the `To` header — a reply can reach the mailbox via Cc,
    Bcc, a distribution alias, or forwarding, in all of which cases `To`
    names someone else entirely and address-based tenant resolution would
    fail or, worse, match the wrong organization.
    """
    message = message_from_bytes(raw)

    from_name, from_email = parseaddr(message.get("From") or "")
    if not from_email:
        raise ValidationError("Inbound message has no parseable From address.")

    to_email = delivered_to
    if not to_email:
        recipients = getaddresses(
            [message.get("Delivered-To") or "", message.get("To") or "", message.get("Cc") or ""]
        )
        to_email = next((addr for _name, addr in recipients if addr), None)
    if not to_email:
        raise ValidationError("Inbound message has no parseable recipient address.")

    text_body, html_body = _extract_bodies(message)
    stripped = strip_quoted_reply(text_body)
    # An HTML-only reply still has to yield *something* for the classifier
    # and for `Message.body_text`, which is NOT NULL.
    if not stripped and html_body:
        stripped = strip_quoted_reply(re.sub(r"<[^>]+>", " ", html_body))
    if not stripped:
        stripped = text_body.strip() or "(empty message)"

    return ParsedInboundEmail(
        from_email=from_email.lower(),
        from_name=_decode(from_name) or None,
        to_email=to_email.lower(),
        subject=_decode(message.get("Subject")),
        body_text=stripped,
        body_html=html_body,
        external_message_id=_first_message_id(message.get("Message-ID")),
        in_reply_to=_first_message_id(message.get("In-Reply-To")),
        references=_split_message_ids(message.get("References")),
        auto_response_type=_detect_auto_response(message),
    )


_PARSERS = {
    "generic": _parse_generic,
    "postmark": _parse_postmark,
}


def parse_inbound_payload(provider: str, payload: dict) -> ParsedInboundEmail:
    parser = _PARSERS.get(provider)
    if parser is None:
        raise ValidationError(f"Unsupported inbound email provider: '{provider}'.")
    return parser(payload)
