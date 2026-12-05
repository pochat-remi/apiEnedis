"""Tests des conversions de l'API MyElectricalData v2 vers les formats hérités."""
from __future__ import annotations

from custom_components.apiEnedis import apiV2

PDL = "12345678901234"


def _measure(points, unite="Wh"):
    return {
        "success": True,
        "data": {
            "idPrm": PDL,
            "periode": {"dateDebut": "2026-12-01", "dateFin": "2026-12-03"},
            "grandeur": [{"grandeurMetier": "CONS", "unite": unite, "points": points}],
        },
    }


def test_build_request_measures():
    url, params = apiV2.build_request(
        {
            "type": "daily_consumption",
            "usage_point_id": PDL,
            "start": "2026-12-01",
            "end": "2026-12-03",
        }
    )
    assert url == f"{apiV2.BASE_URL}/enedis/consumption/daily/{PDL}"
    assert params == {"start": "2026-12-01", "end": "2026-12-03", "use_cache": "true"}

    url, _ = apiV2.build_request(
        {"type": "consumption_load_curve", "usage_point_id": PDL,
         "start": "a", "end": "b"}
    )
    assert url.endswith(f"/enedis/consumption/detail/{PDL}")
    url, _ = apiV2.build_request(
        {"type": "daily_consumption_max_power", "usage_point_id": PDL,
         "start": "a", "end": "b"}
    )
    assert url.endswith(f"/enedis/power/{PDL}")
    url, _ = apiV2.build_request(
        {"type": "daily_production", "usage_point_id": PDL, "start": "a", "end": "b"}
    )
    assert url.endswith(f"/enedis/production/daily/{PDL}")


def test_build_request_other():
    url, params = apiV2.build_request({"type": "contracts", "usage_point_id": PDL})
    assert url == f"{apiV2.BASE_URL}/enedis/contract/{PDL}" and params is None
    url, params = apiV2.build_request(
        {"type": "rte/tempo", "start": "2026-12-01", "end": "2026-12-04"}
    )
    assert url == f"{apiV2.BASE_URL}/tempo/days"
    assert params == {"start_date": "2026-12-01", "end_date": "2026-12-04"}
    url, _ = apiV2.build_request({"type": "rte/ecowatt", "start": "a", "end": "b"})
    assert url == f"{apiV2.BASE_URL}/ecowatt/forecast"


def test_headers_ask_2026_format():
    headers = apiV2.default_headers("secret", "3.0.0")
    assert headers["Authorization"] == "Bearer secret"
    assert headers["X-MED-Format"] == "2026"


def test_daily_consumption():
    answer = apiV2.convert_answer(
        "daily_consumption",
        _measure([{"v": "12345", "d": "2026-12-01"}, {"v": "6789", "d": "2026-12-02"}]),
        PDL,
    )
    readings = answer["meter_reading"]["interval_reading"]
    assert readings == [
        {"value": "12345", "date": "2026-12-01"},
        {"value": "6789", "date": "2026-12-02"},
    ]
    assert answer["meter_reading"]["reading_type"]["unit"] == "Wh"


def test_load_curve_back_to_end_of_interval():
    """La passerelle horodate le début ; le code hérité attend la fin."""
    answer = apiV2.convert_answer(
        "consumption_load_curve",
        _measure(
            [
                {"v": "400", "d": "2026-12-01 00:00:00", "p": "PT30M"},
                {"v": "500", "d": "2026-12-01 23:30:00", "p": "PT30M"},
                {"v": "600", "d": "2026-12-02T00:00:00"},
            ],
            unite="W",
        ),
        PDL,
    )
    readings = answer["meter_reading"]["interval_reading"]
    assert readings[0] == {
        "value": "400", "date": "2026-12-01 00:30:00", "interval_length": "PT30M"
    }
    assert readings[1]["date"] == "2026-12-02 00:00:00"
    # Pas absent : 30 minutes par défaut, format ISO accepté
    assert readings[2]["date"] == "2026-12-02 00:30:00"
    assert readings[2]["interval_length"] == "PT30M"


def test_max_power_keeps_time():
    answer = apiV2.convert_answer(
        "daily_consumption_max_power",
        _measure([{"v": "4521", "d": "2026-12-01 18:42:00"}], unite="VA"),
        PDL,
    )
    assert answer["meter_reading"]["interval_reading"][0]["date"] == (
        "2026-12-01 18:42:00"
    )


def test_empty_measure_is_no_data():
    answer = apiV2.convert_answer("daily_consumption", _measure([]), PDL)
    assert answer["error_code"] == "no_data_found"


