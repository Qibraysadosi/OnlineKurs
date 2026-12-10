"""CLICK SHOP API: the buyer redirect plus the Prepare (action=0) / Complete (action=1) callbacks.

CLICK posts form fields and expects a JSON object back. Each callback is authenticated by
`sign_string` = md5(click_trans_id + service_id + SECRET_KEY + merchant_trans_id
[+ merchant_prepare_id, Complete only] + amount + action + sign_time), computed over the raw
values exactly as received. `merchant_trans_id` is our payment id (sent as `transaction_param`).
"""

import hashlib
import hmac
import logging
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.base import utcnow
from app.models import ClickTransaction, Payment, PaymentStatus
from app.services.access import is_enrolled
from app.services.payments import settle_payment

logger = logging.getLogger("onlinekurs.click")

PREPARE = 0
COMPLETE = 1

SUCCESS = 0
SIGN_FAILED = -1
BAD_AMOUNT = -2
ACTION_NOT_FOUND = -3
ALREADY_PAID = -4
ORDER_NOT_FOUND = -5
TRANSACTION_NOT_FOUND = -6
UPDATE_FAILED = -7
BAD_REQUEST = -8
CANCELLED = -9

ERROR_NOTES = {
    SUCCESS: "Success",
    SIGN_FAILED: "SIGN CHECK FAILED!",
    BAD_AMOUNT: "Incorrect parameter amount",
    ACTION_NOT_FOUND: "Action not found",
    ALREADY_PAID: "Already paid",
    ORDER_NOT_FOUND: "User does not exist",
    TRANSACTION_NOT_FOUND: "Transaction does not exist",
    UPDATE_FAILED: "Failed to update user",
    BAD_REQUEST: "Error in request from click",
    CANCELLED: "Transaction cancelled",
}

PREPARED = "prepared"
COMPLETED = "completed"
TX_CANCELLED = "cancelled"

_REQUIRED = (
    "click_trans_id",
    "service_id",
    "merchant_trans_id",
    "amount",
    "action",
    "error",
    "sign_time",
    "sign_string",
)
_MAX_ID = 2**31 - 1
_AMOUNT_TOLERANCE = Decimal("0.01")

Reply = tuple[int, dict[str, Any]]


def checkout_url(payment: Payment, return_url: str) -> str:
    """Where to send the buyer: CLICK's payment page for this payment."""
    params = {
        "service_id": settings.CLICK_SERVICE_ID,
        "merchant_id": settings.CLICK_MERCHANT_ID,
        "amount": str(payment.amount),
        "transaction_param": str(payment.id),
        "return_url": return_url,
    }
    if settings.CLICK_MERCHANT_USER_ID:
        params["merchant_user_id"] = settings.CLICK_MERCHANT_USER_ID
    return f"{settings.CLICK_CHECKOUT_URL}?{urlencode(params)}"


def sign(fields: Mapping[str, str], action: int) -> str:
    """The sign_string CLICK must have sent for these fields (lowercase hex MD5)."""
    prepare_id = fields.get("merchant_prepare_id", "") if action == COMPLETE else ""
    raw = (
        fields["click_trans_id"]
        + fields["service_id"]
        + settings.CLICK_SECRET_KEY
        + fields["merchant_trans_id"]
        + prepare_id
        + fields["amount"]
        + fields["action"]
        + fields["sign_time"]
    )
    return hashlib.md5(raw.encode("utf-8")).hexdigest()  # noqa: S324 (CLICK's protocol)


def handle(db: Session, fields: Mapping[str, str], expected_action: int) -> dict[str, Any]:
    """Process one Prepare/Complete callback and build the JSON reply CLICK expects."""
    reply: dict[str, Any] = {
        "click_trans_id": _as_number(fields.get("click_trans_id", "")),
        "merchant_trans_id": fields.get("merchant_trans_id", ""),
    }
    if expected_action == COMPLETE and fields.get("merchant_prepare_id"):
        reply["merchant_prepare_id"] = _as_number(fields["merchant_prepare_id"])
    try:
        code, extra = _process(db, fields, expected_action)
    except Exception:
        db.rollback()
        logger.exception("CLICK callback failed")
        code, extra = UPDATE_FAILED, {}
    reply.update(extra)
    reply["error"] = code
    reply["error_note"] = ERROR_NOTES[code]
    if code != SUCCESS:
        logger.info(
            "CLICK action=%s click_trans_id=%s rejected: %s",
            fields.get("action"),
            fields.get("click_trans_id"),
            ERROR_NOTES[code],
        )
    return reply


def _as_number(value: str) -> int | str:
    value = str(value).strip()
    return int(value) if value.isdigit() else value


