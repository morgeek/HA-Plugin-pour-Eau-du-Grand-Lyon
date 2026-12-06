"""Sensors de coûts et économies (estimés et réels)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass

from ..models import ContractData, CostBreakdown
from .base import _EauGrandLyonBase

if TYPE_CHECKING:
    from .. import EauGrandLyonConfigEntry
    from ..coordinator import EauGrandLyonCoordinator


def _billing_attributes(contract: ContractData, period: str) -> dict[str, object]:
    """Expose the origin and assumptions of an estimated cost."""
    breakdown: CostBreakdown = (
        contract.get("cost_breakdown_monthly") or {}
        if period == "monthly"
        else contract.get("cost_breakdown_annual") or {}
    )
    return {
        "estimation": True,
        "mode_tarifaire": contract.get("billing_mode"),
        "source_tarif": contract.get("tariff_source"),
        "volume_utilisé_m3": breakdown.get("volume_m3"),
        "tarif_effectif_eur_m3": breakdown.get("effective_rate_eur_m3"),
        "part_variable_eur": breakdown.get("variable_eur"),
        "part_fixe_eur": breakdown.get("fixed_eur"),
        "dernière_facture_ttc_eur": contract.get("latest_invoice_ttc"),
        "volume_dernière_facture_m3": contract.get("latest_invoice_volume_m3"),
        "tarif_effectif_dernière_facture_eur_m3": contract.get("latest_invoice_effective_rate_eur_m3"),
    }


class EauGrandLyonCoutMoisSensor(_EauGrandLyonBase):
    """Coût estimé du mois courant (€)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_translation_key = "cout_mois"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_cout_mois"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("cout_mois_courant_eur")

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        return {
            **_billing_attributes(c, "monthly"),
            "période": c.get("label_mois_courant", ""),
            "consommation_m3": c.get("consommation_mois_courant"),
            "tarif_appliqué_eur_m3": c.get("tarif_m3"),
            "note": "Estimation ; le montant facturé réel est exposé par le capteur Dernière facture.",
        }


class EauGrandLyonCoutMoisEnCoursSensor(_EauGrandLyonBase):
    """Coût estimé du mois civil en cours, à ce jour (€).

    Basé sur ``consommation_mois_en_cours_m3`` (relevés journaliers Téléo déjà
    reçus pour le mois civil en cours) ; n'inclut pas la part fixe de
    l'abonnement, contrairement aux capteurs « Coût estimé ... ».
    """

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_translation_key = "cout_mois_en_cours"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_cout_mois_en_cours"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("cout_mois_en_cours_eur")

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        return {
            "consommation_m3": c.get("consommation_mois_en_cours_m3"),
            "jours_écoulés": c.get("jours_ecoules_mois_en_cours"),
            "tarif_appliqué_eur_m3": c.get("tarif_m3"),
            "note": "Estimation partielle ; ne comprend pas la part fixe de l'abonnement.",
        }


class EauGrandLyonCoutAnnuelSensor(_EauGrandLyonBase):
    """Coût estimé des 12 derniers mois (€)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_translation_key = "cout_annuel"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_cout_annuel"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("cout_annuel_eur")

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        consos = c.get("consommations", [])
        last_12 = consos[-12:] if len(consos) >= 12 else consos
        tarif = c.get("tarif_m3", 0)
        monthly_chart = [
            {
                "label": e["label"],
                "conso_m3": e["consommation_m3"],
                "cout_eur": round(e["consommation_m3"] * tarif, 2) if tarif else None,
            }
            for e in last_12
        ]
        return {
            **_billing_attributes(c, "annual"),
            "consommation_annuelle_m3": c.get("consommation_annuelle"),
            "tarif_appliqué_eur_m3": tarif,
            "monthly_chart_data": monthly_chart,
            "note": "Estimation glissante sur 12 mois, distincte de la période de facturation réelle.",
        }


class EauGrandLyonCoutCumuleSensor(_EauGrandLyonBase):
    """Coût cumulé depuis le début de l'année (€)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    # MONETARY n'autorise que None ou TOTAL (pas TOTAL_INCREASING).
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_translation_key = "cout_cumule"
    _attr_suggested_display_precision = 2
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_cout_cumule"

    @property
    def native_value(self) -> float | None:
        c = self._contract
        conso_cumulee = c.get("consommation_cumulee_annee", 0)
        tarif = c.get("tarif_m3", 0)
        return round(conso_cumulee * tarif, 2) if tarif else None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        return {
            "estimation": True,
            "mode_tarifaire": c.get("billing_mode"),
            "source_tarif": c.get("tariff_source"),
            "consommation_cumulee_m3": c.get("consommation_cumulee_annee"),
            "tarif_appliqué_eur_m3": c.get("tarif_m3"),
            "last_reset": self._current_year_str,
            "note": "Coût cumulé depuis le 1er janvier",
        }


