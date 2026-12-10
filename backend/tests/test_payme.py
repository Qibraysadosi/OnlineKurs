"""Payme Merchant API: auth, JSON-RPC errors and the transaction state machine."""

import base64
import itertools

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Enrollment, Payment, PaymentStatus, PaymeTransaction, User
from app.services.gateways import payme
from tests.conftest import create_course, login

KEY = "payme-test-key"
PRICE = 200_000
TIYIN = PRICE * 100
_ids = itertools.count(1)


@pytest.fixture(autouse=True)
def _payme_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PAYME_MERCHANT_ID", "5e730e8e0b852a417aa49ceb")
    monkeypatch.setattr(settings, "PAYME_KEY", KEY)


def _auth(key: str = KEY) -> dict[str, str]:
    token = base64.b64encode(f"Paycom:{key}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def rpc(client: TestClient, method: str, params: dict, key: str = KEY) -> dict:
    response = client.post(
        "/api/payments/payme",
        json={"jsonrpc": "2.0", "id": next(_ids), "method": method, "params": params},
        headers=_auth(key),
    )
    assert response.status_code == 200
    return response.json()


def _pending_payment(client: TestClient, db: Session, teacher: User, student: User) -> Payment:
    course = create_course(db, teacher, title="Payme kursi", price=PRICE)
    response = client.post(
        "/api/payments", json={"course_id": course.id}, headers=login(client, student.email)
    )
    assert response.status_code == 201, response.text
    return db.get(Payment, response.json()["id"])


def _create(client: TestClient, payment_id: int, payme_id: str, amount: int = TIYIN,
            time_ms: int | None = None) -> dict:
    return rpc(client, "CreateTransaction", {
        "id": payme_id,
        "time": time_ms if time_ms is not None else payme.now_ms(),
        "amount": amount,
        "account": {"order_id": str(payment_id)},
    })


def test_auth_is_required(client: TestClient, db: Session, teacher: User, student: User) -> None:
    payment = _pending_payment(client, db, teacher, student)
    params = {"amount": TIYIN, "account": {"order_id": str(payment.id)}}
    assert rpc(client, "CheckPerformTransaction", params, key="wrong")["error"]["code"] == -32504
    response = client.post("/api/payments/payme", json={"id": 1, "method": "CheckTransaction",
                                                        "params": {"id": "x"}})
    assert response.status_code == 200
    assert response.json()["error"]["code"] == -32504


def test_unconfigured_payme_rejects_everything(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PAYME_KEY", "")
    reply = rpc(client, "CheckTransaction", {"id": "abc"}, key="")
    assert reply["error"]["code"] == -32504


def test_protocol_errors(client: TestClient) -> None:
    bad_json = client.post("/api/payments/payme", content=b"{not json", headers=_auth())
    assert bad_json.status_code == 200
    assert bad_json.json()["error"]["code"] == -32700

    unknown = rpc(client, "ChangePassword", {"password": "x"})
    assert unknown["error"]["code"] == -32601
    assert unknown["error"]["data"] == "ChangePassword"

    missing = client.post("/api/payments/payme", json={"id": 7, "method": "CheckTransaction"},
                          headers=_auth())
    assert missing.json() == {"jsonrpc": "2.0", "id": 7, "error": missing.json()["error"]}
    assert missing.json()["error"]["code"] == -32600
    assert set(missing.json()["error"]["message"]) == {"uz", "ru", "en"}


def test_check_perform_transaction(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    ok = rpc(client, "CheckPerformTransaction", {"amount": TIYIN, "account": {"order_id": str(payment.id)}})
    assert ok["result"] == {"allow": True}

    wrong_amount = rpc(client, "CheckPerformTransaction",
                       {"amount": TIYIN - 100, "account": {"order_id": str(payment.id)}})
    assert wrong_amount["error"]["code"] == -31001

    missing_order = rpc(client, "CheckPerformTransaction",
                        {"amount": TIYIN, "account": {"order_id": "987654"}})
    assert missing_order["error"]["code"] == -31050
    assert missing_order["error"]["data"] == "order_id"

    garbage = rpc(client, "CheckPerformTransaction", {"amount": TIYIN, "account": {"order_id": "x1"}})
    assert garbage["error"]["code"] == -31050


def test_fiscal_detail_is_sent_when_configured(
    client: TestClient, db: Session, teacher: User, student: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PAYME_IKPU_CODE", "10305008002000000")
    monkeypatch.setattr(settings, "PAYME_PACKAGE_CODE", "1545643")
    monkeypatch.setattr(settings, "PAYME_VAT_PERCENT", 12)
    payment = _pending_payment(client, db, teacher, student)
    result = rpc(client, "CheckPerformTransaction",
                 {"amount": TIYIN, "account": {"order_id": payment.id}})["result"]
    assert result["allow"] is True
    item = result["detail"]["items"][0]
    assert result["detail"]["receipt_type"] == 0
    assert item == {"title": "Payme kursi", "price": TIYIN, "count": 1, "code": "10305008002000000",
                    "package_code": "1545643", "vat_percent": 12}


def test_full_happy_path_create_perform(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    created = _create(client, payment.id, "pm-0001")["result"]
    assert created["state"] == 1
    assert created["transaction"].isdigit()

    # Payme sends every mutating call twice: the answer must not change.
    assert _create(client, payment.id, "pm-0001")["result"] == created

    checked = rpc(client, "CheckTransaction", {"id": "pm-0001"})["result"]
    assert checked == {"create_time": created["create_time"], "perform_time": 0, "cancel_time": 0,
                       "transaction": created["transaction"], "state": 1, "reason": None}

    performed = rpc(client, "PerformTransaction", {"id": "pm-0001"})["result"]
    assert performed["state"] == 2 and performed["perform_time"] > 0
    assert rpc(client, "PerformTransaction", {"id": "pm-0001"})["result"] == performed

    db.expire_all()
    settled = db.get(Payment, payment.id)
    assert settled.status == PaymentStatus.paid
    assert settled.provider == "payme"
    assert db.query(Enrollment).filter_by(user_id=student.id, course_id=settled.course_id).count() == 1

    # The order is closed now.
    again = rpc(client, "CheckPerformTransaction", {"amount": TIYIN, "account": {"order_id": str(payment.id)}})
    assert again["error"]["code"] == -31051


def test_second_transaction_for_same_order_is_refused(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    assert _create(client, payment.id, "pm-a")["result"]["state"] == 1
    busy = _create(client, payment.id, "pm-b")
    assert busy["error"]["code"] == -31008


def test_cancel_before_perform_keeps_order_open(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    _create(client, payment.id, "pm-c1")
    cancelled = rpc(client, "CancelTransaction", {"id": "pm-c1", "reason": 3})["result"]
    assert cancelled["state"] == -1 and cancelled["cancel_time"] > 0
    assert rpc(client, "CancelTransaction", {"id": "pm-c1", "reason": 3})["result"] == cancelled
    assert rpc(client, "PerformTransaction", {"id": "pm-c1"})["error"]["code"] == -31008
    assert rpc(client, "CheckTransaction", {"id": "pm-c1"})["result"]["reason"] == 3

    db.expire_all()
    assert db.get(Payment, payment.id).status == PaymentStatus.pending
    # The buyer can pay with a new transaction.
    assert _create(client, payment.id, "pm-c2")["result"]["state"] == 1


def test_cancel_after_perform_refunds_and_revokes_access(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    _create(client, payment.id, "pm-r1")
    rpc(client, "PerformTransaction", {"id": "pm-r1"})
    refunded = rpc(client, "CancelTransaction", {"id": "pm-r1", "reason": 5})["result"]
    assert refunded["state"] == -2
    assert rpc(client, "CancelTransaction", {"id": "pm-r1", "reason": 5})["result"] == refunded

    db.expire_all()
    assert db.get(Payment, payment.id).status == PaymentStatus.refunded
    assert db.query(Enrollment).filter_by(user_id=student.id).count() == 0


def test_timeout_cancels_created_transaction(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    _create(client, payment.id, "pm-t1")
    transaction = db.query(PaymeTransaction).filter_by(payme_id="pm-t1").one()
    transaction.create_time -= payme.TIMEOUT_MS + 1
    db.commit()

    assert rpc(client, "PerformTransaction", {"id": "pm-t1"})["error"]["code"] == -31008
    checked = rpc(client, "CheckTransaction", {"id": "pm-t1"})["result"]
    assert checked["state"] == -1 and checked["reason"] == 4
    # A stale Payme `time` is refused outright.
    stale = _create(client, payment.id, "pm-t2", time_ms=payme.now_ms() - payme.TIMEOUT_MS - 1000)
    assert stale["error"]["code"] == -31008


def test_expired_active_transaction_does_not_block_a_new_one(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    _create(client, payment.id, "pm-e1")
    old = db.query(PaymeTransaction).filter_by(payme_id="pm-e1").one()
    old.create_time -= payme.TIMEOUT_MS + 1
    db.commit()
    assert _create(client, payment.id, "pm-e2")["result"]["state"] == 1
    db.expire_all()
    assert db.query(PaymeTransaction).filter_by(payme_id="pm-e1").one().state == -1


def test_perform_refused_when_paid_elsewhere(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    _create(client, payment.id, "pm-x1")
    # Meanwhile the buyer paid with the test checkout (development mode).
    headers = login(client, student.email)
    assert client.post(f"/api/payments/{payment.id}/confirm", headers=headers).status_code == 200
    assert rpc(client, "PerformTransaction", {"id": "pm-x1"})["error"]["code"] == -31008


def test_unknown_transaction(client: TestClient) -> None:
    for method in ("PerformTransaction", "CheckTransaction"):
        assert rpc(client, method, {"id": "nope"})["error"]["code"] == -31003
    assert rpc(client, "CancelTransaction", {"id": "nope", "reason": 1})["error"]["code"] == -31003


def test_get_statement_and_fiscal_data(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    start = payme.now_ms()
    _create(client, payment.id, "pm-s1", time_ms=start + 10)
    statement = rpc(client, "GetStatement", {"from": start, "to": start + 1000})["result"]
    assert [item["id"] for item in statement["transactions"]] == ["pm-s1"]
    item = statement["transactions"][0]
    assert item["account"] == {"order_id": str(payment.id)}
    assert item["amount"] == TIYIN and item["state"] == 1
    assert rpc(client, "GetStatement", {"from": 0, "to": start})["result"] == {"transactions": []}

    fiscal = {"receipt_id": 1, "status_code": 0, "message": "ok", "terminal_id": "T1",
              "fiscal_sign": "S", "qr_code_url": "https://ofd.soliq.uz/check", "date": "20261210120000"}
    stored = rpc(client, "SetFiscalData", {"id": "pm-s1", "type": "PERFORM", "fiscal_data": fiscal})
    assert stored["result"] == {"success": True}
    assert rpc(client, "SetFiscalData", {"id": "nope", "type": "PERFORM", "fiscal_data": fiscal})[
        "error"]["code"] == -32001
    assert rpc(client, "SetFiscalData", {"id": "pm-s1", "type": "X", "fiscal_data": fiscal})[
        "error"]["code"] == -32602
