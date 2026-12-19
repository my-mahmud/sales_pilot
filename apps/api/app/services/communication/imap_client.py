"""
Inbound mail retrieval over IMAP.

This is the counterpart to `app.services.email.sender_client` and has the
same shape and the same rule: it is the ONLY module that speaks IMAP, so
`InboundPollingService` never touches protocol details. Built on the stdlib
`imaplib`, matching `sender_client`'s use of stdlib `smtplib` rather than
introducing a second mail library — and, like it, `imaplib` is synchronous,
so every network call runs in a worker thread via `asyncio.to_thread`.

**Why polling rather than a provider webhook.** Outgoing mail goes out over
plain SMTP from the organization's own mailbox (Gmail, Outlook, or any
custom host), so a reply is delivered straight back into that same mailbox.
There is no ESP in the path to call a webhook, which is precisely why the
pre-existing `/webhooks/email/inbound/{provider}` route never fired: nothing
was ever configured to call it. Reading the mailbox we already hold
credentials for is the only mechanism that observes those replies without
demanding new DNS/MX records and without diverting replies away from the
inbox the operator actually reads. The webhook path is still supported for
deployments that do put an ESP in front.

**Incremental reads.** Fetching is keyed on IMAP UIDs, which are defined to
increase monotonically within a mailbox, so a poll only ever asks for
`UID <last_seen+1>:*`. Messages are never marked \\Seen and never moved or
deleted — the operator's own inbox must look untouched, and read state is
theirs, not ours. `UIDVALIDITY` is returned alongside so the caller can
detect the one case where stored UIDs become meaningless (the server
renumbered the mailbox) and restart from scratch rather than silently
skipping every future reply.
"""

import imaplib
import re
import socket
import ssl
from asyncio import to_thread
from dataclasses import dataclass

import structlog

from app.exceptions.errors import InboundMailError

logger = structlog.get_logger(__name__)

# A single poll never pulls more than this many messages. A mailbox being
# connected for the first time (or after a UIDVALIDITY reset) can hold years
# of history; without a ceiling that first poll would try to parse and
# classify all of it in one task. The remainder is picked up by the next
# poll a minute later, because `last_uid` advances as we go.
_MAX_MESSAGES_PER_POLL = 50

# IMAP servers are entitled to reject an over-long command line. Requesting
# UIDs in chunks keeps the FETCH command well inside the RFC 3501 limit.
_FETCH_CHUNK = 25


@dataclass(frozen=True)
class FetchedMessage:
    uid: int
    raw: bytes


@dataclass(frozen=True)
class FetchResult:
    messages: list[FetchedMessage]
    uid_validity: int | None
    highest_uid: int | None


def _connect(host: str, port: int, encryption_type: str, timeout: int = 30) -> imaplib.IMAP4:
    """`encryption_type` mirrors the SMTP side's vocabulary exactly: "ssl"
    connects with implicit TLS (typically port 993), "starttls" connects
    plain then upgrades (typically 143), "none" stays plain."""
    if encryption_type == "ssl":
        return imaplib.IMAP4_SSL(host, port, timeout=timeout, ssl_context=ssl.create_default_context())
    connection = imaplib.IMAP4(host, port, timeout=timeout)
    if encryption_type == "starttls":
        connection.starttls(ssl_context=ssl.create_default_context())
    return connection


def quote_folder(folder: str) -> str:
    """IMAP mailbox names with spaces or brackets (`[Gmail]/Spam`, `Junk
    E-mail`) must be sent as quoted strings; `INBOX` and other plain atoms
    are sent as-is so existing behaviour is unchanged."""
    if folder.startswith('"') and folder.endswith('"'):
        return folder
    if re.fullmatch(r"[A-Za-z0-9._/-]+", folder):
        return folder
    escaped = folder.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


# `(\HasNoChildren \Junk) "/" "[Gmail]/Spam"` — flags, delimiter, name.
_LIST_LINE_RE = re.compile(rb'^\((?P<flags>[^)]*)\)\s+(?:"(?:[^"\\]|\\.)*"|NIL)\s+(?P<name>.+)$')

# Fallback names when a server doesn't advertise RFC 6154 special-use flags.
_JUNK_FALLBACK_NAMES = ("[Gmail]/Spam", "Junk", "Spam", "Junk E-mail", "Junk Email", "INBOX.Spam", "INBOX.Junk")


