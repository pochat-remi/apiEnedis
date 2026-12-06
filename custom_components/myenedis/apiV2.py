"""Accès à l'API MyElectricalData v2 (www.v2.myelectricaldata.fr).

Depuis la bascule d'Enedis vers les API « Data Connect 2026 » (fin septembre
2026), l'ancienne passerelle www.myelectricaldata.fr ne rend plus les mesures.
La passerelle v2 répond au format Data Connect 2026 :

    {"success": true, "data": {"grandeur": [{"points": [{"v", "d", "p"?}]}]}}

Le reste de l'intégration lit l'ancien format v5 (``meter_reading``) et l'ancien
format v1 de Tempo et EcoWatt. Ce module fait les appels et convertit les
réponses vers ces formats, pour ne pas toucher aux calculs existants.

Aucune dépendance à Home Assistant : le module est testable seul.
"""
from __future__ import annotations

import datetime
from typing import Any

from . import apiconst as API

BASE_URL = "https://www.v2.myelectricaldata.fr/api"

# Sans cet en-tête, la passerelle sert encore l'ancien format v5, mais en
# mode « déprécié ». On demande le format 2026 et on convertit nous-mêmes.
FORMAT_HEADER = "X-MED-Format"
FORMAT_2026 = "2026"

# Types de requête utilisés par le reste de l'intégration (hérités de la v1)
TYPE_CONTRACT = "contracts"
TYPE_DAILY_CONSUMPTION = "daily_consumption"
TYPE_MAX_POWER = "daily_consumption_max_power"
TYPE_DAILY_PRODUCTION = "daily_production"
TYPE_LOAD_CURVE = "consumption_load_curve"
TYPE_ECOWATT = "rte/ecowatt"
TYPE_TEMPO = "rte/tempo"

_MEASURE_PATHS = {
    TYPE_DAILY_CONSUMPTION: "/enedis/consumption/daily/{pdl}",
    TYPE_MAX_POWER: "/enedis/power/{pdl}",
    TYPE_DAILY_PRODUCTION: "/enedis/production/daily/{pdl}",
    TYPE_LOAD_CURVE: "/enedis/consumption/detail/{pdl}",
}

# Codes d'erreur de la passerelle v2 traduits vers les codes que l'intégration
# sait déjà traiter (voir myCheckData).
_ERROR_CODES = {
    "NO_DATA": "no_data_found",
}
_ENEDIS_CODES = ("ADAM-ERR0123", "ADAM-ERR0069", "ADAM-ERR0075")


def default_headers(secret: str, version: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {secret}",
        "Accept": "application/json",
        FORMAT_HEADER: FORMAT_2026,
        "User-Agent": f"home-assistant-myEnedis/{version}",
    }


def build_request(data: dict[str, Any]) -> tuple[str, dict[str, str] | None]:
    """Chemin et paramètres de la requête v2 pour un « payload » hérité de la v1."""
    kind = data["type"]
    pdl = data.get("usage_point_id", "")
    if kind in _MEASURE_PATHS:
        return (
            BASE_URL + _MEASURE_PATHS[kind].format(pdl=pdl),
            {"start": data["start"], "end": data["end"], "use_cache": "true"},
        )
    if kind == TYPE_CONTRACT:
        return f"{BASE_URL}/enedis/contract/{pdl}", None
    if kind == TYPE_TEMPO:
        return (
            f"{BASE_URL}/tempo/days",
            {"start_date": data["start"], "end_date": data["end"]},
        )
    if kind == TYPE_ECOWATT:
        return f"{BASE_URL}/ecowatt/forecast", {"days": "4"}
    raise ValueError(f"Type de requête inconnu : {kind}")


def error_answer(
    code: str, message: str, tag: str = "myelectricaldata"
) -> dict[str, Any]:
    """Réponse d'erreur au format lu par l'intégration (myCheckData, myContrat).

    ``tag`` : origine de l'erreur, affichée avec elle.
    """
    return {
        API.ERROR_CODE: code,
        API.DESCRIPTION: message,
        API.TAG: tag,
        API.ALERT_USER: True,
        API.ENEDIS_RETURN: {
            API.ENEDIS_RETURN_ERROR: code,
            API.ENEDIS_RETURN_MESSAGE: message,
        },
    }


def _error_from_envelope(error: Any) -> dict[str, Any]:
    if not isinstance(error, dict):
        return error_answer("UNKERROR_V2", str(error))
    code = str(error.get("code") or "UNKERROR_V2")
    message = str(error.get("message") or "")
    # Les erreurs Enedis remontent dans le message : on reprend leur code
    for enedis_code in _ENEDIS_CODES:
        if enedis_code in message:
            code = enedis_code
            break
    else:
        code = _ERROR_CODES.get(code, code)
    return error_answer(code, message)


