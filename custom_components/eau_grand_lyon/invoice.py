"""Téléchargement de la dernière facture dans le navigateur.

Le PDF est demandé au portail au moment du clic et renvoyé directement au
navigateur : rien n'est écrit sur le disque. L'adresse exige une session Home
Assistant ou un lien signé, valable une heure.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from aiohttp import web
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .api import ApiError, AuthenticationError, NetworkError, WafBlockedError
from .const import DOMAIN

if TYPE_CHECKING:
    from . import EauGrandLyonConfigEntry

_LOGGER = logging.getLogger(__name__)

INVOICE_URL = "/api/eau_grand_lyon/invoice/{entry_id}/{key}"
LINK_VALIDITY = timedelta(hours=1)
PUBLIC_INVOICE_ISSUE = "public_invoice"


def latest_downloadable_invoice(contract: Mapping[str, Any]) -> dict[str, Any] | None:
    """Retourne la facture la plus récente dont le portail fournit le PDF."""
    return next(
        (
            invoice
            for invoice in contract.get("factures", [])
            if invoice.get("id") not in (None, "") and invoice.get("telechargeable") is not False
        ),
        None,
    )


def invoice_key(invoice: Mapping[str, Any]) -> str:
    """Clé stable d'une facture : le portail change son ``id`` à chaque réponse."""
    return str(invoice.get("reference") or invoice.get("id"))


@callback
def async_signed_invoice_url(hass: HomeAssistant, entry_id: str, key: str) -> str:
    """Retourne un lien temporaire, utilisable sans en-tête d'authentification."""
    path = INVOICE_URL.format(entry_id=quote(entry_id, safe=""), key=quote(key, safe=""))
    return async_sign_path(hass, path, LINK_VALIDITY, use_content_user=True)


def _known_invoice(entry: EauGrandLyonConfigEntry | None, key: str) -> dict[str, Any] | None:
    """Retourne la facture seulement si elle appartient à un contrat de cette entrée."""
    if entry is None or entry.domain != DOMAIN:
        return None
    coordinator = getattr(entry, "runtime_data", None)
    contracts = ((coordinator.data or {}) if coordinator is not None else {}).get("contracts", {})
    for contract in contracts.values():
        for invoice in contract.get("factures", []):
            if invoice_key(invoice) == key and invoice.get("telechargeable") is not False:
                return dict(invoice)
    return None


class InvoiceDownloadView(HomeAssistantView):
    """Sert le duplicata PDF d'une facture en pièce jointe."""

    url = INVOICE_URL
    name = "api:eau_grand_lyon:invoice"
    requires_auth = True

    async def get(self, request: web.Request, entry_id: str, key: str) -> web.Response:
        """Demande le PDF au portail et le transmet au navigateur."""
        entry = request.app[KEY_HASS].config_entries.async_get_entry(entry_id)
        invoice = _known_invoice(entry, key)
        if entry is None or invoice is None:
            return web.Response(status=HTTPStatus.NOT_FOUND, text="Facture introuvable.")

        try:
            pdf_data = await entry.runtime_data.api.get_invoice_pdf(str(invoice["id"]))
        except (NetworkError, WafBlockedError, ApiError, AuthenticationError, OSError, ValueError, KeyError) as err:
            _LOGGER.warning("Téléchargement de la facture impossible : %s", err)
            return web.Response(
                status=HTTPStatus.BAD_GATEWAY,
                text="Le portail Eau du Grand Lyon n'a pas fourni la facture. Réessayez plus tard.",
            )

        date = re.sub(r"[^0-9-]", "", str(invoice.get("date_edition") or ""))
        filename = f"facture_eau_{date}.pdf" if date else "facture_eau.pdf"
        return web.Response(
            body=pdf_data,
            content_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )


async def async_check_public_invoice(hass: HomeAssistant) -> None:
    """Signale la facture que les versions 3.8.0 et antérieures laissaient dans ``www``.

    Home Assistant sert ce dossier sans authentification. Le fichier n'est pas
    supprimé d'office : il appartient à l'utilisateur.
    """
    path = Path(hass.config.path("www")) / DOMAIN / "latest_invoice.pdf"
    if await hass.async_add_executor_job(path.is_file):
        ir.async_create_issue(
            hass,
            DOMAIN,
            PUBLIC_INVOICE_ISSUE,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=PUBLIC_INVOICE_ISSUE,
            translation_placeholders={"path": str(path)},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, PUBLIC_INVOICE_ISSUE)
