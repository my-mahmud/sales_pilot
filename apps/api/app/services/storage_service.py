"""File storage for the Organization/Company modules' logo uploads and the
Lead/Company modules' attachments.

Two backends, switched by `Settings.storage_backend`:

- "local" (default, matches local/docker-compose dev): writes to a
  Docker-volume-backed path on disk, served back via the /media StaticFiles
  mount in app/main.py.
- "s3": writes to an S3 bucket. Logos are written under `s3_public_prefix`
  and returned as a permanent public URL (the bucket policy grants public
  GetObject only for that prefix — see docs/aws-deployment.md) so
  `Organization.logo_url`/`Company.logo_url` can keep storing one permanent
  URL string, same as the local backend. Attachments are written to a
  private key and never get a persisted URL — `build_media_url()` computes a
  short-lived presigned GET URL fresh on every read instead (attachments can
  be business documents, unlike logos, so they default to private).

Credentials for "s3" always come from boto3's default credential chain (the
EC2 instance role in production) — never store AWS keys in Settings.

A given attachment/logo is always read back by the same backend that wrote
it (the deployment's `storage_backend` doesn't change mid-life-of-data), so
the two backends are free to use different key/URL conventions internally.
"""

import io
import time
import uuid
from functools import lru_cache
from pathlib import Path

from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

from app.core.config import Settings, get_settings
from app.exceptions.errors import ValidationError

_ALLOWED_FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
_ALLOWED_CONTENT_TYPES = {"image/png", "image/jpeg", "image/webp"}

# Lead attachments accept a broader set of everyday business-document types.
# Unlike the logo path, these aren't necessarily images, so there's no
# decode-and-verify step — validation is by declared content-type/extension.
_ATTACHMENT_EXTENSIONS_BY_CONTENT_TYPE = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.ms-excel": "xls",
    "text/csv": "csv",
    "application/zip": "zip",
    "application/x-zip-compressed": "zip",
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}


@lru_cache
def _s3_client():
    # Imported lazily so a "local" backend deployment never needs boto3
    # importable/configured at all.
    import boto3

    return boto3.client("s3", region_name=get_settings().s3_region)


def build_media_url(file_key: str) -> str:
    """The URL a client should fetch an attachment from, computed fresh on
    every read (never persisted) — see module docstring for why. Cheap to
    call from a sync serializer: presigned-URL generation is local HMAC
    signing, not a network call to AWS."""
    settings = get_settings()
    if settings.storage_backend == "s3":
        return _s3_client().generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.s3_bucket_name, "Key": file_key},
            ExpiresIn=settings.s3_presigned_url_expire_seconds,
        )
    return f"/media/{file_key}"


