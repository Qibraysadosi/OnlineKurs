"""Checkout API around the gateways: provider discovery, redirects, status, test-mode gating."""

import base64
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Payment, PaymentStatus, User, UserRole
from tests.conftest import create_course, create_user, login

PRICE = 99_000


@pytest.fixture()
def gateways_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CLICK_SERVICE_ID", "111")
    monkeypatch.setattr(settings, "CLICK_MERCHANT_ID", "222")
    monkeypatch.setattr(settings, "CLICK_SECRET_KEY", "secret")
    monkeypatch.setattr(settings, "CLICK_MERCHANT_USER_ID", "333")
    monkeypatch.setattr(settings, "PAYME_MERCHANT_ID", "merchant-abc")
    monkeypatch.setattr(settings, "PAYME_KEY", "key")
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://onlinekurs.uz")


def _payment(client: TestClient, db: Session, teacher: User, student: User) -> tuple[Payment, dict]:
    course = create_course(db, teacher, title="Checkout kursi", price=PRICE)
    headers = login(client, student.email)
    response = client.post("/api/payments", json={"course_id": course.id}, headers=headers)
    assert response.status_code == 201, response.text
    return db.get(Payment, response.json()["id"]), headers


def test_providers_reflect_configuration(client: TestClient, gateways_on: None,
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    assert client.get("/api/payments/providers").json() == {
        "providers": ["click", "payme"], "test_mode": True,
    }
    monkeypatch.setattr(settings, "PAYME_KEY", "")
    monkeypatch.setattr(settings, "PAYMENTS_TEST_MODE", False)
    assert client.get("/api/payments/providers").json() == {"providers": ["click"], "test_mode": False}


def test_no_gateways_by_default(client: TestClient) -> None:
    assert client.get("/api/payments/providers").json() == {"providers": [], "test_mode": True}


def test_click_checkout_redirect(client: TestClient, db: Session, teacher: User, student: User,
                                 gateways_on: None) -> None:
    payment, headers = _payment(client, db, teacher, student)
    response = client.post(f"/api/payments/{payment.id}/checkout", json={"provider": "click"},
                           headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["payment"]["provider"] == "click"
    url = urlsplit(body["redirect_url"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://my.click.uz/services/pay"
    assert parse_qs(url.query) == {
        "service_id": ["111"], "merchant_id": ["222"], "amount": [str(PRICE)],
        "transaction_param": [str(payment.id)], "merchant_user_id": ["333"],
        "return_url": [f"https://onlinekurs.uz/payments/{payment.id}"],
    }


def test_payme_checkout_redirect(client: TestClient, db: Session, teacher: User, student: User,
                                 gateways_on: None) -> None:
    payment, headers = _payment(client, db, teacher, student)
    response = client.post(f"/api/payments/{payment.id}/checkout", json={"provider": "payme"},
                           headers=headers)
    assert response.status_code == 200, response.text
    url = response.json()["redirect_url"]
    assert url.startswith("https://checkout.paycom.uz/")
    decoded = base64.b64decode(url.rsplit("/", 1)[1]).decode()
    assert decoded == (f"m=merchant-abc;ac.order_id={payment.id};a={PRICE * 100};l=uz;"
                       f"c=https://onlinekurs.uz/payments/{payment.id}")


def test_checkout_requotes_price_and_validates(
    client: TestClient, db: Session, teacher: User, student: User, gateways_on: None
) -> None:
    payment, headers = _payment(client, db, teacher, student)
    payment.course.price = 120_000
    db.commit()
    response = client.post(f"/api/payments/{payment.id}/checkout", json={"provider": "click"},
                           headers=headers)
    assert response.json()["payment"]["amount"] == 120_000

    bad = client.post(f"/api/payments/{payment.id}/checkout", json={"provider": "uzcard"},
                      headers=headers)
    assert bad.status_code == 422

    other = create_user(db, "other@test.uz", UserRole.student)
    foreign = client.post(f"/api/payments/{payment.id}/checkout", json={"provider": "click"},
                          headers=login(client, other.email))
    assert foreign.status_code == 403


def test_checkout_refuses_disabled_provider_and_closed_payments(
    client: TestClient, db: Session, teacher: User, student: User
) -> None:
    payment, headers = _payment(client, db, teacher, student)
    disabled = client.post(f"/api/payments/{payment.id}/checkout", json={"provider": "payme"},
                           headers=headers)
    assert disabled.status_code == 400

    payment.status = PaymentStatus.failed
    db.commit()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "PAYME_MERCHANT_ID", "m")
        patch.setattr(settings, "PAYME_KEY", "k")
        closed = client.post(f"/api/payments/{payment.id}/checkout", json={"provider": "payme"},
                             headers=headers)
    assert closed.status_code == 409


def test_get_own_payment(client: TestClient, db: Session, teacher: User, student: User) -> None:
    payment, headers = _payment(client, db, teacher, student)
    response = client.get(f"/api/payments/{payment.id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "pending"
    assert response.json()["provider"] == ""

    other = create_user(db, "spy@test.uz", UserRole.student)
    assert client.get(f"/api/payments/{payment.id}", headers=login(client, other.email)).status_code == 403
    assert client.get("/api/payments/999999", headers=headers).status_code == 404
    assert client.get(f"/api/payments/{payment.id}").status_code == 401


def test_test_checkout_is_disabled_when_test_mode_off(
    client: TestClient, db: Session, teacher: User, student: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    payment, headers = _payment(client, db, teacher, student)
    monkeypatch.setattr(settings, "PAYMENTS_TEST_MODE", False)
    response = client.post(f"/api/payments/{payment.id}/confirm", headers=headers)
    assert response.status_code == 403
    db.expire_all()
    assert db.get(Payment, payment.id).status == PaymentStatus.pending


def test_test_mode_defaults_to_off_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "PAYMENTS_TEST_MODE", None)
    assert settings.payments_test_mode is False
    monkeypatch.setattr(settings, "PAYMENTS_TEST_MODE", True)
    assert settings.payments_test_mode is True


def test_mock_confirm_records_provider(client: TestClient, db: Session, teacher: User,
                                       student: User) -> None:
    payment, headers = _payment(client, db, teacher, student)
    response = client.post(f"/api/payments/{payment.id}/confirm", headers=headers)
    assert response.status_code == 200
    assert response.json()["provider"] == "mock"
    assert response.json()["status"] == "paid"
