"""Nettoyage de l'ancien appareil « compte » dans un vrai Home Assistant."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eau_grand_lyon.const import DOMAIN

from .conftest import NOW


async def test_orphaned_account_device_is_removed(
    hass: HomeAssistant,
    mock_api: dict[str, AsyncMock],
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to(NOW)
    config_entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    legacy = registry.async_get_or_create(
        config_entry_id=config_entry.entry_id, identifiers={(DOMAIN, config_entry.entry_id)}, name="Ancien compte"
    )

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert registry.async_get(legacy.id) is None
    remaining = dr.async_entries_for_config_entry(registry, config_entry.entry_id)
    assert len(remaining) == 1
    assert "Removed orphaned legacy device" in caplog.text
