"""Pannes du portail et changement d'année dans un vrai Home Assistant."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eau_grand_lyon.api import ApiError
from custom_components.eau_grand_lyon.const import CONF_TARIFF_MODE, TARIFF_MODE_OFFICIAL_2026

from .conftest import CONTRACT_REF, NOW

INDEX = "sensor.eau_du_grand_lyon_index_compteur"


@pytest.fixture(autouse=True)
def no_retry_delay():
    """Supprime l'attente entre deux tentatives."""
    with patch("custom_components.eau_grand_lyon.coordinator.NETWORK_RETRY_BASE_DELAY_S", 0.0):
        yield


async def _setup(hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory, now: str = NOW) -> None:
    freezer.move_to(now)
    hass.config.language = "fr"
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param({"side_effect": ApiError("Portail indisponible (503)")}, id="connexion-503"),
        pytest.param({"return_value": []}, id="aucun-contrat"),
    ],
)
async def test_portal_outage_keeps_cached_data_and_recovers(
    hass: HomeAssistant,
    mock_api: dict[str, AsyncMock],
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    failure: dict[str, object],
) -> None:
    await _setup(hass, config_entry, freezer)
    coordinator = config_entry.runtime_data
    contracts = mock_api["get_contracts"].return_value
    before = hass.states.get(INDEX).state

    mock_api["get_contracts"].configure_mock(**failure)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.data["offline_mode"] is True
    assert CONTRACT_REF in coordinator.data["contracts"]
    assert hass.states.get(INDEX).state == before
    assert not hass.config_entries.flow.async_progress()

    mock_api["get_contracts"].configure_mock(side_effect=None, return_value=contracts)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data["offline_mode"] is False


async def test_december_cost_is_unchanged_in_january(
    hass: HomeAssistant, mock_api: dict[str, AsyncMock], config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Le coût de décembre ne dépend pas de la date à laquelle on le consulte."""
    mock_api["get_monthly_consumptions"].return_value = [
        {"annee": 2026, "mois": month, "consommation": 12.0} for month in range(12)
    ]
    await _setup(hass, config_entry, freezer, "2026-12-31 10:00:00+00:00")
    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, CONF_TARIFF_MODE: TARIFF_MODE_OFFICIAL_2026}
    )
    await hass.async_block_till_done()
    december = config_entry.runtime_data.data["contracts"][CONTRACT_REF]["cout_mois_courant_eur"]

    freezer.move_to("2027-01-05 10:00:00+00:00")
    await config_entry.runtime_data.async_refresh()
    january = config_entry.runtime_data.data["contracts"][CONTRACT_REF]

    assert january["cout_mois_courant_eur"] == december
    assert january["consommation_cumulee_annee"] == 0
