"""Scripted provider for tests. `script` maps an email (or "*") to a
ProviderCheck, an exception instance, or a list of either (consumed per call)."""

from app.services.verification.types import ProviderCheck, VerificationStatus


class FakeProvider:
    def __init__(self, name: str, script: dict | None = None, *, credits_left: int | None = 1000) -> None:
        self.name = name
        self.script = dict(script or {})
        self.credits_left = credits_left
        self.calls: list[str] = []

    async def credits(self) -> int | None:
        return self.credits_left

    async def verify(self, email: str) -> ProviderCheck:
        self.calls.append(email)
        entry = self.script.get(email, self.script.get("*"))
        if isinstance(entry, list):
            entry = entry.pop(0) if len(entry) > 1 else entry[0]
        if entry is None:
            entry = ProviderCheck(VerificationStatus.UNKNOWN, "unknown", credits_used=1)
        if isinstance(entry, BaseException):
            raise entry
        return entry


def check(status: str, *, credits: int = 1, sub_status: str | None = None) -> ProviderCheck:
    return ProviderCheck(VerificationStatus(status), status, sub_status, {}, {"fake": status}, credits)
