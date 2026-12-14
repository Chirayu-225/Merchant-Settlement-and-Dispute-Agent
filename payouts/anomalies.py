"""Anomaly checks on a reconciled day. All code, no LLM.

Each anomaly says what is wrong, how many rupees it cost the merchant, and which records
prove it.
"""
import config
import db
from payouts.reconcile import deduction, money

LABELS = {
    "duplicate_refund": "The same payment was refunded more than once",
    "fee_overcharge": "More fees were deducted than the fee rates allow",
    "deduction_mismatch": "A deduction on the settlement does not match the records",
    "gross_mismatch": "The sales total on the settlement does not match the records",
    "net_mismatch": "The settlement amount does not match the records",
    "short_bank_credit": "The bank received less than the settlement amount",
    "missing_bank_credit": "The settlement is marked paid but no bank credit was found",
    "settlement_failed": "The settlement failed and no money was sent",
    "settlement_missing": "No settlement was created for this day",
}


def _anomaly(kind: str, impact: float, detail: str, record_ids: list[str],
             figures: list[float] | None = None) -> dict:
    """`figures` lists every rupee amount quoted in `detail`, so the explanation check
    knows those numbers are legitimate."""
    return {"type": kind, "label": LABELS[kind], "impact": money(impact), "detail": detail,
            "record_ids": [r for r in record_ids if r],
            "figures": [money(f) for f in (figures or [])]}


def _duplicate_refunds(breakdown: dict) -> list[dict]:
    found = []
    seen_today: dict[str, float] = {}
    for refund in breakdown["refund_rows"]:
        txn = db.one("SELECT * FROM transactions WHERE txn_id=?", (refund["txn_id"],))
        if not txn:
            continue
        earlier = db.one(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM refunds WHERE txn_id=? AND "
            "settlement_date<?", (refund["txn_id"], breakdown["date"]))["total"]
        already = earlier + seen_today.get(refund["txn_id"], 0.0)
        seen_today[refund["txn_id"]] = seen_today.get(refund["txn_id"], 0.0) + refund["amount"]
        excess = min(refund["amount"], already + refund["amount"] - txn["amount"])
        if excess > config.TOLERANCE:
            found.append(_anomaly(
                "duplicate_refund", excess,
                f"Payment {txn['txn_id']} was for Rs {txn['amount']:.2f} but refunds on it now "
                f"total Rs {already + refund['amount']:.2f}. Refund {refund['refund_id']} took "
                f"Rs {excess:.2f} too much.",
                [refund["refund_id"], txn["txn_id"]],
                [txn["amount"], already + refund["amount"], excess]))
    return found


def _totals(breakdown: dict, already_counted: float) -> list[dict]:
    """Do the settlement's own gross and net match what the records add up to?

    The deduction checks above already count money taken by a deduction that is too high, so
    only the part of the shortfall they do not explain is counted here. A short gross claims its
    share of that remainder first, then the net takes what is left, so no rupee is owed twice.
    A total that is too HIGH is flagged too, with an impact of zero: nothing is owed for it.
    """
    settlement = breakdown["settlement"]
    sid = settlement["settlement_id"]
    gross, net = breakdown["gross_sales"], settlement["net_amount"]
    expected = breakdown["expected_net"]
    gross_short = money(gross - settlement["gross"])
    net_short = money(expected - net)
    unexplained = money(net_short - already_counted)
    found = []

    gross_impact = 0.0
    if abs(gross_short) > config.TOLERANCE:
        gross_impact = max(0.0, min(gross_short, unexplained))
        found.append(_anomaly(
            "gross_mismatch", gross_impact,
            f"Sales on record total Rs {gross:.2f} but settlement {sid} shows "
            f"Rs {settlement['gross']:.2f}.", [sid], [gross, settlement["gross"]]))

    rest = money(unexplained - gross_impact)
    owed_more = rest > config.TOLERANCE
    # A net that differs only because of problems already listed is not reported again.
    overstated = net_short < -config.TOLERANCE
    if abs(net_short) > config.TOLERANCE and (owed_more or overstated):
        found.append(_anomaly(
            "net_mismatch", rest if owed_more else 0.0,
            f"The records add up to Rs {expected:.2f} but settlement {sid} is for "
            f"Rs {net:.2f}.", [sid], [expected, net]))
    return found


def detect(breakdown: dict) -> list[dict]:
    found = _duplicate_refunds(breakdown)
    settlement = breakdown["settlement"]

    if settlement is None:
        if breakdown["gross_sales"] > 0:
            found.append(_anomaly("settlement_missing", max(breakdown["expected_net"], 0.0),
                                  "Sales exist for this day but there is no settlement record.", []))
        return found

    sid = settlement["settlement_id"]

    # Settlement side: do its deductions match what the records and fee rates say?
    expected_fee_total = deduction(breakdown, "fees") + deduction(breakdown, "gst")
    charged_fee_total = settlement["fees"] + settlement["gst"]
    if charged_fee_total - expected_fee_total > config.TOLERANCE:
        found.append(_anomaly(
            "fee_overcharge", charged_fee_total - expected_fee_total,
            f"Fees and GST should be Rs {expected_fee_total:.2f} but Rs {charged_fee_total:.2f} "
            f"was deducted.", [sid], [expected_fee_total, charged_fee_total]))
    for key, column, name in [("refunds", "refunds", "Refunds"),
                              ("chargebacks", "chargebacks", "Chargebacks"),
                              ("loan", "loan", "Loan repayment")]:
        extra = settlement[column] - deduction(breakdown, key)
        if extra > config.TOLERANCE:
            found.append(_anomaly(
                "deduction_mismatch", extra,
                f"{name} on record total Rs {deduction(breakdown, key):.2f} but the settlement "
                f"deducted Rs {settlement[column]:.2f}.", [sid],
                [deduction(breakdown, key), settlement[column]]))

    counted = sum(a["impact"] for a in found
                  if a["type"] in ("fee_overcharge", "deduction_mismatch"))
    found += _totals(breakdown, counted)

    # Bank side: did the settlement amount actually arrive?
    net = settlement["net_amount"]
    credit = breakdown["bank_credit"]
    # If the settlement overstates what is due, the bank side can only be owed what is due.
    due = min(net, breakdown["expected_net"])
    if settlement["status"] == "FAILED":
        found.append(_anomaly("settlement_failed", max(due, 0.0),
                              f"Settlement {sid} for Rs {net:.2f} failed.", [sid], [net]))
    elif settlement["status"] == "SETTLED":
        if credit is None:
            found.append(_anomaly("missing_bank_credit", max(due, 0.0),
                                  f"Settlement {sid} for Rs {net:.2f} is marked paid, but no "
                                  f"bank credit matches it.", [sid], [net]))
        elif net - credit["amount"] > config.TOLERANCE:
            found.append(_anomaly(
                "short_bank_credit", max(due - credit["amount"], 0.0),
                f"Settlement {sid} was for Rs {net:.2f} but bank credit {credit['credit_id']} "
                f"was Rs {credit['amount']:.2f}.", [sid, credit["credit_id"]],
                [net, credit["amount"]]))
    # status PENDING is normal: the money is on its way, so nothing is flagged.
    return found
