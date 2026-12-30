"""PKCE OAuth helpers for Eau du Grand Lyon."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

import aiohttp

from .endpoints import (
    AUTHORIZE_URL,
    BROWSER_NAV_HEADERS,
    CLIENT_ID,
    LOGIN_URL,
    REDIRECT_URI,
    TOKEN_REVOKE_URL,
    TOKEN_URL,
)

_LOGGER = logging.getLogger(__name__)


def _new_correlation_id() -> str:
    return uuid.uuid4().hex[:12]


def _log_http_event(
    *,
    phase: str,
    correlation_id: str,
    method: str,
    url: str,
    duration_ms: float,
    status: int | None = None,
    error: Exception | None = None,
) -> None:
    extra = {
        "correlation_id": correlation_id,
        "http_method": method,
        "http_url": url,
        "duration_ms": round(duration_ms, 1),
        "phase": phase,
    }
    if status is not None:
        extra["http_status"] = status
    if error is None:
        _LOGGER.debug(
            "api_http phase=%s cid=%s method=%s status=%s duration_ms=%.1f url=%s",
            phase,
            correlation_id,
            method,
            status,
            duration_ms,
            url,
            extra=extra,
        )
    else:
        extra["error_type"] = type(error).__name__
        _LOGGER.warning(
            "api_http phase=%s cid=%s method=%s status=%s duration_ms=%.1f url=%s error=%s",
            phase,
            correlation_id,
            method,
            status,
            duration_ms,
            url,
            type(error).__name__,
            extra=extra,
        )


class AuthenticationError(Exception):
    """Identifiants invalides ou flux OAuth2 echoue."""


class WafBlockedError(Exception):
    """Le WAF Apache a bloque la requete (HTTP 403)."""


class ApiError(Exception):
    """Erreur generique lors d'un appel API."""


class HttpError(ApiError):
    """Erreur HTTP avec statut exploitable par les fallbacks optionnels."""

    def __init__(self, status: int, method: str, url: str, message: str = "") -> None:
        self.status = status
        super().__init__(f"HTTP {status} sur {method} {url}: {message}")


class NetworkError(Exception):
    """Erreur reseau / timeout lors d'un appel API."""


def _is_transient_status(status: int) -> bool:
    """Vrai pour une indisponibilité du portail, qui ne dit rien des identifiants."""
    return status in (408, 429) or status >= 500


def _compute_code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _extract_code_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    code = qs.get("code", [None])[0]
    if not code:
        frag = parse_qs(parsed.fragment)
        code = frag.get("code", [None])[0]
    return code


@dataclass(frozen=True)
class AuthUrls:
    """URLs required for one authentication attempt."""

    login_url: str
    authorize_url: str
    token_url: str


