"""Provider-side transactions for CLICK and Payme, linked to our `payments` rows."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, PkCreatedMixin

if TYPE_CHECKING:
    from app.models.payment import Payment


class ClickTransaction(PkCreatedMixin, Base):
    """One CLICK SHOP API transaction: created by Prepare, settled or cancelled by Complete.

    Our row id is the `merchant_prepare_id` / `merchant_confirm_id` we hand back to CLICK.
    """

    __tablename__ = "click_transactions"

    click_trans_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    click_paydoc_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("payments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Whole so'm, as quoted to CLICK.
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    # prepared -> completed | cancelled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="prepared")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    payment: Mapped["Payment"] = relationship()


class PaymeTransaction(PkCreatedMixin, Base):
    """One Payme Merchant API transaction. Times are Payme-style milliseconds since the epoch."""

    __tablename__ = "payme_transactions"

    payme_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("payments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Tiyin (1 so'm = 100 tiyin).
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # When Payme created the transaction (CreateTransaction `time`); GetStatement filters on it.
    payme_time: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    create_time: Mapped[int] = mapped_column(BigInteger, nullable=False)
    perform_time: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cancel_time: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    # 1 created, 2 performed, -1 cancelled before perform, -2 cancelled after perform.
    state: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reason: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # SetFiscalData payloads (JSON text) for the sale and the refund receipts.
    fiscal_perform: Mapped[str | None] = mapped_column(Text, nullable=True)
    fiscal_cancel: Mapped[str | None] = mapped_column(Text, nullable=True)

    payment: Mapped["Payment"] = relationship()
