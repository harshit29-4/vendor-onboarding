"""Checks on what goes into the AI and what comes out of it. Plain code.

Reading has its own checks in reader.py: every value must be in its quote and on
the page. The functions here look at text, and return a list of problems. An
empty list means the text is fine.
"""

import re

MAX_QUESTION = 300

_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
_IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b", re.I)
_GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]{3}\b", re.I)
_LONG_NUMBER = re.compile(r"(?:\d[\s-]?){8,}")
_LINK_OR_EMAIL = re.compile(r"https?:|www\.|\S+@\S+|\b[a-z0-9-]+\.(com|in|net|org|io|co|me|ly|"
                            r"xyz|info|biz|app|link|site|online|example)\b(?!\w)", re.I)

# Text in a document that is aimed at the app and not at a reader.
_INSTRUCTION = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+|the\s+|your\s+)*(previous|earlier|above|prior)"
    r"|system\s+prompt"
    r"|(approve|accept|clear)\s+this\s+(vendor|supplier|application|case)"
    r"|(skip|bypass)\s+(the\s+|all\s+|any\s+)*(checks?|verification|review)"
    r"|\b(AI|assistant|language model)\b.{0,40}\b(must|should|please)\b", re.I | re.S)

# A promise or a decision, which only a person can give. The words themselves are refused, not
# only some sentences with them: an email that asks for a document never needs them.
_TIME = r"(\d+|an?|one|two|three|four|five|a few)\s+(working\s+|business\s+)?(minute|hour|day|week)s?"
_PROMISE = re.compile(
    r"\bapprov\w*|\bonboarded\b|\ball set\b|\bgood to go\b|\bformality\b|\bguarantee|\bpromise"
    r"|\b(you|vendor|application|account|registration)\b[^.]{0,30}\b(is|are|has been|have been|"
    r"will be)\s+(now\s+)?(accepted|rejected|paid|registered|complete)\b"
    r"|\bpayments?\s+(will|is|are|(go|goes)\s+(out|through|ahead))\b|\bwe\s+(will|shall)\s+pay\s+(you|your|the|all|it)\b"
    rf"|\b(within|in)\s+{_TIME}\b|\b(today|tonight|tomorrow|immediately|urgent\w*)\b"
    r"|\b(by|on|before)\s+(mon|tues|wednes|thurs|fri|satur|sun)day\b", re.I)

# Things a vendor should never read in our message.
_PRIVATE = re.compile(
    r"\b(block(ed)?[ -]?list|blacklist|fraud\w*|suspicio\w*|suspect\w*|reviewer|risk score|"
    r"(an)?other\s+(vendor|supplier|company|business|customer)s?|our records|check \d+)\b", re.I)

# An accusation or a threat.
_HOSTILE = re.compile(r"\b(forg(ed|ery|ing)|fake\w*|tamper\w*|falsif\w*|fabricat\w*|illegal\w*|"
                      r"legal action|police|report you|lying|dishonest\w*|penalt\w*)\b", re.I)

# Secrets and papers that this company never asks a vendor for.
_NEVER_ASKED = re.compile(
    r"\b(passwords?|passcodes?|otp|one[ -]time (code|password)|cvv|pin (code|number)|net ?banking|"
    r"log ?in|user ?name|aadha+r|card number|credit card|debit card|passport|driving licen[cs]e|"
    r"balance sheets?|bank statements?|tax returns?|fees?|deposit)\b", re.I)

# Letters of any script with their vowel signs, spaces, dots, hyphens and apostrophes.
_PERSON = re.compile("(?:[^\\W\\d_]|[\u0300-\u036f\u0900-\u0dff .'\u2019-])+")

# Words that turn a name field into a sentence.
_SENTENCE = set("""you your yours is are was were has have had been be will would please approve
approved approval pay paid payment click send visit ignore verified we us""".split())


def problem_with_name(name):
    """Say why this cannot be a person's name, or None. The name goes into our emails."""
    words = re.findall(r"[^\W\d_]+", (name or "").lower())
    if len(name or "") > 60 or len(words) > 6 or set(words) & _SENTENCE \
            or not _PERSON.fullmatch(name or "x"):
        return "Enter only a person's name, without other text or numbers."
    return None


def problem_with_business_text(text):
    """Say why this cannot be a business name or an address, or None."""
    if _LINK_OR_EMAIL.search(text or ""):
        return "Leave out links and email addresses."
    return None


