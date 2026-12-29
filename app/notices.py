"""Messages for vendors who are held or rejected and have nothing to send.

Mira writes the emails that ask for something. These texts are fixed, so they are the same
for everyone. Each one gives the true reason and says what happens next. Two things are left
out on purpose: another vendor's details, and the exact match behind a blocked vendor or a
suspicious change, because that would tell a fraudster what to alter. The reviewer sees
everything.
"""

from app.assistant import Draft, ask_list, letter
from app.checks import ASK_REVIEWER, FAILED, FREEZE, NOT_RUN, REJECT

CONTACT = "your usual contact at our company"
MISTAKE = f"If you think this is a mistake, please tell {CONTACT}."


def _shared(finding):
    """Which details are shared, without a word about the other vendor."""
    kinds = list(dict.fromkeys(e["label"].lower() for e in finding.evidence))
    if len(kinds) > 1:
        kinds = [", ".join(kinds[:-1]) + " and " + kinds[-1]]
    return f"We need to confirm that the {kinds[0]} you gave us belongs to your business."


def _changed(finding):
    labels = [e["label"].removesuffix(" now") for e in finding.evidence
              if e["label"].endswith(" now")]
    names = " and ".join(label if label == "IFSC" else label.lower() for label in labels)
    return f"The {names} we received {'is' if len(labels) == 1 else 'are'} different from " \
           "what we have for you."


def _known(finding):
    if finding.evidence and finding.evidence[0]["source"] == "Blocked list":
        return "Our company policy does not allow us to work with this business at the moment."
    return ("Your business is already registered with us under the same GST number, so it does "
            "not need a second registration.")


def _pan_known(finding):
    if finding.action == REJECT:
        return ("We could not find an active vendor with the PAN and GST number in the request, "
                "so there is no bank account for us to change.")
    return ("Your business is already registered with us under a different GST number, and we "
            "need to decide whether to add this one as well.")


REASONS = {
    7: lambda f: "The GST number on your certificate was issued to a different PAN from the one "
                 "on your PAN card.",
    8: lambda f: "The bank account is in a different name from the business on your documents.",
    9: _shared,
    10: _known,
    11: _pan_known,
    12: _changed,
    13: lambda f: "The request came from an email address that we do not have for you.",
    14: lambda f: "The form or one of the files contains text that does not belong there.",
    15: lambda f: "We need to look at some of your details by hand.",
}


def reasons(findings, actions):
    """What a vendor may know about each finding that holds or ends the case."""
    found = [REASONS[f.check](f) for f in findings
             if f.outcome == FAILED and f.action in actions and f.check in REASONS]
    if not found and any(f.outcome == NOT_RUN for f in findings) and ASK_REVIEWER in actions:
        found = ["We could not confirm one of your details from the documents."]
    return found


def _also_needed(findings):
    """What the vendor can get ready meanwhile, so that it is not a surprise later."""
    lines = ask_list(findings)
    if not lines:
        return ""
    return ("We will also need the following. Please get it ready. We will send you a link for "
            "it:\n\n" + "\n".join(lines))


def welcome(request, form, trusted, vendor_code):
    """The message for a vendor who is now active, or whose new bank account is in use."""
    if request["type"] == "bank_change":
        return Draft("Your new bank account is in use", letter(
            {"contact_name": trusted["legal_name"]},
            "We have changed your bank details as you asked and confirmed. We will use the new "
            f"account from now on.\n\nIf you did not ask for this, please tell {CONTACT} now."),
            [], "standard")
    return Draft("You are now registered as our vendor", letter(
        form, f"Your registration is finished. Your vendor code is {vendor_code}. Please write it "
        "on every invoice.\n\nRegistration is not an order. We can pay an invoice only when "
        "there is a purchase order for it and the goods or services have arrived.\n\nIf your bank "
        "details change one day, tell us before you send the next invoice. We will call you on "
        "the number you gave us to confirm the change."), [], "standard")


def _why(found):
    if len(found) < 2:
        return found[0] if found else ""
    return "There is more than one reason:\n\n" + "\n".join(f"- {reason}" for reason in found)


def _join(*parts):
    return "\n\n".join(part for part in parts if part)


def for_result(request, form, trusted, status, findings=(), denied_by_phone=False, said=""):
    """The message for this result, or None if Mira asks the vendor or nothing is needed.

    said is the reason a person typed when they rejected the case. It is used only when no
    check gives a reason, and the person reads the message before it goes out.
    """
    change = request["type"] == "bank_change"
    if change and trusted:
        # Greet the vendor on file, not the name that came with the request.
        form = {**form, "contact_name": trusted["legal_name"]}
    if status == "pending_reviewer":
        subject = "We need to look at one of your details"
        text = _join("Thank you for your details. We cannot finish your registration yet."
                     if not change else "We cannot make this change yet.",
                     _why(reasons(findings, (ASK_REVIEWER,))),
                     "One of our colleagues is looking at this now. We will write to you when "
                     "that is done.", _also_needed(findings), MISTAKE)
    elif status == "frozen":
        subject = "We have not changed your bank details"
        if trusted.get("phone"):
            step = ("Before we change any bank details, we call the vendor on the number we "
                    "already have. Please wait for that call. We cannot use a number that was "
                    "sent with the new details. On the call we will ask you for the last four "
                    "digits of the new account.")
        else:
            step = ("Before we change any bank details, we confirm them by phone. We have no "
                    "number for you from before, and we cannot use one that was sent with the "
                    f"new details. Please arrange this with {CONTACT}.")
        text = _join("We received new bank details for your business. We have not used them.",
                     _why(reasons(findings, (FREEZE,))), step,
                     f"If you did not send new bank details, please tell {CONTACT} now.")
    elif status == "rejected" and denied_by_phone:
        subject = "Your bank details have not changed"
        text = ("Thank you for speaking with us. You told us that you did not ask to change your "
                "bank details, so we have not used the new ones.\n\nWe have closed this request, "
                "because it did not come from you. Please check who can use your email account.")
    elif status == "rejected":
        why = _why(reasons(findings, (REJECT,)) or reasons(findings, (FREEZE, ASK_REVIEWER))
                   or [said.strip()])
        subject = "We could not change the bank details" if change \
            else "We cannot go ahead with your registration"
        text = _join("We could not go ahead with the request to change bank details. Nothing has "
                     "changed." if change else
                     "Thank you for your details. We cannot go ahead with this registration.",
                     why, MISTAKE)
    else:
        return None
    return Draft(subject, letter(form, text), [], "standard")
