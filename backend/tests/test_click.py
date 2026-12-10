"""CLICK SHOP API callbacks: signature, Prepare/Complete state machine, idempotency."""

import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import ClickTransaction, Enrollment, Payment, PaymentStatus, User
from tests.conftest import create_course, login

SERVICE_ID = "12345"
SECRET = "click-secret-key"
PRICE = 150_000


@pytest.fixture(autouse=True)
def _click_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CLICK_SERVICE_ID", SERVICE_ID)
    monkeypatch.setattr(settings, "CLICK_MERCHANT_ID", "777")
    monkeypatch.setattr(settings, "CLICK_SECRET_KEY", SECRET)


def _pending_payment(client: TestClient, db: Session, teacher: User, student: User) -> Payment:
    course = create_course(db, teacher, title="Pullik kurs", price=PRICE)
    headers = login(client, student.email)
    response = client.post("/api/payments", json={"course_id": course.id}, headers=headers)
    assert response.status_code == 201, response.text
    return db.get(Payment, response.json()["id"])


def _signed(action: int, payment_id: int, *, click_trans_id: str = "900001", amount: str | None = None,
            prepare_id: str = "", error: int = 0, secret: str = SECRET) -> dict[str, str]:
    fields = {
        "click_trans_id": click_trans_id,
        "service_id": SERVICE_ID,
        "click_paydoc_id": "5550001",
        "merchant_trans_id": str(payment_id),
        "amount": amount if amount is not None else f"{PRICE}.00",
        "action": str(action),
        "error": str(error),
        "error_note": "Success" if error == 0 else "Card error",
        "sign_time": "2026-12-10 12:00:00",
    }
    if action == 1:
        fields["merchant_prepare_id"] = prepare_id
    raw = (
        fields["click_trans_id"] + fields["service_id"] + secret + fields["merchant_trans_id"]
        + (prepare_id if action == 1 else "") + fields["amount"] + fields["action"]
        + fields["sign_time"]
    )
    fields["sign_string"] = hashlib.md5(raw.encode()).hexdigest()
    return fields


def _prepare(client: TestClient, fields: dict[str, str]) -> dict:
    response = client.post("/api/payments/click/prepare", data=fields)
    assert response.status_code == 200
    return response.json()


def _complete(client: TestClient, fields: dict[str, str]) -> dict:
    response = client.post("/api/payments/click/complete", data=fields)
    assert response.status_code == 200
    return response.json()


def test_prepare_then_complete_settles_payment_and_enrolls(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)

    prepared = _prepare(client, _signed(0, payment.id))
    assert prepared["error"] == 0, prepared
    assert prepared["click_trans_id"] == 900001
    assert prepared["merchant_trans_id"] == str(payment.id)
    prepare_id = prepared["merchant_prepare_id"]
    db.expire_all()
    assert db.get(Payment, payment.id).status == PaymentStatus.pending

    completed = _complete(client, _signed(1, payment.id, prepare_id=str(prepare_id)))
    assert completed["error"] == 0, completed
    assert completed["merchant_confirm_id"] == prepare_id

    db.expire_all()
    settled = db.get(Payment, payment.id)
    assert settled.status == PaymentStatus.paid
    assert settled.provider == "click"
    assert settled.paid_at is not None
    assert db.query(Enrollment).filter_by(user_id=student.id, course_id=settled.course_id).count() == 1
    assert db.get(ClickTransaction, prepare_id).status == "completed"

    # CLICK may repeat Complete: same answer, no second settlement.
    again = _complete(client, _signed(1, payment.id, prepare_id=str(prepare_id)))
    assert again["error"] == 0 and again["merchant_confirm_id"] == prepare_id


