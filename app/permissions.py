"""Who may do what. Anything not listed is refused.

The AI gets no tools and no database access: it receives text and returns text.
This list is a second lock, for the places where the app acts on a result.
"""

ALLOWED = {
    "ai": {
        "read_document",
        "draft_message",
        "answer_question",
    },
    "app": {
        "run_checks",
        "set_status",       # Up to "ready for approval". Never "approved".
        "reject",           # Only by the rules in decide.py.
        "freeze",
    },
    "vendor": {
        "submit_form",
        "reply",
    },
    "reviewer": {
        "ask_question",
        "edit_message",
        "send_message",
        "answer_review",
        "record_call",      # The only way to release a freeze.
        "approve",
        "reject",
    },
}


class NotAllowed(Exception):
    pass


def require(who, action):
    if action not in ALLOWED.get(who, ()):
        raise NotAllowed(f"{who} is not allowed to {action.replace('_', ' ')}")
