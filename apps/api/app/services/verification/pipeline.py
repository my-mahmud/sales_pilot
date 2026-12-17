"""Pure pipeline rules (phase-02 sections 6.3 and 6.4): when a chain stops and
how step results combine into one verdict. No I/O, fully unit-tested."""

from dataclasses import dataclass

from app.services.verification.types import (
    OUTCOME_FOR_STATUS,
    StepOutcome,
    StopRule,
    VerificationStatus,
)

# Most severe first. unknown / error / skipped give no opinion.
_SEVERITY: dict[str, int] = {
    VerificationStatus.INVALID: 4,
    VerificationStatus.RISKY: 3,
    VerificationStatus.CATCH_ALL: 2,
    VerificationStatus.VALID: 1,
}
_OPINIONS = {StepOutcome.PASS, StepOutcome.FAIL, StepOutcome.WARN}


def outcome_for(status: VerificationStatus | str) -> StepOutcome:
    return OUTCOME_FOR_STATUS[VerificationStatus(status)]


def should_stop(rule: StopRule | str, outcome: StepOutcome | str) -> bool:
    """After a step with `outcome`, do the remaining steps run?"""
    rule, outcome = StopRule(rule), StepOutcome(outcome)
    if rule is StopRule.RUN_ALL:
        return False
    if rule is StopRule.STOP_ON_DEFINITIVE:
        return outcome in (StepOutcome.PASS, StepOutcome.FAIL)
    # STOP_ON_FAIL: keep going only while steps pass or say nothing useful.
    return outcome in (StepOutcome.FAIL, StepOutcome.WARN)


@dataclass(frozen=True)
class StepView:
    provider: str
    outcome: str
    status: str | None


@dataclass(frozen=True)
class Verdict:
    status: VerificationStatus
    decided_by: str | None
    conflict: bool


def final_verdict(steps: list[StepView]) -> Verdict:
    """Most severe opinion wins; ties go to the earliest step. With no
    opinion: `error` if every executed step errored, otherwise `unknown`."""
    opinions = [s for s in steps if StepOutcome(s.outcome) in _OPINIONS and s.status in _SEVERITY]
    if not opinions:
        executed = [s for s in steps if StepOutcome(s.outcome) is not StepOutcome.SKIPPED]
        if executed and all(StepOutcome(s.outcome) is StepOutcome.ERROR for s in executed):
            return Verdict(VerificationStatus.ERROR, None, False)
        decided_by = next(
            (s.provider for s in executed if StepOutcome(s.outcome) is StepOutcome.INCONCLUSIVE), None
        )
        return Verdict(VerificationStatus.UNKNOWN, decided_by, False)

    worst = max(opinions, key=lambda s: _SEVERITY[s.status])  # max() keeps the first on ties
    statuses = {s.status for s in opinions}
    conflict = VerificationStatus.VALID in statuses and bool(
        statuses & {VerificationStatus.INVALID, VerificationStatus.RISKY}
    )
    return Verdict(VerificationStatus(worst.status), worst.provider, conflict)


def email_valid_for(status: str | None) -> bool | None:
    """Back-compat value for contacts.email_valid."""
    if status == VerificationStatus.VALID:
        return True
    if status == VerificationStatus.INVALID:
        return False
    return None
