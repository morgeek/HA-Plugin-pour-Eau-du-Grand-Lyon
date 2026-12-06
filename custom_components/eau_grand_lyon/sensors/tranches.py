"""Sensors de synthèse annuelle par tranche tarifaire (grille progressive).

Ces capteurs exposent le détail du palier tarifaire (tranche 1 = volume
solidaire/social généralement à 0 €/m³, tranche 2 = tarif plein, etc.) tel que
renvoyé par l'espace client Eau du Grand Lyon pour l'année en cours
(endpoint `interfaces/portail/contrats/{id}/consommationsTranches`).

Seules les tranches 1 et 2 sont exposées : c'est ce qui est confirmé sur un
contrat « Eau domestique » standard. Un contrat avec davantage de tranches
(ex. professionnel) n'exposera que ces deux premières — dégradation propre,
jamais une erreur.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import EntityCategory

from ..models import TrancheConsommation
from .base import _EauGrandLyonBase

if TYPE_CHECKING:
    from .. import EauGrandLyonConfigEntry
    from ..coordinator import EauGrandLyonCoordinator


def _tranche(contract_tranches: list[TrancheConsommation], numero: int) -> TrancheConsommation | None:
    for tranche in contract_tranches:
        if tranche.get("numero") == numero:
            return tranche
    return None


class _EauGrandLyonTrancheBase(_EauGrandLyonBase):
    """Base commune aux capteurs d'une tranche tarifaire donnée."""

    _attr_entity_registry_enabled_default = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: EauGrandLyonCoordinator,
        entry: EauGrandLyonConfigEntry,
        contract_ref: str,
        numero: int,
    ) -> None:
        super().__init__(coordinator, entry, contract_ref)
        self._numero = numero

    @property
    def _tranche_data(self) -> TrancheConsommation | None:
        return _tranche(self._contract.get("tranches_consommation_annee") or [], self._numero)

    @property
    def available(self) -> bool:
        return super().available and self._tranche_data is not None

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return {
            "numero_tranche": self._numero,
            "annee": self._contract.get("tranches_annee_reference"),
            "source": "Synthèse annuelle par tranche — espace client Eau du Grand Lyon",
        }


class EauGrandLyonTrancheVolumeSensor(_EauGrandLyonTrancheBase):
    """Volume consommé (m³) dans cette tranche, pour l'année en cours."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "m³"
    _attr_suggested_display_precision = 1

    def __init__(
        self,
        coordinator: EauGrandLyonCoordinator,
        entry: EauGrandLyonConfigEntry,
        contract_ref: str,
        numero: int,
    ) -> None:
        super().__init__(coordinator, entry, contract_ref, numero)
        self._attr_translation_key = f"tranche_{numero}_volume"
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_tranche_{numero}_volume"

    @property
    def native_value(self) -> float | None:
        tranche = self._tranche_data
        return tranche.get("volume_m3") if tranche else None


class EauGrandLyonTranchePrixSensor(_EauGrandLyonTrancheBase):
    """Prix unitaire (€/m³) de cette tranche, pour l'année en cours."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "EUR/m³"
    _attr_suggested_display_precision = 3

    def __init__(
        self,
        coordinator: EauGrandLyonCoordinator,
        entry: EauGrandLyonConfigEntry,
        contract_ref: str,
        numero: int,
    ) -> None:
        super().__init__(coordinator, entry, contract_ref, numero)
        self._attr_translation_key = f"tranche_{numero}_prix"
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_tranche_{numero}_prix"

    @property
    def native_value(self) -> float | None:
        tranche = self._tranche_data
        return tranche.get("prix_eur_m3") if tranche else None


class EauGrandLyonTrancheMontantSensor(_EauGrandLyonTrancheBase):
    """Montant HT (€) facturé pour cette tranche, pour l'année en cours."""

    # Pas de device_class WATER ni MEASUREMENT pour le volume : ici c'est un
    # montant, cohérent avec les autres capteurs de coût du projet.
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_suggested_display_precision = 2

    def __init__(
        self,
        coordinator: EauGrandLyonCoordinator,
        entry: EauGrandLyonConfigEntry,
        contract_ref: str,
        numero: int,
    ) -> None:
        super().__init__(coordinator, entry, contract_ref, numero)
        self._attr_translation_key = f"tranche_{numero}_montant"
        self._attr_unique_id = f"{entry.entry_id}_{contract_ref}_tranche_{numero}_montant"

    @property
    def native_value(self) -> float | None:
        tranche = self._tranche_data
        return tranche.get("montant_eur") if tranche else None
