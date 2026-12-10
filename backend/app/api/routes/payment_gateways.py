"""Real payment gateways: provider discovery, checkout redirects, payment status and the
CLICK / Payme server-to-server callbacks."""

import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app.api.common import IdPath, bad_request, conflict, forbidden, get_payment_or_404
from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.models import Payment, PaymentStatus
from app.schemas.payment import CheckoutRedirect, CheckoutStart, PaymentOut, PaymentProviders
from app.services import gateways
from app.services.access import is_enrolled
from app.services.catalog import payment_out
from app.services.gateways import click, payme

router = APIRouter(tags=["payments"])

NOT_PAYMENT_OWNER = "Bu to'lov sizga tegishli emas"


def _own_payment(db: DbSession, payment_id: int, user: CurrentUser) -> Payment:
    payment = get_payment_or_404(db, payment_id)
    if payment.user_id != user.id:
        raise forbidden(NOT_PAYMENT_OWNER)
    return payment


@router.get("/payments/providers", response_model=PaymentProviders)
def payment_providers() -> PaymentProviders:
    return PaymentProviders(
        providers=gateways.enabled_providers(), test_mode=settings.payments_test_mode
    )


@router.get("/payments/{payment_id}", response_model=PaymentOut)
def get_payment(payment_id: IdPath, db: DbSession, user: CurrentUser) -> PaymentOut:
    """The buyer's own payment; the return page polls this until the gateway settles it."""
    return payment_out(db, _own_payment(db, payment_id, user))


@router.post("/payments/{payment_id}/checkout", response_model=CheckoutRedirect)
def start_checkout(
    payment_id: IdPath, payload: CheckoutStart, db: DbSession, user: CurrentUser
) -> CheckoutRedirect:
    """Point a pending payment at CLICK or Payme and return the URL to send the buyer to."""
    payment = _own_payment(db, payment_id, user)
    if payload.provider not in gateways.enabled_providers():
        raise bad_request("Bu to'lov tizimi hozircha ulanmagan")
    if payment.status == PaymentStatus.paid:
        raise conflict("Bu to'lov allaqachon amalga oshirilgan")
    if payment.status != PaymentStatus.pending:
        raise conflict("Bu to'lov bekor qilingan, kurs sahifasidan qaytadan boshlang")
    if is_enrolled(db, payment.user_id, payment.course_id):
        payment.status = PaymentStatus.failed
        db.commit()
        raise conflict("Siz bu kursga allaqachon yozilgansiz")
    price = payment.course.price
    if price <= 0:
        raise bad_request("Bu kurs bepul, to'g'ridan-to'g'ri yozilishingiz mumkin")
    # Quote what the course costs now; the gateway charges exactly this amount.
    payment.amount = price
    payment.provider = payload.provider
    db.commit()
    db.refresh(payment)
    return CheckoutRedirect(
        payment=payment_out(db, payment),
        redirect_url=gateways.checkout_url(payload.provider, payment),
    )


async def _callback_fields(request: Request) -> dict[str, str]:
    """CLICK posts form fields; accept a JSON object too."""
    if "application/json" in request.headers.get("content-type", ""):
        try:
            data: Any = json.loads(await request.body())
        except ValueError:
            return {}
        if not isinstance(data, dict):
            return {}
        return {str(key): "" if value is None else str(value) for key, value in data.items()}
    form = await request.form()
    return {key: value for key, value in form.items() if isinstance(value, str)}


@router.post("/payments/click/prepare", include_in_schema=False)
async def click_prepare(request: Request, db: DbSession) -> JSONResponse:
    fields = await _callback_fields(request)
    return JSONResponse(await run_in_threadpool(click.handle, db, fields, click.PREPARE))


@router.post("/payments/click/complete", include_in_schema=False)
async def click_complete(request: Request, db: DbSession) -> JSONResponse:
    fields = await _callback_fields(request)
    return JSONResponse(await run_in_threadpool(click.handle, db, fields, click.COMPLETE))


@router.post("/payments/payme", include_in_schema=False)
async def payme_merchant_api(request: Request, db: DbSession) -> JSONResponse:
    body = await request.body()
    reply = await run_in_threadpool(
        payme.handle, db, body, request.headers.get("authorization")
    )
    return JSONResponse(reply)
