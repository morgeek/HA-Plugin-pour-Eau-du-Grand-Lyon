"""Historique persistant (mensuel/journalier) pour Eau du Grand Lyon."""

from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import cast

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .models import DailyConsumption, MonthlyConsumption

_LOGGER = logging.getLogger(__name__)

# 37 mois couvrent le mois courant et les trois périodes homologues nécessaires
# au calcul Warsmann (l'API ne retourne que 12 mois).
MONTHLY_HISTORY_MAX_MONTHS = 37
DAILY_HISTORY_MAX_DAYS = 1097

# Caches persistants propres à une config entry (.storage/eau_grand_lyon_<entry_id>_<nom>).
ENTRY_STORE_NAMES = ("history", "monthly_history", "daily_history")


def entry_store_key(entry_id: str, name: str) -> str:
    """Clé `.storage` d'un cache persistant d'une config entry."""
    return f"{DOMAIN}_{entry_id}_{name}"


async def async_remove_entry_stores(hass: HomeAssistant, entry_id: str) -> None:
    """Supprime les caches persistants (historique, données hors-ligne) d'une entrée."""
    for name in ENTRY_STORE_NAMES:
        store: Store[dict[str, object]] = Store(hass, 1, entry_store_key(entry_id, name))
        await store.async_remove()


class RebuildableStore(Store[dict[str, object]]):
    """Store pour caches reconstructibles (historique mensuel, cache offline).

    Le Store par défaut lève NotImplementedError au chargement quand le fichier
    `.storage` porte une version antérieure à celle du code sans fonction de
    migration — ce qui plante le setup de l'intégration après une montée de
    version du schéma (ex. v1 -> v2 de l'historique mensuel).

    Ici les données sont entièrement reconstruites depuis l'API aux cycles
    suivants : une migration se résume donc à repartir d'un cache vide, ce qui
    est sûr et évite tout crash au démarrage.
    """

    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, object],
    ) -> dict[str, object]:
        _LOGGER.debug(
            "Cache %s en version %s.%s — reconstruction depuis l'API (reset)",
            self.key,
            old_major_version,
            old_minor_version,
        )
        return {}


def merge_monthly_history(
    stored: list[MonthlyConsumption],
    fresh: list[MonthlyConsumption],
    max_months: int = MONTHLY_HISTORY_MAX_MONTHS,
) -> list[MonthlyConsumption]:
    """Fusionne l'historique stocké avec les données fraîches de l'API.

    Les données fraîches priment sur les données stockées pour le même mois.
    Retourne la liste triée chronologiquement, plafonnée à max_months.
    """
    by_key: dict[tuple[object, object], MonthlyConsumption] = {}
    for entry in stored:
        key = (entry.get("annee"), entry.get("mois_index"))
        if None not in key:
            by_key[key] = entry
    for entry in fresh:
        key = (entry.get("annee"), entry.get("mois_index"))
        if None not in key:
            by_key[key] = entry  # API prime sur le stocké
    merged = sorted(
        by_key.values(),
        key=lambda e: (e.get("annee", 0), e.get("mois_index", 0)),
    )
    return merged[-max_months:]


def merge_daily_history(
    stored: list[DailyConsumption],
    fresh: list[DailyConsumption],
    max_days: int = DAILY_HISTORY_MAX_DAYS,
) -> list[DailyConsumption]:
    """Fusionne les journées, les données fraîches remplaçant les anciennes."""
    by_date: dict[str, DailyConsumption] = {}
    entries = stored if isinstance(stored, list) else []
    fresh_entries = fresh if isinstance(fresh, list) else []
    for entry in (*entries, *fresh_entries):
        date = entry.get("date")
        if date:
            by_date[str(date)] = entry
    return sorted(by_date.values(), key=lambda entry: str(entry.get("date", "")))[-max_days:]


def sanitize_daily_history(stored: object) -> dict[str, list[DailyConsumption]]:
    """Conserve uniquement les contrats et journées valides du cache."""
    if not isinstance(stored, dict):
        return {}
    sanitized: dict[str, list[DailyConsumption]] = {}
    for ref, entries in stored.items():
        if not isinstance(ref, str) or not isinstance(entries, list):
            continue
        valid_entries = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                datetime.fromisoformat(str(entry["date"]))
                value = float(entry["consommation_m3"])
                if not math.isfinite(value):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            valid_entries.append(cast(DailyConsumption, entry))
        if valid_entries:
            sanitized[ref] = valid_entries
    return sanitized


def fill_daily_gaps(entries: list[DailyConsumption]) -> list[DailyConsumption]:
    """Ajoute les journées que le portail n'a pas publiées, d'après l'index du compteur.

    L'index du portail est celui du début de journée : l'eau consommée pendant un
    trou vaut donc la différence d'index, moins les journées connues. Elle est
    répartie également sur les jours absents. Le total est exact, seul le détail
    par jour est estimé.
    """
    by_day = {
        date.fromisoformat(str(entry["date"])[:10]): entry
        for entry in sanitize_daily_history({"_": entries}).get("_", [])
    }
    days = sorted(by_day.items(), key=lambda item: item[0])
    meter = [(day, entry, index) for day, entry in days if (index := entry.get("index_m3")) is not None]

    # D'autres compteurs pourraient publier l'index de fin de journée : ne rien
    # estimer si la règle ne se vérifie pas sur les jours qui se suivent.
    checks = [
        abs(next_index - index - entry["consommation_m3"]) < 0.01
        for (day, entry, index), (next_day, _, next_index) in pairwise(meter)
        if (next_day - day).days == 1
    ]
    if not checks or sum(checks) < 0.9 * len(checks):
        return entries

    known = {day: entry["consommation_m3"] for day, entry in days}
    estimated: list[DailyConsumption] = []
    for (start, _, start_index), (end, _, end_index) in pairwise(meter):
        period = [start + timedelta(days=offset) for offset in range((end - start).days)]
        missing = [day for day in period if day not in known]
        volume = end_index - start_index - sum(known.get(day, 0.0) for day in period)
        if missing and volume > 0.0005:
            share = volume / len(missing)
            estimated.extend({"date": day.isoformat(), "consommation_m3": share} for day in missing)
    return sorted([*entries, *estimated], key=lambda entry: str(entry.get("date", ""))) if estimated else entries
