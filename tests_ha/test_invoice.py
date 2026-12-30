"""Facture téléchargée par le navigateur, à travers le vrai serveur HTTP de Home Assistant."""

from __future__ import annotations

import re
from http import HTTPStatus
from pathlib import Path
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.persistent_notification import _async_get_or_create_notifications
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.eau_grand_lyon.api.client import EauGrandLyonApi
from custom_components.eau_grand_lyon.const import DOMAIN
from custom_components.eau_grand_lyon.diagnostics import async_get_config_entry_diagnostics

from .conftest import NOW


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_button_offers_a_link_that_downloads_the_invoice(
    hass: HomeAssistant,
    mock_api: dict[str, AsyncMock],
    config_entry: MockConfigEntry,
    hass_client_no_auth: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
    tmp_path: Path,
) -> None:
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "persistent_notification", {})
    await _setup(hass, config_entry)
    button = next(
        state.entity_id
        for state in hass.states.async_all("button")
        if "factur" in state.entity_id or "invoice" in state.entity_id
    )

    with patch.object(EauGrandLyonApi, "get_invoice_pdf", AsyncMock(return_value=b"%PDF-test")) as get_pdf:
        await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
        get_pdf.assert_not_awaited()
        (notification,) = _async_get_or_create_notifications(hass).values()
        link = re.search(r'href="([^"]+)"', notification["message"])
        assert link is not None
        client = await hass_client_no_auth()

        response = await client.get(link[1])
        assert response.status == HTTPStatus.OK
        assert await response.read() == b"%PDF-test"
        assert response.headers["Content-Disposition"] == 'attachment; filename="facture_eau_2026-09-15.pdf"'

        # Ni sans signature, ni pour une autre facture, ni après une heure.
        path, signature = link[1].split("?")
        assert (await client.get(path)).status == HTTPStatus.UNAUTHORIZED
        assert (await client.get(f"{path}0?{signature}")).status == HTTPStatus.UNAUTHORIZED
        freezer.tick(3601)
        assert (await client.get(link[1])).status == HTTPStatus.UNAUTHORIZED

    assert not (tmp_path / "www").exists()


async def test_invoice_left_in_www_raises_a_repair_until_deleted(
    hass: HomeAssistant,
    mock_api: dict[str, AsyncMock],
    config_entry: MockConfigEntry,
    tmp_path: Path,
) -> None:
    hass.config.config_dir = str(tmp_path)
    old_invoice = tmp_path / "www" / DOMAIN / "latest_invoice.pdf"
    old_invoice.parent.mkdir(parents=True)
    old_invoice.write_bytes(b"%PDF")
    await _setup(hass, config_entry)
    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, "public_invoice") is not None
    assert old_invoice.exists()

    old_invoice.unlink()
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get_issue(DOMAIN, "public_invoice") is None


async def test_diagnostics_hide_the_commune(
    hass: HomeAssistant,
    mock_api: dict[str, AsyncMock],
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, config_entry)
    diagnostics = str(await async_get_config_entry_diagnostics(hass, config_entry))
    assert "'commune': 'Lyon'" not in diagnostics
    assert "69123" not in diagnostics
