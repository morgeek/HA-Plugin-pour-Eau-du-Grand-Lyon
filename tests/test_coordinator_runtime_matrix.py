"""Runtime behavior matrix for coordinator persistence, calculations, and recorder fallbacks."""

from __future__ import annotations

import asyncio
import calendar
import json
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.eau_grand_lyon import analytics
from custom_components.eau_grand_lyon import recorder_statistics as stats_module
from custom_components.eau_grand_lyon.api.cycle_cache import CycleCachedApi
from custom_components.eau_grand_lyon.coordinator import EauGrandLyonCoordinator
from custom_components.eau_grand_lyon.outages import parse_outage_alertes
from homeassistant.exceptions import HomeAssistantError


def _coordinator() -> EauGrandLyonCoordinator:
    coord = EauGrandLyonCoordinator.__new__(EauGrandLyonCoordinator)
    coord._entry = MagicMock()
    coord._entry.entry_id = "entry-1"
    coord._entry.data = {"tarif_m3": 4.0}
    coord._entry.options = {}
    coord.hass = MagicMock()
    coord.data = None
    coord._last_good_data = None
    coord._monthly_history = {}
    coord._daily_history = {}
    coord._cumulative_index_cache = {}
    coord._prev_nb_alertes = 0
    coord.vacation_mode = False
    coord.vacation_since = None
    coord._persistent_data_loaded = False
    coord._persistent_data_lock = asyncio.Lock()
    coord._store = MagicMock()
    coord._monthly_history_store = MagicMock()
    coord._daily_history_store = MagicMock()
    return coord


@pytest.mark.asyncio
async def test_initialize_and_load_all_persistent_stores_with_timestamp_normalization():
    coord = _coordinator()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    coord._monthly_history_store.async_load = AsyncMock(return_value={"REF1": [{"annee": 2026}]})
    coord._daily_history_store.async_load = AsyncMock(
        return_value={
            "REF1": [
                {"date": "2026-08-01", "consommation_m3": 0.2},
                {"date": "2026-08-02"},  # volume absent : ferait planter les agrégats
                {"date": "pas-une-date", "consommation_m3": 0.1},
            ],
            12: [],
            "BROKEN": "not-list",
        }
    )
    coord._store.async_load = AsyncMock(
        return_value={
            "contracts": {"REF1": {}},
            "last_update_success_time": now.isoformat(),
            "offline_since": "invalid",
            "last_failure_time": now.isoformat(),
            "cache_saved_at": now.isoformat(),
        }
    )

    await coord.async_initialize()
    await coord.async_initialize()

    assert coord._persistent_data_loaded is True
    assert coord._monthly_history == {"REF1": [{"annee": 2026}]}
    assert coord._daily_history == {"REF1": [{"date": "2026-08-01", "consommation_m3": 0.2}]}
    assert coord.data["offline_mode"] is False
    assert coord.data["offline_since"] is None
    assert isinstance(coord.data["last_update_success_time"], datetime)
    coord._store.async_load.assert_awaited_once()


@pytest.mark.asyncio
async def test_expired_and_corrupt_persistent_stores_are_safely_ignored():
    expired = _coordinator()
    expired._monthly_history_store.async_load = AsyncMock(return_value={})
    expired._daily_history_store.async_load = AsyncMock(return_value={})
    expired._store.async_load = AsyncMock(
        return_value={
            "contracts": {"REF1": {}},
            "cache_saved_at": (datetime.now(timezone.utc) - timedelta(days=400)).isoformat(),
        }
    )
    expired._store.async_remove = AsyncMock()
    await expired._load_persistent_data()
    expired._store.async_remove.assert_awaited_once()
    assert expired._last_good_data is None

    corrupt = _coordinator()
    corrupt._monthly_history_store.async_load = AsyncMock(side_effect=json.JSONDecodeError("bad", "x", 0))
    corrupt._daily_history_store.async_load = AsyncMock(side_effect=OSError("daily broken"))
    corrupt._store.async_load = AsyncMock(side_effect=KeyError("cache broken"))
    await corrupt._load_persistent_data()
    assert corrupt._monthly_history == {}
    assert corrupt._daily_history == {}
    assert corrupt._last_good_data is None


