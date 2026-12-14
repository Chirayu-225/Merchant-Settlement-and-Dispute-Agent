"""Mock Paytm tools. These read and write the local SQLite database only.

They are simplified stand-ins, not copies of real Paytm API responses, and nothing here
calls a live Paytm system.
"""
import db


def get_order(order_id: str) -> dict | None:
    return db.one("SELECT * FROM orders WHERE order_id=?", (order_id,))


def get_payments(order_id: str) -> list[dict]:
    """Every payment attempt for an order, successful ones first."""
    return db.many("SELECT * FROM payments WHERE order_id=? ORDER BY status='SUCCESS' DESC, rowid",
                   (order_id,))


def get_payment(order_id: str) -> dict | None:
    """The payment that counts: the first successful one, or else the first attempt."""
    payments = get_payments(order_id)
    return payments[0] if payments else None


def get_delivery(order_id: str) -> dict | None:
    return db.one("SELECT * FROM deliveries WHERE order_id=?", (order_id,))


def get_orders_sharing_proof(proof_ref: str | None, order_id: str) -> list[str]:
    """Other orders whose delivery carries the same proof reference."""
    if not (proof_ref or "").strip():
        return []
    rows = db.many("SELECT order_id FROM deliveries WHERE UPPER(TRIM(proof_ref))=UPPER(TRIM(?)) "
                   "AND order_id<>? ORDER BY order_id", (proof_ref, order_id))
    return [r["order_id"] for r in rows]


def get_refunds(order_id: str) -> list[dict]:
    """Refunds already made against any payment for this order."""
    return db.many("SELECT r.* FROM refunds r JOIN payments p ON p.txn_id = r.txn_id "
                   "WHERE p.order_id=? ORDER BY r.refund_id", (order_id,))


def get_device_customers(device_id: str | None) -> list[str]:
    """Every customer who has ordered from this device, at any shop."""
    if not device_id:
        return []
    rows = db.many("SELECT DISTINCT customer_id FROM orders WHERE device_id=? ORDER BY customer_id",
                   (device_id,))
    return [r["customer_id"] for r in rows]


def get_customer_history(customer_id: str, device_id: str, before: str, exclude_order: str) -> list[dict]:
    """Earlier orders by the same customer on the same device that were paid successfully."""
    return db.many(
        """SELECT o.* FROM orders o JOIN payments p ON p.order_id = o.order_id
           WHERE o.customer_id=? AND o.device_id=? AND o.created_at<? AND o.order_id<>?
             AND p.status='SUCCESS'
           ORDER BY o.created_at DESC""",
        (customer_id, device_id, before, exclude_order))


def collect_evidence(parsed: dict) -> dict:
    """Pull every record the dispute could need."""
    order = get_order(parsed["order_id"])
    payment = get_payment(parsed["order_id"])
    delivery = get_delivery(parsed["order_id"])
    history = []
    if order:
        history = get_customer_history(order["customer_id"], order["device_id"],
                                       order["created_at"], order["order_id"])
    shared = get_orders_sharing_proof(delivery and delivery["proof_ref"], parsed["order_id"])
    return {"order": order, "payment": payment, "payments": get_payments(parsed["order_id"]), "delivery": delivery, "history": history,
            "proof_reused_on": shared, "refunds": get_refunds(parsed["order_id"]),
            "device_customers": get_device_customers(order and order["device_id"])}


def records_by_id(bundle: dict) -> dict:
    """Index the evidence bundle by record ID, for citation checks."""
    index = {}
    if bundle.get("order"):
        index[bundle["order"]["order_id"]] = bundle["order"]
    if bundle.get("payment"):
        index[bundle["payment"]["txn_id"]] = bundle["payment"]
    if bundle.get("delivery"):
        index[bundle["delivery"]["delivery_id"]] = bundle["delivery"]
    for record in bundle.get("history") or []:
        index[record["order_id"]] = record
    return index


def real_submission(dispute_id: str, conn=None) -> dict | None:
    """The reply that was really sent, if any. Dry-run rows do not count."""
    sql = "SELECT * FROM submissions WHERE dispute_id=? AND dry_run=0"
    if conn is None:
        return db.one(sql, (dispute_id,))
    row = conn.execute(sql, (dispute_id,)).fetchone()
    return dict(row) if row else None


def submit_dispute_response(dispute_id: str, response_text: str, dry_run: bool) -> dict:
    """Submit a dispute response. Idempotent: a dispute can be really submitted only once."""
    with db.transaction() as conn:  # the check and the write must not be separable
        existing = real_submission(dispute_id, conn)
        if existing:
            return {"status": "ALREADY_SUBMITTED", "dispute_id": dispute_id, "duplicate": True,
                    "dry_run": False, "submitted_at": existing["submitted_at"]}
        submitted_at = db.now().isoformat(timespec="seconds")
        conn.execute(
            "INSERT OR REPLACE INTO submissions (dispute_id, response_text, submitted_at, dry_run) "
            "VALUES (?,?,?,?)", (dispute_id, response_text, submitted_at, 1 if dry_run else 0))
    return {"status": "DRY_RUN_OK" if dry_run else "SUBMITTED", "dispute_id": dispute_id,
            "duplicate": False, "dry_run": dry_run, "submitted_at": submitted_at}
