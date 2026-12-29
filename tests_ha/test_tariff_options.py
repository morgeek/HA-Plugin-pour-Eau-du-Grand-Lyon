"""Saisie et effacement des prix de la grille officielle dans un vrai Home Assistant."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eau_grand_lyon.const import (
    CONF_GRID_OTHER,
    CONF_GRID_TIER_2,
    CONF_TARIFF_MODE,
    TARIFF_MODE_OFFICIAL_2026,
)

from .conftest import CONTRACT_REF, NOW


async def test_grid_prices_can_be_entered_then_cleared(
    hass: HomeAssistant, mock_api: dict[str, AsyncMock], config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    async def submit(values: dict[str, object]) -> float:
        flow = await hass.config_entries.options.async_init(config_entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            flow["flow_id"], {CONF_TARIFF_MODE: TARIFF_MODE_OFFICIAL_2026, **values}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        return config_entry.runtime_data.data["contracts"][CONTRACT_REF]["tarif_m3"]

    built_in = await submit({})
    assert CONF_GRID_TIER_2 not in config_entry.options

    assert await submit({CONF_GRID_TIER_2: 1.5, CONF_GRID_OTHER: 2.25}) == 3.75
    assert config_entry.options[CONF_GRID_TIER_2] == 1.5

    # Vider les champs revient à la grille intégrée.
    assert await submit({}) == built_in
    assert CONF_GRID_TIER_2 not in config_entry.options


async def test_negative_grid_price_is_rejected(
    hass: HomeAssistant, mock_api: dict[str, AsyncMock], config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    flow = await hass.config_entries.options.async_init(config_entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(flow["flow_id"], {CONF_GRID_TIER_2: -1})
