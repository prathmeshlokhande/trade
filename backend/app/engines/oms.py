"""Order Management System (OMS): strict state machine, idempotency, partial fills & recovery."""

from sqlalchemy.orm import Session
from backend.app.db.models import Order


class InvalidOrderTransitionError(ValueError):
    """Raised on an illegal OMS lifecycle state transition."""


ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "NEW": {"SUBMITTED", "REJECTED", "CANCELLED", "UNKNOWN"},
    "SUBMITTED": {"PARTIAL_FILL", "FILLED", "REJECTED", "CANCELLED", "UNKNOWN"},
    "PARTIAL_FILL": {"PARTIAL_FILL", "FILLED", "CANCELLED", "UNKNOWN"},
    "UNKNOWN": {"FILLED", "PARTIAL_FILL", "REJECTED", "CANCELLED"},  # Reconciliation only; NO blind retry.
    "FILLED": set(),
    "REJECTED": set(),
    "CANCELLED": set(),
}


def can_retry_order(status: str) -> bool:
    """NEVER blindly retry an order when execution status is UNKNOWN or already terminal."""
    return status.upper() not in ("UNKNOWN", "SUBMITTED", "PARTIAL_FILL", "FILLED")


def create_idempotent_order(
    db: Session,
    *,
    idempotency_key: str,
    instrument_id: int,
    trading_symbol: str,
    side: str,
    quantity: int,
    lot_size: int,
    price: float,
    mode: str = "PAPER",
    order_type: str = "LIMIT",
    stop_loss: float | None = None,
    target_price: float | None = None,
    data_source: str = "SIMULATED",
    signal_id: int | None = None,
) -> tuple[Order, bool]:
    """Return `(order, created_new)`. Duplicate idempotency keys never create duplicate orders."""
    existing = db.query(Order).filter(Order.idempotency_key == idempotency_key).first()
    if existing:
        return existing, False

    order = Order(
        idempotency_key=idempotency_key,
        instrument_id=instrument_id,
        signal_id=signal_id,
        mode=mode,
        trading_symbol=trading_symbol,
        side=side.upper(),
        order_type=order_type.upper(),
        quantity=quantity,
        lot_size=lot_size,
        price=price,
        stop_loss=stop_loss,
        target_price=target_price,
        status="NEW",
        data_source=data_source,
    )
    db.add(order)
    db.flush()
    return order, True


def transition_order(
    db: Session,
    order: Order,
    target_status: str,
    broker_order_id: str | None = None,
) -> Order:
    current = order.status.upper()
    nxt = target_status.upper()
    if nxt not in ALLOWED_TRANSITIONS.get(current, set()):
        raise InvalidOrderTransitionError(f"Illegal order transition: {current} -> {nxt} (order_id={order.id}).")
    order.status = nxt
    if broker_order_id is not None:
        order.broker_order_id = broker_order_id
    db.flush()
    return order


def recover_open_orders(db: Session) -> dict[str, list[dict]]:
    """Load non-terminal orders on startup so operators can reconcile safely."""
    rows = db.query(Order).filter(Order.status.in_(["NEW", "SUBMITTED", "PARTIAL_FILL", "UNKNOWN"])).all()
    grouped: dict[str, list[dict]] = {"open": [], "unknown_requires_reconciliation": []}
    for r in rows:
        item = {
            "id": r.id,
            "idempotency_key": r.idempotency_key,
            "trading_symbol": r.trading_symbol,
            "status": r.status,
            "quantity": r.quantity,
            "mode": r.mode,
            "can_retry": can_retry_order(r.status),
        }
        if r.status == "UNKNOWN":
            grouped["unknown_requires_reconciliation"].append(item)
        else:
            grouped["open"].append(item)
    return grouped
