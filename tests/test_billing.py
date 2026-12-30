"""Tests for transparent invoice and official-tariff calculations."""

import pytest

from custom_components.eau_grand_lyon.billing import (
    OFFICIAL_2026_GRID,
    OFFICIAL_2026_OTHER_VARIABLE_TTC_M3,
    OFFICIAL_2026_TIER_2_TOTAL_TTC_M3,
    TariffGrid,
    build_billing_data,
    effective_invoice_rate,
    linear_estimate,
    official_2026_estimate,
    official_2026_subscription,
    tariff_grid_from_options,
)
from custom_components.eau_grand_lyon.const import (
    CONF_GRID_OTHER,
    CONF_GRID_SUBSCRIPTION,
    CONF_GRID_TIER_2,
    CONF_GRID_TIER_3,
    TARIFF_MODE_LATEST_INVOICE,
    TARIFF_MODE_MANUAL,
    TARIFF_MODE_OFFICIAL_2026,
)


def test_anonymized_real_invoice_reference_totals_328_42():
    """88 m³ all in tier 2 plus the prorated fixed part totals €328.42."""
    estimate = official_2026_estimate(
        88,
        fixed_eur=25.41,
        starting_annual_volume_m3=12,
    )

    assert estimate.variable_eur == 303.01
    assert estimate.fixed_eur == 25.41
    assert estimate.total_eur == 328.42
    assert estimate.effective_rate_eur_m3 == pytest.approx(3.732045, abs=0.000001)


def test_first_twelve_cubic_metres_only_exempt_potable_component():
    estimate = official_2026_estimate(12)
    assert estimate.variable_eur == round(12 * OFFICIAL_2026_OTHER_VARIABLE_TTC_M3, 2)


def test_tier_two_rate_applies_after_vital_allowance():
    estimate = official_2026_estimate(10, starting_annual_volume_m3=12)
    assert estimate.variable_eur == round(10 * OFFICIAL_2026_TIER_2_TOTAL_TTC_M3, 2)


def test_official_120_m3_reference_rounds_to_published_average():
    estimate = official_2026_estimate(120, fixed_eur=50.66)
    assert estimate.total_eur == 447.14
    assert round(estimate.total_eur / 120, 2) == 3.73


def test_invoice_rate_uses_real_ttc_and_volume():
    assert effective_invoice_rate({"montant_ttc": 328.42, "volume_m3": 88}) == pytest.approx(3.73204545)
    assert effective_invoice_rate({"montant_ttc": 328.42, "volume_m3": 0}) is None
    assert effective_invoice_rate({"montant_ttc": float("nan"), "volume_m3": 88}) is None
    assert effective_invoice_rate({"montant_ttc": "invalid", "volume_m3": 88}) is None
    assert effective_invoice_rate(None) is None


def test_linear_estimate_keeps_variable_and_fixed_parts_separate():
    estimate = linear_estimate(88, 3.4433, 25.41, source="invoice_fixture")
    assert estimate.variable_eur == 303.01
    assert estimate.total_eur == 328.42
    assert estimate.as_dict()["source"] == "invoice_fixture"


def test_non_finite_inputs_are_safely_zeroed():
    estimate = linear_estimate(float("nan"), float("inf"), float("nan"), source="test")
    assert estimate.total_eur == 0
    assert estimate.effective_rate_eur_m3 is None


def test_invalid_volume_type_is_safely_zeroed():
    estimate = linear_estimate("not-a-number", 3.5, source="invalid_fixture")
    assert estimate.volume_m3 == 0
    assert estimate.total_eur == 0


@pytest.mark.parametrize(
    ("calibre", "amount", "source"),
    [
        ("DN15", 50.66, "official_2026_dn15"),
        (20, 242.87, "official_2026_dn20"),
        (None, 50.66, "official_2026_dn15_assumed"),
        ("DN17", 50.66, "official_2026_dn15_fallback"),
    ],
)
def test_subscription_uses_meter_diameter_with_explicit_fallback(calibre, amount, source):
    assert official_2026_subscription(calibre) == (amount, source)


# ── Régression : cout_mois_courant_eur / cout_annuel_eur incluent l'abonnement ──
# (sans quoi le coût affiché par défaut -- capteurs "Coût estimé..." -- sous-estime
# la facture réelle, qui inclut toujours la part fixe.)


