"""The settlement itself can be short: its gross or net may not match the records, even when the
deduction columns are right and the bank credit equals the settlement."""
from payouts import anomalies, explain, reconcile, verify


def _clean(day_with):
    merchant_id, date = day_with("none", "MID-2001")
    return merchant_id, date


def _check(merchant_id, date):
    breakdown = reconcile.build_breakdown(merchant_id, date)
    found = anomalies.detect(breakdown)
    owed = reconcile.money(sum(a["impact"] for a in found))
    text = explain.template_explanation(breakdown, found, owed)
    ok, problems = verify.verify_explanation(text, breakdown, found, owed)
    assert ok, problems
    return found, owed, text


def _shift(merchant_id, date, settlement_column, delta, credit_delta=0.0):
    """Add `delta` to a settlement column and `credit_delta` to the bank credit."""
    import db
    utr = db.one("SELECT utr FROM settlements WHERE merchant_id=? AND settlement_date=?",
                 (merchant_id, date))["utr"]
    db.execute(f"UPDATE settlements SET {settlement_column}={settlement_column}+? "
               "WHERE merchant_id=? AND settlement_date=?", (delta, merchant_id, date))
    if credit_delta:
        db.execute("UPDATE bank_credits SET amount=amount+? WHERE merchant_id=? AND utr=?",
                   (credit_delta, merchant_id, utr))


def test_net_short_by_1000_with_matching_bank_credit_is_flagged(fresh_db, day_with):
    merchant_id, date = _clean(day_with)
    _shift(merchant_id, date, "net_amount", -1000, -1000)
    found, owed, text = _check(merchant_id, date)
    assert [a["type"] for a in found] == ["net_mismatch"]
    assert owed == 1000.00 and found[0]["impact"] == 1000.00
    assert "amounts match" not in text


def test_gross_and_net_both_short_count_the_money_once(fresh_db, day_with):
    merchant_id, date = _clean(day_with)
    _shift(merchant_id, date, "gross", -1000)
    _shift(merchant_id, date, "net_amount", -1000, -1000)
    found, owed, text = _check(merchant_id, date)
    assert [a["type"] for a in found] == ["gross_mismatch"]
    assert owed == 1000.00
    assert "amounts match" not in text


def test_fee_overcharge_that_explains_the_short_net_is_not_counted_twice(fresh_db, day_with):
    merchant_id, date = _clean(day_with)
    _shift(merchant_id, date, "fees", 100)
    _shift(merchant_id, date, "net_amount", -100, -100)
    found, owed, _ = _check(merchant_id, date)
    assert [a["type"] for a in found] == ["fee_overcharge"]
    assert owed == 100.00


def test_two_anomalies_on_one_day_add_up_to_the_real_shortfall(fresh_db, day_with):
    merchant_id, date = _clean(day_with)
    _shift(merchant_id, date, "fees", 100)
    _shift(merchant_id, date, "net_amount", -600, -600)
    found, owed, _ = _check(merchant_id, date)
    assert [a["type"] for a in found] == ["fee_overcharge", "net_mismatch"]
    assert [a["impact"] for a in found] == [100.00, 500.00]
    assert owed == 600.00


def test_net_too_high_is_flagged_but_nothing_is_owed(fresh_db, day_with):
    merchant_id, date = _clean(day_with)
    _shift(merchant_id, date, "net_amount", 250, 250)
    found, owed, text = _check(merchant_id, date)
    assert [a["type"] for a in found] == ["net_mismatch"]
    assert owed == 0.0
    assert "amounts match" not in text and "may be owed" not in text


def test_overstated_net_does_not_invent_a_bank_shortfall(fresh_db, day_with):
    merchant_id, date = _clean(day_with)
    _shift(merchant_id, date, "net_amount", 1000)  # the bank got exactly what was due
    found, owed, _ = _check(merchant_id, date)
    assert owed == 0.0
    assert {a["type"] for a in found} == {"net_mismatch", "short_bank_credit"}


def test_bank_credit_above_the_expected_amount_does_not_claim_a_match(fresh_db, day_with):
    merchant_id, date = _clean(day_with)
    _shift(merchant_id, date, "gross", 0, 300)
    found, owed, text = _check(merchant_id, date)
    assert found == [] and owed == 0.0
    assert "amounts match" not in text


def test_control_a_one_paisa_rounding_difference_is_not_flagged(fresh_db, day_with):
    merchant_id, date = _clean(day_with)
    _shift(merchant_id, date, "net_amount", -0.01, -0.01)
    found, owed, text = _check(merchant_id, date)
    assert found == [] and owed == 0.0
    assert "The amounts match. No errors were found." in text
