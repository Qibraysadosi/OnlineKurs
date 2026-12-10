"""Settling and refunding payments: shared by the test checkout, the gateways and the admin panel."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models import Payment, PaymentStatus
from app.services.access import is_enrolled
from app.services.enrollments import ensure_enrollment, remove_enrollment


def can_still_be_paid(db: Session, payment: Payment) -> bool:
    """A gateway may charge for this payment: it is pending and the buyer has no access yet."""
    return payment.status == PaymentStatus.pending and not is_enrolled(
        db, payment.user_id, payment.course_id
    )


def settle_payment(
    db: Session, payment: Payment, provider: str, amount: int | None = None
) -> None:
    """Mark the payment paid through `provider` and grant course access. Does not commit."""
    payment.status = PaymentStatus.paid
    payment.provider = provider
    if amount is not None:
        payment.amount = amount
    if payment.paid_at is None:
        payment.paid_at = utcnow()
    ensure_enrollment(db, payment.user_id, payment.course_id)


def refund_payment(db: Session, payment: Payment) -> None:
    """Mark the payment refunded and revoke access unless another paid payment still covers
    the course. Does not commit."""
    payment.status = PaymentStatus.refunded
    other_paid = db.execute(
        select(Payment.id).where(
            Payment.user_id == payment.user_id,
            Payment.course_id == payment.course_id,
            Payment.id != payment.id,
            Payment.status == PaymentStatus.paid,
        )
    ).first()
    if other_paid is None:
        remove_enrollment(db, payment.user_id, payment.course_id)
