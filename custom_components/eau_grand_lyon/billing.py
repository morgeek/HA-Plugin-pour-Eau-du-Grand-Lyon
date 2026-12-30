"""Calculs tarifaires transparents pour Eau du Grand Lyon."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from collections.abc import Mapping
from typing import Any

from .const import (
    CONF_GRID_OTHER,
    CONF_GRID_SUBSCRIPTION,
    CONF_GRID_TIER_2,
    CONF_GRID_TIER_3,
    TARIFF_MODE_DYNAMIC,
    TARIFF_MODE_LATEST_INVOICE,
    TARIFF_MODE_MANUAL,
    TARIFF_MODE_OFFICIAL_2026,
)
from .models import BillingData, CostBreakdown, InvoiceData

# Grille générale TTC applicable au 01/01/2026.
# Source : https://www.eaudugrandlyon.com/wp-content/uploads/2026/04/Tarif-general-2026.pdf
OFFICIAL_2026_POTABLE_TIER_1_MAX_M3 = 12.0
OFFICIAL_2026_POTABLE_TIER_2_MAX_M3 = 180.0
OFFICIAL_2026_POTABLE_TIER_2_TTC_M3 = 1.3926
OFFICIAL_2026_POTABLE_TIER_3_TTC_M3 = 2.7852

# Assainissement et redevances, dus sur chaque m³ y compris les 12 m³ dont
# seule la part eau potable est gratuite.
OFFICIAL_2026_OTHER_VARIABLE_TTC_M3 = sum(
    (
        1.4495,  # assainissement collectif
        0.0095,  # VNF eau potable
        0.0471,  # VNF assainissement
        0.4115,  # redevance consommation
        0.0211,  # performance eau potable
        0.0559,  # prélèvement ressource
        0.0561,  # performance assainissement
    )
)
OFFICIAL_2026_TIER_2_TOTAL_TTC_M3 = OFFICIAL_2026_OTHER_VARIABLE_TTC_M3 + OFFICIAL_2026_POTABLE_TIER_2_TTC_M3

OFFICIAL_2026_SUBSCRIPTIONS_TTC: dict[int, float] = {
    15: 50.66,
    20: 242.87,
    30: 378.85,
    40: 783.53,
    50: 1265.70,
    60: 1498.18,
    80: 2324.76,
    100: 3843.85,
    150: 6157.54,
    200: 6734.43,
}


@dataclass(frozen=True, slots=True)
class TariffGrid:
    """Prix TTC de la grille officielle, éventuellement remplacés dans les options."""

    tier_2_eur_m3: float = OFFICIAL_2026_POTABLE_TIER_2_TTC_M3
    tier_3_eur_m3: float = OFFICIAL_2026_POTABLE_TIER_3_TTC_M3
    other_eur_m3: float = OFFICIAL_2026_OTHER_VARIABLE_TTC_M3
    # None : abonnement de la grille intégrée, selon le calibre du compteur.
    subscription_eur: float | None = None

    @property
    def tier_2_total_eur_m3(self) -> float:
        """Prix complet d'un m³ en tranche 2."""
        return self.tier_2_eur_m3 + self.other_eur_m3


OFFICIAL_2026_GRID = TariffGrid()


def _price_override(value: object) -> float | None:
    """Return a usable price from an option, or None to keep the built-in one."""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return None
    try:
        price = float(value)
    except ValueError:
        return None
    return price if math.isfinite(price) and price >= 0 else None


def tariff_grid_from_options(options: Mapping[str, Any]) -> TariffGrid:
    """Apply the prices entered in the options on top of the built-in grid."""
    tier_2 = _price_override(options.get(CONF_GRID_TIER_2))
    tier_3 = _price_override(options.get(CONF_GRID_TIER_3))
    other = _price_override(options.get(CONF_GRID_OTHER))
    default = OFFICIAL_2026_GRID
    return TariffGrid(
        tier_2_eur_m3=default.tier_2_eur_m3 if tier_2 is None else tier_2,
        tier_3_eur_m3=default.tier_3_eur_m3 if tier_3 is None else tier_3,
        other_eur_m3=default.other_eur_m3 if other is None else other,
        subscription_eur=_price_override(options.get(CONF_GRID_SUBSCRIPTION)),
    )


