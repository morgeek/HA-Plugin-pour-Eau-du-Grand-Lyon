"""Téléchargement de la facture dans le navigateur."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.eau_grand_lyon import invoice as invoice_module
from custom_components.eau_grand_lyon.api import ApiError
from custom_components.eau_grand_lyon.const import DOMAIN
from custom_components.eau_grand_lyon.invoice import InvoiceDownloadView, async_check_public_invoice


def _entry(*, domain=DOMAIN, date="2026-09-15", downloadable=True):
    coordinator = MagicMock()
    coordinator.data = {
        "contracts": {"REF1": {"factures": [{"id": 42, "date_edition": date, "telechargeable": downloadable}]}}
    }
    coordinator.api.get_invoice_pdf = AsyncMock(return_value=b"%PDF-test")
    return SimpleNamespace(domain=domain, runtime_data=coordinator)


def _request(entry):
    hass = MagicMock()
    hass.config_entries.async_get_entry.return_value = entry
    return SimpleNamespace(app={"hass": hass})


async def test_pdf_is_sent_as_attachment():
    response = await InvoiceDownloadView().get(_request(_entry()), "entry-1", "42")
    assert response.status == 200
    assert response.body == b"%PDF-test"
    assert response.headers["Content-Disposition"] == 'attachment; filename="facture_eau_2026-09-15.pdf"'
    assert response.headers["Cache-Control"] == "no-store"


async def test_filename_ignores_unexpected_characters():
    response = await InvoiceDownloadView().get(_request(_entry(date='"\r\nX: y')), "entry-1", "42")
    assert response.headers["Content-Disposition"] == 'attachment; filename="facture_eau.pdf"'


@pytest.mark.parametrize(
    ("entry", "invoice_id"),
    [
        (None, "42"),
        (_entry(domain="other"), "42"),
        (_entry(), "43"),
        (_entry(downloadable=False), "42"),
        (SimpleNamespace(domain=DOMAIN), "42"),
    ],
)
async def test_unknown_invoice_is_never_requested(entry, invoice_id):
    response = await InvoiceDownloadView().get(_request(entry), "entry-1", invoice_id)
    assert response.status == 404
    if entry is not None and hasattr(entry, "runtime_data"):
        entry.runtime_data.api.get_invoice_pdf.assert_not_awaited()


async def test_portal_error_returns_bad_gateway():
    entry = _entry()
    entry.runtime_data.api.get_invoice_pdf.side_effect = ApiError("panne")
    response = await InvoiceDownloadView().get(_request(entry), "entry-1", "42")
    assert response.status == 502


@pytest.mark.parametrize("present", [True, False])
async def test_invoice_left_in_www_is_reported(tmp_path, monkeypatch, present):
    if present:
        (tmp_path / DOMAIN).mkdir()
        (tmp_path / DOMAIN / "latest_invoice.pdf").write_bytes(b"%PDF")
    registry = SimpleNamespace(
        async_create_issue=MagicMock(), async_delete_issue=MagicMock(), IssueSeverity=MagicMock()
    )
    monkeypatch.setattr(invoice_module, "ir", registry)
    hass = MagicMock()
    hass.config.path.return_value = str(tmp_path)
    hass.async_add_executor_job = AsyncMock(side_effect=lambda func: func())

    await async_check_public_invoice(hass)

    assert registry.async_create_issue.called is present
    assert registry.async_delete_issue.called is not present


async def test_link_survives_the_portal_changing_the_invoice_id():
    entry = _entry()
    (invoice,) = entry.runtime_data.data["contracts"]["REF1"]["factures"]
    invoice["reference"] = "FAC1"
    key = invoice_module.invoice_key(invoice)
    invoice["id"] = "nouvel-id"
    response = await InvoiceDownloadView().get(_request(entry), "entry-1", key)
    assert response.status == 200
    entry.runtime_data.api.get_invoice_pdf.assert_awaited_once_with("nouvel-id")