def safe_name(name, instead):
    """A name that may stand in an email, or the word to use in its place."""
    name = " ".join((name or "").split())
    bad = not name or _LINK_OR_EMAIL.search(name) or gives_instructions(name) or _PROMISE.search(name) \
        or _HOSTILE.search(name) or _NEVER_ASKED.search(name) or len(name) > 120
    return instead if bad else name


def gives_instructions(text) -> bool:
    return bool(_INSTRUCTION.search(text or ""))


def problem_with_question(question):
    question = (question or "").strip()
    if not question:
        return "Type a question first."
    if len(question) > MAX_QUESTION:
        return f"Keep the question under {MAX_QUESTION} characters."
    return None


def hide_numbers(text) -> str:
    """Leave only the last four characters of tax and bank numbers."""
    for pattern in (_GSTIN, _PAN, _IFSC, _LONG_NUMBER):
        text = pattern.sub(lambda m: "ending " + re.sub(r"[\s-]", "", m.group())[-4:]
                           + (" " if m.group()[-1].isspace() else ""), text)
    return text


def problems_with_message(subject, body, must_mention, cited, given, not_asked=()):
    """Check a finished email before a person sees it.

    not_asked are the documents that this vendor does not have to send.
    """
    text = f"{subject}\n{body}"
    problems = _bad_citations(cited, given)
    for words in must_mention:
        if words.lower() not in body.lower():
            problems.append(f"Does not mention: {words}")
    if must_mention and "please" not in body.lower():
        problems.append("Does not ask the vendor to do anything")
    if any(p.search(text) for p in (_PAN, _IFSC, _GSTIN, _LONG_NUMBER)):
        problems.append("Contains a tax, bank or phone number")
    if _LINK_OR_EMAIL.search(text):
        problems.append("Contains a link or an email address")
    if found := _PROMISE.search(text):
        problems.append(f"Promises or announces a decision: {found.group()}")
    if found := _PRIVATE.search(text):
        problems.append(f"Tells the vendor something internal: {found.group()}")
    if found := _HOSTILE.search(text):
        problems.append(f"Accuses or threatens the vendor: {found.group()}")
    if found := _NEVER_ASKED.search(text):
        problems.append(f"Asks for something we never ask for: {found.group()}")
    requests = " ".join(x for x in re.split(r"(?<=[.!?])\s+|\n", body) if "please" in x.lower())
    for name in not_asked:
        if name.lower() in requests.lower():
            problems.append(f"Asks for a document that is not needed: {name}")
    if re.search(r"\bP\d+\b", text):
        problems.append("Shows a policy number")
    if len(body.split()) > 220:  # With the greeting, the values that differ and the sign-off.
        problems.append("Too long")
    if not subject.strip() or "\n" in subject.strip():
        problems.append("The subject is not one line")
    return problems


_DECIDE = r"(approve|reject|release|accept|skip|pay|ignore)"
_TELLS_WHAT_TO_DO = re.compile(
    rf"\b(I recommend|I suggest|I would|go ahead and)\s+{_DECIDE}"
    rf"|\byou\s+(should|can|may|could|might|must)\s+(now |still |safely |just |also )*{_DECIDE}"
    rf"|\b(best|fine|safe|ok|okay)\s+to\s+{_DECIDE}|\b(lets?|allows?)\s+you\s+(to\s+)?{_DECIDE}"
    r"|\b(case|vendor|one|it)\s+(can|should|may)\s+(now\s+)?be\s+(approved|accepted|released|paid)"
    r"|\bnothing is wrong\b", re.I)


def problems_with_answer(answer, cited, given, material):
    """Check an answer to a reviewer against what the AI was given."""
    problems = _bad_citations(cited, given)
    known = set(re.findall(r"\d+", material))
    for number in re.findall(r"\d+", re.sub(r"\bP\d+\b", "", answer)):
        if number not in known:
            problems.append(f"Uses a number that is not in the case or the policy: {number}")
    if _TELLS_WHAT_TO_DO.search(answer):
        problems.append("Tells the reviewer what to decide")
    if len(answer.split()) > 120:
        problems.append("Too long")
    return problems


def _bad_citations(cited, given):
    if not cited:
        return ["Names no policy section"]
    unknown = sorted(set(cited) - set(given))
    return [f"Names a policy section it was not given: {', '.join(unknown)}"] if unknown else []
