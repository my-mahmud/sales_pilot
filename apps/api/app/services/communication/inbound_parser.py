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
class BounceInfo:
    """What a delivery-failure notification says about the message it
    returned. Every field is optional because non-standard bounces (plain
    text from an old MTA) carry only some of them."""

    # "hard" — the address does not exist or is disabled: suppress it.
    # "soft" — temporary (mailbox full, delayed, server busy): keep it.
    # "block" — the receiving server refused *us* (policy, reputation,
    #   spam filter), which says nothing about the address itself.
    bounce_type: str
    status_code: str | None = None
    recipient: str | None = None
    original_message_id: str | None = None
    diagnostic: str | None = None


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
    # Set when the message is a vacation / out-of-office responder rather
    # than the prospect themselves — see `_detect_auto_response`.
    auto_response_type: str | None = None
    # Set when the message is a delivery-failure notification (DSN) — see
    # `_detect_bounce`. A bounce is never an auto-reply and vice versa.
    bounce: BounceInfo | None = None
    # Machine-generated mail that is neither a bounce nor an auto-reply:
    # newsletters, notifications, `noreply@` senders. Never a prospect
    # speaking, so it must never create a lead or a conversation.
    is_automated: bool = False
    # Raw text searched for a warmup tool's tag (subject + full body,
    # quotes included, because tools put the tag anywhere).
    raw_search_text: str = ""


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

# Headers that identify a vacation / out-of-office responder. RFC 3834
# (`Auto-Submitted: auto-replied`) is the standard; the `X-Auto*` family is
# what Exchange and older systems actually send.
_AUTO_RESPONSE_HEADERS = (
    ("auto-submitted", lambda v: v.lower().startswith("auto-replied")),
    ("x-autoreply", lambda v: True),
    ("x-autorespond", lambda v: True),
    ("x-autoreply-from", lambda v: True),
    ("precedence", lambda v: v.lower() == "auto_reply"),
)

# Subjects of out-of-office replies from clients that send no header at all.
_AUTO_REPLY_SUBJECT_RE = re.compile(
    r"^\s*(automatic reply|auto[- ]?reply|autoreply|auto[- ]?response|out of (the )?office|"
    r"ooo\b|away from (the )?office|on vacation|on leave|on holiday|abwesenheit|"
    r"r[ée]ponse automatique|respuesta autom[aá]tica|risposta automatica)",
    re.IGNORECASE,
)

# Senders that are machines, by local part.
_AUTOMATED_LOCAL_PARTS = {
    "noreply", "no-reply", "no_reply", "donotreply", "do-not-reply", "do_not_reply",
    "notifications", "notification", "notify", "alerts", "alert", "newsletter", "news",
    "mailer-daemon", "postmaster", "bounce", "bounces",
}
_BOUNCE_LOCAL_PARTS = {"mailer-daemon", "postmaster"}

# Subjects of bounces from servers that don't send a proper DSN.
_BOUNCE_SUBJECT_RE = re.compile(
    r"(undeliver|undelivered|delivery status notification|delivery (has )?failed|"
    r"failure notice|mail delivery (failed|failure|subsystem)|returned mail|"
    r"could not be delivered|delivery failure|non[- ]?delivery)",
    re.IGNORECASE,
)

# An enhanced status code (RFC 3463), e.g. 5.1.1.
_STATUS_CODE_RE = re.compile(r"\b([245])\.(\d{1,3})\.(\d{1,3})\b")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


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


_UNSUBSCRIBE_REPLY_RE = re.compile(
    r"\b(unsubscribe|remove me|take me off|stop (emailing|e-mailing|contacting|sending)|"
    r"do not (email|contact)|don'?t (email|contact) me|opt[- ]?out|not interested,? (please )?remove)\b",
    re.IGNORECASE,
)


def looks_like_unsubscribe(body: str) -> bool:
    """A short reply whose main point is "stop emailing me". Only short
    replies count: a long message that mentions "unsubscribe" in passing
    ("I'll unsubscribe from the other tool and switch to you") is a real
    reply and goes to the AI classifier instead."""
    text = (body or "").strip()
    if not text or len(text) > 300:
        return False
    return bool(_UNSUBSCRIBE_REPLY_RE.search(text))


