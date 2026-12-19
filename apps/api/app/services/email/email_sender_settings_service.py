"""
Per-organization outreach sender identity (Settings -> Email Sender / Sender
Mailbox Management).

Mirrors `app.services.ai.ai_settings_service.AISettingsService` exactly:
credentials live encrypted on org-level Integration rows
(integration_type="smtp", user_id NULL) and take precedence over the
platform-level `outreach_smtp_*` env fallback. Decrypted credentials never
leave the backend — every read path projects to booleans/non-secret fields.

**Multi-mailbox note**: an organization can now have MORE than one
`integration_type="smtp"` row (Sender Mailbox Management). No schema
migration was needed for this — every per-mailbox field the feature needs
already had a home on the existing `Integration` model: `name` (mailbox
nickname), `external_account_email` (the mailbox's own email address,
otherwise unused for SMTP), `is_active` (status), and `config` JSONB, which
now also carries `encryption_type`/`from_name`/`reply_to`/`is_default`
alongside the pre-existing `host`/`port`/`username`/`use_tls`/
`daily_send_limit` keys. The original single-mailbox methods
(`resolve_credentials`/`status`/`connect`/`disconnect`, all built on
`IntegrationRepository.get_org_level`'s "the one row" convention) are left
exactly as they were for backward compatibility; the multi-mailbox methods
below (`list_mailboxes`/`create_mailbox`/... ) are additive and operate on
`list_org_level_by_type` instead.
"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import NotFoundError, ValidationError
from app.models.enums import AuditActionEnum
from app.models.identity.models import User
from app.models.remaining_domains import Integration
from app.repositories.audit_log_repository import AuditLogRepository
from app.repositories.email_repository import EmailRepository
from app.repositories.integration_repository import IntegrationRepository
from app.schemas.email_sending import CreateSenderMailboxRequest, UpdateSenderMailboxRequest
from app.security.crypto import decrypt_secret, encrypt_secret
from app.services.communication.imap_client import test_imap_connection
from app.services.email.mailbox_ramp_up import effective_daily_limit, ramp_up_cap
from app.services.email.sender_client import test_smtp_connection

_INTEGRATION_TYPE = "smtp"
_DEFAULT_IMAP_PORTS = {"ssl": 993, "starttls": 143, "none": 143}



def _clean_keywords(keywords: list[str]) -> list[str]:
    """Trimmed, non-empty, de-duplicated, at most 100 characters each."""
    cleaned: list[str] = []
    for keyword in keywords:
        value = (keyword or "").strip()[:100]
        if value and value.lower() not in {k.lower() for k in cleaned}:
            cleaned.append(value)
    return cleaned

class EmailSenderSettingsService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.integrations = IntegrationRepository(db)
        self.emails = EmailRepository(db)
        self.audit_log = AuditLogRepository(db)

    # ─── Credential resolution (used by EmailSendingService — never exposed via API) ─

    async def resolve_credentials(
        self, organization_id: uuid.UUID, *, mailbox_id: uuid.UUID | None = None
    ) -> tuple[str, int, str | None, str | None, bool, str] | None:
        """Returns (host, port, username, password, use_tls, encryption_type).

        - `mailbox_id` given: resolve exactly that mailbox (a specific Email
          row's `sender_mailbox_id`, e.g. from a manually-composed or
          per-step-configured send).
        - `mailbox_id` omitted: resolve the org's default mailbox — the one
          with `config.is_default = True`, or (backward compatibility for
          orgs that connected a single mailbox before this feature existed
          and so never got an explicit `is_default` flag) the sole mailbox
          if exactly one exists, or the first-created one if several exist
          and somehow none is flagged default.
        - Nothing configured at all: platform env fallback, same as before.
        """
        row: Integration | None = None
        if mailbox_id is not None:
            row = await self.integrations.get_by_id(mailbox_id, organization_id)
            if row is not None and row.integration_type != _INTEGRATION_TYPE:
                row = None
        else:
            row = await self.resolve_default_mailbox(organization_id)

        if row is not None and row.is_active:
            config = row.config or {}
            password = decrypt_secret(row.access_token_encrypted) if row.access_token_encrypted else None
            if config.get("host") and password:
                use_tls = bool(config.get("use_tls", True))
                encryption_type = config.get("encryption_type") or ("starttls" if use_tls else "none")
                return (
                    config["host"], int(config.get("port", 587)), config.get("username"),
                    password, use_tls, encryption_type,
                )

        settings = get_settings()
        if settings.outreach_smtp_host and settings.outreach_smtp_password:
            return (
                settings.outreach_smtp_host, settings.outreach_smtp_port, settings.outreach_smtp_username,
                settings.outreach_smtp_password, settings.outreach_smtp_use_tls,
                "starttls" if settings.outreach_smtp_use_tls else "none",
            )
        return None

    async def resolve_default_mailbox(self, organization_id: uuid.UUID) -> Integration | None:
        """The org's default mailbox: the one flagged `config.is_default`,
        else (backward compatibility for orgs that connected a single mailbox
        before the flag existed) the first active one. Extracted so
        `resolve_credentials`, the send-time mailbox stamp, and Mailbox Daily
        Activity all agree on which mailbox "the default" means."""
        candidates = [
            r for r in await self.integrations.list_org_level_by_type(organization_id, _INTEGRATION_TYPE)
            if r.is_active
        ]
        return next((r for r in candidates if (r.config or {}).get("is_default")), None) or (
            candidates[0] if candidates else None
        )

    async def daily_send_limit(self, organization_id: uuid.UUID) -> int:
        """Org Integration override (`config.daily_send_limit`) first,
        platform default second — same override shape as credentials."""
        row = await self.integrations.get_org_level(organization_id, _INTEGRATION_TYPE)
        if row is not None and row.config and row.config.get("daily_send_limit"):
            return int(row.config["daily_send_limit"])
        return get_settings().outreach_daily_send_limit_default

    async def mailbox_daily_send_limit(self, organization_id: uuid.UUID, mailbox_id: uuid.UUID) -> int:
        """What one specific mailbox may send today: its own limit (or the
        platform default), lowered by its ramp-up cap while it is new."""
        row = await self.integrations.get_by_id(mailbox_id, organization_id)
        if row is not None:
            return effective_daily_limit(row)
        return get_settings().outreach_daily_send_limit_default

    # ─── Mailbox Daily Activity ────────────────────────────────────────────────

    async def daily_activity(self, organization_id: uuid.UUID) -> list[dict]:
        """Per-mailbox counters for the Mailbox Daily Activity view: what each
        connected mailbox sent today, what it still has queued, and how much
        of its daily allowance is left.

        Counts come from `EmailRepository.mailbox_activity_today`, which keys
        off the `sender_mailbox_id` every send stamps onto the Email row — so
        the numbers describe what actually went through each mailbox rather
        than what was configured to."""
        mailboxes = await self.list_mailboxes(organization_id)
        default_mailbox = await self.resolve_default_mailbox(organization_id)

        activity: list[dict] = []
        for mailbox in mailboxes:
            config = mailbox.config or {}
            limit = effective_daily_limit(mailbox)
            counts = await self.emails.mailbox_activity_today(organization_id, mailbox.id)
            activity.append(
                {
                    "mailbox_id": str(mailbox.id),
                    "name": mailbox.name,
                    "email_address": mailbox.external_account_email or config.get("username"),
                    "is_active": mailbox.is_active,
                    "is_default": bool(default_mailbox is not None and default_mailbox.id == mailbox.id),
                    "daily_limit": limit,
                    "remaining": max(limit - counts["sent_today"], 0),
                    **counts,
                    "ramp_up_daily_cap": ramp_up_cap(mailbox),
                    "health_status": config.get("health_status") or "healthy",
                    "health_score": config.get("health_score"),
                    "health_reason": config.get("health_reason"),
                    "health_checked_at": config.get("health_checked_at"),
                    "spam_replies_today": await self._spam_replies_today(mailbox.id),
                    "inbound_enabled": bool(config.get("inbound_enabled")),
                    "inbound_last_success_at": config.get("inbound_last_success_at"),
                    "inbound_last_error": config.get("inbound_last_error"),
                }
            )
        return activity

    async def _spam_replies_today(self, mailbox_id: uuid.UUID) -> int:
        from sqlalchemy import func, select

        from app.models.communication.models import Message

        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.db.scalar(
            select(func.count(Message.id)).where(
                Message.mailbox_id == mailbox_id, Message.folder == "spam",
                Message.kind.in_(("reply", "unsubscribe")), Message.received_at >= today_start,
            )
        ) or 0

    # ─── Settings read ──────────────────────────────────────────────────────────

    async def status(self, organization_id: uuid.UUID) -> dict:
        settings = get_settings()
        row = await self.integrations.get_org_level(organization_id, _INTEGRATION_TYPE)
        has_platform_fallback = bool(settings.outreach_smtp_host and settings.outreach_smtp_password)
        config = (row.config or {}) if row else {}
        is_connected = bool(row is not None and row.is_active and config.get("host") and row.access_token_encrypted)
        sent_today = await self.emails.count_sent_today(organization_id)
        return {
            "is_connected": is_connected,
            "integration_id": str(row.id) if row and is_connected else None,
            "host": config.get("host") if is_connected else None,
            "port": config.get("port") if is_connected else None,
            "username": config.get("username") if is_connected else None,
            "use_tls": config.get("use_tls") if is_connected else None,
            "has_platform_fallback": has_platform_fallback,
            "daily_send_limit": int(config.get("daily_send_limit") or settings.outreach_daily_send_limit_default),
            "sent_today": sent_today,
        }

    # ─── Settings write ─────────────────────────────────────────────────────────

    async def connect(
        self,
        *,
        organization_id: uuid.UUID,
        host: str,
        port: int,
        username: str | None,
        password: str,
        use_tls: bool,
        daily_send_limit: int | None,
        actor: User,
    ) -> None:
        if not host or not password:
            raise ValidationError(
                "Host and password are required.", errors={"host": ["Required."], "password": ["Required."]}
            )
        row = await self.integrations.get_org_level(organization_id, _INTEGRATION_TYPE)
        fields = {
            "access_token_encrypted": encrypt_secret(password),
            "config": {
                "host": host, "port": port, "username": username, "use_tls": use_tls,
                **({"daily_send_limit": daily_send_limit} if daily_send_limit else {}),
            },
            "is_active": True,
        }
        if row is None:
            await self.integrations.create(
                organization_id=organization_id, created_by=actor.id,
                integration_type=_INTEGRATION_TYPE, name="Outreach sending mailbox", **fields,
            )
        else:
            await self.integrations.update(row, fields, updated_by=actor.id)

        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="email_sender_settings",
            changes={"event": "sender_identity_connected", "host": host},
        )
        await self.db.commit()

    async def disconnect(self, *, organization_id: uuid.UUID, integration_id: uuid.UUID, actor: User) -> None:
        row = await self.integrations.get_org_level(organization_id, _INTEGRATION_TYPE)
        if row is None or row.id != integration_id:
            raise NotFoundError("Sender identity not found.")
        await self.integrations.delete(row)
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="email_sender_settings",
            changes={"event": "sender_identity_disconnected"},
        )
        await self.db.commit()

    # ─── Sender Mailbox Management (multi-mailbox) ─────────────────────────────

    async def list_mailboxes(self, organization_id: uuid.UUID) -> list[Integration]:
        return await self.integrations.list_org_level_by_type(organization_id, _INTEGRATION_TYPE)

    async def require_mailbox(self, organization_id: uuid.UUID, mailbox_id: uuid.UUID) -> Integration:
        row = await self.integrations.get_by_id(mailbox_id, organization_id)
        if row is None or row.integration_type != _INTEGRATION_TYPE:
            raise NotFoundError("Sender mailbox not found.")
        return row

    async def get_mailbox_identity(self, organization_id: uuid.UUID, mailbox_id: uuid.UUID) -> tuple[str, str | None, str | None]:
        """(from_email, from_name, reply_to) for a chosen mailbox — used by
        the manual email composer (Phase X Issue 08) to fill in sender
        identity fields once a mailbox is picked, without duplicating the
        `config` JSONB unpacking logic that already lives in
        `serialize_sender_mailbox`."""
        mailbox = await self.require_mailbox(organization_id, mailbox_id)
        config = mailbox.config or {}
        from_email = mailbox.external_account_email or config.get("username") or ""
        return from_email, config.get("from_name"), config.get("reply_to")

    async def create_mailbox(
        self, organization_id: uuid.UUID, *, payload: CreateSenderMailboxRequest, actor: User
    ) -> Integration:
        # "Before saving a mailbox: run a real SMTP connection test... if
        # connection fails, do NOT save." `test_smtp_connection` raises
        # `ValidationError` on any failure, which propagates straight out of
        # this method before anything touches the database.
        await test_smtp_connection(
            host=payload.host, port=payload.port, username=payload.username, password=payload.password,
            encryption_type=payload.encryption_type,
        )

        existing = await self.list_mailboxes(organization_id)
        is_default = payload.is_default or not existing  # the org's first mailbox is always the default

        config: dict[str, Any] = {
            "host": payload.host, "port": payload.port, "username": payload.username,
            "use_tls": payload.encryption_type != "none", "encryption_type": payload.encryption_type,
            "from_name": payload.from_name, "reply_to": payload.reply_to, "is_default": is_default,
        }
        if payload.daily_send_limit:
            config["daily_send_limit"] = payload.daily_send_limit
        if payload.ramp_up_enabled is not None:
            config["ramp_up_enabled"] = payload.ramp_up_enabled
        if payload.warmup_confirmed is not None:
            config["warmup_confirmed"] = payload.warmup_confirmed
        if payload.inbound_spam_enabled is not None:
            config["inbound_spam_enabled"] = payload.inbound_spam_enabled
        if payload.warmup_filter_keywords:
            config["warmup_filter_keywords"] = _clean_keywords(payload.warmup_filter_keywords)

        if payload.inbound_enabled:
            # Verified before saving, exactly like SMTP above: a mailbox
            # saved with inbound credentials that don't work looks connected
            # in the UI while silently receiving nothing, which is the worst
            # possible failure mode for this feature.
            config.update(
                await self._verified_imap_config(
                    imap_host=payload.imap_host, imap_port=payload.imap_port,
                    imap_encryption=payload.imap_encryption,
                    imap_username=payload.imap_username or payload.username,
                    imap_password=payload.imap_password or payload.password,
                    imap_folder=payload.imap_folder,
                    store_password=bool(payload.imap_password),
                )
            )

        if is_default:
            await self._clear_other_defaults(existing, actor=actor)

        mailbox = await self.integrations.create(
            organization_id=organization_id, created_by=actor.id, integration_type=_INTEGRATION_TYPE,
            name=payload.name, external_account_email=payload.email_address,
            access_token_encrypted=encrypt_secret(payload.password), config=config, is_active=True,
        )
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.CREATE, resource_type="sender_mailbox", resource_id=mailbox.id,
            changes={"event": "sender_mailbox_created", "name": payload.name, "host": payload.host},
        )
        await self.db.commit()
        return await self.require_mailbox(organization_id, mailbox.id)

    async def update_mailbox(
        self, mailbox: Integration, *, payload: UpdateSenderMailboxRequest, actor: User
    ) -> Integration:
        config = dict(mailbox.config or {})
        changes: dict[str, Any] = {}
        set_fields = payload.model_fields_set

        credential_fields = {"host", "port", "username", "password", "encryption_type"}
        if credential_fields & set_fields:
            # Re-verify before persisting any credential-affecting change —
            # same "do NOT save on failure" rule as creation.
            test_host = payload.host if payload.host is not None else config.get("host")
            test_port = payload.port if payload.port is not None else int(config.get("port", 587))
            test_username = payload.username if "username" in set_fields else config.get("username")
            test_password = (
                payload.password if payload.password is not None
                else (decrypt_secret(mailbox.access_token_encrypted) if mailbox.access_token_encrypted else None)
            )
            test_encryption = payload.encryption_type or config.get("encryption_type") or "starttls"
            if not test_password:
                raise ValidationError("A password is required to verify this mailbox.")
            await test_smtp_connection(
                host=test_host, port=test_port, username=test_username, password=test_password,
                encryption_type=test_encryption,
            )
            config.update(
                host=test_host, port=test_port, username=test_username,
                encryption_type=test_encryption, use_tls=test_encryption != "none",
            )
            if payload.password is not None:
                changes["access_token_encrypted"] = encrypt_secret(payload.password)

        if "name" in set_fields:
            changes["name"] = payload.name
        if "email_address" in set_fields:
            changes["external_account_email"] = payload.email_address
        if "from_name" in set_fields:
            config["from_name"] = payload.from_name
        if "reply_to" in set_fields:
            config["reply_to"] = payload.reply_to
        if "daily_send_limit" in set_fields:
            if payload.daily_send_limit:
                config["daily_send_limit"] = payload.daily_send_limit
            else:
                config.pop("daily_send_limit", None)
        if "ramp_up_enabled" in set_fields and payload.ramp_up_enabled is not None:
            if payload.ramp_up_enabled and config.get("ramp_up_enabled", True) is False:
                # Switching ramp-up back on restarts the climb from today,
                # not from the day the mailbox was first connected.
                config["ramp_up_started_at"] = datetime.now(timezone.utc).isoformat()
            config["ramp_up_enabled"] = payload.ramp_up_enabled
        if "warmup_confirmed" in set_fields and payload.warmup_confirmed is not None:
            config["warmup_confirmed"] = payload.warmup_confirmed
        if "is_active" in set_fields:
            changes["is_active"] = payload.is_active
        if "inbound_spam_enabled" in set_fields:
            if payload.inbound_spam_enabled is None:
                config.pop("inbound_spam_enabled", None)
            else:
                config["inbound_spam_enabled"] = payload.inbound_spam_enabled
        if "warmup_filter_keywords" in set_fields:
            config["warmup_filter_keywords"] = _clean_keywords(payload.warmup_filter_keywords or [])

        inbound_fields = {
            "inbound_enabled", "imap_host", "imap_port", "imap_encryption",
            "imap_username", "imap_password", "imap_folder",
        }
        if inbound_fields & set_fields:
            enabled = payload.inbound_enabled if "inbound_enabled" in set_fields else config.get("inbound_enabled")
            if enabled:
                stored_password = (
                    decrypt_secret(config["imap_password_encrypted"])
                    if config.get("imap_password_encrypted")
                    else (decrypt_secret(mailbox.access_token_encrypted) if mailbox.access_token_encrypted else None)
                )
                config.update(
                    await self._verified_imap_config(
                        imap_host=payload.imap_host if "imap_host" in set_fields else config.get("imap_host"),
                        imap_port=payload.imap_port if "imap_port" in set_fields else config.get("imap_port"),
                        imap_encryption=(
                            payload.imap_encryption if "imap_encryption" in set_fields
                            else config.get("imap_encryption")
                        ),
                        imap_username=(
                            payload.imap_username if "imap_username" in set_fields
                            else (config.get("imap_username") or config.get("username"))
                        ),
                        imap_password=payload.imap_password or stored_password,
                        imap_folder=payload.imap_folder if "imap_folder" in set_fields else config.get("imap_folder"),
                        store_password=bool(payload.imap_password),
                    )
                )
            else:
                # Switching inbound off leaves the connection settings in
                # place (so re-enabling doesn't mean retyping them) but stops
                # the poller picking this mailbox up.
                config["inbound_enabled"] = False

        changes["config"] = config
        mailbox = await self.integrations.update(mailbox, changes, updated_by=actor.id)
        await self.audit_log.record(
            organization_id=mailbox.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="sender_mailbox", resource_id=mailbox.id,
            changes={"event": "sender_mailbox_updated"},
        )
        await self.db.commit()
        return await self.require_mailbox(mailbox.organization_id, mailbox.id)

    async def set_default_mailbox(self, organization_id: uuid.UUID, mailbox_id: uuid.UUID, *, actor: User) -> Integration:
        mailbox = await self.require_mailbox(organization_id, mailbox_id)
        existing = await self.list_mailboxes(organization_id)
        await self._clear_other_defaults(existing, exclude_id=mailbox.id, actor=actor)
        config = dict(mailbox.config or {})
        config["is_default"] = True
        mailbox = await self.integrations.update(mailbox, {"config": config}, updated_by=actor.id)
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="sender_mailbox", resource_id=mailbox.id,
            changes={"event": "sender_mailbox_set_default"},
        )
        await self.db.commit()
        return await self.require_mailbox(organization_id, mailbox.id)

    async def delete_mailbox(self, organization_id: uuid.UUID, mailbox_id: uuid.UUID, *, actor: User) -> None:
        mailbox = await self.require_mailbox(organization_id, mailbox_id)
        await self.integrations.delete(mailbox)
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.DELETE, resource_type="sender_mailbox", resource_id=mailbox_id,
            changes={"event": "sender_mailbox_deleted", "name": mailbox.name},
        )
        await self.db.commit()

    async def _verified_imap_config(
        self, *, imap_host: str | None, imap_port: int | None, imap_encryption: str | None,
        imap_username: str | None, imap_password: str | None, imap_folder: str | None,
        store_password: bool,
    ) -> dict[str, Any]:
        """Probes the IMAP settings and returns the `config` fragment to
        merge. Raises `ValidationError` (which propagates out before anything
        is persisted) if the mailbox cannot actually be read."""
        if not imap_host:
            raise ValidationError(
                "An IMAP host is required to receive replies.", errors={"imap_host": ["Required."]}
            )
        if not imap_username:
            raise ValidationError(
                "An IMAP username is required to receive replies.", errors={"imap_username": ["Required."]}
            )
        if not imap_password:
            raise ValidationError(
                "An IMAP password is required to receive replies.", errors={"imap_password": ["Required."]}
            )

        encryption = imap_encryption or "ssl"
        port = int(imap_port or _DEFAULT_IMAP_PORTS.get(encryption, 993))
        folder = imap_folder or "INBOX"

        await test_imap_connection(
            host=imap_host, port=port, username=imap_username, password=imap_password,
            encryption_type=encryption, folder=folder,
        )

        fragment: dict[str, Any] = {
            "inbound_enabled": True,
            "imap_host": imap_host,
            "imap_port": port,
            "imap_encryption": encryption,
            "imap_username": imap_username,
            "imap_folder": folder,
        }
        if store_password:
            # Only stored when it differs from the SMTP credential — see
            # `InboundPollingService._build_client`, which falls back to the
            # SMTP password when this key is absent.
            fragment["imap_password_encrypted"] = encrypt_secret(imap_password)
        return fragment

    async def _clear_other_defaults(
        self, mailboxes: list[Integration], *, exclude_id: uuid.UUID | None = None, actor: User
    ) -> None:
        for other in mailboxes:
            if other.id == exclude_id or not (other.config or {}).get("is_default"):
                continue
            config = dict(other.config or {})
            config["is_default"] = False
            await self.integrations.update(other, {"config": config}, updated_by=actor.id)
