"""Coût du tableau Énergie et journées absentes du portail (valeurs fictives)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.eau_grand_lyon.history import fill_daily_gaps
from custom_components.eau_grand_lyon.sensors.cost import EauGrandLyonEnergyCostSensor


def _sensor(contract, *, extra=None, state=None):
    coordinator = SimpleNamespace(data={"contracts": {"REF1": contract}})

    def index(_ref):
        for key in ("real_index", "index_journalier_dernier", "somme"):
            if contract.get(key) is not None:
                return contract[key]
        return None

    coordinator.get_cumulative_index = index
    sensor = EauGrandLyonEnergyCostSensor.__new__(EauGrandLyonEnergyCostSensor)
    EauGrandLyonEnergyCostSensor.__init__(sensor, coordinator, SimpleNamespace(entry_id="e1"), "REF1")
    sensor.coordinator = coordinator

    async def last_extra():
        return None if extra is None else SimpleNamespace(as_dict=lambda: extra)

    async def last_state():
        return None if state is None else SimpleNamespace(state=state)

    sensor.async_get_last_extra_data = last_extra
    sensor.async_get_last_state = last_state
    return sensor


async def _start(sensor):
    await sensor.async_added_to_hass()
    return sensor


@pytest.mark.asyncio
async def test_price_change_only_applies_to_new_water():
    contract = {"tarif_m3": 3.0, "index_journalier_dernier": 1000.0}
    sensor = await _start(_sensor(contract))
    assert sensor.native_value == 3000.0
    contract["tarif_m3"] = 4.0
    sensor._update_total()
    assert sensor.native_value == 3000.0
    contract["index_journalier_dernier"] = 1002.0
    sensor._update_total()
    assert sensor.native_value == 3008.0
    assert "last_reset" not in sensor.extra_state_attributes


@pytest.mark.asyncio
async def test_restart_resumes_total_and_counts_water_used_meanwhile():
    contract = {"tarif_m3": 4.0, "index_journalier_dernier": 1002.0}
    extra = {"total": 3000.0, "index": 1000.0, "from_meter": True}
    sensor = await _start(_sensor(contract, extra=extra))
    assert sensor.native_value == 3008.0
    assert sensor.extra_restore_state_data.as_dict() == {"total": 3008.0, "index": 1002.0, "from_meter": True}


@pytest.mark.asyncio
@pytest.mark.parametrize(("state", "expected"), [("2500.5", 2500.5), ("unavailable", 4000.0), ("nan", 4000.0)])
async def test_upgrade_keeps_the_displayed_total(state, expected):
    sensor = await _start(_sensor({"tarif_m3": 4.0, "index_journalier_dernier": 1000.0}, state=state))
    assert sensor.native_value == expected


@pytest.mark.asyncio
async def test_missing_price_then_back():
    contract = {"tarif_m3": 0, "index_journalier_dernier": 1000.0}
    sensor = await _start(_sensor(contract))
    assert sensor.native_value is None
    contract["tarif_m3"] = 2.0
    sensor._update_total()
    assert sensor.native_value == 2000.0


@pytest.mark.asyncio
async def test_index_drops_never_count_water_twice():
    contract = {"tarif_m3": 1.0, "real_index": 1000.0}
    sensor = await _start(_sensor(contract))
    for index, expected in ((997.0, 1000.0), (1001.0, 1001.0), (0.5, 1001.0), (2.5, 1003.0)):
        contract["real_index"] = index
        sensor._update_total()
        assert sensor.native_value == expected


@pytest.mark.asyncio
async def test_monthly_sum_and_meter_index_are_not_mixed():
    contract = {"tarif_m3": 1.0, "somme": 100.0}
    sensor = await _start(_sensor(contract))
    contract["index_journalier_dernier"] = 900.0
    sensor._update_total()
    assert sensor.native_value == 100.0
    contract.update(index_journalier_dernier=None, somme=110.0)
    sensor._update_total()
    assert sensor.native_value == 100.0
    contract["index_journalier_dernier"] = 903.0
    sensor._update_total()
    assert sensor.native_value == 103.0


def _day(day, conso, index=None):
    entry = {"date": f"2026-03-{day:02d}", "consommation_m3": conso}
    return entry if index is None else {**entry, "index_m3": index}


def _by_day(entries):
    return {entry["date"][-2:]: round(entry["consommation_m3"], 3) for entry in entries}


def test_gap_is_filled_from_the_meter_index():
    # 3 et 4 absents ; le 5 porte une moyenne sans index, comme sur le portail.
    days = [_day(1, 0.2, 100.0), _day(2, 0.3, 100.2), _day(5, 0.4), _day(6, 0.1, 101.9), _day(7, 0.1, 102.0)]
    filled = fill_daily_gaps(days)
    assert _by_day(filled) == {"01": 0.2, "02": 0.3, "03": 0.5, "04": 0.5, "05": 0.4, "06": 0.1, "07": 0.1}
    assert len(days) == 5
    # Une journée en double ne change rien.
    assert _by_day(fill_daily_gaps([_day(1, 0.2, 100.0), *days])) == _by_day(filled)


@pytest.mark.parametrize(
    "days",
    [
        [],
        [_day(1, 0.2), _day(4, 0.2)],
        # Aucun jour consécutif pour vérifier la règle.
        [_day(1, 0.2, 100.0), _day(4, 0.2, 101.0)],
        # Index de fin de journée : la règle ne s'applique pas.
        [_day(1, 0.2, 100.2), _day(2, 0.5, 100.7), _day(3, 0.1, 100.8), _day(6, 0.3, 102.0)],
        # Compteur remplacé pendant le trou.
        [_day(1, 0.2, 100.0), _day(2, 0.3, 100.2), _day(5, 0.4, 1.0), _day(6, 0.1, 1.4)],
        # Rien consommé pendant le trou.
        [_day(1, 0.2, 100.0), _day(2, 0.3, 100.2), _day(5, 0.4, 100.5), _day(6, 0.1, 100.9)],
    ],
)
def test_nothing_is_estimated_without_proof(days):
    assert fill_daily_gaps(days) == days