def test_bad_signature_is_rejected_without_side_effects(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    reply = _prepare(client, _signed(0, payment.id, secret="wrong-secret"))
    assert reply["error"] == -1
    assert db.query(ClickTransaction).count() == 0

    # A forged "payment failed" Complete must not touch anything either.
    prepared = _prepare(client, _signed(0, payment.id))
    forged = _signed(1, payment.id, prepare_id=str(prepared["merchant_prepare_id"]), error=-5017,
                     secret="wrong-secret")
    assert _complete(client, forged)["error"] == -1
    db.expire_all()
    assert db.get(ClickTransaction, prepared["merchant_prepare_id"]).status == "prepared"


def test_wrong_amount_unknown_order_and_wrong_action(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    assert _prepare(client, _signed(0, payment.id, amount="1000.00"))["error"] == -2
    assert _prepare(client, _signed(0, 999_999))["error"] == -5
    assert _prepare(client, _signed(0, payment.id) | {"merchant_trans_id": "abc"})["error"] in (-1, -5)
    # A Complete payload sent to the prepare URL: action does not match the endpoint.
    assert _prepare(client, _signed(1, payment.id, prepare_id="1"))["error"] == -3


def test_missing_fields_and_unconfigured_click(
    client: TestClient, db: Session, teacher: User, student: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    fields = _signed(0, payment.id)
    del fields["sign_time"]
    assert _prepare(client, fields)["error"] == -8

    monkeypatch.setattr(settings, "CLICK_SECRET_KEY", "")
    unsigned = _signed(0, payment.id, secret="")
    assert _prepare(client, unsigned)["error"] == -1


def test_click_reports_failure_then_buyer_can_retry(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    first = _prepare(client, _signed(0, payment.id, click_trans_id="1001"))
    failed = _complete(client, _signed(1, payment.id, click_trans_id="1001",
                                       prepare_id=str(first["merchant_prepare_id"]), error=-5017))
    assert failed["error"] == -9
    db.expire_all()
    assert db.get(Payment, payment.id).status == PaymentStatus.pending
    assert db.get(ClickTransaction, first["merchant_prepare_id"]).status == "cancelled"

    second = _prepare(client, _signed(0, payment.id, click_trans_id="1002"))
    assert second["error"] == 0
    done = _complete(client, _signed(1, payment.id, click_trans_id="1002",
                                     prepare_id=str(second["merchant_prepare_id"])))
    assert done["error"] == 0
    db.expire_all()
    assert db.get(Payment, payment.id).status == PaymentStatus.paid


def test_complete_with_unknown_or_mismatched_prepare_id(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    prepared = _prepare(client, _signed(0, payment.id, click_trans_id="2001"))
    assert _complete(client, _signed(1, payment.id, click_trans_id="2001", prepare_id="424242"))["error"] == -6
    other = _signed(1, payment.id, click_trans_id="2002", prepare_id=str(prepared["merchant_prepare_id"]))
    assert _complete(client, other)["error"] == -6


def test_already_paid_order_is_refused(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    first = _prepare(client, _signed(0, payment.id, click_trans_id="3001"))
    second = _prepare(client, _signed(0, payment.id, click_trans_id="3002"))
    assert first["error"] == 0 and second["error"] == 0
    assert _complete(client, _signed(1, payment.id, click_trans_id="3001",
                                     prepare_id=str(first["merchant_prepare_id"])))["error"] == 0
    # The second CLICK transaction must not charge the buyer again.
    duplicate = _complete(client, _signed(1, payment.id, click_trans_id="3002",
                                          prepare_id=str(second["merchant_prepare_id"])))
    assert duplicate["error"] == -4
    # And a fresh Prepare for the paid order is refused up front.
    assert _prepare(client, _signed(0, payment.id, click_trans_id="3003"))["error"] == -4


def test_repeated_prepare_returns_same_prepare_id(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    first = _prepare(client, _signed(0, payment.id, click_trans_id="4001"))
    again = _prepare(client, _signed(0, payment.id, click_trans_id="4001"))
    assert first["error"] == 0 and again["error"] == 0
    assert first["merchant_prepare_id"] == again["merchant_prepare_id"]
    assert db.query(ClickTransaction).count() == 1


def test_json_callback_body_is_accepted(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment = _pending_payment(client, db, teacher, student)
    response = client.post("/api/payments/click/prepare", json=_signed(0, payment.id))
    assert response.status_code == 200
    assert response.json()["error"] == 0
