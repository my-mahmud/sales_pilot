"""
Communication -> Inbound Reply Retrieval (IMAP polling).

Bridges `ImapClient` (protocol) to `InboundEmailService.ingest_parsed_reply`
(business logic). This module owns exactly one concern: deciding *which*
messages in a mailbox are new, and making that decision survive crashes,
overlapping runs and mailbox renumbering.

Poll position lives on the mailbox's own `Integration.config` JSONB —
`inbound_last_uid` plus the `inbound_uid_validity` it was recorded under.
No migration is needed for this, matching how every other per-mailbox
setting (host/port/encryption/daily limit) already lives there.

Three rules govern correctness here:

1. **Never replay an inbox.** The first poll of a newly-connected mailbox
   records the current high-water mark and ingests nothing. Without that, a
   mailbox with five years of history would import all of it as "replies"
   the moment inbound was switched on. Real replies are what arrive *after*
   you connect.
2. **Advance the cursor only past messages that were actually handled.**
   `inbound_last_uid` moves forward one message at a time, immediately after
   that message is ingested and committed, so a crash mid-batch re-reads at
   most one message rather than skipping the rest of the batch.
3. **Re-reading must be harmless.** Rule 2 guarantees at-least-once, never
   exactly-once, so ingestion is idempotent on `Message.external_message_id`
   (see `InboundEmailService.ingest_parsed_reply`), which carries a unique
   index. Duplicate delivery is therefore a no-op rather than a duplicate
   conversation.
"""

import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import InboundMailError, ValidationError
from app.models.remaining_domains import Integration
from app.repositories.integration_repository import IntegrationRepository
from app.security.crypto import decrypt_secret
from app.services.communication.imap_client import ImapClient
from app.services.communication.inbound_email_service import InboundEmailService
from app.services.communication.inbound_parser import parse_raw_message

logger = structlog.get_logger(__name__)

MAILBOX_INTEGRATION_TYPE = "smtp"

# Default IMAP ports by encryption, applied when a mailbox configures inbound
# without naming one explicitly.
_DEFAULT_PORTS = {"ssl": 993, "starttls": 143, "none": 143}


