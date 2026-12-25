from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from app.core.config import Settings


def paise_to_rupees(paise: int) -> Decimal:
    return (Decimal(paise) / Decimal(100)).quantize(Decimal("0.01"))


def rupees_to_paise(rupees: int | Decimal) -> int:
    if isinstance(rupees, bool):
        raise ValueError("Boolean is not a valid monetary value.")
    return int((Decimal(str(rupees)) * Decimal(100)).to_integral_exact(rounding=ROUND_HALF_UP))


def calculate_line_total_paise(unit_price_paise: int, quantity: int) -> int:
    if unit_price_paise <= 0 or quantity <= 0:
        raise ValueError("Unit price and quantity must be positive integers.")
    return int(unit_price_paise) * int(quantity)


def calculate_tax_paise(subtotal_paise: int, tax_bps: int) -> int:
    if subtotal_paise <= 0 or tax_bps <= 0:
        return 0
    raw = (Decimal(subtotal_paise) * Decimal(tax_bps)) / Decimal(10000)
    return int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def calculate_delivery_fee_paise(
    *,
    subtotal_paise: int,
    distance_km: float | None,
    settings: Settings,
) -> int:
    if subtotal_paise <= 0:
        return 0
    if subtotal_paise >= settings.delivery_free_above_paise:
        return 0
    if distance_km is None:
        return int(settings.delivery_min_fee_paise)
    dist_fee = (Decimal(str(distance_km)) * Decimal(settings.delivery_per_km_fee_paise)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    computed = int(settings.delivery_base_fee_paise) + int(dist_fee)
    return max(int(settings.delivery_min_fee_paise), computed)


@dataclass(frozen=True)
class PriceBreakdown:
    subtotal_paise: int
    tax_paise: int
    delivery_fee_paise: int
    total_paise: int
    budget_paise: int | None
    remaining_budget_paise: int | None
    requires_high_value_confirm: bool


def compute_order_pricing(
    *,
    subtotal_paise: int,
    distance_km: float | None,
    budget_paise: int | None,
    settings: Settings,
) -> PriceBreakdown:
    tax_paise = calculate_tax_paise(subtotal_paise, settings.delivery_tax_bps)
    delivery_fee_paise = calculate_delivery_fee_paise(
        subtotal_paise=subtotal_paise,
        distance_km=distance_km,
        settings=settings,
    )
    total_paise = int(subtotal_paise) + int(tax_paise) + int(delivery_fee_paise)
    remaining = (
        int(budget_paise) - total_paise if budget_paise is not None else None
    )
    # Strictly above threshold (exactly INR 2,000 / 200,000 paise does NOT require extra confirm)
    requires_high_value = total_paise > int(settings.high_value_order_threshold_paise)
    return PriceBreakdown(
        subtotal_paise=int(subtotal_paise),
        tax_paise=tax_paise,
        delivery_fee_paise=delivery_fee_paise,
        total_paise=total_paise,
        budget_paise=budget_paise,
        remaining_budget_paise=remaining,
        requires_high_value_confirm=requires_high_value,
    )
