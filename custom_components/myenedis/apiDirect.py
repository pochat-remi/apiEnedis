"""Accès direct aux API Enedis « Data Connect » (espace client entreprise).

Pour les compteurs que MyElectricalData ne peut pas suivre (compteurs
professionnels notamment), le titulaire crée une application sur
https://mon-compte-entreprise.enedis.fr (Vos données énergétiques > Vos API),
y ajoute les API ci-dessous, et saisit l'identifiant et le secret de cette
application dans Home Assistant :

- ``usagepointid_perimeter_synch`` v1 : liste des PRM du titulaire ;
- ``mesure_synchrone`` v3 : consommation, production, puissance max et courbes
  de charge ;
- ``customer_contract_summary`` v1 : date de mise en service ;
- ``situation_comptage`` v1 : plages heures creuses programmées.

Le jeton s'obtient par « client credentials » (API Authentification v3).

Les mesures sont au même format Data Connect 2026 que celles de
MyElectricalData : on réutilise la conversion d'apiV2. Une différence : Enedis
horodate la FIN de chaque intervalle de la courbe de charge (MyElectricalData
le recule au début), ce qu'attend déjà le reste de l'intégration.

Tempo et EcoWatt ne viennent pas d'Enedis : ils ne sont pas disponibles ici.

Aucune dépendance à Home Assistant : le module est testable seul.
"""
from __future__ import annotations

import threading
import time
from typing import Any

from . import apiV2

BASE_URL = "https://gw.ext.prod.api.enedis.fr"
TOKEN_URL = f"{BASE_URL}/oauth2/v3/token"
PERIMETER_URL = f"{BASE_URL}/usage_point_id_perimeter/v1/usage_point_id"
MEASURES_URL = f"{BASE_URL}/mesures/v3"
CONTRACT_SUMMARY_URL = f"{BASE_URL}/contract_summary/v1"
COMPTAGE_URL = f"{BASE_URL}/comptage/v1"

_MEASURE_PATHS = {
    apiV2.TYPE_DAILY_CONSUMPTION: "/consommation_quotidienne",
    apiV2.TYPE_MAX_POWER: "/puissance_conso_max_quotidienne",
    apiV2.TYPE_DAILY_PRODUCTION: "/production_quotidienne",
    apiV2.TYPE_LOAD_CURVE: "/courbe_de_charge_consommation",
}

# Marge avant l'expiration du jeton (secondes)
_TOKEN_MARGIN = 60
_DEFAULT_TOKEN_LIFETIME = 3600


class NotSubscribedError(PermissionError):
    """L'application n'a pas accès à l'API (non ajoutée à l'application)."""


def _headers(version: str) -> dict[str, str]:
    return {
        "Accept": "application/json",
        "User-Agent": f"home-assistant-myEnedis/{version}",
    }


