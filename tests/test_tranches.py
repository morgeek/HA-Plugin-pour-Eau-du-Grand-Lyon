"""Tests de la synthèse annuelle par tranche tarifaire (grille progressive).

Couvre la méthode API `get_consommations_tranches` (nouvel endpoint
`interfaces/portail/contrats/{id}/consommationsTranches`, découvert en
explorant l'API en direct) ainsi que les capteurs de tranche 1 et 2.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.eau_grand_lyon.api.client import EauGrandLyonApi
from custom_components.eau_grand_lyon.sensors.tranches import (
    EauGrandLyonTrancheMontantSensor,
    EauGrandLyonTranchePrixSensor,
    EauGrandLyonTrancheVolumeSensor,
)


def _make_api() -> EauGrandLyonApi:
    return EauGrandLyonApi(MagicMock(), "user@example.com", "secret")


# ── API : get_consommations_tranches ─────────────────────────────────────────


async def test_get_consommations_tranches_parses_values():
    api = _make_api()

    async def fake(sub_path, params=None):
        assert sub_path == "contrats/CID/consommationsTranches"
        assert params == {"annee": 2025}
        return {
            "annee": 2025,
            "consommationsTranches": [
                # Volontairement dans le désordre pour vérifier le tri par numéro.
                {
                    "numero": 2,
                    "quantite": {"value": 142.0, "unit": "m³"},
                    "prix": {"value": 1.296, "unit": "€/m³"},
                    "montant": {"value": 184.03, "currency": "EUR"},
                },
                {
                    "numero": 1,
                    "quantite": {"value": 12.0, "unit": "m³"},
                    "prix": {"value": 0.0, "unit": "€/m³"},
                    "montant": {"value": 0.0, "currency": "EUR"},
                },
            ],
            "pageHtmlRecapitulatifTranche": None,
        }

    api._get_portail = fake  # type: ignore[assignment]
    res = await api.get_consommations_tranches("CID", 2025)
    assert res["annee"] == 2025
    assert res["tranches"] == [
        {"numero": 1, "volume_m3": 12.0, "prix_eur_m3": 0.0, "montant_eur": 0.0},
        {"numero": 2, "volume_m3": 142.0, "prix_eur_m3": 1.296, "montant_eur": 184.03},
    ]


async def test_get_consommations_tranches_handles_unexpected_shape():
    api = _make_api()

    async def fake(sub_path, params=None):
        return None  # réponse inattendue (pas un dict)

    api._get_portail = fake  # type: ignore[assignment]
    res = await api.get_consommations_tranches("CID", 2026)
    assert res == {"annee": 2026, "tranches": []}


async def test_get_consommations_tranches_skips_malformed_entries():
    api = _make_api()

    async def fake(sub_path, params=None):
        return {
            "annee": 2026,
            "consommationsTranches": [
                "pas-un-dict",
                {"numero": "abc", "quantite": {"value": 1.0}},  # numero non numérique
                {"quantite": {"value": 1.0}},  # numero absent
                {"numero": 1, "quantite": None, "prix": {"value": "oops"}, "montant": {}},
            ],
        }

    api._get_portail = fake  # type: ignore[assignment]
    res = await api.get_consommations_tranches("CID", 2026)
    assert res["tranches"] == [
        {"numero": 1, "volume_m3": None, "prix_eur_m3": None, "montant_eur": None},
    ]


async def test_get_consommations_tranches_missing_annee_in_response_falls_back():
    api = _make_api()

    async def fake(sub_path, params=None):
        return {"consommationsTranches": []}

    api._get_portail = fake  # type: ignore[assignment]
    res = await api.get_consommations_tranches("CID", 2026)
    assert res == {"annee": 2026, "tranches": []}


# ── Capteurs ──────────────────────────────────────────────────────────────────

_TRANCHES = [
    {"numero": 1, "volume_m3": 12.0, "prix_eur_m3": 0.0, "montant_eur": 0.0},
    {"numero": 2, "volume_m3": 142.0, "prix_eur_m3": 1.296, "montant_eur": 184.03},
]


def _sensor(cls, contract_data, numero, ref="REF1"):
    coordinator = MagicMock()
    coordinator.data = {"contracts": {ref: contract_data}}
    entry = MagicMock()
    entry.entry_id = "test_entry"
    s = cls.__new__(cls)
    s.coordinator = coordinator
    s._entry = entry
    s._contract_ref = ref
    s._numero = numero
    return s


def test_tranche_volume_native_value():
    data = {"tranches_consommation_annee": _TRANCHES, "tranches_annee_reference": 2025}
    assert _sensor(EauGrandLyonTrancheVolumeSensor, data, 1).native_value == 12.0
    assert _sensor(EauGrandLyonTrancheVolumeSensor, data, 2).native_value == 142.0


def test_tranche_prix_native_value():
    data = {"tranches_consommation_annee": _TRANCHES, "tranches_annee_reference": 2025}
    assert _sensor(EauGrandLyonTranchePrixSensor, data, 1).native_value == 0.0
    assert _sensor(EauGrandLyonTranchePrixSensor, data, 2).native_value == 1.296


def test_tranche_montant_native_value():
    data = {"tranches_consommation_annee": _TRANCHES, "tranches_annee_reference": 2025}
    assert _sensor(EauGrandLyonTrancheMontantSensor, data, 1).native_value == 0.0
    assert _sensor(EauGrandLyonTrancheMontantSensor, data, 2).native_value == 184.03


def test_tranche_sensor_native_value_none_when_tranche_absent():
    data = {"tranches_consommation_annee": [_TRANCHES[0]], "tranches_annee_reference": 2025}
    # Seule la tranche 1 existe : la tranche 2 n'a pas de valeur.
    assert _sensor(EauGrandLyonTrancheVolumeSensor, data, 2).native_value is None


def test_tranche_sensor_unavailable_when_tranche_missing():
    data = {"tranches_consommation_annee": [_TRANCHES[0]], "tranches_annee_reference": 2025}
    sensor = _sensor(EauGrandLyonTrancheVolumeSensor, data, 2)
    assert sensor.available is False


def test_tranche_sensor_available_when_tranche_present():
    data = {"tranches_consommation_annee": _TRANCHES, "tranches_annee_reference": 2025}
    sensor = _sensor(EauGrandLyonTrancheVolumeSensor, data, 1)
    assert sensor.available is True


def test_tranche_sensor_extra_state_attributes():
    data = {"tranches_consommation_annee": _TRANCHES, "tranches_annee_reference": 2025}
    sensor = _sensor(EauGrandLyonTrancheVolumeSensor, data, 1)
    attrs = sensor.extra_state_attributes
    assert attrs["numero_tranche"] == 1
    assert attrs["annee"] == 2025


def test_tranche_entities_are_disabled_by_default_and_diagnostic():
    for cls in (
        EauGrandLyonTrancheVolumeSensor,
        EauGrandLyonTranchePrixSensor,
        EauGrandLyonTrancheMontantSensor,
    ):
        assert cls._attr_entity_registry_enabled_default is False


def test_tranche_sensor_unique_ids_and_translation_keys():
    coordinator = MagicMock()
    coordinator.data = {"contracts": {}}
    entry = MagicMock()
    entry.entry_id = "entry1"
    volume = EauGrandLyonTrancheVolumeSensor(coordinator, entry, "REF1", 1)
    assert volume._attr_unique_id == "entry1_REF1_tranche_1_volume"
    assert volume._attr_translation_key == "tranche_1_volume"
    prix = EauGrandLyonTranchePrixSensor(coordinator, entry, "REF1", 2)
    assert prix._attr_unique_id == "entry1_REF1_tranche_2_prix"
    montant = EauGrandLyonTrancheMontantSensor(coordinator, entry, "REF1", 2)
    assert montant._attr_unique_id == "entry1_REF1_tranche_2_montant"