def test_build_billing_data_manual_mode_includes_subscription_in_default_cost_fields():
    result = build_billing_data(
        TARIFF_MODE_MANUAL,
        {},
        None,
        10.0,
        120.0,
        60.0,
        4.0,
        180.0,
    )
    # 10 m3 * 4.0 EUR/m3 + 180/12 EUR (abonnement mensualisé) = 55.0
    assert result["cout_mois_courant_eur"] == 55.0
    # 120 m3 * 4.0 EUR/m3 + 180 EUR (abonnement annuel) = 660.0
    assert result["cout_annuel_eur"] == 660.0
    # Les capteurs "Coût estimé..." et "...(part fixe incluse)" doivent désormais
    # exposer la même valeur : il n'y a plus qu'une seule bonne réponse.
    assert result["cout_mois_courant_eur"] == result["cout_reel_mois"]
    assert result["cout_annuel_eur"] == result["cout_reel_annuel"]


def test_build_billing_data_official_2026_mode_includes_subscription_in_default_cost_fields():
    result = build_billing_data(
        TARIFF_MODE_OFFICIAL_2026,
        {"calibre_compteur": "DN15"},
        None,
        10.0,
        120.0,
        60.0,
        4.0,
        0.0,
    )
    assert result["cout_mois_courant_eur"] == result["cout_reel_mois"]
    assert result["cout_annuel_eur"] == result["cout_reel_annuel"]


def test_build_billing_data_cout_mois_courant_eur_is_none_without_current_consumption():
    result = build_billing_data(
        TARIFF_MODE_MANUAL,
        {},
        None,
        None,
        120.0,
        60.0,
        4.0,
        180.0,
    )
    assert result["cout_mois_courant_eur"] is None


# ── Prix de la grille officielle modifiables dans les options ──


def _official(grid: TariffGrid, latest_invoice=None, mode=TARIFF_MODE_OFFICIAL_2026):
    return build_billing_data(mode, {"calibre_compteur": "DN15"}, latest_invoice, 10.0, 200.0, 60.0, 4.0, 0.0, grid)


def test_grid_without_options_is_the_built_in_grid():
    assert tariff_grid_from_options({}) == OFFICIAL_2026_GRID
    assert _official(OFFICIAL_2026_GRID)["tariff_source"] == "official_2026_dn15"


@pytest.mark.parametrize("value", [None, "", "abc", -1, float("nan"), float("inf"), True, [1]])
def test_unusable_grid_option_keeps_the_built_in_price(value):
    keys = (CONF_GRID_TIER_2, CONF_GRID_TIER_3, CONF_GRID_OTHER, CONF_GRID_SUBSCRIPTION)
    assert tariff_grid_from_options(dict.fromkeys(keys, value)) == OFFICIAL_2026_GRID


def test_custom_grid_prices_apply_to_every_tier_and_to_the_subscription():
    grid = tariff_grid_from_options(
        {CONF_GRID_TIER_2: 1.5, CONF_GRID_TIER_3: 3.0, CONF_GRID_OTHER: 2.0, CONF_GRID_SUBSCRIPTION: 60.0}
    )
    result = _official(grid)
    # 200 m³ : 12 gratuits, 168 en tranche 2, 20 en tranche 3, redevances sur les 200.
    assert result["cout_annuel_eur"] == 168 * 1.5 + 20 * 3.0 + 200 * 2.0 + 60.0
    # 10 m³ en tranche 2 et un douzième de l'abonnement.
    assert result["cout_mois_courant_eur"] == 10 * 3.5 + 5.0
    assert result["tarif_m3"] == 3.5
    assert result["subscription_annual"] == 60.0
    assert result["tariff_source"] == "official_2026_dn15_custom"


def test_single_custom_price_keeps_the_rest_of_the_grid():
    result = _official(tariff_grid_from_options({CONF_GRID_TIER_2: 0}))
    assert result["tarif_m3"] == pytest.approx(OFFICIAL_2026_OTHER_VARIABLE_TTC_M3)
    assert result["subscription_annual"] == 50.66


def test_custom_grid_is_used_when_no_invoice_is_usable():
    grid = tariff_grid_from_options({CONF_GRID_TIER_2: 1.5, CONF_GRID_OTHER: 2.0})
    assert _official(grid, mode=TARIFF_MODE_LATEST_INVOICE)["tarif_m3"] == 3.5
