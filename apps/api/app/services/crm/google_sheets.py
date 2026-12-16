"""
Read a Google Sheet that is shared as "Anyone with the link can view".

The app never fetches the URL the user typed. It parses the spreadsheet id
(and optional tab `gid`) out of it and builds the CSV export URL itself, on
docs.google.com only — so a source can't be pointed at an internal address
(SSRF) by pasting some other link.

Supported links:
* https://docs.google.com/spreadsheets/d/<id>/edit#gid=<gid>   (normal share link)
* https://docs.google.com/spreadsheets/d/e/<pub-id>/pubhtml     ("Publish to web")
"""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import httpx

from app.exceptions.errors import AppError

MAX_SHEET_BYTES = 10 * 1024 * 1024  # 10 MB
FETCH_TIMEOUT_SECONDS = 30.0

_ID_RE = re.compile(r"^/spreadsheets/d/(e/)?([A-Za-z0-9_-]{20,})")
_GID_RE = re.compile(r"gid=(\d+)")


class SheetSourceError(AppError):
    status_code = 422
    error_code = "sheet_source_error"
    default_message = "The Google Sheet could not be read."


@dataclass(frozen=True)
class SheetRef:
    spreadsheet_id: str  # "e/<pub-id>" for published-to-web sheets
    gid: str | None

    @property
    def export_url(self) -> str:
        if self.spreadsheet_id.startswith("e/"):
            url = f"https://docs.google.com/spreadsheets/d/{self.spreadsheet_id}/pub?output=csv"
            return f"{url}&gid={self.gid}" if self.gid else url
        url = f"https://docs.google.com/spreadsheets/d/{self.spreadsheet_id}/export?format=csv"
        return f"{url}&gid={self.gid}" if self.gid else url


def parse_sheet_url(url: str) -> SheetRef:
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https") or parts.hostname != "docs.google.com":
        raise SheetSourceError(
            "Use a Google Sheets link (https://docs.google.com/spreadsheets/...).",
            errors={"sheet_url": ["Not a Google Sheets link."]},
        )
    match = _ID_RE.match(parts.path)
    if not match:
        raise SheetSourceError(
            "This link doesn't contain a spreadsheet id.",
            errors={"sheet_url": ["Copy the link from the sheet's Share button."]},
        )
    spreadsheet_id = f"e/{match.group(2)}" if match.group(1) else match.group(2)
    gid = (parse_qs(parts.query).get("gid") or [None])[0]
    if gid is None:
        gid_match = _GID_RE.search(parts.fragment or "")
        gid = gid_match.group(1) if gid_match else None
    return SheetRef(spreadsheet_id=spreadsheet_id, gid=gid)


async def fetch_sheet_csv(ref: SheetRef, *, transport: httpx.AsyncBaseTransport | None = None) -> bytes:
    """Download the sheet tab as CSV bytes. Raises SheetSourceError with a
    message the user can act on (not shared, not found, too big, timeout)."""
    try:
        async with httpx.AsyncClient(
            follow_redirects=True, timeout=FETCH_TIMEOUT_SECONDS, transport=transport
        ) as client:
            async with client.stream("GET", ref.export_url) as response:
                final_host = response.url.host or ""
                content_type = response.headers.get("content-type", "")
                if response.status_code == 404:
                    raise SheetSourceError("Sheet not found. Check the link.", meta={"code": "not_found"})
                if (
                    response.status_code in (401, 403)
                    or final_host.startswith("accounts.google.")
                    or "text/html" in content_type
                ):
                    raise SheetSourceError(
                        "The sheet isn't shared publicly. In Google Sheets, click Share and set "
                        "General access to 'Anyone with the link' (Viewer).",
                        meta={"code": "not_shared"},
                    )
                if response.status_code >= 400:
                    raise SheetSourceError(
                        f"Google returned HTTP {response.status_code}. Try again later.",
                        meta={"code": "http_error"},
                    )
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_SHEET_BYTES:
                        raise SheetSourceError(
                            "The sheet is larger than 10 MB. Split it into smaller tabs.",
                            meta={"code": "too_large"},
                        )
                    chunks.append(chunk)
                return b"".join(chunks)
    except httpx.TimeoutException as exc:
        raise SheetSourceError("Google Sheets took too long to respond.", meta={"code": "timeout"}) from exc
    except httpx.HTTPError as exc:
        raise SheetSourceError("Could not reach Google Sheets.", meta={"code": "network"}) from exc
