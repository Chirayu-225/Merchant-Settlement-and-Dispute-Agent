"""Citation check: every claim in a draft must point at a real record and match its value."""
import re

CITATION = re.compile(r"\[((?:ORD|TXN|DLV)-[A-Za-z0-9\-]+)\]")

_TRUE = {"1", "true", "yes", "verified"}
_FALSE = {"0", "false", "no"}


def _same(record_value, claimed_value) -> bool:
    a, b = str(record_value).strip().casefold(), str(claimed_value).strip().casefold()
    if a == b:
        return True
    if (a in _TRUE and b in _TRUE) or (a in _FALSE and b in _FALSE):
        return True
    try:
        return abs(float(a.replace(",", "")) - float(b.replace(",", "").replace("inr", ""))) < 0.01
    except ValueError:
        return False


def verify_draft(draft: dict, records: dict) -> tuple[bool, list[str]]:
    """Return (ok, problems). `records` maps record ID to the record."""
    problems = []
    text = draft.get("response_text", "")
    claims = draft.get("claims", [])

    if not text.strip():
        problems.append("The draft has no response text.")
    if not claims:
        problems.append("The draft lists no claims.")

    cited = CITATION.findall(text)
    if not cited:
        problems.append("The response text cites no record IDs in square brackets.")
    for record_id in sorted(set(cited)):
        if record_id not in records:
            problems.append(f"The text cites {record_id}, which is not in the evidence.")

    for claim in claims:
        record_id, field = claim.get("record_id"), claim.get("field")
        if record_id not in records:
            problems.append(f"Claim cites {record_id}, which is not in the evidence.")
            continue
        if field not in records[record_id]:
            problems.append(f"Claim cites field '{field}', which {record_id} does not have.")
            continue
        if not _same(records[record_id][field], claim.get("value")):
            problems.append(f"Claim says {record_id}.{field} is '{claim.get('value')}', but the "
                            f"record says '{records[record_id][field]}'.")
    return (len(problems) == 0, problems)


# ------------------------------------------------------------------ the reply text itself
_ID_FIELD = {"order": "order_id", "payment": "txn_id", "delivery": "delivery_id"}
_LABELS = {"ship_to": "shipping address", "delivered_to": "delivery address",
           "delivered_at": "delivery time", "paid_at": "payment time", "created_at": "order time",
           "proof_ref": "proof reference", "proof_type": "proof type", "device_id": "device",
           "auth_method": "authentication method", "auth_verified": "authentication verified"}


def _shown(field: str, value) -> str:
    """A record value as it appears in the reply."""
    if field == "auth_verified":
        return "yes" if value else "no"
    if field == "amount":
        return f"INR {float(value):.2f}"
    return " ".join(str(value).split())


def compose(claims: list[dict], bundle: dict) -> list[str]:
    """The sentences a reply may consist of: one per claim, built from the RECORD's value (never
    the model's), each ending in the record it came from, between a fixed opening and closing."""
    order = bundle.get("order")
    if not order:
        return []
    records, earlier = {}, set()
    for kind, id_field in _ID_FIELD.items():
        record = bundle.get(kind)
        if record:
            records[record[id_field]] = (record, kind)
    for record in bundle.get("history") or []:
        records[record["order_id"]] = (record, "earlier order")
        earlier.add(record["order_id"])

    oid = order["order_id"]
    sentences = [f"We contest the chargeback on order {oid} [{oid}]."]
    for claim in claims:
        record_id, field = claim.get("record_id"), claim.get("field")
        if record_id not in records or records[record_id][0].get(field) in (None, ""):
            continue
        record, kind = records[record_id]
        about = ("An earlier successful order by the same customer"
                 if record_id in earlier else f"The {kind} record")
        label = _LABELS.get(field, str(field).replace("_", " "))
        sentence = f"{about} shows {label}: {_shown(field, record[field])} [{record_id}]."
        if sentence not in sentences:
            sentences.append(sentence)
    sentences.append("We request that the chargeback be reversed in the merchant's favour "
                     f"[{oid}].")
    return sentences


# The facts a reply cannot go without, per reason code. Fixed here, not chosen by the model.
# "earlier order" is a successful order by the same customer on the same device.
REQUIRED_FACTS = {
    "GNR": [("order", "amount"), ("payment", "status"), ("delivery", "status"),
            ("delivery", "delivered_at"), ("delivery", "proof_type")],
    "UNAUTH": [("order", "amount"), ("payment", "status"), ("payment", "auth_method"),
               ("payment", "auth_verified"), ("earlier order", "device_id")],
}


def missing_facts(draft: dict, reason_code: str, bundle: dict) -> list[str]:
    """One problem per required fact the draft's claims do not bring into the reply."""
    claimed = {(c.get("record_id"), c.get("field")) for c in draft.get("claims", [])}
    problems = []
    for kind, field in REQUIRED_FACTS.get(reason_code, []):
        if kind == "earlier order":
            records = bundle.get("history") or []
        else:
            records = [bundle[kind]] if bundle.get(kind) else []
        id_field = _ID_FIELD.get(kind, "order_id")
        # An empty value would be left out of the reply, so it does not count as present.
        if not any((r[id_field], field) in claimed and r.get(field) not in (None, "")
                   for r in records):
            problems.append(f"A required fact is missing: {kind} {_LABELS.get(field, field)} "
                            f"(field '{field}').")
    return problems


def verify_text(draft: dict, bundle: dict) -> tuple[bool, list[str]]:
    """Every part of the reply must be a sentence that code can rebuild from the claims. Anything
    else (an added fact, a changed number, a missing citation) is left over and rejected."""
    remainder = str(draft.get("response_text", ""))
    if len(compose(draft.get("claims", []), bundle)) <= 2:  # opening and closing only
        return False, ["No claim gives the reply a fact from the records."]
    # Longest first, so one sentence cannot break up another that contains it.
    for sentence in sorted(compose(draft.get("claims", []), bundle), key=len, reverse=True):
        remainder = remainder.replace(sentence, " ", 1)
    remainder = " ".join(remainder.split())
    if remainder:
        return False, [f"The reply contains text that no verified claim supports: "
                       f"'{remainder[:200]}'"]
    return True, []
