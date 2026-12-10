"""Payme Business Merchant API (JSON-RPC 2.0) plus the buyer redirect.

Payme calls a single endpoint with HTTP Basic auth (password = merchant key) and expects
HTTP 200 with either `result` or `error` for every request. Amounts are tiyin
(1 so'm = 100 tiyin), times are milliseconds since the epoch, and the account field
`order_id` carries our payment id.
"""

import base64
import binascii
import hmac
import json
import logging
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Payment, PaymeTransaction, PaymentStatus
from app.services.access import is_enrolled
from app.services.payments import can_still_be_paid, refund_payment, settle_payment

logger = logging.getLogger("onlinekurs.payme")

ACCOUNT_FIELD = "order_id"
# A created transaction that is not performed within 12 hours is cancelled.
TIMEOUT_MS = 43_200_000

STATE_CREATED = 1
STATE_PERFORMED = 2
STATE_CANCELLED = -1
STATE_CANCELLED_AFTER_PERFORM = -2
REASON_TIMEOUT = 4

_MAX_ID = 2**31 - 1


class PaymeError(Exception):
    def __init__(self, code: int, message: dict[str, str] | str, data: Any = None) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.data = data

    def as_dict(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.data is not None:
            error["data"] = self.data
        return error


def _text(uz: str, ru: str, en: str) -> dict[str, str]:
    return {"uz": uz, "ru": ru, "en": en}


def _insufficient_privileges() -> PaymeError:
    return PaymeError(
        -32504,
        _text(
            "Avtorizatsiya xatosi",
            "Недостаточно привилегий для выполнения метода",
            "Insufficient privileges to perform this method",
        ),
    )


def _parse_error() -> PaymeError:
    return PaymeError(
        -32700, _text("JSON xato", "Ошибка разбора JSON", "JSON parse error")
    )


def _invalid_request() -> PaymeError:
    return PaymeError(
        -32600,
        _text(
            "So'rov parametrlari noto'g'ri",
            "Отсутствуют обязательные поля в RPC-запросе или тип полей не соответствует спецификации",
            "Required fields are missing or have wrong types",
        ),
    )


def _method_not_found(method: str) -> PaymeError:
    return PaymeError(
        -32601,
        _text("Metod topilmadi", "Запрашиваемый метод не найден", "Method not found"),
        data=method,
    )


def _system_error() -> PaymeError:
    return PaymeError(
        -32400, _text("Tizim xatosi", "Системная ошибка", "System error")
    )


def _invalid_amount() -> PaymeError:
    return PaymeError(
        -31001, _text("Noto'g'ri summa", "Неверная сумма", "Invalid amount")
    )


def _transaction_not_found() -> PaymeError:
    return PaymeError(
        -31003,
        _text("Tranzaksiya topilmadi", "Транзакция не найдена", "Transaction not found"),
    )


def _cannot_perform(
    message: dict[str, str] | None = None,
) -> PaymeError:
    return PaymeError(
        -31008,
        message
        or _text(
            "Amalni bajarib bo'lmaydi",
            "Невозможно выполнить данную операцию",
            "Unable to perform the operation",
        ),
    )


def _order_not_found() -> PaymeError:
    return PaymeError(
        -31050,
        _text("Buyurtma topilmadi", "Заказ не найден", "Order not found"),
        data=ACCOUNT_FIELD,
    )


def _order_unavailable() -> PaymeError:
    return PaymeError(
        -31051,
        _text(
            "Buyurtma allaqachon to'langan yoki bekor qilingan",
            "Заказ уже оплачен или отменён",
            "The order is already paid or cancelled",
        ),
        data=ACCOUNT_FIELD,
    )


def _order_busy() -> PaymeError:
    return _cannot_perform(
        _text(
            "Bu buyurtma uchun boshqa to'lov jarayonda",
            "Для этого заказа уже создана другая транзакция",
            "Another transaction is already in progress for this order",
        )
    )


def now_ms() -> int:
    return int(time.time() * 1000)


def checkout_url(payment: Payment, return_url: str) -> str:
    """Where to send the buyer: Payme's checkout for this payment (GET, base64 params)."""
    params = (
        f"m={settings.PAYME_MERCHANT_ID};ac.{ACCOUNT_FIELD}={payment.id};"
        f"a={payment.amount * 100};l=uz;c={return_url}"
    )
    encoded = base64.b64encode(params.encode("utf-8")).decode("ascii")
    return f"{settings.PAYME_CHECKOUT_URL}/{encoded}"


def handle(db: Session, body: bytes, authorization: str | None) -> dict[str, Any]:
    """Process one Merchant API call and build the JSON-RPC response."""
    request_id: Any = None
    try:
        payload = _parse(body)
        if isinstance(payload, dict):
            request_id = payload.get("id")
        if not _authorized(authorization):
            raise _insufficient_privileges()
        if payload is None:
            raise _parse_error()
        if not isinstance(payload, dict):
            raise _invalid_request()
        method = payload.get("method")
        params = payload.get("params")
        if not isinstance(method, str) or not isinstance(params, dict):
            raise _invalid_request()
        handler = METHODS.get(method)
        if handler is None:
            raise _method_not_found(method)
        result = handler(db, params)
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    except PaymeError as exc:
        db.rollback()
        return {"jsonrpc": "2.0", "id": request_id, "error": exc.as_dict()}
    except Exception:
        db.rollback()
        logger.exception("Payme request failed")
        return {"jsonrpc": "2.0", "id": request_id, "error": _system_error().as_dict()}


def _parse(body: bytes) -> Any:
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None


def _authorized(header: str | None) -> bool:
    if not settings.payme_enabled or not header:
        return False
    scheme, _, credentials = header.partition(" ")
    if scheme.lower() != "basic" or not credentials:
        return False
    try:
        decoded = base64.b64decode(credentials.strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    _login, separator, password = decoded.partition(":")
    if not separator:
        return False
    return hmac.compare_digest(password.encode("utf-8"), settings.PAYME_KEY.strip().encode("utf-8"))


# --- parameter helpers -------------------------------------------------------------------


def _int_param(params: dict[str, Any], name: str) -> int:
    value = params.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _invalid_request()
    if isinstance(value, float) and not value.is_integer():
        raise _invalid_request()
    return int(value)


def _id_param(params: dict[str, Any]) -> str:
    value = params.get("id")
    if not isinstance(value, str) or not value.strip() or len(value) > 64:
        raise _invalid_request()
    return value.strip()


def _amount_param(params: dict[str, Any]) -> int:
    amount = _int_param(params, "amount")
    if amount <= 0:
        raise _invalid_amount()
    return amount


def _order(db: Session, params: dict[str, Any]) -> Payment:
    account = params.get("account")
    if not isinstance(account, dict):
        raise _invalid_request()
    raw = account.get(ACCOUNT_FIELD)
    order_id: int | None = None
    if isinstance(raw, int) and not isinstance(raw, bool):
        order_id = raw
    elif isinstance(raw, str) and raw.strip().isdigit():
        order_id = int(raw.strip())
    if order_id is None or not 1 <= order_id <= _MAX_ID:
        raise _order_not_found()
    payment = db.get(Payment, order_id)
    if payment is None:
        raise _order_not_found()
    return payment


def _check_payable(db: Session, payment: Payment, amount: int) -> None:
    if amount != payment.amount * 100:
        raise _invalid_amount()
    if not can_still_be_paid(db, payment):
        raise _order_unavailable()


def _find(db: Session, payme_id: str) -> PaymeTransaction | None:
    return db.execute(
        select(PaymeTransaction).where(PaymeTransaction.payme_id == payme_id)
    ).scalar_one_or_none()


def _find_or_fail(db: Session, params: dict[str, Any]) -> PaymeTransaction:
    transaction = _find(db, _id_param(params))
    if transaction is None:
        raise _transaction_not_found()
    return transaction


def _expired(transaction: PaymeTransaction) -> bool:
    return now_ms() - transaction.create_time > TIMEOUT_MS


def _cancel(transaction: PaymeTransaction, reason: int) -> None:
    transaction.state = STATE_CANCELLED
    transaction.reason = reason
    transaction.cancel_time = now_ms()


def _fiscal_detail(payment: Payment) -> dict[str, Any] | None:
    if not (settings.PAYME_IKPU_CODE.strip() and settings.PAYME_PACKAGE_CODE.strip()):
        return None
    return {
        "receipt_type": 0,
        "items": [
            {
                "title": payment.course.title,
                "price": payment.amount * 100,
                "count": 1,
                "code": settings.PAYME_IKPU_CODE.strip(),
                "package_code": settings.PAYME_PACKAGE_CODE.strip(),
                "vat_percent": settings.PAYME_VAT_PERCENT,
            }
        ],
    }


# --- methods -----------------------------------------------------------------------------


def check_perform_transaction(db: Session, params: dict[str, Any]) -> dict[str, Any]:
    amount = _amount_param(params)
    payment = _order(db, params)
    _check_payable(db, payment, amount)
    result: dict[str, Any] = {"allow": True}
    detail = _fiscal_detail(payment)
    if detail is not None:
        result["detail"] = detail
    return result


def create_transaction(db: Session, params: dict[str, Any]) -> dict[str, Any]:
    payme_id = _id_param(params)
    payme_time = _int_param(params, "time")
    amount = _amount_param(params)
    transaction = _find(db, payme_id)
    if transaction is not None:
        # Payme repeats requests: answer with the transaction created the first time.
        if transaction.state != STATE_CREATED:
            raise _cannot_perform()
        if _expired(transaction):
            _cancel(transaction, REASON_TIMEOUT)
            db.commit()
            raise _cannot_perform()
        return _created(transaction)

    payment = _order(db, params)
    _check_payable(db, payment, amount)
    if now_ms() - payme_time > TIMEOUT_MS:
        raise _cannot_perform()
    active = db.execute(
        select(PaymeTransaction).where(
            PaymeTransaction.payment_id == payment.id,
            PaymeTransaction.state == STATE_CREATED,
        )
    ).scalars()
    for other in active:
        if not _expired(other):
            raise _order_busy()
        _cancel(other, REASON_TIMEOUT)
    transaction = PaymeTransaction(
        payme_id=payme_id,
        payment_id=payment.id,
        amount=amount,
        payme_time=payme_time,
        create_time=now_ms(),
        state=STATE_CREATED,
    )
    db.add(transaction)
    payment.provider = "payme"
    db.commit()
    return _created(transaction)


def _created(transaction: PaymeTransaction) -> dict[str, Any]:
    return {
        "create_time": transaction.create_time,
        "transaction": str(transaction.id),
        "state": transaction.state,
    }


def perform_transaction(db: Session, params: dict[str, Any]) -> dict[str, Any]:
    transaction = _find_or_fail(db, params)
    if transaction.state == STATE_CREATED:
        if _expired(transaction):
            _cancel(transaction, REASON_TIMEOUT)
            db.commit()
            raise _cannot_perform()
        payment = transaction.payment
        if payment.status == PaymentStatus.paid or is_enrolled(
            db, payment.user_id, payment.course_id
        ):
            # Paid meanwhile through another gateway: refuse so the buyer is not charged twice.
            raise _cannot_perform()
        transaction.state = STATE_PERFORMED
        transaction.perform_time = now_ms()
        settle_payment(db, payment, "payme", amount=transaction.amount // 100)
        db.commit()
    elif transaction.state != STATE_PERFORMED:
        raise _cannot_perform()
    return {
        "transaction": str(transaction.id),
        "perform_time": transaction.perform_time,
        "state": transaction.state,
    }


def cancel_transaction(db: Session, params: dict[str, Any]) -> dict[str, Any]:
    transaction = _find_or_fail(db, params)
    reason = _int_param(params, "reason")
    if transaction.state == STATE_CREATED:
        # The payment itself stays pending so the buyer can try again.
        _cancel(transaction, reason)
        db.commit()
    elif transaction.state == STATE_PERFORMED:
        # Refund initiated from the Payme cabinet: money goes back, access is revoked.
        transaction.state = STATE_CANCELLED_AFTER_PERFORM
        transaction.reason = reason
        transaction.cancel_time = now_ms()
        refund_payment(db, transaction.payment)
        db.commit()
    return {
        "transaction": str(transaction.id),
        "cancel_time": transaction.cancel_time,
        "state": transaction.state,
    }


def check_transaction(db: Session, params: dict[str, Any]) -> dict[str, Any]:
    transaction = _find_or_fail(db, params)
    return {
        "create_time": transaction.create_time,
        "perform_time": transaction.perform_time,
        "cancel_time": transaction.cancel_time,
        "transaction": str(transaction.id),
        "state": transaction.state,
        "reason": transaction.reason,
    }


def get_statement(db: Session, params: dict[str, Any]) -> dict[str, Any]:
    start = _int_param(params, "from")
    end = _int_param(params, "to")
    transactions = db.execute(
        select(PaymeTransaction)
        .where(PaymeTransaction.payme_time >= start, PaymeTransaction.payme_time <= end)
        .order_by(PaymeTransaction.payme_time, PaymeTransaction.id)
    ).scalars()
    return {
        "transactions": [
            {
                "id": transaction.payme_id,
                "time": transaction.payme_time,
                "amount": transaction.amount,
                "account": {ACCOUNT_FIELD: str(transaction.payment_id)},
                "create_time": transaction.create_time,
                "perform_time": transaction.perform_time,
                "cancel_time": transaction.cancel_time,
                "transaction": str(transaction.id),
                "state": transaction.state,
                "reason": transaction.reason,
            }
            for transaction in transactions
        ]
    }


def set_fiscal_data(db: Session, params: dict[str, Any]) -> dict[str, Any]:
    payme_id = params.get("id")
    if not isinstance(payme_id, str) or not payme_id.strip():
        raise PaymeError(-32602, "id")
    kind = params.get("type")
    if kind not in ("PERFORM", "CANCEL"):
        raise PaymeError(-32602, "type")
    fiscal_data = params.get("fiscal_data")
    if not isinstance(fiscal_data, dict):
        raise PaymeError(-32602, "fiscal_data")
    transaction = _find(db, payme_id.strip())
    if transaction is None:
        raise PaymeError(
            -32001,
            _text("Chek topilmadi", "Чек с таким id не найден", "Receipt not found"),
        )
    stored = json.dumps(fiscal_data, ensure_ascii=False)
    if kind == "PERFORM":
        transaction.fiscal_perform = stored
    else:
        transaction.fiscal_cancel = stored
    db.commit()
    return {"success": True}


METHODS: dict[str, Callable[[Session, dict[str, Any]], dict[str, Any]]] = {
    "CheckPerformTransaction": check_perform_transaction,
    "CreateTransaction": create_transaction,
    "PerformTransaction": perform_transaction,
    "CancelTransaction": cancel_transaction,
    "CheckTransaction": check_transaction,
    "GetStatement": get_statement,
    "SetFiscalData": set_fiscal_data,
}