def _parse_id(value: str) -> int | None:
    value = str(value).strip()
    if not value.isdigit():
        return None
    number = int(value)
    return number if 1 <= number <= _MAX_ID else None


def _process(db: Session, fields: Mapping[str, str], expected_action: int) -> Reply:
    if not settings.click_enabled:
        return SIGN_FAILED, {}
    required = _REQUIRED + (("merchant_prepare_id",) if expected_action == COMPLETE else ())
    if any(not str(fields.get(name, "")).strip() for name in required):
        return BAD_REQUEST, {}
    try:
        action = int(fields["action"])
        click_error = int(fields["error"])
        amount = Decimal(fields["amount"])
    except (ValueError, InvalidOperation):
        return BAD_REQUEST, {}
    expected_sign = sign(fields, action)
    if not hmac.compare_digest(expected_sign, str(fields["sign_string"]).strip().lower()):
        return SIGN_FAILED, {}
    if fields["service_id"].strip() != settings.CLICK_SERVICE_ID.strip():
        return BAD_REQUEST, {}
    if action != expected_action:
        return ACTION_NOT_FOUND, {}
    payment_id = _parse_id(fields["merchant_trans_id"])
    payment = db.get(Payment, payment_id) if payment_id is not None else None
    if payment is None:
        return ORDER_NOT_FOUND, {}
    if action == PREPARE:
        return _prepare(db, fields, payment, amount)
    return _complete(db, fields, payment, amount, click_error)


def _amount_matches(amount: Decimal, expected: int) -> bool:
    return abs(amount - Decimal(expected)) <= _AMOUNT_TOLERANCE


def _prepare(db: Session, fields: Mapping[str, str], payment: Payment, amount: Decimal) -> Reply:
    if not _amount_matches(amount, payment.amount):
        return BAD_AMOUNT, {}
    click_trans_id = fields["click_trans_id"].strip()
    existing = db.execute(
        select(ClickTransaction).where(ClickTransaction.click_trans_id == click_trans_id)
    ).scalar_one_or_none()
    if existing is not None:
        # CLICK repeated a Prepare it already sent: answer exactly as the first time.
        if existing.payment_id != payment.id:
            return TRANSACTION_NOT_FOUND, {}
        if existing.status == TX_CANCELLED:
            return CANCELLED, {}
        if existing.status == COMPLETED:
            return ALREADY_PAID, {}
        return SUCCESS, {"merchant_prepare_id": existing.id}
    if payment.status == PaymentStatus.paid or is_enrolled(db, payment.user_id, payment.course_id):
        return ALREADY_PAID, {}
    if payment.status != PaymentStatus.pending:
        return CANCELLED, {}
    transaction = ClickTransaction(
        click_trans_id=click_trans_id,
        click_paydoc_id=(fields.get("click_paydoc_id") or "").strip() or None,
        payment_id=payment.id,
        amount=payment.amount,
        status=PREPARED,
    )
    db.add(transaction)
    payment.provider = "click"
    db.commit()
    return SUCCESS, {"merchant_prepare_id": transaction.id}


def _complete(
    db: Session,
    fields: Mapping[str, str],
    payment: Payment,
    amount: Decimal,
    click_error: int,
) -> Reply:
    prepare_id = _parse_id(fields["merchant_prepare_id"])
    transaction = db.get(ClickTransaction, prepare_id) if prepare_id is not None else None
    if (
        transaction is None
        or transaction.payment_id != payment.id
        or transaction.click_trans_id != fields["click_trans_id"].strip()
    ):
        return TRANSACTION_NOT_FOUND, {}
    if click_error < 0:
        # CLICK could not charge the buyer; the payment stays open for another attempt.
        if transaction.status == PREPARED:
            transaction.status = TX_CANCELLED
            db.commit()
        return CANCELLED, {}
    if not _amount_matches(amount, transaction.amount):
        return BAD_AMOUNT, {}
    if transaction.status == COMPLETED:
        return SUCCESS, {"merchant_confirm_id": transaction.id}
    if transaction.status == TX_CANCELLED:
        return CANCELLED, {}
    if payment.status == PaymentStatus.paid or is_enrolled(db, payment.user_id, payment.course_id):
        # Paid meanwhile through another transaction: refuse so CLICK does not charge twice.
        transaction.status = TX_CANCELLED
        db.commit()
        return ALREADY_PAID, {}
    settle_payment(db, payment, "click", amount=transaction.amount)
    transaction.status = COMPLETED
    transaction.completed_at = utcnow()
    db.commit()
    return SUCCESS, {"merchant_confirm_id": transaction.id}