@pytest.mark.asyncio
async def test_save_clear_and_close_persistence_paths_are_best_effort():
    coord = _coordinator()
    now = datetime.now(timezone.utc)
    coord._last_good_data = {
        "contracts": {"REF1": {}},
        "last_update_success_time": now,
        "last_failure_time": now,
    }
    coord._store.async_save = AsyncMock()
    coord._monthly_history_store.async_save = AsyncMock()
    coord._daily_history_store.async_save = AsyncMock()

    await coord._save_persistent_data()
    saved = coord._store.async_save.await_args.args[0]
    assert isinstance(saved["last_update_success_time"], str)
    assert saved["offline_mode"] is False
    await coord._save_monthly_history()
    await coord._save_daily_history()

    coord._store.async_save = AsyncMock(side_effect=TypeError("serialize"))
    coord._monthly_history_store.async_save = AsyncMock(side_effect=OSError("monthly"))
    coord._daily_history_store.async_save = AsyncMock(side_effect=OSError("daily"))
    await coord._save_persistent_data()
    await coord._save_monthly_history()
    await coord._save_daily_history()

    coord._store.async_remove = AsyncMock()
    coord._monthly_history_store.async_remove = AsyncMock()
    coord._daily_history_store.async_remove = AsyncMock()
    coord.data = {"contracts": {"REF1": {}}}
    await coord.async_clear_cache()
    assert coord.data == {}
    assert coord._last_good_data is None

    coord.api = MagicMock()
    coord.api.async_revoke_token = AsyncMock()
    coord._own_session = MagicMock(closed=False)
    coord._own_session.close = AsyncMock()
    await coord.async_close()
    coord.api.async_revoke_token.assert_awaited_once()
    # Home Assistant détache lui-même la session ; close() est neutralisé par HA.
    coord._own_session.close.assert_not_awaited()


def test_tariff_intelligence_eco_score_and_date_calculation_edge_cases():
    coord = _coordinator()
    coord._entry.options = {"price_entity": "sensor.price"}
    coord.hass.states.get.return_value = MagicMock(state="4.25")
    assert coord._calculate_tarif_m3() == 4.25
    coord.hass.states.get.return_value = MagicMock(state="bad")
    assert coord._calculate_tarif_m3() == 4.0
    coord._entry.options = {"tarif_m3": "bad"}
    assert coord._calculate_tarif_m3() > 0

    assert analytics.consumption_n1([]) == (None, None)
    assert analytics.consumption_n1(
        [
            {"mois_index": 7, "annee": 2025, "consommation_m3": 8.0, "label": "Août 2025"},
            {"mois_index": 7, "annee": 2026, "consommation_m3": 9.0, "label": "Août 2026"},
        ]
    ) == (8.0, "Août 2025")
    assert analytics.trend_and_prediction(None, None, [], 4.0) == (None, None, None)
    assert analytics.trend_and_prediction(10, 5, [{"date": "bad"}], 4.0)[2] == 100.0
    assert analytics.trend_and_prediction(10, 5, [{"date": "2020-01-01"}], 4.0) == (None, None, 100.0)

    assert analytics.household_size({"nombre_habitants": "4 personnes"}, 1, 2) == 1
    assert analytics.household_size({"nombre_habitants": "4 personnes"}, None, 2) == 4
    assert analytics.household_size({"nombre_habitants": "0 personne"}, None, 2) == 2
    assert analytics.eco_score(None, 1)[1] == "Inconnu"
    for volume, grade in ((2, "A"), (3, "B"), (5, "C"), (7, "D"), (9, "E"), (12, "F"), (15, "G")):
        assert analytics.eco_score(volume, 1)[1] == grade

    assert analytics.estimate_next_bill_date(None) is None
    assert analytics.estimate_next_bill_date("invalid") is None
    assert analytics.experimental_leak_30d(False, []) is None
    assert analytics.experimental_leak_30d(True, [{"volume_fuite_estime_m3": 0.1}]) == 0.1


