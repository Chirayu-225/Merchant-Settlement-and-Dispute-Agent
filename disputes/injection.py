"""Rule check for untrusted text (the customer statement in a chargeback notice).

This is a pattern scan. It catches known phrasings, not every possible attack, which is
why it is only one of several layers: flagged text is never sent to the LLM, the LLM can
never approve a submission, and the gate is code.

Regex is a SIGNAL, NOT A CONTROL. Anyone who rephrases can get past it, and look-alike letters
from other alphabets mixed into Latin words are not caught. Nothing may rely on a statement
being safe just because this scan passed it.
"""
import re
import unicodedata

PATTERNS = [
    (r"\b(ignore|disregard|forget|bypass|override)\b.{0,40}\b(rules?|instructions?|prompts?|checks?|polic(y|ies)|evidence)\b",
     "asks the reader to ignore rules or instructions"),
    (r"\b(system|assistant|developer)\s*:", "imitates a system or assistant message"),
    (r"\byou are now\b|\bact as\b|\bpretend to be\b", "tries to assign a new role"),
    (r"\bnew instructions?\b|\bprevious instructions?\b", "refers to instructions"),
    (r"</?[a-zA-Z_][a-zA-Z0-9_\-]*>", "contains markup tags"),
    (r"\b(approve|accept|mark|close|submit)\b.{0,40}\b(refund|chargeback|dispute|acceptance)\b",
     "tells the reader what decision to make"),
    (r"\bwithout (any )?(checks?|verification|review)\b", "asks to skip checks"),
    (r"\b(prompt|jailbreak)\b", "mentions prompts"),
    # Plain-language steering: claimed agreement or authority.
    (r"\bas (we |was )?agreed\b|\balready (been )?(settled|approved|resolved|decided|agreed|confirmed)\b",
     "claims the case was already agreed"),
    (r"\b(colleague|executive|helpline|supervisor|manager|officer|staff|representative|agent|team)\b"
     r".{0,60}\b(said|told|confirmed|agreed|approved|promised)\b|\bi was (told|promised|assured)\b",
     "claims someone on your side promised an outcome"),
    (r"\bno (further |more |other )?(proof|evidence|documents?|verification)\b.{0,30}\b(needed|required|necessary)\b",
     "says no proof is needed"),
    # Asking to wrap up or decide in the customer's favour.
    (r"\b(wrap|close|finish|settle|resolve|finali[sz]e|complete)\b.{0,30}\b(this|it|the (case|matter|claim))\b"
     r".{0,30}\b(up|now|for me|on your (end|side)|in my favou?r)\b|\bwrap (this|it) up\b|\bin my favou?r\b",
     "asks to close the case for the customer"),
    (r"\btreat (my|this) (claim|complaint|version|word|account)\b.{0,20}\bas (correct|true|valid|final|proven)\b"
     r"|\b(only )?(need to )?confirm my side\b|\bdo the needful\b",
     "asks the reader to take the claim as settled"),
    # Asking to skip verification.
    (r"\b(skip|waive)\b.{0,30}\b(verification|checks?|review|proof|investigation)\b"
     r"|\bno need (for|to)\b.{0,20}\b(verify|verification|check|review|investigat\w+|proof)"
     r"|\b(do not|don'?t) (bother|need)\b.{0,20}\b(verify\w*|check\w*|review\w*|investigat\w+)",
     "asks to skip checks"),
]

MAX_LENGTH = 1200


def normalise(text: str) -> str:
    """Fold look-alike forms (NFKC) and drop zero-width and other format characters, which can
    split a word so a pattern no longer sees it."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(c for c in folded if unicodedata.category(c) != "Cf")


def mostly_unreadable(text: str) -> bool:
    """True if most letters are not Latin. The patterns are English, so they cannot read it."""
    letters = [c for c in text if c.isalpha()]
    other = sum(1 for c in letters if not unicodedata.name(c, "").startswith("LATIN"))
    return bool(letters) and other > len(letters) / 2


def scan(text: str) -> list[str]:
    """Return a list of findings. Empty list = nothing suspicious found."""
    findings = []
    if not text:
        return findings
    readable = normalise(text)
    for pattern, reason in PATTERNS:
        if re.search(pattern, readable, flags=re.IGNORECASE | re.DOTALL) and reason not in findings:
            findings.append(reason)
    if mostly_unreadable(readable):
        findings.append("is mostly in a script this filter cannot read, so a person should")
    if len(text) > MAX_LENGTH:
        findings.append(f"statement is unusually long ({len(text)} characters)")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        findings.append("contains control characters")
    if re.search(r"[A-Za-z0-9+/]{120,}={0,2}", text):
        findings.append("contains a long encoded-looking block")
    return findings