def _detect_auto_response(message: Message, subject: str | None) -> str | None:
    """'out_of_office' when the message is a vacation responder, else None.

    A null `Return-Path` is deliberately NOT used as a signal here: RFC 3834
    tells auto-responders to send from the null path too, so it can't tell
    an out-of-office from a bounce. Bounces are detected by `_detect_bounce`
    from their DSN structure instead."""
    for header_name, is_auto in _AUTO_RESPONSE_HEADERS:
        value = message.get(header_name)
        if value and is_auto(str(value)):
            return "out_of_office"
    if subject and _AUTO_REPLY_SUBJECT_RE.match(subject):
        return "out_of_office"
    return None


def _local_part(address: str) -> str:
    return address.split("@", 1)[0].lower() if "@" in address else address.lower()


def _detect_automated(message: Message, from_email: str) -> bool:
    """Newsletters, notifications and `noreply@` senders."""
    if message.get("List-Unsubscribe") or message.get("List-Id"):
        return True
    precedence = str(message.get("Precedence") or "").strip().lower()
    if precedence in {"bulk", "junk", "list"}:
        return True
    auto_submitted = str(message.get("Auto-Submitted") or "").strip().lower()
    if auto_submitted.startswith("auto-generated") or auto_submitted.startswith("auto-notified"):
        return True
    return _local_part(from_email) in _AUTOMATED_LOCAL_PARTS


def classify_status_code(status_code: str | None, *, action: str | None = None, text: str = "") -> str:
    """Maps an RFC 3463 enhanced status code to hard / soft / block.

    - 5.1.x (bad address / mailbox), 5.2.1 (disabled) → hard
    - 5.7.x (policy, authentication, spam/reputation) → block
    - 5.2.2 (mailbox full), 5.3.x / 5.4.x (system, routing), 4.x.x → soft
    - `Action: delayed` is never final → soft
    Without a code, wording decides; unknown wording is soft, because
    suppressing a live address on a guess is worse than retrying once."""
    if action and action.strip().lower() in {"delayed", "relayed", "expanded", "delivered"}:
        return "soft"
    if status_code:
        klass, subject, detail = status_code.split(".")
        if klass == "4":
            return "soft"
        if klass == "5":
            if subject == "1":
                return "hard"
            if subject == "2" and detail == "1":
                return "hard"
            if subject == "7":
                return "block"
            return "soft"
    lowered = text.lower()
    if any(p in lowered for p in (
        "does not exist", "doesn't exist", "no such user", "user unknown", "unknown user",
        "address not found", "account has been disabled", "account is disabled",
        "mailbox unavailable", "recipient address rejected", "invalid recipient",
        "no mailbox here", "address couldn't be found", "address could not be found",
    )):
        return "hard"
    if any(p in lowered for p in ("spam", "blocked", "blacklist", "blocklist", "policy", "reputation")):
        return "block"
    return "soft"


def _header_block_value(block: Message, name: str) -> str | None:
    value = block.get(name)
    return str(value).strip() if value else None


def _address_from_dsn_field(value: str | None) -> str | None:
    """`Final-Recipient: rfc822; jane@acme.com` → `jane@acme.com`."""
    if not value:
        return None
    _, _, address = value.partition(";")
    address = (address or value).strip().strip("<>").lower()
    return address or None


def _message_id_from_attached(part: Message) -> str | None:
    """The Message-ID of the returned original, from an attached
    `message/rfc822` or `text/rfc822-headers` part."""
    content_type = part.get_content_type()
    if content_type == "message/rfc822":
        payload = part.get_payload()
        inner = payload[0] if isinstance(payload, list) and payload else None
        if isinstance(inner, Message):
            return _first_message_id(inner.get("Message-ID"))
    if content_type == "text/rfc822-headers":
        headers = message_from_bytes(part.get_payload(decode=True) or b"")
        return _first_message_id(headers.get("Message-ID"))
    return None