@pytest.mark.asyncio
async def test_real_index_vacation_and_statistic_error_branches(monkeypatch):
    coord = _coordinator()
    cycle = MagicMock()
    cycle.get_derniere_releve_siamm = AsyncMock(
        side_effect=[
            {"grandeursPhysiques": [{"modeleGrandeurPhysique": {"code": "VOLUME"}, "valeur": 321}]},
            None,
            None,
        ]
    )
    assert await coord._get_real_index(cycle, True, "C1", []) == 321
    assert await coord._get_real_index(cycle, True, "C1", [{"index_m3": 12.3}]) == 12.3
    assert await coord._get_real_index(cycle, True, "C1", []) is None

    coord.vacation_mode = True
    coord.vacation_since = date(2026, 8, 1)
    assert coord._check_vacation_alert({"REF1": {"consommations_journalieres": []}}) is False
    # Le jour du départ est ignoré, seules les journées suivantes comptent.
    departure_day = {"REF1": {"consommations_journalieres": [{"date": "2026-08-01", "consommation_m3": 0.1}]}}
    assert coord._check_vacation_alert(departure_day) is False
    next_day = {"REF1": {"consommations_journalieres": [{"date": "2026-08-02", "consommation_m3": 0.1}]}}
    assert coord._check_vacation_alert(next_day) is True
    coord.vacation_mode = False
    assert coord._check_vacation_alert(next_day) is False

    with patch.object(stats_module, "StatisticData", new=lambda **kwargs: kwargs):
        series = stats_module.build_monthly_series(
            [
                {"annee": 2026, "mois_index": 99, "consommation_m3": 1},
                {"annee": 2026, "mois_index": 0, "consommation_m3": 1},
            ],
            lambda value: value,
            None,
            2,
        )
        assert len(series) == 1
        daily = stats_module.build_daily_series(
            [
                {"date": "bad", "consommation_m3": 1},
                {"date": "2026-01-01", "consommation_m3": "bad"},
            ]
        )
        assert daily == []

    await stats_module.async_inject_series(coord.hass, {}, [], "empty")
    monkeypatch.setattr(stats_module, "async_add_external_statistics", AsyncMock())
    await stats_module.async_inject_series(coord.hass, {}, [MagicMock()], "async")
    monkeypatch.setattr(
        stats_module,
        "async_add_external_statistics",
        MagicMock(side_effect=HomeAssistantError("recorder rejected")),
    )
    await stats_module.async_inject_series(coord.hass, {}, [MagicMock()], "failure")


@pytest.mark.asyncio
async def test_last_recorder_anchor_datetime_timestamp_empty_and_failure(monkeypatch):
    coord = _coordinator()
    recorder = MagicMock()
    recorder.async_add_executor_job = AsyncMock(
        side_effect=[
            {},
            {"stat": [{"start": datetime(2026, 8, 1, tzinfo=timezone.utc), "sum": 20, "state": 5}]},
            {"stat": [{"start": datetime(2026, 7, 1, tzinfo=timezone.utc).timestamp(), "sum": 10, "state": 2}]},
            RuntimeError("recorder down"),
        ]
    )
    monkeypatch.setattr(stats_module, "_HAS_LAST_STATS", True)
    monkeypatch.setattr(stats_module, "_get_recorder_instance", MagicMock(return_value=recorder), raising=False)
    monkeypatch.setattr(stats_module, "_get_last_statistics", MagicMock(), raising=False)

    assert await stats_module.async_last_recorded_anchor(coord.hass, "stat") is None
    assert await stats_module.async_last_recorded_anchor(coord.hass, "stat") == ((2026, 8), 15.0)
    assert await stats_module.async_last_recorded_anchor(coord.hass, "stat") == ((2026, 7), 8.0)
    assert await stats_module.async_last_recorded_anchor(coord.hass, "stat") is None

    monkeypatch.setattr(stats_module, "_HAS_LAST_STATS", False)
    assert await stats_module.async_last_recorded_anchor(coord.hass, "stat") is None


@pytest.mark.asyncio
async def test_recorder_absence_daily_index_and_cycle_cache_wrappers(monkeypatch):
    coord = _coordinator()
    monkeypatch.setattr(stats_module, "_HAS_RECORDER", False)
    await coord._inject_statistics({"REF1": {"consommations": []}})

    coord.data = {"contracts": {"REF1": {"index_journalier_dernier": 123.4567}}}
    assert coord.get_cumulative_index("REF1") == 123.457

    api = MagicMock()
    method_names = (
        "get_contracts",
        "get_alertes",
        "get_interventions",
        "get_factures",
        "get_factures_contrat",
        "get_monthly_consumptions",
        "get_daily_consumptions",
        "get_alerte_surconsommation",
        "get_date_prochaine_facture",
        "get_point_de_service_etendu",
        "get_courbe_de_charge",
        "get_derniere_releve_siamm",
    )
    for name in method_names:
        setattr(api, name, AsyncMock(return_value=name))
    cycle = CycleCachedApi(api)

    assert await cycle.get_contracts() == "get_contracts"
    assert await cycle.get_alertes() == "get_alertes"
    assert await cycle.get_interventions() == "get_interventions"
    assert await cycle.get_factures() == "get_factures"
    assert await cycle.get_factures_contrat("C1") == "get_factures_contrat"
    assert await cycle.get_monthly_consumptions("C1") == "get_monthly_consumptions"
    assert await cycle.get_daily_consumptions("C1", 30) == "get_daily_consumptions"
    assert await cycle.get_alerte_surconsommation("C1") == "get_alerte_surconsommation"
    assert await cycle.get_date_prochaine_facture("C1") == "get_date_prochaine_facture"
    assert await cycle.get_point_de_service_etendu("C1") == "get_point_de_service_etendu"
    assert await cycle.get_courbe_de_charge("C1", 3) == "get_courbe_de_charge"
    assert await cycle.get_derniere_releve_siamm("C1") == "get_derniere_releve_siamm"
    await cycle.aclose()


