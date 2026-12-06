"""Sensors d'intelligence : tendance, prédiction, eco-score, coaching, CO2, signal."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import EntityCategory

from .base import _EauGrandLyonBase

if TYPE_CHECKING:
    from .. import EauGrandLyonConfigEntry
    from ..coordinator import EauGrandLyonCoordinator


class EauGrandLyonTrendSensor(_EauGrandLyonBase):
    """Sensor de tendance N-1 (%)."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "%"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "trend"
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_trend_n1"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("tendance_n1_pct")

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            "conso_actuelle": self._contract.get("consommation_mois_courant"),
            "conso_n1": self._contract.get("consommation_n1"),
            "mois_n1": self._contract.get("label_n1"),
        }


class EauGrandLyonPredictionConsoSensor(_EauGrandLyonBase):
    """Sensor de prédiction de consommation fin de mois (m³)."""

    # Prévision (valeur estimée, non cumulative) : MEASUREMENT sans device_class
    # WATER (WATER interdit MEASUREMENT).
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "m³"
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "prediction_conso"
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_prediction_conso"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("prediction_conso_mois")


class EauGrandLyonPredictionCostSensor(_EauGrandLyonBase):
    """Sensor de prédiction de coût mensuel (EUR)."""

    # Prévision ponctuelle : aucune state_class statistique/cumulative.
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = None
    _attr_native_unit_of_measurement = "EUR"
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "prediction_cost"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_prediction_cost"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("prediction_cout_mois")


class EauGrandLyonEcoScoreSensor(_EauGrandLyonBase):
    """Note de performance environnementale (A-G)."""

    _attr_translation_key = "eco_score"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["a", "b", "c", "d", "e", "f", "g", "unknown"]

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_eco_score"

    @property
    def native_value(self) -> str:
        grade = (self._contract.get("eco_score_grade") or "").lower()
        return grade if grade in self._attr_options else "unknown"

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            "m3_par_personne": self._contract.get("eco_score_m3_pers"),
            "nb_habitants": self._contract.get("nb_habitants"),
            "méthode": "Barème national (A < 2.5m3/pers/mois)",
        }


class EauGrandLyonCO2FootprintSensor(_EauGrandLyonBase):
    """Empreinte carbone de la consommation d'eau (kg CO2e)."""

    _attr_state_class = SensorStateClass.TOTAL
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "co2_footprint"
    _attr_native_unit_of_measurement = "kg CO2e"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_co2_footprint"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("co2_footprint_kg")

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            "méthode": "Facteur ADEME (0.52 kg/m3)",
            "note": "Inclut le pompage, le traitement et la distribution.",
        }


class EauGrandLyonLimescaleSensor(_EauGrandLyonBase):
    """Estimation de l'accumulation de calcaire (g)."""

    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "g"
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "limescale"
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_limescale"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("limescale_g")

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        limescale_g = self._contract.get("limescale_g")
        poids_kg = round(limescale_g / 1000, 2) if isinstance(limescale_g, (int, float)) else None
        return {
            "dureté_appliquée_fh": self._contract.get("hardness_fh"),
            "période": "12 derniers mois glissants",
            "poids_kg": poids_kg,
            "note": "Basé sur le volume des 12 derniers mois glissants et la dureté configurée.",
        }


class EauGrandLyonCoachingSensor(_EauGrandLyonBase):
    """Conseils personnalisés basés sur l'analyse de consommation."""

    _attr_translation_key = "coaching"

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_coaching"

    @property
    def native_value(self) -> str:
        c = self._contract
        score = c.get("eco_score_grade", "Inconnu")
        # La clé existe toujours mais vaut None sans donnée N-1 — `or 0`, pas un default
        trend = c.get("tendance_n1_pct") or 0

        if score == "A":
            return "Excellent ! Votre consommation est exemplaire. Continuez ainsi."
        if score == "B":
            return "Bonne performance. Vous êtes sous la moyenne lyonnaise."
        if trend > 20:
            return "Attention : votre consommation a bondi de 20% par rapport à l'an dernier."
        if c.get("local_leak_pattern"):
            return "Alerte : Un flux constant est détecté. Vérifiez vos robinets ou chasses d'eau."
        if score in ["F", "G"]:
            return "Consommation élevée. Pensez à installer des mousseurs ou réduire la durée des douches."
        return "Consommation stable. Pensez à vérifier régulièrement l'absence de fuites."


class EauGrandLyonSignalSensor(_EauGrandLyonBase):
    """Niveau de signal radio du module Téléo (%)."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "%"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "signal"

    def __init__(self, coordinator: EauGrandLyonCoordinator, entry: EauGrandLyonConfigEntry, contract_ref: str) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_signal_pct"

    @property
    def native_value(self) -> float | None:
        return self._contract.get("signal_pct")

    @property
    def icon(self) -> str:
        val = self.native_value
        if val is None:
            return "mdi:signal-off"
        if val < 20:
            return "mdi:signal-cellular-outline"
        if val < 50:
            return "mdi:signal-cellular-1"
        if val < 80:
            return "mdi:signal-cellular-2"
        return "mdi:signal-cellular-3"