@dataclass(frozen=True, slots=True)
class BillingEstimate:
    """Résultat sérialisable d'une estimation de coût."""

    variable_eur: float
    fixed_eur: float
    total_eur: float
    volume_m3: float
    effective_rate_eur_m3: float | None
    source: str

    def as_dict(self) -> CostBreakdown:
        """Convert to a coordinator-safe plain mapping."""
        return {
            "variable_eur": self.variable_eur,
            "fixed_eur": self.fixed_eur,
            "total_eur": self.total_eur,
            "volume_m3": self.volume_m3,
            "effective_rate_eur_m3": self.effective_rate_eur_m3,
            "source": self.source,
        }


def _safe_volume(volume_m3: float | int | None) -> float:
    """Return a finite non-negative volume."""
    try:
        value = float(volume_m3 or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return value if math.isfinite(value) and value >= 0 else 0.0


def effective_invoice_rate(invoice: Mapping[str, object] | None) -> float | None:
    """Return the all-in TTC rate observed on one real invoice."""
    if not invoice:
        return None
    try:
        raw_amount = invoice.get("montant_ttc")
        raw_volume = invoice.get("volume_m3")
        if not isinstance(raw_amount, (str, int, float)) or not isinstance(raw_volume, (str, int, float)):
            return None
        amount = float(raw_amount)
        volume = float(raw_volume)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(amount) or not math.isfinite(volume) or amount <= 0 or volume <= 0:
        return None
    return amount / volume


def linear_estimate(
    volume_m3: float | int | None,
    rate_eur_m3: float,
    fixed_eur: float = 0.0,
    *,
    source: str,
) -> BillingEstimate:
    """Estimate a bill with a flat all-in or user-provided rate."""
    volume = _safe_volume(volume_m3)
    rate = float(rate_eur_m3)
    fixed_value = float(fixed_eur)
    rate = rate if math.isfinite(rate) and rate >= 0 else 0.0
    fixed_value = fixed_value if math.isfinite(fixed_value) and fixed_value >= 0 else 0.0
    variable = round(volume * rate, 2)
    fixed = round(fixed_value, 2)
    total = round(variable + fixed, 2)
    return BillingEstimate(
        variable_eur=variable,
        fixed_eur=fixed,
        total_eur=total,
        volume_m3=volume,
        effective_rate_eur_m3=round(total / volume, 6) if volume else None,
        source=source,
    )


def _official_2026_potable_total(volume_m3: float, grid: TariffGrid) -> float:
    """Return cumulative potable-water cost at one annual tier position."""
    volume = _safe_volume(volume_m3)
    tier_2_volume = min(
        max(volume - OFFICIAL_2026_POTABLE_TIER_1_MAX_M3, 0.0),
        OFFICIAL_2026_POTABLE_TIER_2_MAX_M3 - OFFICIAL_2026_POTABLE_TIER_1_MAX_M3,
    )
    tier_3_volume = max(volume - OFFICIAL_2026_POTABLE_TIER_2_MAX_M3, 0.0)
    return tier_2_volume * grid.tier_2_eur_m3 + tier_3_volume * grid.tier_3_eur_m3


def official_2026_estimate(
    volume_m3: float | int | None,
    *,
    fixed_eur: float = 0.0,
    starting_annual_volume_m3: float = 0.0,
    grid: TariffGrid = OFFICIAL_2026_GRID,
) -> BillingEstimate:
    """Estimate an incremental 2026 bill using the official TTC tiers.

    ``starting_annual_volume_m3`` represents the volume already billed in the
    tariff year. It matters because only the potable-water part of the first
    12 m³ is free, and the third tier starts above 180 m³.
    """
    volume = _safe_volume(volume_m3)
    start = _safe_volume(starting_annual_volume_m3)
    potable = _official_2026_potable_total(start + volume, grid) - _official_2026_potable_total(start, grid)
    other = volume * grid.other_eur_m3
    variable = round(potable + other, 2)
    fixed_value = float(fixed_eur)
    fixed = round(fixed_value, 2) if math.isfinite(fixed_value) and fixed_value >= 0 else 0.0
    total = round(variable + fixed, 2)
    return BillingEstimate(
        variable_eur=variable,
        fixed_eur=fixed,
        total_eur=total,
        volume_m3=volume,
        effective_rate_eur_m3=round(total / volume, 6) if volume else None,
        source="official_2026",
    )


def official_2026_subscription(calibre: object) -> tuple[float, str]:
    """Return annual TTC subscription for a meter calibre.

    The API commonly returns values such as ``15`` or ``DN15``. A standard
    domestic 15 mm meter is used as an explicit fallback when no calibre is
    available.
    """
    match = re.search(r"\d+", str(calibre or ""))
    diameter = int(match.group()) if match else 15
    if diameter in OFFICIAL_2026_SUBSCRIPTIONS_TTC:
        source = f"official_2026_dn{diameter}"
        if not match:
            source += "_assumed"
        return OFFICIAL_2026_SUBSCRIPTIONS_TTC[diameter], source
    return OFFICIAL_2026_SUBSCRIPTIONS_TTC[15], "official_2026_dn15_fallback"


def build_billing_data(
    mode: str,
    details: Mapping[str, Any],
    latest_invoice: InvoiceData | None,
    conso_courant: float | None,
    conso_annuelle: float,
    conso_cumulee_annee: float,
    configured_rate: float,
    subscription_annual: float | int | str,
    grid: TariffGrid = OFFICIAL_2026_GRID,
) -> BillingData:
    """Build transparent monthly and rolling-annual cost estimates.

    `subscription_annual` est la valeur brute de l'option : elle n'est
    convertie qu'en mode manuel/dynamique, seuls modes qui l'utilisent.
    """
    monthly_volume = conso_courant or 0.0

    if mode == TARIFF_MODE_LATEST_INVOICE:
        invoice_rate = effective_invoice_rate(latest_invoice)
        if invoice_rate is not None:
            source = "latest_invoice_ttc_per_m3"
            monthly = linear_estimate(monthly_volume, invoice_rate, source=source)
            annual = linear_estimate(conso_annuelle, invoice_rate, source=source)
            rate = invoice_rate
            subscription = 0.0
        else:
            # Aucune facture exploitable : la grille officielle vaut mieux
            # que l'ancien tarif indicatif 5,20 €/m³.
            mode = TARIFF_MODE_OFFICIAL_2026

    if mode == TARIFF_MODE_OFFICIAL_2026:
        subscription, subscription_source = official_2026_subscription(details.get("calibre_compteur"))
        if grid.subscription_eur is not None:
            subscription = grid.subscription_eur
        if grid != OFFICIAL_2026_GRID:
            subscription_source += "_custom"
        annual = official_2026_estimate(conso_annuelle, fixed_eur=subscription, grid=grid)
        volume_before_month = max(0.0, conso_cumulee_annee - monthly_volume)
        monthly = official_2026_estimate(
            monthly_volume,
            fixed_eur=subscription / 12.0,
            starting_annual_volume_m3=volume_before_month,
            grid=grid,
        )
        rate = grid.tier_2_total_eur_m3
        source = subscription_source
    elif mode in (TARIFF_MODE_MANUAL, TARIFF_MODE_DYNAMIC):
        subscription = float(subscription_annual)
        source = "dynamic_entity" if mode == TARIFF_MODE_DYNAMIC else "manual_flat_rate"
        monthly = linear_estimate(
            monthly_volume,
            configured_rate,
            subscription / 12.0,
            source=source,
        )
        annual = linear_estimate(conso_annuelle, configured_rate, subscription, source=source)
        rate = configured_rate

    invoice_amount = None
    invoice_volume = None
    invoice_rate = effective_invoice_rate(latest_invoice)
    if latest_invoice:
        invoice_amount = latest_invoice.get("montant_ttc")
        invoice_volume = latest_invoice.get("volume_m3")

    return {
        "billing_mode": mode,
        "tariff_source": source,
        "estimation": True,
        "tarif_m3": round(rate, 6),
        "subscription_annual": round(subscription, 2),
        "cout_mois_courant_eur": (monthly.total_eur if conso_courant is not None else None),
        "cout_annuel_eur": annual.total_eur,
        "cout_reel_mois": (monthly.total_eur if conso_courant is not None or monthly.fixed_eur else None),
        "cout_reel_annuel": annual.total_eur,
        "cost_breakdown_monthly": monthly.as_dict(),
        "cost_breakdown_annual": annual.as_dict(),
        "latest_invoice_ttc": invoice_amount,
        "latest_invoice_volume_m3": invoice_volume,
        "latest_invoice_effective_rate_eur_m3": (round(invoice_rate, 6) if invoice_rate is not None else None),
    }