def _json(response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text


def _is_not_subscribed(body: Any) -> bool:
    """Erreur WSO2 « API Subscription validation failed » (code 900908)."""
    return "900908" in str(body)


class TokenCache:
    """Jetons d'accès par application, partagés entre les PRM (threads)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tokens: dict[str, tuple[str, float]] = {}

    def clear(self, client_id: str | None = None) -> None:
        with self._lock:
            if client_id is None:
                self._tokens.clear()
            else:
                self._tokens.pop(client_id, None)

    def get(self, client_id: str, secret: str, version: str, timeout: int = 30) -> str:
        """Jeton valide pour l'application.

        Lève ``PermissionError`` si l'identifiant ou le secret est refusé,
        ``ConnectionError`` si Enedis est injoignable ou répond en erreur.
        """
        with self._lock:
            token, expires = self._tokens.get(client_id, ("", 0.0))
            if token and time.monotonic() < expires:
                return token
            token, lifetime = request_token(client_id, secret, version, timeout)
            self._tokens[client_id] = (
                token,
                time.monotonic() + max(lifetime - _TOKEN_MARGIN, 30),
            )
            return token


TOKENS = TokenCache()


def request_token(
    client_id: str, secret: str, version: str, timeout: int = 30
) -> tuple[str, int]:
    """Nouveau jeton « client credentials » : (jeton, durée de vie en secondes)."""
    import requests

    try:
        response = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": secret,
            },
            headers=_headers(version),
            timeout=timeout,
        )
    except requests.exceptions.RequestException as exc:
        raise ConnectionError(str(exc)) from exc
    body = _json(response)
    if response.status_code in (400, 401, 403):
        raise PermissionError("Identifiant ou secret de l'application refusé")
    if response.status_code >= 300 or not isinstance(body, dict):
        raise ConnectionError(f"Jeton Enedis indisponible ({response.status_code})")
    token = body.get("access_token")
    if not token:
        raise ConnectionError("Réponse sans jeton")
    try:
        lifetime = int(body.get("expires_in") or _DEFAULT_TOKEN_LIFETIME)
    except (TypeError, ValueError):
        lifetime = _DEFAULT_TOKEN_LIFETIME
    return str(token), lifetime


def _authorized_call(
    method: str,
    url: str,
    client_id: str,
    secret: str,
    version: str,
    timeout: int,
    **kwargs,
):
    """Appel avec jeton ; un 401 (jeton expiré côté Enedis) est retenté une fois.

    Les exceptions ``requests`` (timeout, réseau) remontent à l'appelant.
    """
    import requests

    response = None
    for _ in range(2):
        token = TOKENS.get(client_id, secret, version, timeout)
        headers = {**_headers(version), "Authorization": f"Bearer {token}"}
        response = requests.request(
            method, url, headers=headers, timeout=timeout, **kwargs
        )
        if response.status_code != 401:
            break
        TOKENS.clear(client_id)
    return response


def http_error_answer(status: int, body: Any, measure: bool = True) -> dict[str, Any]:
    """Erreur HTTP Enedis → réponse d'erreur lue par l'intégration."""
    code = message = None
    if isinstance(body, dict):
        if isinstance(body.get("fault"), dict):  # passerelle WSO2
            fault = body["fault"]
            code = str(fault.get("code") or "")
            message = fault.get("description") or fault.get("message")
        else:
            code = body.get("error") or body.get("code")
            message = body.get("error_description") or body.get("libelle") or body.get(
                "message"
            )
    if code and str(code).startswith("ADAM-"):
        # Période antérieure à la mise en service, données absentes... :
        # codes déjà traités par myCheckData
        return apiV2.error_answer(str(code), str(message or ""))
    if status == 403 and _is_not_subscribed(body):
        return apiV2.error_answer(
            "NOT_SUBSCRIBED",
            "API non ajoutée à votre application sur l'espace entreprise Enedis",
        )
    if status in (401, 403):
        return apiV2.error_answer(
            "UNAUTHORIZED",
            "Accès refusé par Enedis : vérifiez l'application et ses API",
        )
    if status == 404 and measure:
        return apiV2.error_answer("no_data_found", str(message or "Aucune donnée"))
    if status == 429:
        return apiV2.error_answer("RATE_LIMITED", "Quota d'appels Enedis atteint")
    if status >= 500:
        return apiV2.error_answer(500, f"Erreur serveur Enedis ({status})")
    return apiV2.error_answer(f"HTTP_{status}", str(message or body)[:300])


def build_measure_request(data: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """Adresse et paramètres d'une mesure, pour un « payload » hérité de la v1."""
    kind = data["type"]
    if kind not in _MEASURE_PATHS:
        raise ValueError(f"Type de requête non disponible en accès direct : {kind}")
    params = {
        "pointId": data.get("usage_point_id", ""),
        "dateDebut": data["start"],
        "dateFin": data["end"],
    }
    if kind == apiV2.TYPE_MAX_POWER:
        params.update({"mesuresPas": "P1D", "grandeurPhysique": "PMA"})
    return MEASURES_URL + _MEASURE_PATHS[kind], params


def contract_to_v5(
    summary: dict[str, Any], comptage: dict[str, Any] | None, pdl: str
) -> dict[str, Any]:
    """Synthèse contractuelle + situation de comptage → contrat v5.

    L'API titulaire ne donne ni la puissance souscrite ni le tarif : seuls la
    date de mise en service, le segment et les plages heures creuses sont
    connus.
    """
    contracts: dict[str, Any] = {}
    segments = summary.get("segments") or []
    if segments and isinstance(segments[0], dict) and segments[0].get("segment"):
        contracts["segment"] = segments[0]["segment"]
    activation = summary.get("consumption_last_activation_date") or summary.get(
        "generation_last_activation_date"
    )
    # Clé attendue par myContrat (une date inconnue est remplacée par une
    # date ancienne : aucune période n'est alors écartée)
    contracts["last_activation_date"] = str(activation)[:10] if activation else (
        "2000-01-01"
    )
    if comptage:
        offpeak = apiV2._offpeak_text(
            (comptage.get("relais") or {}).get("plageHeuresCreuses")
        )
        if offpeak:
            contracts["offpeak_hours"] = offpeak
        typeComptage = (comptage.get("dispositifComptage") or {}).get("typeComptage")
        if isinstance(typeComptage, dict) and typeComptage.get("code"):
            contracts["meter_type"] = typeComptage["code"]
    return {
        "customer": {
            "usage_points": [
                {"usage_point": {"usage_point_id": pdl}, "contracts": contracts}
            ]
        }
    }


def fetch(
    kind: str,
    data: dict[str, Any],
    pdl: str,
    client_id: str,
    secret: str,
    version: str,
    timeout: int = 60,
) -> dict[str, Any]:
    """Appel Enedis et réponse au format hérité (v5) lu par l'intégration.

    Les exceptions ``requests`` (timeout, réseau) remontent à l'appelant
    (myCall), qui sait les traiter.
    """
    try:
        if kind == apiV2.TYPE_CONTRACT:
            return _fetch_contract(pdl, client_id, secret, version, timeout)
        if kind in (apiV2.TYPE_TEMPO, apiV2.TYPE_ECOWATT):
            return apiV2.error_answer(
                "no_data_found", "Tempo et EcoWatt indisponibles en accès direct"
            )
        url, params = build_measure_request(data)
        response = _authorized_call(
            "GET", url, client_id, secret, version, timeout, params=params
        )
    except PermissionError:
        return apiV2.error_answer(
            "UNAUTHORIZED", "Identifiant ou secret de l'application refusé par Enedis"
        )
    except ConnectionError as exc:
        return apiV2.error_answer(500, f"Jeton Enedis indisponible : {exc}")
    body = _json(response)
    if response.status_code >= 400:
        return http_error_answer(response.status_code, body)
    if not isinstance(body, dict):
        return apiV2.error_answer("UNKERROR_DIRECT", "Réponse inattendue d'Enedis")
    return apiV2.measure_to_v5(kind, body, shift=False)


def _fetch_contract(pdl, client_id, secret, version, timeout) -> dict[str, Any]:
    response = _authorized_call(
        "GET", f"{CONTRACT_SUMMARY_URL}/{pdl}", client_id, secret, version, timeout
    )
    body = _json(response)
    if response.status_code >= 400:
        return http_error_answer(response.status_code, body, measure=False)
    if not isinstance(body, dict):
        return apiV2.error_answer("UNKERROR_001", "Contrat illisible")

    # Plages heures creuses : facultatives (sinon réglage du PDL, ou Base)
    comptage = None
    response = _authorized_call(
        "GET", f"{COMPTAGE_URL}/{pdl}", client_id, secret, version, timeout
    )
    if response.status_code < 400:
        comptage = _json(response)
        if not isinstance(comptage, dict):
            comptage = None
    return contract_to_v5(body, comptage, pdl)


def list_pdls(
    client_id: str, secret: str, version: str, timeout: int = 30
) -> list[dict[str, Any]]:
    """PRM du titulaire, pour l'écran de configuration.

    Lève ``PermissionError`` si l'identifiant ou le secret est refusé,
    ``NotSubscribedError`` si l'API de périmètre n'est pas ajoutée à
    l'application, ``ConnectionError`` sinon.
    """
    import requests

    TOKENS.clear(client_id)  # identifiants peut-être changés
    pdls: list[dict[str, Any]] = []
    page, pages = 1, 1
    while page <= pages:
        try:
            response = _authorized_call(
                "POST",
                PERIMETER_URL,
                client_id,
                secret,
                version,
                timeout,
                json={"page_number": page},
            )
        except requests.exceptions.RequestException as exc:
            raise ConnectionError(str(exc)) from exc
        body = _json(response)
        if response.status_code == 403 and _is_not_subscribed(body):
            raise NotSubscribedError("usagepointid_perimeter_synch")
        if response.status_code in (401, 403):
            raise PermissionError("Accès refusé")
        if response.status_code >= 400 or not isinstance(body, dict):
            raise ConnectionError(f"Enedis a répondu {response.status_code}")
        query = body.get("query_parameters") or {}
        for pdl in query.get("usage_point_id") or []:
            pdl = str(pdl)
            if len(pdl) == 14 and pdl not in {p["usage_point_id"] for p in pdls}:
                pdls.append(
                    {
                        "usage_point_id": pdl,
                        "name": "",
                        "has_consumption": True,
                        "has_production": False,
                    }
                )
        try:
            pages = int(query.get("page_total_count") or 1)
        except (TypeError, ValueError):
            pages = 1
        page += 1
    return pdls