class EauGrandLyonEconomieSensor(_EauGrandLyonBase):
    """Économie réalisée vs année N-1 (€)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_suggested_display_precision = 2
    _attr_translation_key = "economie"

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_economie"

    @property
    def native_value(self) -> float | None:
        c = self._contract
        tarif = c.get("tarif_m3")
        if not tarif:
            return None
        # Preferred: full 12-month vs 12-month comparison (requires 24 months of API history)
        conso_n1_annuelle = c.get("consommation_annuelle_n1")
        conso_annuelle = c.get("consommation_annuelle")
        if conso_n1_annuelle is not None and conso_annuelle is not None:
            return round((conso_n1_annuelle - conso_annuelle) * tarif, 2)
        # Fallback: extrapolate from month-level N-1 (API only returns 12 months, so this
        # is the common case — projects the month-over-month saving to a full year estimate)
        conso_n1 = c.get("consommation_n1")
        conso_courant = c.get("consommation_mois_courant")
        if conso_n1 is not None and conso_courant is not None:
            return round((conso_n1 - conso_courant) * 12 * tarif, 2)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        has_annual = c.get("consommation_annuelle_n1") is not None
        return {
            "consommation_n1_annuelle_m3": c.get("consommation_annuelle_n1"),
            "consommation_actuelle_m3": c.get("consommation_annuelle"),
            "consommation_n1_mois_m3": c.get("consommation_n1"),
            "consommation_mois_courant_m3": c.get("consommation_mois_courant"),
            "tarif_eur_m3": c.get("tarif_m3"),
            "methode": "annuelle" if has_annual else "extrapolation_mensuelle",
            "note": (
                "Comparaison 12 mois vs 12 mois précédents."
                if has_annual
                else "Estimation extrapolée depuis la comparaison mois courant vs mois N-1 × 12."
            ),
        }


class EauGrandLyonSoldeSensor(_EauGrandLyonBase):
    """Solde du compte client (€)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_translation_key = "solde"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_solde"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("solde_eur")

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        return {
            "mensualise": c.get("mensualise"),
            "mode_paiement": c.get("mode_paiement", ""),
            "référence_contrat": c.get("reference", ""),
        }


class EauGrandLyonCoutReelMoisSensor(_EauGrandLyonBase):
    """Coût mensuel estimé avec part fixe."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_translation_key = "cout_reel_mois"
    _attr_suggested_display_precision = 2
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_cout_reel_mois"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("cout_reel_mois")

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        breakdown: CostBreakdown = c.get("cost_breakdown_monthly") or {}
        variable = breakdown.get("variable_eur", c.get("cout_mois_courant_eur"))
        fixed = breakdown.get("fixed_eur")
        if fixed is None and c.get("subscription_annual") is not None:
            fixed = round(float(c["subscription_annual"]) / 12, 2)
        return {
            **_billing_attributes(c, "monthly"),
            "part_variable_eur": variable,
            "part_fixe_eur": fixed,
            "abonnement_annuel": c.get("subscription_annual"),
            "inclut_part_fixe": bool(fixed),
            # Kept for dashboards and automations created before v3.5.0.
            "inclut_abonnement": bool(fixed),
            "tarif_eur_m3": c.get("tarif_m3"),
            "note": "Estimation mensuelle ; ce n'est pas le montant d'une facture fournisseur.",
        }


class EauGrandLyonCoutReelAnnuelSensor(_EauGrandLyonBase):
    """Coût glissant estimé avec part fixe annuelle."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_translation_key = "cout_reel_annuel"
    _attr_suggested_display_precision = 2
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_cout_reel_annuel"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("cout_reel_annuel")

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        breakdown: CostBreakdown = c.get("cost_breakdown_annual") or {}
        variable = breakdown.get("variable_eur", c.get("cout_annuel_eur"))
        fixed = breakdown.get("fixed_eur", c.get("subscription_annual"))
        return {
            **_billing_attributes(c, "annual"),
            "part_variable_eur": variable,
            "part_fixe_eur": fixed,
            "abonnement_annuel": c.get("subscription_annual"),
            "inclut_part_fixe": bool(fixed),
            # Kept for dashboards and automations created before v3.5.0.
            "inclut_abonnement": bool(fixed),
            "consommation_m3": c.get("consommation_annuelle"),
            "tarif_eur_m3": c.get("tarif_m3"),
            "note": "Estimation glissante sur 12 mois ; utilisez Dernière facture pour le réel TTC.",
        }


class EauGrandLyonEnergyWaterSensor(_EauGrandLyonBase):
    """Consommation d'eau pour le tableau de bord Énergie (en m³ cumulés)."""

    _attr_device_class = SensorDeviceClass.WATER
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = "m³"
    _attr_translation_key = "energy_water"
    _attr_suggested_display_precision = 1
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_energy_water"

    @property
    def native_value(self) -> float | None:
        return self.coordinator.get_cumulative_index(self._contract_ref)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        return {
            "device_class": "water",
            "state_class": "total_increasing",
            "last_reset": c.get("date_reset_conso", self._current_year_str),
            "note": "Sensor optimisé pour le tableau de bord Énergie HA",
        }


class EauGrandLyonEnergyCostSensor(_EauGrandLyonBase):
    """Coûts énergétiques pour le tableau de bord Énergie (€ cumulés)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    # MONETARY n'autorise que None ou TOTAL (pas TOTAL_INCREASING). Le tableau de
    # bord Énergie HA attend TOTAL + last_reset pour les coûts.
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_translation_key = "energy_cost"
    _attr_suggested_display_precision = 2
    _attr_entity_registry_enabled_default = True

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_energy_cost"

    @property
    def native_value(self) -> float | None:
        tarif = self._contract.get("tarif_m3", 0)
        if not tarif:
            return None
        index = self.coordinator.get_cumulative_index(self._contract_ref)
        if index is not None:
            return round(index * tarif, 2)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        c = self._contract
        return {
            "estimation": True,
            "mode_tarifaire": c.get("billing_mode"),
            "source_tarif": c.get("tariff_source"),
            "device_class": "monetary",
            "state_class": "total",
            "last_reset": c.get("date_reset_cout", self._current_year_str),
            "tarif_eur_m3": c.get("tarif_m3"),
            "note": "Sensor optimisé pour le tableau de bord Énergie HA",
        }