def test_outage_parser_ignores_malformed_alert_and_normalizes_fallback_fields():
    alerts = [
        None,
        {"id": 1, "typeCode": "maintenance", "dateDebut": "2026-09-02T10:00:00", "description": "x"},
    ]
    assert parse_outage_alertes(alerts) == [
        {
            "titre": "Interruption service eau",
            "date_debut": "2026-09-02",
            "date_fin": None,
            "type": "MAINTENANCE",
            "description": "x",
            "reference": "1",
        }
    ]


def test_trend_and_prediction_uses_current_month_daily_entries() -> None:
    now = analytics.local_now()
    month_start = now.replace(day=1)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    daily = [
        {"date": (month_start - timedelta(days=1)).strftime("%Y-%m-%d"), "consommation_m3": 9.0},
        {"date": month_start.strftime("%Y-%m-%d"), "consommation_m3": 0.2},
    ]

    # 12.0 is the last monthly reading (previous month): it must not be extrapolated.
    pred, cost, tendance = analytics.trend_and_prediction(12.0, 6.0, daily, 4.0)

    assert pred == round(0.2 * days_in_month, 1)
    assert cost == round(pred * 4.0, 2)
    assert tendance == 100.0


def test_current_month_actual_sums_daily_entries_for_current_month() -> None:
    now = analytics.local_now()
    month_start = now.replace(day=1)
    daily = [
        {"date": (month_start - timedelta(days=1)).strftime("%Y-%m-%d"), "consommation_m3": 9.0},
        {"date": month_start.strftime("%Y-%m-%d"), "consommation_m3": 0.2},
        {"date": (month_start + timedelta(days=1)).strftime("%Y-%m-%d"), "consommation_m3": 1.0},
    ]

    volume, jours_ecoules = analytics.current_month_actual(daily)

    # Seules les 2 entrées du mois en cours comptent (9.0, la veille, est exclue).
    assert volume == 1.2
    assert jours_ecoules == 2


def test_current_month_actual_returns_none_without_current_month_entries() -> None:
    assert analytics.current_month_actual([]) == (None, None)
    assert analytics.current_month_actual([{"date": "2020-01-01", "consommation_m3": 9.0}]) == (None, None)


def test_current_month_actual_returns_none_on_unparseable_date() -> None:
    now = analytics.local_now()
    prefixe = now.strftime("%Y-%m-")
    assert analytics.current_month_actual([{"date": f"{prefixe}bad", "consommation_m3": 1.0}]) == (None, None)


def test_current_month_actual_backs_trend_and_prediction() -> None:
    """trend_and_prediction doit extrapoler exactement le cumul retourné par current_month_actual."""
    now = analytics.local_now()
    month_start = now.replace(day=1)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    daily = [{"date": month_start.strftime("%Y-%m-%d"), "consommation_m3": 0.2}]

    volume, jours_ecoules = analytics.current_month_actual(daily)
    pred, _cost, _tendance = analytics.trend_and_prediction(12.0, 6.0, daily, 4.0)

    assert pred == round((volume / jours_ecoules) * days_in_month, 1)


def test_trend_and_prediction_uses_lyon_date_at_month_boundary() -> None:
    # 1er novembre 00:30 à Lyon = 31 octobre 23:30 UTC : le mois courant est novembre.
    lyon_now = datetime(2026, 11, 1, 0, 30, tzinfo=analytics.LOCAL_TZ)
    daily = [
        {"date": "2026-10-31", "consommation_m3": 9.0},
        {"date": "2026-11-01", "consommation_m3": 0.2},
    ]

    with patch.object(analytics, "local_now", return_value=lyon_now):
        pred, _cost, _tendance = analytics.trend_and_prediction(12.0, 6.0, daily, 4.0)
        assert analytics.drought_level() == "normal"

    assert pred == 6.0  # 0.2 m³ × 30 jours, et non 9.2 m³ extrapolés sur octobre
