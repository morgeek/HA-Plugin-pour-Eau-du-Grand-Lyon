"""Statistiques long terme injectées dans un vrai Recorder (base SQLite en mémoire)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.statistics import list_statistic_ids, statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
)

from custom_components.eau_grand_lyon.const import DOMAIN

from .conftest import NOW, daily_response, raw_daily


@pytest.fixture
def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """Prépare la base du Recorder avant la création de l'instance hass."""


async def test_external_statistics_are_injected_into_the_recorder(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_api: dict[str, AsyncMock],
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)

    statistic_ids = {
        item["statistic_id"]
        for item in await recorder_mock.async_add_executor_job(list_statistic_ids, hass)
        if item["statistic_id"].startswith("eau_grand_lyon:")
    }
    assert statistic_ids == {
        "eau_grand_lyon:water_ab1234567890",
        "eau_grand_lyon:water_daily_ab1234567890",
        "eau_grand_lyon:cost_ab1234567890",
        "eau_grand_lyon:cost_daily_ab1234567890",
    }


async def _sums(recorder: Recorder, hass: HomeAssistant, statistic_id: str, period: str) -> list[float]:
    stats = await recorder.async_add_executor_job(
        statistics_during_period, hass, dt_util.utc_from_timestamp(0), None, {statistic_id}, period, None, {"sum"}
    )
    return [round(row["sum"], 2) for row in stats[statistic_id]]


async def test_missing_days_are_rebuilt_in_the_recorder(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_api: dict[str, AsyncMock],
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Les 5 et 6 octobre manquent : le total reste celui du compteur."""
    freezer.move_to(NOW)
    days = [day for day in raw_daily() if day["date"] not in ("2026-10-05", "2026-10-06")]
    mock_api["get_daily_consumptions"].side_effect = lambda *args, **kwargs: daily_response(days)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)

    sums = await _sums(recorder_mock, hass, "eau_grand_lyon:water_daily_ab1234567890", "hour")
    assert len(sums) == 12
    assert sums[-1] == 2.25


async def test_energy_cost_has_no_jump_on_price_change_or_new_year(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    mock_api: dict[str, AsyncMock],
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Ni un nouveau tarif ni le 1er janvier n'ajoutent de dépense dans Énergie."""
    await hass.config.async_set_time_zone("Europe/Paris")
    start = dt_util.parse_datetime("2026-12-31 22:30:00+00:00")
    assert start is not None
    freezer.move_to(start)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{config_entry.entry_id}_AB1234567890_energy_cost"
    )
    assert entity_id is not None
    before = hass.states.get(entity_id)
    assert before is not None
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=start)

    later = start + timedelta(hours=1)
    freezer.move_to(later)
    coordinator = config_entry.runtime_data
    for contract in coordinator.data["contracts"].values():
        contract["tarif_m3"] += 1
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    after = hass.states.get(entity_id)
    assert after is not None
    assert after.attributes["tarif_eur_m3"] == before.attributes["tarif_eur_m3"] + 1
    assert after.state == before.state
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=later)
    await async_wait_recording_done(hass)

    sums = await _sums(recorder_mock, hass, entity_id, "5minute")
    assert len(sums) == 2
    assert sums == [0.0, 0.0]