class StorageService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._use_s3 = self.settings.storage_backend == "s3"

    # ─── backend-dispatch helpers ──────────────────────────────────────────

    async def _write(self, key: str, content: bytes) -> None:
        if self._use_s3:
            _s3_client().put_object(Bucket=self.settings.s3_bucket_name, Key=key, Body=content)
            return
        path = Path(self.settings.upload_dir) / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def _delete(self, key: str) -> None:
        if self._use_s3:
            _s3_client().delete_object(Bucket=self.settings.s3_bucket_name, Key=key)
            return
        (Path(self.settings.upload_dir) / key).unlink(missing_ok=True)

    def _delete_keys_with_prefix(self, prefix: str) -> None:
        """Deletes every object/file under `prefix` — used to clear a prior
        logo before writing a replacement that may have a different
        extension (e.g. old logo.png -> new logo.webp)."""
        if self._use_s3:
            client = _s3_client()
            response = client.list_objects_v2(Bucket=self.settings.s3_bucket_name, Prefix=prefix)
            keys = [obj["Key"] for obj in response.get("Contents", [])]
            if keys:
                client.delete_objects(
                    Bucket=self.settings.s3_bucket_name,
                    Delete={"Objects": [{"Key": key} for key in keys]},
                )
            return
        directory = Path(self.settings.upload_dir) / prefix
        parent, name_prefix = directory.parent, directory.name
        if not parent.exists():
            return
        for existing in parent.glob(f"{name_prefix}.*"):
            existing.unlink(missing_ok=True)

    def _logo_url(self, key: str, version: int) -> str:
        if self._use_s3:
            public_key = f"{self.settings.s3_public_prefix}/{key}"
            region = self.settings.s3_region
            host = f"{self.settings.s3_bucket_name}.s3.{region}.amazonaws.com"
            return f"https://{host}/{public_key}?v={version}"
        return f"/media/{key}?v={version}"

    def _logo_storage_key(self, key: str) -> str:
        """The key actually written to — S3 logos live under the public
        prefix; local logos use the plain key (already served from under
        /media by app/main.py's StaticFiles mount)."""
        return f"{self.settings.s3_public_prefix}/{key}" if self._use_s3 else key

    # ─── organization / company logos ──────────────────────────────────────

    async def save_logo(self, organization_id: uuid.UUID, file: UploadFile) -> str:
        """Validates and persists an organization logo, replacing any existing
        one (including a stale file left over from a different extension).
        Returns the URL to store on `Organization.logo_url`."""
        content, extension = await self._validate_logo(file)

        key_prefix = f"organizations/{organization_id}/logo"
        self._delete_keys_with_prefix(self._logo_storage_key(key_prefix))
        key = f"{key_prefix}.{extension}"
        await self._write(self._logo_storage_key(key), content)

        # Cache-bust: a "replace" that keeps the same extension would
        # otherwise produce an identical URL, and browsers/CDNs would keep
        # showing the old cached image.
        return self._logo_url(key, version=int(time.time()))

    def delete_logo(self, organization_id: uuid.UUID) -> None:
        self._delete_keys_with_prefix(self._logo_storage_key(f"organizations/{organization_id}/logo"))

    async def save_company_logo(self, organization_id: uuid.UUID, company_id: uuid.UUID, file: UploadFile) -> str:
        """Validates and persists a company logo, replacing any existing one.
        Mirrors `save_logo` (organization logos) — same validation, same
        single-slot-per-entity replace semantics, different directory."""
        content, extension = await self._validate_logo(file)

        key_prefix = f"organizations/{organization_id}/companies/{company_id}/logo"
        self._delete_keys_with_prefix(self._logo_storage_key(key_prefix))
        key = f"{key_prefix}.{extension}"
        await self._write(self._logo_storage_key(key), content)

        return self._logo_url(key, version=int(time.time()))

    def delete_company_logo(self, organization_id: uuid.UUID, company_id: uuid.UUID) -> None:
        self._delete_keys_with_prefix(
            self._logo_storage_key(f"organizations/{organization_id}/companies/{company_id}/logo")
        )

    async def _validate_logo(self, file: UploadFile) -> tuple[bytes, str]:
        if file.content_type not in _ALLOWED_CONTENT_TYPES:
            raise ValidationError(
                "Unsupported file type. Upload a PNG, JPEG, or WEBP image.",
                errors={"file": ["Unsupported file type."]},
            )

        content = await file.read()
        max_bytes = self.settings.max_logo_size_mb * 1024 * 1024
        if len(content) > max_bytes:
            raise ValidationError(
                f"File too large. Maximum size is {self.settings.max_logo_size_mb}MB.",
                errors={"file": ["File too large."]},
            )

        try:
            image = Image.open(io.BytesIO(content))
            image.verify()
            # `verify()` leaves the Image unusable for further reads — reopen
            # to actually inspect the format now that we know it's decodable.
            image = Image.open(io.BytesIO(content))
            image_format = image.format
        except (UnidentifiedImageError, OSError) as exc:
            raise ValidationError(
                "The uploaded file is not a valid image.",
                errors={"file": ["Not a valid image."]},
            ) from exc

        extension = _ALLOWED_FORMATS.get(image_format or "")
        if extension is None:
            raise ValidationError(
                "Unsupported image format. Upload a PNG, JPEG, or WEBP image.",
                errors={"file": ["Unsupported image format."]},
            )
        return content, extension

    # ─── lead / company attachments ────────────────────────────────────────

    async def save_lead_attachment(
        self, organization_id: uuid.UUID, lead_id: uuid.UUID, file: UploadFile
    ) -> tuple[str, int]:
        """Validates and persists a lead attachment. Returns
        `(file_key, file_size)` — `file_key` is what's stored on
        `Attachment.file_key` and later passed back into `build_media_url()`
        / `delete_lead_attachment()`; multiple attachments per lead coexist
        (unlike the single-slot logo), each under its own generated filename
        so same-named uploads never collide."""
        content, extension = await self._validate_attachment(file)

        stored_name = f"{uuid.uuid4().hex}.{extension}"
        file_key = f"organizations/{organization_id}/leads/{lead_id}/{stored_name}"
        await self._write(file_key, content)
        return file_key, len(content)

    def delete_lead_attachment(self, organization_id: uuid.UUID, lead_id: uuid.UUID, file_key: str) -> None:
        self._delete(file_key)

    async def save_company_attachment(
        self, organization_id: uuid.UUID, company_id: uuid.UUID, file: UploadFile
    ) -> tuple[str, int]:
        """Validates and persists a company attachment. Mirrors `save_lead_attachment`."""
        content, extension = await self._validate_attachment(file)

        stored_name = f"{uuid.uuid4().hex}.{extension}"
        file_key = f"organizations/{organization_id}/companies/{company_id}/attachments/{stored_name}"
        await self._write(file_key, content)
        return file_key, len(content)

    def delete_company_attachment(self, organization_id: uuid.UUID, company_id: uuid.UUID, file_key: str) -> None:
        self._delete(file_key)

    async def _validate_attachment(self, file: UploadFile) -> tuple[bytes, str]:
        extension = _ATTACHMENT_EXTENSIONS_BY_CONTENT_TYPE.get(file.content_type or "")
        if extension is None:
            raise ValidationError(
                "Unsupported file type. Allowed: PDF, DOCX, XLSX, CSV, images, ZIP.",
                errors={"file": ["Unsupported file type."]},
            )

        content = await file.read()
        max_bytes = self.settings.max_attachment_size_mb * 1024 * 1024
        if len(content) > max_bytes:
            raise ValidationError(
                f"File too large. Maximum size is {self.settings.max_attachment_size_mb}MB.",
                errors={"file": ["File too large."]},
            )
        return content, extension