class InboundPollingService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.integrations = IntegrationRepository(db)
        self.inbound = InboundEmailService(db)

    # ─── Entry points ───────────────────────────────────────────────────────────

    async def list_pollable_mailbox_ids(self) -> list[uuid.UUID]:
        rows = await self.integrations.list_inbound_pollable(MAILBOX_INTEGRATION_TYPE)
        return [row.id for row in rows]

    async def poll_mailbox(self, mailbox_id: uuid.UUID) -> int:
        """Fetches and ingests everything new in one mailbox. Returns the
        number of messages ingested.

        Never raises for an operational failure (bad credentials, host down,
        TLS problem): the reason is recorded on the mailbox so the settings
        UI can show it, and the poll simply ends. One organization's expired
        app password must not stop every other tenant's mail being read on
        this tick."""
        mailbox = await self.integrations.get_by_id_unscoped(mailbox_id)
        if mailbox is None or not mailbox.is_active:
            return 0

        config = dict(mailbox.config or {})
        if not config.get("inbound_enabled"):
            return 0

        try:
            client = self._build_client(mailbox, config)
        except ValidationError as exc:
            await self._record_poll_error(mailbox, str(exc))
            return 0

        last_uid = int(config.get("inbound_last_uid") or 0)
        stored_validity = config.get("inbound_uid_validity")

        try:
            result = await client.fetch_since(last_uid)
        except InboundMailError as exc:
            logger.warning("inbound_poll_failed", mailbox_id=str(mailbox_id), error=str(exc))
            await self._record_poll_error(mailbox, str(exc))
            return 0

        # UIDVALIDITY changing means the server renumbered the mailbox, so
        # every stored UID now points at a different message (or nothing).
        # Continuing against the old cursor would either replay old mail or
        # skip new mail forever, so re-baseline exactly as if the mailbox
        # had just been connected.
        validity_changed = (
            stored_validity is not None
            and result.uid_validity is not None
            and int(stored_validity) != int(result.uid_validity)
        )
        if validity_changed:
            logger.info(
                "inbound_uid_validity_changed",
                mailbox_id=str(mailbox_id), stored=stored_validity, current=result.uid_validity,
            )
            await self._establish_baseline(mailbox, result.uid_validity, result.highest_uid or 0)
            return 0

        if last_uid == 0 and stored_validity is None:
            # First ever poll — adopt the current high-water mark instead of
            # importing the mailbox's entire history (rule 1 above).
            await self._establish_baseline(mailbox, result.uid_validity, result.highest_uid or 0)
            return 0

        delivered_to = self._mailbox_address(mailbox, config)
        ingested = 0
        failure: str | None = None
        for fetched in result.messages:
            try:
                parsed = parse_raw_message(fetched.raw, delivered_to=delivered_to)
            except ValidationError as exc:
                # An unparseable message must still advance the cursor, or
                # the poller would re-read it forever and never reach the
                # messages behind it.
                logger.warning(
                    "inbound_message_unparseable",
                    mailbox_id=str(mailbox_id), uid=fetched.uid, error=str(exc),
                )
                await self._advance_cursor(mailbox, fetched.uid, result.uid_validity)
                continue

            if self._is_own_send(parsed.from_email, delivered_to):
                # Mail from the mailbox to itself, and the copies some
                # providers place in the polled folder, are our own outbound
                # traffic — ingesting them would fabricate a reply from the
                # sender to themselves.
                await self._advance_cursor(mailbox, fetched.uid, result.uid_validity)
                continue

            try:
                await self.inbound.ingest_parsed_reply(parsed)
                ingested += 1
            except Exception as exc:  # noqa: BLE001 — one bad message must not stall the mailbox
                # The cursor still advances past this message below. That is a
                # deliberate trade-off: holding it back would make a single
                # unprocessable message block every reply behind it, forever.
                # The cost is that this one message is skipped, so the failure
                # is surfaced on the mailbox as well as logged rather than
                # being visible only in worker logs nobody is watching.
                logger.exception(
                    "inbound_message_ingest_failed", mailbox_id=str(mailbox_id), uid=fetched.uid
                )
                await self.db.rollback()
                failure = f"Could not process message uid={fetched.uid} from {parsed.from_email}: {exc}"

            await self._advance_cursor(mailbox, fetched.uid, result.uid_validity)

        if failure:
            await self._record_poll_error(mailbox, failure)
        else:
            await self._record_poll_success(mailbox)
        return ingested

    # ─── Cursor / status persistence ────────────────────────────────────────────

    async def _establish_baseline(
        self, mailbox: Integration, uid_validity: int | None, highest_uid: int
    ) -> None:
        config = dict(mailbox.config or {})
        config["inbound_last_uid"] = highest_uid
        config["inbound_uid_validity"] = uid_validity
        config["inbound_last_polled_at"] = datetime.now(timezone.utc).isoformat()
        config.pop("inbound_last_error", None)
        await self.integrations.update(mailbox, {"config": config}, updated_by=None)
        await self.db.commit()

    async def _advance_cursor(
        self, mailbox: Integration, uid: int, uid_validity: int | None
    ) -> None:
        # Re-read rather than trusting the in-memory row: ingestion above
        # commits its own transaction, which expires this instance's
        # attributes, and a stale `config` would silently roll the cursor
        # backwards.
        fresh = await self.integrations.get_by_id_unscoped(mailbox.id)
        if fresh is None:
            return
        config = dict(fresh.config or {})
        if uid > int(config.get("inbound_last_uid") or 0):
            config["inbound_last_uid"] = uid
        if uid_validity is not None:
            config["inbound_uid_validity"] = uid_validity
        await self.integrations.update(fresh, {"config": config}, updated_by=None)
        await self.db.commit()

    async def _record_poll_success(self, mailbox: Integration) -> None:
        fresh = await self.integrations.get_by_id_unscoped(mailbox.id)
        if fresh is None:
            return
        config = dict(fresh.config or {})
        config["inbound_last_polled_at"] = datetime.now(timezone.utc).isoformat()
        config.pop("inbound_last_error", None)
        await self.integrations.update(
            fresh, {"config": config, "last_synced_at": datetime.now(timezone.utc)}, updated_by=None
        )
        await self.db.commit()

    async def _record_poll_error(self, mailbox: Integration, error: str) -> None:
        fresh = await self.integrations.get_by_id_unscoped(mailbox.id)
        if fresh is None:
            return
        config = dict(fresh.config or {})
        config["inbound_last_polled_at"] = datetime.now(timezone.utc).isoformat()
        # Truncated: this is surfaced in the settings UI, and some servers
        # return very long diagnostic strings.
        config["inbound_last_error"] = error[:500]
        await self.integrations.update(fresh, {"config": config}, updated_by=None)
        await self.db.commit()

    # ─── Config helpers ─────────────────────────────────────────────────────────

    def _build_client(self, mailbox: Integration, config: dict) -> ImapClient:
        host = config.get("imap_host")
        if not host:
            raise ValidationError("Inbound polling is enabled but no IMAP host is configured for this mailbox.")

        encryption = config.get("imap_encryption") or "ssl"
        port = int(config.get("imap_port") or _DEFAULT_PORTS.get(encryption, 993))
        username = config.get("imap_username") or config.get("username")
        if not username:
            raise ValidationError("Inbound polling is enabled but no IMAP username is configured for this mailbox.")

        # A mailbox may hold a distinct IMAP secret (some providers issue one
        # app password per protocol); otherwise the SMTP credential is reused,
        # since for every common provider it is the same account password.
        secret = config.get("imap_password_encrypted") or mailbox.access_token_encrypted
        if not secret:
            raise ValidationError("Inbound polling is enabled but this mailbox has no stored password.")
        password = decrypt_secret(secret)

        return ImapClient(
            host=host, port=port, username=username, password=password,
            encryption_type=encryption, folder=config.get("imap_folder") or "INBOX",
        )

    @staticmethod
    def _mailbox_address(mailbox: Integration, config: dict) -> str | None:
        return mailbox.external_account_email or config.get("imap_username") or config.get("username")

    @staticmethod
    def _is_own_send(from_email: str, delivered_to: str | None) -> bool:
        return bool(delivered_to and from_email.lower() == delivered_to.lower())