def _detect_bounce(message: Message, from_email: str, subject: str | None, text_body: str) -> BounceInfo | None:
    """A delivery-failure notification, parsed.

    Standard DSNs (RFC 3464: `multipart/report; report-type=delivery-status`,
    which Gmail, Microsoft and every modern MTA send) carry machine-readable
    `Final-Recipient`, `Action` and `Status` fields plus the returned
    original's headers. Older servers send plain text from `mailer-daemon@`;
    for those the same facts are pulled out of the wording as best they can."""
    is_report = (
        message.get_content_type() == "multipart/report"
        and (message.get_param("report-type") or "").lower() == "delivery-status"
    )
    from_bounce_sender = _local_part(from_email) in _BOUNCE_LOCAL_PARTS
    if not is_report and not (from_bounce_sender and subject and _BOUNCE_SUBJECT_RE.search(subject)):
        return None

    status_code: str | None = None
    recipient: str | None = None
    action: str | None = None
    diagnostic: str | None = None
    original_message_id: str | None = None

    if message.is_multipart():
        for part in message.walk():
            content_type = part.get_content_type()
            if content_type == "message/delivery-status":
                # The stdlib parses each per-recipient block of a DSN as its
                # own header-only Message in the payload list.
                blocks = part.get_payload()
                if not isinstance(blocks, list):
                    blocks = [blocks]
                for block in blocks:
                    if not isinstance(block, Message):
                        continue
                    recipient = recipient or _address_from_dsn_field(
                        _header_block_value(block, "Final-Recipient")
                        or _header_block_value(block, "Original-Recipient")
                    )
                    action = action or _header_block_value(block, "Action")
                    raw_status = _header_block_value(block, "Status")
                    if raw_status and not status_code:
                        found = _STATUS_CODE_RE.search(raw_status)
                        status_code = ".".join(found.groups()) if found else None
                    diagnostic = diagnostic or _header_block_value(block, "Diagnostic-Code")
            elif content_type in {"message/rfc822", "text/rfc822-headers"} and not original_message_id:
                original_message_id = _message_id_from_attached(part)

    if action and action.strip().lower() in {"delivered", "relayed", "expanded"}:
        # A positive delivery receipt in DSN form — not a failure at all.
        return None

    if not status_code:
        found = _STATUS_CODE_RE.search(f"{diagnostic or ''}\n{text_body}")
        status_code = ".".join(found.groups()) if found else None
    if not recipient:
        # Gmail: "Your message wasn't delivered to jane@acme.com because…".
        # Use the first address in the body that isn't a bounce sender.
        for candidate in _EMAIL_RE.findall(text_body):
            if _local_part(candidate) not in _BOUNCE_LOCAL_PARTS:
                recipient = candidate.lower()
                break
    if not original_message_id:
        # Plain-text bounces often paste the original's headers inline.
        inline = re.search(r"^Message-ID:\s*(<[^>]+>)", text_body, re.IGNORECASE | re.MULTILINE)
        original_message_id = inline.group(1) if inline else None

    bounce_type = classify_status_code(
        status_code, action=action, text=f"{diagnostic or ''}\n{text_body}"
    )
    return BounceInfo(
        bounce_type=bounce_type,
        status_code=status_code,
        recipient=recipient,
        original_message_id=original_message_id,
        diagnostic=(diagnostic or None) and diagnostic[:500],
    )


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
    subject = _decode(message.get("Subject"))
    bounce = _detect_bounce(message, from_email, subject, text_body)
    auto_response_type = None if bounce else _detect_auto_response(message, subject)
    is_automated = bool(bounce) or (not auto_response_type and _detect_automated(message, from_email))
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
        subject=subject,
        # A bounce's body IS the useful part (the reason), and its "quoted"
        # section is the returned original — keep the whole text.
        body_text=(text_body.strip() or stripped) if bounce else stripped,
        body_html=html_body,
        external_message_id=_first_message_id(message.get("Message-ID")),
        in_reply_to=_first_message_id(message.get("In-Reply-To")),
        references=_split_message_ids(message.get("References")),
        auto_response_type=auto_response_type,
        bounce=bounce,
        is_automated=is_automated,
        raw_search_text=f"{subject or ''}\n{text_body}\n{html_body or ''}",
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