class EauGrandLyonAuth:
    """OAuth2 PKCE authenticator bound to a client session."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
    ) -> None:
        self._session = session
        self._email = email
        self._password = password
        self._access_token: str | None = None
        # Sérialise les ré-authentifications : lors d'un cycle, plusieurs requêtes
        # concurrentes reçoivent un 401 en même temps et déclenchent chacune un
        # flux OAuth complet — tempête de login contre un WAF agressif. Le premier
        # ré-authentifie, les suivants réutilisent le token fraîchement obtenu.
        self._auth_lock = asyncio.Lock()

    @property
    def access_token(self) -> str | None:
        return self._access_token

    @access_token.setter
    def access_token(self, value: str | None) -> None:
        self._access_token = value

    async def authenticate(self, correlation_id: str | None = None) -> str:
        # Snapshot AVANT le lock : si un autre appel concurrent rafraîchit le token
        # pendant qu'on attend, on réutilise le sien au lieu de relancer un login.
        token_before = self._access_token
        async with self._auth_lock:
            if self._access_token and self._access_token != token_before:
                return self._access_token
            correlation_id = correlation_id or _new_correlation_id()
            _LOGGER.debug("auth_start cid=%s", correlation_id)
            return await self._authenticate_with_urls(
                AuthUrls(LOGIN_URL, AUTHORIZE_URL, TOKEN_URL),
                correlation_id,
            )

    async def _authenticate_with_urls(self, urls: AuthUrls, correlation_id: str) -> str:
        start = time.perf_counter()
        try:
            async with self._session.post(
                urls.login_url,
                data={
                    "username": self._email,
                    "password": self._password,
                    "client_id": CLIENT_ID,
                },
                headers={
                    **BROWSER_NAV_HEADERS,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
            ) as resp:
                login_body = await resp.text()
                login_status = resp.status
            _log_http_event(
                phase="auth_login",
                correlation_id=correlation_id,
                method="POST",
                url=urls.login_url,
                duration_ms=(time.perf_counter() - start) * 1000,
                status=login_status,
            )
        except (aiohttp.ClientError, TimeoutError) as err:
            _log_http_event(
                phase="auth_login",
                correlation_id=correlation_id,
                method="POST",
                url=urls.login_url,
                duration_ms=(time.perf_counter() - start) * 1000,
                error=err,
            )
            raise NetworkError(f"Impossible de joindre le serveur: {err}") from err

        if login_status == 401:
            raise AuthenticationError("Identifiants incorrects. Verifiez votre email et mot de passe.")
        if login_status == 403:
            raise WafBlockedError(
                "Le WAF a bloque la requete de login (HTTP 403). Attendez quelques minutes avant de reessayer."
            )
        if login_status == 404:
            raise ApiError(f"URL de login non trouvee (404): {urls.login_url}")
        if login_status not in (200, 204):
            raise ApiError(f"Login echoue ({login_status}): {login_body[:200]}")

        # RFC 7636 §4.1 : verifier aléatoire de 43–128 chars, unique par session.
        code_verifier = secrets.token_urlsafe(32)  # 43 chars base64url, cryptographiquement sûr
        code_challenge = _compute_code_challenge(code_verifier)
        params = {
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "client_id": CLIENT_ID,
        }
        start = time.perf_counter()
        status: int | None = None
        try:
            async with self._session.get(
                urls.authorize_url,
                params=params,
                headers=BROWSER_NAV_HEADERS,
                allow_redirects=True,
            ) as resp:
                status = resp.status
                if resp.status == 403:
                    raise WafBlockedError("Le WAF a bloque la requete authorize-internet (HTTP 403).")
                if resp.status == 404:
                    raise ApiError(f"URL authorize non trouvee (404): {urls.authorize_url}")
                final_url = str(resp.url)
            _log_http_event(
                phase="auth_authorize",
                correlation_id=correlation_id,
                method="GET",
                url=urls.authorize_url,
                duration_ms=(time.perf_counter() - start) * 1000,
                status=status,
            )
        except (WafBlockedError, ApiError):
            _log_http_event(
                phase="auth_authorize",
                correlation_id=correlation_id,
                method="GET",
                url=urls.authorize_url,
                duration_ms=(time.perf_counter() - start) * 1000,
                status=status,
            )
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            _log_http_event(
                phase="auth_authorize",
                correlation_id=correlation_id,
                method="GET",
                url=urls.authorize_url,
                duration_ms=(time.perf_counter() - start) * 1000,
                error=err,
            )
            raise NetworkError(f"Erreur reseau sur /authorize: {err}") from err

        code = _extract_code_from_url(final_url)
        if not code:
            if _is_transient_status(status):
                raise ApiError(f"Portail indisponible sur /authorize ({status})")
            raise AuthenticationError(f"Pas de code d'autorisation dans l'URL de callback: {final_url[:200]}")

        return await self._exchange_code(code, code_verifier, urls.token_url, correlation_id)

    async def _exchange_code(self, code: str, code_verifier: str, token_url: str, correlation_id: str) -> str:
        token_data = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": code_verifier,
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
        }
        start = time.perf_counter()
        status: int | None = None
        try:
            async with self._session.post(
                token_url,
                data=token_data,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            ) as resp:
                status = resp.status
                if resp.status == 403:
                    raise WafBlockedError("Le WAF a bloque l'echange de token (HTTP 403).")
                if resp.status == 404:
                    raise ApiError(f"URL token non trouvee (404): {token_url}")
                if _is_transient_status(resp.status):
                    # Une AuthenticationError arrêterait les mises à jour et
                    # demanderait une reconnexion pour une simple panne du portail.
                    raise ApiError(f"Portail indisponible pendant l'echange de token ({resp.status})")
                if resp.status != 200:
                    body = await resp.text()
                    raise AuthenticationError(f"Echange de token echoue ({resp.status}): {body[:200]}")
                result: dict[str, Any] = json.loads(await resp.text())
            _log_http_event(
                phase="auth_token",
                correlation_id=correlation_id,
                method="POST",
                url=token_url,
                duration_ms=(time.perf_counter() - start) * 1000,
                status=status,
            )
        except (WafBlockedError, AuthenticationError, ApiError):
            _log_http_event(
                phase="auth_token",
                correlation_id=correlation_id,
                method="POST",
                url=token_url,
                duration_ms=(time.perf_counter() - start) * 1000,
                status=status,
            )
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            _log_http_event(
                phase="auth_token",
                correlation_id=correlation_id,
                method="POST",
                url=token_url,
                duration_ms=(time.perf_counter() - start) * 1000,
                error=err,
            )
            raise NetworkError(f"Requete token echouee: {err}") from err

        if "access_token" not in result:
            keys = list(result.keys()) if isinstance(result, dict) else type(result).__name__
            raise AuthenticationError(f"Pas d'access_token dans la reponse (clés: {keys})")

        access_token: str = result["access_token"]
        self._access_token = access_token
        _LOGGER.debug("Authentification reussie cid=%s", correlation_id)
        return access_token

    async def revoke_token(self, correlation_id: str | None = None) -> None:
        if not self._access_token:
            return
        correlation_id = correlation_id or _new_correlation_id()
        start = time.perf_counter()
        try:
            async with self._session.post(
                TOKEN_REVOKE_URL,
                data={"token": self._access_token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            ) as resp:
                _log_http_event(
                    phase="auth_revoke",
                    correlation_id=correlation_id,
                    method="POST",
                    url=TOKEN_REVOKE_URL,
                    duration_ms=(time.perf_counter() - start) * 1000,
                    status=resp.status,
                )
        except Exception as err:
            _log_http_event(
                phase="auth_revoke",
                correlation_id=correlation_id,
                method="POST",
                url=TOKEN_REVOKE_URL,
                duration_ms=(time.perf_counter() - start) * 1000,
                error=err,
            )
            _LOGGER.debug("Echec revocation token (best-effort, ignore)")
        finally:
            self._access_token = None