def http_error_answer(status: int, body: Any) -> dict[str, Any]:
    """Réponse d'erreur pour un statut HTTP en échec (401, 404, 429, 5xx...)."""
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        return _error_from_envelope(body["error"])
    message = body.get("detail") if isinstance(body, dict) else body
    if status in (401, 403):
        return error_answer(
            "UNAUTHORIZED",
            "Clé API MyElectricalData refusée : vérifiez le secret client",
        )
    if status == 429:
        return error_answer("RATE_LIMITED", "Quota d'appels MyElectricalData atteint")
    if status >= 500:
        # Code 500 traité comme « réessayer plus tard » par myCheckData
        return error_answer(500, f"Erreur serveur MyElectricalData ({status})")
    return error_answer(f"HTTP_{status}", str(message)[:300])


def _first_grandeur(data: dict[str, Any]) -> dict[str, Any] | None:
    grandeurs = data.get("grandeur") if isinstance(data, dict) else None
    if not grandeurs:
        return None
    return grandeurs[0]


def _shift(date_str: str, step: str | None) -> str:
    """Avance un horodatage de son pas (PT30M...) : début → fin d'intervalle."""
    try:
        minutes = int(str(step).replace("PT", "").replace("M", ""))
        value = datetime.datetime.strptime(date_str[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return date_str
    return (value + datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")


def measure_to_v5(kind: str, data: Any, shift: bool = True) -> dict[str, Any]:
    """Mesure Data Connect 2026 → ``meter_reading`` v5 lu par l'intégration.

    - consommation et production quotidiennes : date au format AAAA-MM-JJ ;
    - courbe de charge : la passerelle horodate le DÉBUT de l'intervalle alors
      que le code hérité attend la FIN (format Enedis v5) : on avance chaque
      point de son pas (``shift``), et on renseigne ``interval_length``.
      Enedis, appelé directement, horodate déjà la fin : ``shift=False`` ;
    - puissance max : date et heure telles quelles.
    """
    grandeur = _first_grandeur(data)
    if grandeur is None:
        return error_answer("no_data_found", "Aucune donnée pour cette période")

    readings = []
    for point in grandeur.get("points") or []:
        value = point.get("v")
        date = str(point.get("d") or "").replace("T", " ")
        if value is None or not date:
            continue
        reading: dict[str, Any] = {"value": str(value)}
        if kind == TYPE_LOAD_CURVE:
            step = point.get("p") or "PT30M"
            if len(date) == 16:
                date += ":00"
            reading["date"] = _shift(date, step) if shift else date[:19]
            reading["interval_length"] = step
        elif kind == TYPE_MAX_POWER:
            reading["date"] = date[:19]
        else:
            reading["date"] = date[:10]
        if point.get("n"):
            reading["measure_type"] = point["n"]
        readings.append(reading)

    if not readings:
        return error_answer("no_data_found", "Aucune donnée pour cette période")

    periode = data.get("periode") or {}
    return {
        API.METER_READING: {
            "usage_point_id": data.get("idPrm"),
            "start": periode.get("dateDebut"),
            "end": periode.get("dateFin"),
            "quality": data.get("etapeMetier", "BRUT"),
            "reading_type": {"unit": grandeur.get("unite")},
            "interval_reading": readings,
        }
    }


def _is_injection(contract: dict[str, Any]) -> bool:
    return "GRD-A" in str(contract.get("contract_type") or "") or str(
        contract.get("segment") or ""
    ).startswith("P")


def _power_text(power: Any) -> str | None:
    if isinstance(power, dict):
        power = power.get("value")
    if power in (None, ""):
        return None
    text = str(power).replace("kVA", "").strip()
    try:
        return f"{int(float(text))} kVA"
    except ValueError:
        return None


def _offpeak_text(raw: Any) -> str | None:
    """Plages heures creuses → chaîne v5 « HC (22H00-6H00;...) »."""
    if not raw:
        return None
    if isinstance(raw, dict):
        if isinstance(raw.get("ranges"), list):
            ranges = [str(r).replace(":", "H") for r in raw["ranges"]]
            return f"HC ({';'.join(ranges)})" if ranges else None
        values = [v for v in raw.values() if isinstance(v, str)]
        raw = values[0] if values else None
    if isinstance(raw, str):
        return raw if "(" in raw else f"HC ({raw})"
    return None


def contract_to_v5(data: Any, pdl: str) -> dict[str, Any]:
    """Contrat agrégé 2026 → ``customer.usage_points[].contracts`` v5."""
    if not isinstance(data, dict) or "situation_contrat" not in data:
        return error_answer("UNKERROR_001", "Contrat illisible")

    situations = data.get("situation_contrat") or []
    if isinstance(situations, dict):
        situations = [situations]
    consumption = next((c for c in situations if not _is_injection(c)), None)
    if consumption is None:
        consumption = situations[0] if situations else {}
    synthese = data.get("synthese_contrat") or {}

    contracts: dict[str, Any] = {
        "segment": consumption.get("segment"),
        "distribution_tariff": consumption.get("distribution_tariff"),
        "contract_type": consumption.get("contract_type"),
        "subscribed_power": _power_text(consumption.get("subscribed_power")),
    }
    activation = synthese.get("consumption_last_activation_date") or synthese.get(
        "generation_last_activation_date"
    )
    if activation:
        contracts["last_activation_date"] = str(activation)[:10]
    offpeak = _offpeak_text(
        ((data.get("comptage") or {}).get("relais") or {}).get("plageHeuresCreuses")
    )
    if offpeak:
        contracts["offpeak_hours"] = offpeak

    return {
        "customer": {
            "usage_points": [
                {"usage_point": {"usage_point_id": pdl}, "contracts": contracts}
            ]
        }
    }


def tempo_to_v1(data: Any) -> dict[str, str]:
    """``[{"date", "color"}]`` → ``{"AAAA-MM-JJ": "BLUE"}``."""
    result: dict[str, str] = {}
    for day in data or []:
        if isinstance(day, dict) and day.get("date") and day.get("color"):
            result[str(day["date"])[:10]] = str(day["color"])
    return result


def ecowatt_to_v1(data: Any) -> dict[str, Any]:
    """Prévisions EcoWatt v2 → ``{"AAAA-MM-JJ": {"value", "message", "detail"}}``."""
    result: dict[str, Any] = {}
    for day in data or []:
        if not isinstance(day, dict) or not day.get("periode"):
            continue
        date = str(day["periode"])[:10]
        detail = {
            f"{date} {hour:02d}:00:00": value
            for hour, value in enumerate(day.get("values") or [])
        }
        result[date] = {
            "value": day.get("dvalue"),
            "message": day.get("message"),
            "detail": detail,
        }
    return result


def convert_answer(kind: str, body: Any, pdl: str) -> dict[str, Any]:
    """Réponse JSON de la passerelle v2 → format attendu par l'intégration."""
    if not isinstance(body, dict) or "success" not in body:
        return error_answer("UNKERROR_V2", "Réponse inattendue de MyElectricalData")
    if not body.get("success"):
        return _error_from_envelope(body.get("error"))
    data = body.get("data")
    if kind in _MEASURE_PATHS:
        # Données partielles : la passerelle rend les points disponibles
        # avec success=true et une erreur informative, qu'on ignore ici.
        return measure_to_v5(kind, data)
    if kind == TYPE_CONTRACT:
        return contract_to_v5(data, pdl)
    if kind == TYPE_TEMPO:
        return tempo_to_v1(data)
    if kind == TYPE_ECOWATT:
        return ecowatt_to_v1(data)
    raise ValueError(f"Type de requête inconnu : {kind}")


def fetch(
    kind: str, data: dict[str, Any], pdl: str, headers: dict[str, str],
    timeout: int = 60,
) -> dict[str, Any]:
    """Appel de la passerelle v2 et réponse au format hérité.

    Les exceptions ``requests`` (timeout, réseau) remontent à l'appelant.
    """
    import requests

    url, query = build_request(data)
    response = requests.get(url, params=query, headers=headers, timeout=timeout)
    try:
        body = response.json()
    except ValueError:
        body = response.text
    if response.status_code >= 400:
        return http_error_answer(response.status_code, body)
    return convert_answer(kind, body, pdl)


def list_pdls(secret: str, version: str, timeout: int = 30) -> list[dict[str, Any]]:
    """PDL du compte MyElectricalData (``GET /pdl``), pour l'écran de configuration.

    Lève ``PermissionError`` si la clé est refusée, ``ConnectionError`` sinon.
    """
    import requests

    try:
        response = requests.get(
            f"{BASE_URL}/pdl",
            headers=default_headers(secret, version),
            timeout=timeout,
        )
    except requests.exceptions.RequestException as exc:
        raise ConnectionError(str(exc)) from exc
    if response.status_code in (401, 403):
        raise PermissionError("Clé API refusée")
    try:
        body = response.json()
    except ValueError as exc:
        raise ConnectionError(f"Réponse illisible ({response.status_code})") from exc
    if response.status_code >= 400 or not body.get("success"):
        raise ConnectionError(str(body.get("error") or response.status_code))
    pdls = []
    for item in body.get("data") or []:
        pdl = str(item.get("usage_point_id") or "")
        if len(pdl) == 14 and item.get("is_active", True):
            pdls.append(
                {
                    "usage_point_id": pdl,
                    "name": item.get("name") or "",
                    "has_consumption": item.get("has_consumption", True),
                    "has_production": item.get("has_production", False),
                }
            )
    return pdls