def test_contract_with_injection_contract():
    body = {
        "success": True,
        "data": {
            "situation_contrat": [
                {"contract_type": "Contrat GRD-A", "segment": "P4"},
                {
                    "contract_type": "Contrat GRD-F",
                    "segment": "C5",
                    "subscribed_power": {"value": "6", "unit": "kVA"},
                    "distribution_tariff": "BTINFCU4",
                },
            ],
            "synthese_contrat": {
                "consumption_last_activation_date": "2013-03-05T00:00:00+0100"
            },
            "comptage": {"relais": {"plageHeuresCreuses": "HC (2H00-7H00;14H00-17H00)"}},
        },
    }
    answer = apiV2.convert_answer("contracts", body, PDL)
    usage_point = answer["customer"]["usage_points"][0]
    assert usage_point["usage_point"]["usage_point_id"] == PDL
    contracts = usage_point["contracts"]
    assert contracts["subscribed_power"] == "6 kVA"
    assert contracts["segment"] == "C5"
    assert contracts["last_activation_date"] == "2013-03-05"
    assert contracts["offpeak_hours"] == "HC (2H00-7H00;14H00-17H00)"


def test_contract_offpeak_variants():
    assert apiV2._offpeak_text({"ranges": ["22:00-06:00"]}) == "HC (22H00-06H00)"
    assert apiV2._offpeak_text("22H00-6H00") == "HC (22H00-6H00)"
    assert apiV2._offpeak_text(None) is None


def test_contract_parsed_by_integration():
    """Le contrat converti est lu par myContrat comme avant."""
    from custom_components.apiEnedis.myClientEnedis import myClientEnedis

    body = {
        "success": True,
        "data": {
            "situation_contrat": [{"segment": "C5", "subscribed_power": "9 kVA"}],
            "synthese_contrat": {"consumption_last_activation_date": "2007-07-06"},
            "comptage": {"relais": {"plageHeuresCreuses": "HC (23H30-7H30)"}},
        },
    }
    myE = myClientEnedis("token", PDL)
    myE.updateContract(apiV2.convert_answer("contracts", body, PDL))
    assert myE.contract.getsubscribed_power() == "9 kVA"
    assert myE.contract.getLastActivationDate() == "2007-07-06"
    assert myE.contract.getcleanoffpeak_hours() == [
        ["23:30", "23:59"], ["00:00", "07:30"]
    ]


def test_tempo():
    body = {
        "success": True,
        "data": [
            {"date": "2026-12-03", "color": "WHITE"},
            {"date": "2026-12-04", "color": "RED"},
        ],
    }
    assert apiV2.convert_answer("rte/tempo", body, PDL) == {
        "2026-12-03": "WHITE",
        "2026-12-04": "RED",
    }


def test_ecowatt():
    body = {
        "success": True,
        "data": [
            {
                "periode": "2026-12-05T00:00:00+01:00",
                "dvalue": 2,
                "message": "Système électrique tendu",
                "values": [1] * 18 + [2] * 6,
            }
        ],
    }
    answer = apiV2.convert_answer("rte/ecowatt", body, PDL)
    day = answer["2026-12-05"]
    assert day["value"] == 2
    assert day["detail"]["2026-12-05 00:00:00"] == 1
    assert day["detail"]["2026-12-05 23:00:00"] == 2
    assert len(day["detail"]) == 24


def test_errors_from_envelope():
    answer = apiV2.convert_answer(
        "daily_consumption",
        {"success": False, "error": {"code": "NO_DATA", "message": "rien"}},
        PDL,
    )
    assert answer["error_code"] == "no_data_found"

    answer = apiV2.convert_answer(
        "daily_consumption",
        {
            "success": False,
            "error": {
                "code": "ENEDIS_ERROR",
                "message": "400 ADAM-ERR0123 période antérieure à la mise en service",
            },
        },
        PDL,
    )
    assert answer["error_code"] == "ADAM-ERR0123"


def test_http_errors():
    assert apiV2.http_error_answer(401, {"detail": "x"})["error_code"] == "UNAUTHORIZED"
    assert apiV2.http_error_answer(429, "")["error_code"] == "RATE_LIMITED"
    assert apiV2.http_error_answer(503, "")["error_code"] == 500
    assert apiV2.http_error_answer(404, {"detail": "<html>"})["error_code"] == "HTTP_404"
    # Enveloppe d'erreur de la passerelle prioritaire
    answer = apiV2.http_error_answer(
        400, {"success": False, "error": {"code": "INVALID_DATE_FORMAT", "message": "x"}}
    )
    assert answer["error_code"] == "INVALID_DATE_FORMAT"


def test_list_pdls(requests_mock):
    requests_mock.get(
        f"{apiV2.BASE_URL}/pdl",
        json={
            "success": True,
            "data": [
                {"usage_point_id": PDL, "name": "Maison", "is_active": True},
                {"usage_point_id": "98765432109876", "name": None,
                 "has_production": True},
                {"usage_point_id": "11111111111111", "is_active": False},
            ],
        },
    )
    pdls = apiV2.list_pdls("secret", "3.0.0")
    assert [p["usage_point_id"] for p in pdls] == [PDL, "98765432109876"]
    assert pdls[0]["name"] == "Maison"
    assert pdls[1]["has_production"] is True
    assert requests_mock.last_request.headers["Authorization"] == "Bearer secret"


def test_list_pdls_refused(requests_mock):
    import pytest

    requests_mock.get(f"{apiV2.BASE_URL}/pdl", status_code=401, json={"detail": "no"})
    with pytest.raises(PermissionError):
        apiV2.list_pdls("bad", "3.0.0")