def parse_list_response(lines) -> list[tuple[set[str], str]]:
    """(flags, name) for every line of an IMAP LIST response."""
    folders: list[tuple[set[str], str]] = []
    for line in lines or []:
        if isinstance(line, tuple):
            line = b" ".join(part for part in line if isinstance(part, (bytes, bytearray)))
        if not isinstance(line, (bytes, bytearray)):
            continue
        match = _LIST_LINE_RE.match(bytes(line).strip())
        if not match:
            continue
        flags = {flag.lower() for flag in match.group("flags").decode("utf-8", "replace").split()}
        name = match.group("name").decode("utf-8", "replace").strip()
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        folders.append((flags, name))
    return folders


def pick_junk_folder(folders: list[tuple[set[str], str]]) -> str | None:
    for flags, name in folders:
        if "\\junk" in flags:
            return name
    names = {name.lower(): name for _flags, name in folders}
    for candidate in _JUNK_FALLBACK_NAMES:
        if candidate.lower() in names:
            return names[candidate.lower()]
    return None


def _require_ok(status: str, data, operation: str) -> None:
    if status != "OK":
        raise InboundMailError(f"IMAP {operation} failed: {status} {data!r}")


class ImapClient:
    def __init__(
        self, *, host: str, port: int, username: str, password: str, encryption_type: str,
        folder: str = "INBOX",
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.encryption_type = encryption_type
        self.folder = folder

    # ─── Sync internals (always called through `to_thread`) ─────────────────────

    def _fetch_sync(self, since_uid: int) -> FetchResult:
        connection = _connect(self.host, self.port, self.encryption_type)
        try:
            connection.login(self.username, self.password)

            # readonly=True is deliberate and load-bearing: SELECT in
            # read-write mode lets the server clear \Recent flags, and any
            # later FETCH of a body would set \Seen. This mailbox belongs to
            # a human who reads it; polling it must not mark their mail as
            # read.
            status, data = connection.select(quote_folder(self.folder), readonly=True)
            _require_ok(status, data, f"SELECT {self.folder}")

            uid_validity = self._read_uid_validity(connection)

            # `UID SEARCH UID n:*` is the standard incremental idiom. Note
            # that when the mailbox's highest UID is below `n`, servers
            # return that highest message rather than nothing (the range is
            # interpreted with the endpoints swapped), so the caller-side
            # `uid > since_uid` filter below is required, not defensive.
            status, data = connection.uid("SEARCH", None, f"UID {since_uid + 1}:*")
            _require_ok(status, data, "SEARCH")

            uids = sorted(int(raw_uid) for raw_uid in (data[0] or b"").split())
            uids = [uid for uid in uids if uid > since_uid][:_MAX_MESSAGES_PER_POLL]
            if not uids:
                return FetchResult(messages=[], uid_validity=uid_validity, highest_uid=None)

            messages: list[FetchedMessage] = []
            for offset in range(0, len(uids), _FETCH_CHUNK):
                chunk = uids[offset : offset + _FETCH_CHUNK]
                # BODY.PEEK[] rather than RFC822/BODY[] — same reason as
                # readonly above: PEEK is the form that does not set \Seen.
                status, fetched = connection.uid("FETCH", ",".join(str(u) for u in chunk), "(BODY.PEEK[])")
                _require_ok(status, fetched, "FETCH")
                messages.extend(self._parse_fetch_response(fetched, chunk))

            return FetchResult(
                messages=messages,
                uid_validity=uid_validity,
                highest_uid=max(uids),
            )
        finally:
            self._close_quietly(connection)

    @staticmethod
    def _read_uid_validity(connection: imaplib.IMAP4) -> int | None:
        status, data = connection.response("UIDVALIDITY")
        if status != "OK" or not data or not data[0]:
            return None
        try:
            return int(data[0])
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _parse_fetch_response(fetched, requested_uids: list[int]) -> list[FetchedMessage]:
        """`imaplib` hands back a flat, awkwardly-shaped list: tuples of
        (envelope-line, raw-body) interleaved with bare closing-paren
        strings. The envelope line carries the UID, which must be read from
        there rather than assumed positional — servers may return the
        requested messages in any order, and may legitimately omit one that
        was expunged between SEARCH and FETCH."""
        results: list[FetchedMessage] = []
        for index, part in enumerate(fetched or []):
            if not isinstance(part, tuple) or len(part) < 2 or not part[1]:
                continue
            envelope = part[0] if isinstance(part[0], (bytes, bytearray)) else b""
            uid = ImapClient._extract_uid(envelope)
            if uid is None:
                # No UID in the envelope (rare, non-conforming server) —
                # fall back to positional correlation so the message is not
                # silently dropped.
                position = len(results)
                uid = requested_uids[position] if position < len(requested_uids) else None
            if uid is None:
                logger.warning("imap_fetch_part_without_uid", index=index)
                continue
            results.append(FetchedMessage(uid=uid, raw=bytes(part[1])))
        return results

    @staticmethod
    def _extract_uid(envelope: bytes) -> int | None:
        marker = envelope.upper().find(b"UID ")
        if marker == -1:
            return None
        digits = bytearray()
        for byte in envelope[marker + 4 :]:
            char = bytes([byte])
            if char.isdigit():
                digits += char
            elif digits:
                break
            else:
                break
        try:
            return int(digits) if digits else None
        except ValueError:
            return None

    @staticmethod
    def _close_quietly(connection: imaplib.IMAP4) -> None:
        """A failure while hanging up must never mask the real outcome of the
        poll — the messages were either fetched or they weren't, and that is
        what the caller needs to act on."""
        try:
            connection.logout()
        except Exception:  # noqa: BLE001 — best-effort teardown
            pass

    def _find_junk_folder_sync(self) -> str | None:
        connection = _connect(self.host, self.port, self.encryption_type, timeout=15)
        try:
            connection.login(self.username, self.password)
            status, data = connection.list()
            _require_ok(status, data, "LIST")
            return pick_junk_folder(parse_list_response(data))
        finally:
            self._close_quietly(connection)

    def _test_sync(self) -> None:
        connection = _connect(self.host, self.port, self.encryption_type, timeout=15)
        try:
            connection.login(self.username, self.password)
            status, data = connection.select(quote_folder(self.folder), readonly=True)
            _require_ok(status, data, f"SELECT {self.folder}")
        finally:
            self._close_quietly(connection)

    # ─── Async surface ──────────────────────────────────────────────────────────

    async def fetch_since(self, since_uid: int) -> FetchResult:
        """Every message with a UID above `since_uid`, oldest first. Raises
        `InboundMailError` — and only `InboundMailError` — on any protocol,
        auth, TLS or network failure, so the polling service has a single
        exception type to decide retry/backoff on."""
        try:
            return await to_thread(self._fetch_sync, since_uid)
        except InboundMailError:
            raise
        except imaplib.IMAP4.error as exc:
            raise InboundMailError(f"IMAP error: {exc}") from exc
        except ssl.SSLError as exc:
            raise InboundMailError(f"IMAP SSL error: {exc}") from exc
        except socket.gaierror as exc:
            raise InboundMailError(f"Could not resolve IMAP host '{self.host}': {exc}") from exc
        except (socket.timeout, TimeoutError) as exc:
            raise InboundMailError(f"IMAP connection timed out: {exc}") from exc
        except OSError as exc:
            raise InboundMailError(f"IMAP connection failed: {exc}") from exc


    async def find_junk_folder(self) -> str | None:
        """The mailbox's Spam/Junk folder name, from the RFC 6154 `\\Junk`
        flag (Gmail: `[Gmail]/Spam`, localised per account language), or a
        well-known fallback name. None when the server has neither."""
        try:
            return await to_thread(self._find_junk_folder_sync)
        except InboundMailError:
            raise
        except (imaplib.IMAP4.error, ssl.SSLError, OSError) as exc:
            raise InboundMailError(f"IMAP LIST failed: {exc}") from exc


async def test_imap_connection(
    *, host: str, port: int, username: str, password: str, encryption_type: str, folder: str = "INBOX"
) -> None:
    """Connect-login-select probe used before an IMAP config is saved, mirroring
    `sender_client.test_smtp_connection`. Raises `ValidationError` with a
    specific reason on failure; returns normally on success. Never persists
    anything and never reads a message."""
    from app.exceptions.errors import ValidationError

    client = ImapClient(
        host=host, port=port, username=username, password=password,
        encryption_type=encryption_type, folder=folder,
    )
    try:
        await to_thread(client._test_sync)
    except imaplib.IMAP4.error as exc:
        raise ValidationError(f"IMAP login or folder selection failed: {exc}") from exc
    except InboundMailError as exc:
        raise ValidationError(str(exc)) from exc
    except ssl.SSLError as exc:
        raise ValidationError(f"SSL error: {exc}") from exc
    except socket.gaierror as exc:
        raise ValidationError(f"Invalid IMAP host — could not resolve '{host}': {exc}") from exc
    except (socket.timeout, TimeoutError) as exc:
        raise ValidationError(f"Connection timed out: {exc}") from exc
    except ConnectionRefusedError as exc:
        raise ValidationError(f"Connection refused by host — check the host and port: {exc}") from exc
    except OSError as exc:
        raise ValidationError(f"Connection failed: {exc}") from exc
