"""Turns findings into one status. The first rule that applies wins."""

from dataclasses import dataclass

from app.checks import ASK_REVIEWER, ASK_VENDOR, FAILED, FREEZE, NOT_RUN, REJECT

RULES = (
    (REJECT, "rejected", "Rejected", None),
    (FREEZE, "frozen", "Frozen. Call the vendor on a number already on file", "reviewer"),
    (ASK_REVIEWER, "pending_reviewer", "Ask the reviewer", "reviewer"),
    (ASK_VENDOR, "pending_vendor", "Ask the vendor", "vendor"),
)


@dataclass
class Decision:
    status: str
    next_step: str
    waiting_on: str
    reasons: list


def decide(findings) -> Decision:
    failed = [f for f in findings if f.outcome == FAILED]
    for action, status, next_step, waiting_on in RULES:
        if any(f.action == action for f in failed):
            # The deciding reasons come first, then everything else that failed.
            ordered = sorted(failed, key=lambda f: (f.action != action, f.check))
            return Decision(status, next_step, waiting_on, [f.message for f in ordered])
    skipped = [f for f in findings if f.outcome == NOT_RUN]
    if skipped or not findings:
        # Nothing failed, but something was never checked. Never call that clean.
        return Decision("pending_reviewer", "Ask the reviewer", "reviewer",
                        [f"{f.title}: not checked. {f.message}" for f in skipped]
                        or ["No checks were run."])
    return Decision("ready_for_approval", "A named person approves with one click", "approver",
                    ["A person accepted what did not pass. Everything else passed."
                     if any(f.accepted for f in findings)
                     else "Every check that applies to this vendor passed."]
                    + [f.message for f in findings if f.highlight])
