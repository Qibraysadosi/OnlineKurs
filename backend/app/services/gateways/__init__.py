"""Payment gateways (CLICK, Payme): which ones are configured and where to send the buyer."""

from app.core.config import settings
from app.models import Payment
from app.services.gateways import click, payme

CLICK = "click"
PAYME = "payme"


def enabled_providers() -> list[str]:
    providers: list[str] = []
    if settings.click_enabled:
        providers.append(CLICK)
    if settings.payme_enabled:
        providers.append(PAYME)
    return providers


def return_url(payment: Payment) -> str:
    """Frontend page the provider sends the buyer back to; it polls the payment status."""
    return f"{settings.frontend_base_url}/payments/{payment.id}"


def checkout_url(provider: str, payment: Payment) -> str:
    if provider == CLICK:
        return click.checkout_url(payment, return_url(payment))
    if provider == PAYME:
        return payme.checkout_url(payment, return_url(payment))
    raise ValueError(f"Unknown payment provider: {provider}")
