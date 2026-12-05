"""Simule la passerelle MyElectricalData v2 à partir des réponses v5 enregistrées.

Les jeux de données de tests/Json ont été enregistrés au format v5 (ancienne
passerelle). Pour les réutiliser, on les reconvertit au format Data Connect 2026
dans l'enveloppe ``{"success", "data", "error"}`` de la passerelle v2, comme elle
les renverrait aujourd'hui.
"""
from __future__ import annotations

import datetime
import json
import re

from custom_components.apiEnedis import apiV2

V2_URL = re.compile(re.escape(apiV2.BASE_URL) + ".*")


def _unshift(date: str, step: str) -> str:
    """La passerelle horodate le début de l'intervalle : fin → début."""
    minutes = int(step.replace("PT", "").replace("M", ""))
    value = datetime.datetime.strptime(date, "%Y-%m-%d %H:%M:%S")
    return (value - datetime.timedelta(minutes=minutes)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def v5_to_v2(body: dict, path: str) -> dict:
    """Réponse v5 enregistrée → réponse que rendrait la passerelle v2."""
    if "error_code" in body:
        return {
            "success": False,
            "error": {
                "code": str(body["error_code"]),
                "message": str(body.get("description", "")),
            },
        }
    if "customer" in body:
        usage_point = body["customer"]["usage_points"][0]
        contracts = usage_point["contracts"]
        return {
            "success": True,
            "data": {
                "situation_contrat": [
                    {
                        "segment": contracts.get("segment"),
                        "contract_type": contracts.get("contract_type"),
                        "distribution_tariff": contracts.get("distribution_tariff"),
                        "subscribed_power": contracts.get("subscribed_power"),
                    }
                ],
                "synthese_contrat": {
                    "consumption_last_activation_date": contracts.get(
                        "last_activation_date"
                    )
                },
                "comptage": {
                    "relais": {"plageHeuresCreuses": contracts.get("offpeak_hours")}
                },
            },
        }
    if "meter_reading" in body:
        reading = body["meter_reading"]
        load_curve = "/consumption/detail/" in path
        points = []
        for item in reading["interval_reading"]:
            point = {"v": item["value"], "d": item["date"]}
            if item.get("interval_length"):
                point["p"] = item["interval_length"]
            if load_curve:
                point["d"] = _unshift(item["date"], item.get("interval_length", "PT30M"))
            points.append(point)
        return {
            "success": True,
            "data": {
                "idPrm": reading.get("usage_point_id"),
                "periode": {
                    "dateDebut": reading.get("start"),
                    "dateFin": reading.get("end"),
                },
                "grandeur": [
                    {
                        "grandeurMetier": "CONS",
                        "unite": (reading.get("reading_type") or {}).get("unit"),
                        "points": points,
                    }
                ],
            },
        }
    return {"success": True, "data": body}


class V2Sequence:
    """Rend, dans l'ordre des appels, les réponses v5 d'une séquence enregistrée.

    Chaque élément est ``{"text": <json v5>}`` ou ``{"exc": <exception>}``.
    """

    def __init__(self, items):
        self._items = list(items)

    def __call__(self, request, context):
        item = self._items.pop(0) if len(self._items) > 1 else self._items[0]
        if "exc" in item:
            raise item["exc"]
        return v5_to_v2(json.loads(item["text"]), request.path)


def register(mocker, items):
    mocker.get(V2_URL, json=V2Sequence(items))
