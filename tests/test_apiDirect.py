"""Accès direct aux API Enedis (application de l'espace client entreprise)."""
from __future__ import annotations

import datetime
import re
from urllib.parse import parse_qs, urlparse

import pytest
import requests

from custom_components.myenedis import apiDirect, myCall
from custom_components.myenedis.const import _ENEDIS_Direct
from custom_components.myenedis.myClientEnedis import myClientEnedis
from custom_components.myenedis.sensorEnedis import manageSensorState

PRM = "30000000000001"
NOT_SUBSCRIBED = {
    "fault": {"code": 900908, "message": "API Subscription validation failed"}
}
CLIENT_ID = "app-id"
SECRET = "app-secret"
VERSION = "3.2.0"


@pytest.fixture(autouse=True)
def fresh_tokens():
    apiDirect.TOKENS.clear()
    yield
    apiDirect.TOKENS.clear()


def _token(requests_mock, status=200):
    return requests_mock.post(
        apiDirect.TOKEN_URL,
        status_code=status,
        json={"access_token": "jeton", "token_type": "Bearer", "expires_in": "12600"}
        if status == 200
        else {"error": "invalid_client"},
    )


def test_token_cached_and_sent(requests_mock):
    token = _token(requests_mock)
    url = f"{apiDirect.MEASURES_URL}/consommation_quotidienne"
    requests_mock.get(url, json={"grandeur": []})
    data = {"type": "daily_consumption", "usage_point_id": PRM,
            "start": "2026-12-01", "end": "2026-12-03"}
    apiDirect.fetch("daily_consumption", data, PRM, CLIENT_ID, SECRET, VERSION)
    apiDirect.fetch("daily_consumption", data, PRM, CLIENT_ID, SECRET, VERSION)
    assert token.call_count == 1
    form = parse_qs(token.last_request.text)
    assert form == {
        "grant_type": ["client_credentials"],
        "client_id": [CLIENT_ID],
        "client_secret": [SECRET],
    }
    assert requests_mock.last_request.headers["Authorization"] == "Bearer jeton"
    assert requests_mock.last_request.qs == {
        "pointid": [PRM], "datedebut": ["2026-12-01"], "datefin": ["2026-12-03"]
    }


def test_expired_token_is_renewed_once(requests_mock):
    token = _token(requests_mock)
    url = f"{apiDirect.MEASURES_URL}/consommation_quotidienne"
    requests_mock.get(url, [
        {"status_code": 401, "json": {}},
        {"json": {"grandeur": [
            {"unite": "Wh", "points": [{"v": "5", "d": "2026-12-01"}]}
        ]}},
    ])
    answer = apiDirect.fetch(
        "daily_consumption",
        {"type": "daily_consumption", "usage_point_id": PRM,
         "start": "2026-12-01", "end": "2026-12-02"},
        PRM, CLIENT_ID, SECRET, VERSION,
    )
    assert token.call_count == 2
    assert answer["meter_reading"]["interval_reading"] == [
        {"value": "5", "date": "2026-12-01"}
    ]


def test_bad_credentials(requests_mock):
    _token(requests_mock, status=401)
    answer = apiDirect.fetch(
        "daily_consumption",
        {"type": "daily_consumption", "usage_point_id": PRM,
         "start": "2026-12-01", "end": "2026-12-02"},
        PRM, CLIENT_ID, "mauvais", VERSION,
    )
    assert answer["error_code"] == "UNAUTHORIZED"
    with pytest.raises(PermissionError):
        apiDirect.list_pdls(CLIENT_ID, "mauvais", VERSION)


def test_max_power_parameters():
    url, params = apiDirect.build_measure_request(
        {"type": "daily_consumption_max_power", "usage_point_id": PRM,
         "start": "2026-12-01", "end": "2026-12-02"}
    )
    assert url == f"{apiDirect.MEASURES_URL}/puissance_conso_max_quotidienne"
    assert params["mesuresPas"] == "P1D" and params["grandeurPhysique"] == "PMA"


def test_load_curve_already_end_of_interval(requests_mock):
    """Enedis horodate la fin de l'intervalle : pas de décalage."""
    _token(requests_mock)
    requests_mock.get(
        f"{apiDirect.MEASURES_URL}/courbe_de_charge_consommation",
        json={
            "idPrm": PRM,
            "periode": {"dateDebut": "2026-12-01", "dateFin": "2026-12-02"},
            "grandeur": [{"grandeurMetier": "CONS", "unite": "W", "points": [
                {"v": "400", "d": "2026-12-01 00:30:00", "p": "PT30M", "n": "B"},
                {"v": "500", "d": "2026-12-02T00:00:00+01:00", "p": "PT30M"},
            ]}],
        },
    )
    answer = apiDirect.fetch(
        "consumption_load_curve",
        {"type": "consumption_load_curve", "usage_point_id": PRM,
         "start": "2026-12-01", "end": "2026-12-02"},
        PRM, CLIENT_ID, SECRET, VERSION,
    )
    readings = answer["meter_reading"]["interval_reading"]
    assert readings[0]["date"] == "2026-12-01 00:30:00"
    assert readings[1]["date"] == "2026-12-02 00:00:00"
    assert readings[1]["interval_length"] == "PT30M"


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (400, {"error": "ADAM-ERR0123", "error_description": "avant la mise en service"},
         "ADAM-ERR0123"),
        (403, NOT_SUBSCRIBED, "NOT_SUBSCRIBED"),
        (403, {"code": "403", "libelle": "Client non autorisé"}, "UNAUTHORIZED"),
        (404, {"error": "not_found"}, "no_data_found"),
        (429, {}, "RATE_LIMITED"),
        (503, "indisponible", apiDirect.SERVER_ERROR),
    ],
)
def test_http_errors(requests_mock, status, body, code):
    _token(requests_mock)
    url = f"{apiDirect.MEASURES_URL}/consommation_quotidienne"
    if isinstance(body, dict):
        requests_mock.get(url, status_code=status, json=body)
    else:
        requests_mock.get(url, status_code=status, text=body)
    answer = apiDirect.fetch(
        "daily_consumption",
        {"type": "daily_consumption", "usage_point_id": PRM,
         "start": "2026-12-01", "end": "2026-12-02"},
        PRM, CLIENT_ID, SECRET, VERSION,
    )
    assert answer["error_code"] == code
    assert answer["tag"] == "enedis"


def test_contract(requests_mock):
    _token(requests_mock)
    requests_mock.get(
        f"{apiDirect.CONTRACT_SUMMARY_URL}/{PRM}",
        json={
            "segments": [{"segment": "C5"}],
            "consumption_last_activation_date": "2019-04-02T00:00:00+0200",
            "services_level": "2",
        },
    )
    requests_mock.get(
        f"{apiDirect.COMPTAGE_URL}/{PRM}",
        json={
            "dispositifComptage": {"typeComptage": {"code": "AMM", "libelle": "Linky"}},
            "relais": {"plageHeuresCreuses": "HC (22H00-6H00)"},
        },
    )
    answer = apiDirect.fetch(
        "contracts", {"type": "contracts", "usage_point_id": PRM},
        PRM, CLIENT_ID, SECRET, VERSION,
    )
    myE = myClientEnedis(SECRET, PRM, serviceEnedis=_ENEDIS_Direct, clientId=CLIENT_ID)
    myE.updateContract(answer)
    assert myE.contract.isLoaded
    assert myE.contract.getLastActivationDate() == "2019-04-02"
    assert myE.contract.getcleanoffpeak_hours() == [
        ["22:00", "23:59"], ["00:00", "06:00"]
    ]
    # Puissance souscrite : inconnue de l'API titulaire
    assert myE.contract.getsubscribed_power() == "???"


def test_contract_without_comptage(requests_mock):
    """Situation de comptage refusée : contrat sans heures creuses (Base)."""
    _token(requests_mock)
    requests_mock.get(f"{apiDirect.CONTRACT_SUMMARY_URL}/{PRM}", json={"segments": []})
    requests_mock.get(f"{apiDirect.COMPTAGE_URL}/{PRM}", status_code=403, json={})
    answer = apiDirect.fetch(
        "contracts", {"type": "contracts", "usage_point_id": PRM},
        PRM, CLIENT_ID, SECRET, VERSION,
    )
    contracts = answer["customer"]["usage_points"][0]["contracts"]
    assert "offpeak_hours" not in contracts
    assert contracts["last_activation_date"] == "2000-01-01"


def test_list_pdls_pages(requests_mock):
    _token(requests_mock)
    perimeter = requests_mock.post(apiDirect.PERIMETER_URL, [
        {"json": {"query_parameters": {
            "page_total_count": 2, "actual_page_number": 1,
            "usage_point_id": [PRM, "123"]}}},
        {"json": {"query_parameters": {
            "page_total_count": 2, "actual_page_number": 2,
            "usage_point_id": ["30000000000002", PRM]}}},
    ])
    pdls = apiDirect.list_pdls(CLIENT_ID, SECRET, VERSION)
    assert [p["usage_point_id"] for p in pdls] == [PRM, "30000000000002"]
    assert [r.json() for r in perimeter.request_history] == [
        {"page_number": 1}, {"page_number": 2}
    ]


def test_list_pdls_not_subscribed(requests_mock):
    _token(requests_mock)
    requests_mock.post(
        apiDirect.PERIMETER_URL,
        status_code=403,
        json=NOT_SUBSCRIBED,
    )
    with pytest.raises(apiDirect.NotSubscribedError):
        apiDirect.list_pdls(CLIENT_ID, SECRET, VERSION)


def test_list_pdls_unreachable(requests_mock):
    requests_mock.post(apiDirect.TOKEN_URL, exc=requests.exceptions.ConnectionError)
    with pytest.raises(ConnectionError):
        apiDirect.list_pdls(CLIENT_ID, SECRET, VERSION)


class FakeEnedis:
    """Enedis simulé : 1 kWh par jour, 2 kW constants sur la courbe de charge."""

    def __init__(self):
        self.paths: list[str] = []

    @staticmethod
    def _days(query):
        start = datetime.date.fromisoformat(query["datedebut"][0])
        end = datetime.date.fromisoformat(query["datefin"][0])
        return [start + datetime.timedelta(days=n) for n in range((end - start).days)]

    def __call__(self, request, context):
        path = urlparse(request.url).path
        self.paths.append(path)
        query = request.qs
        if path.startswith("/contract_summary/"):
            return {"segments": [{"segment": "C5"}],
                    "consumption_last_activation_date": "2019-04-02T00:00:00+0200"}
        if path.startswith("/comptage/"):
            return {"relais": {"plageHeuresCreuses": "HC (22H00-6H00)"}}
        days = self._days(query)
        if path.endswith("/courbe_de_charge_consommation"):
            points = []
            for day in days:
                start = datetime.datetime.combine(day, datetime.time())
                for n in range(1, 49):
                    end = start + datetime.timedelta(minutes=30 * n)
                    points.append({"v": "2000", "d": end.strftime("%Y-%m-%d %H:%M:%S"),
                                   "p": "PT30M"})
            unite = "W"
        elif path.endswith("/puissance_conso_max_quotidienne"):
            points = [{"v": "3000", "d": f"{d} 18:30:00"} for d in days]
            unite = "VA"
        else:
            points = [{"v": "1000", "d": str(d)} for d in days]
            unite = "Wh"
        return {"idPrm": PRM, "grandeur": [
            {"grandeurMetier": "CONS", "unite": unite, "points": points}
        ]}


def test_full_update_without_tempo_ecowatt(requests_mock, monkeypatch, tmpdir):
    """Mise à jour complète d'un PRM en accès direct, sans appel Tempo/EcoWatt."""
    for name in ("INITIAL_CALL_DELAY", "NEXT_MIN_CALL_DELAY", "MAX_CALL_DELAY"):
        monkeypatch.setattr(myCall, name, 0)
    monkeypatch.setattr(myCall.myCall, "_MyCallsByPdl", {})
    _token(requests_mock)
    enedis = FakeEnedis()
    requests_mock.get(
        re.compile(re.escape(apiDirect.BASE_URL) + "/(mesures|contract|comptage).*"),
        json=enedis,
    )

    myE = myClientEnedis(
        SECRET, PRM, heuresCreusesON=True,
        serviceEnedis=_ENEDIS_Direct, clientId=CLIENT_ID,
    )
    assert myE.hasRte is False
    myE.setPathArchive(str(tmpdir))
    monkeypatch.setattr(myE, "getHorairePossible", lambda: True)
    assert myE.getData() is True

    assert myE.getStatusLastCall() is True
    assert myE.getYesterday().getValue() == 1000
    # 22h-6h en heures creuses : 16 demi-heures à 2 kW = 16 kWh
    assert myE.getYesterdayHCHP().getHC() == 16000
    assert myE.getYesterdayHCHP().getHP() == 32000
    assert myE.getYesterdayConsumptionMaxPower().getValue() == 3000
    assert not any("tempo" in p or "ecowatt" in p for p in enedis.paths)
    # Aucune requête vers MyElectricalData
    assert all(
        r.url.startswith(apiDirect.BASE_URL) for r in requests_mock.request_history
    )


def test_server_error_retried_within_the_hour(requests_mock, monkeypatch, tmpdir):
    """Erreur technique Enedis (500) : mise à jour en erreur, retentée une heure
    plus tard, et non une mise à jour « réussie » sans valeur."""
    for name in ("INITIAL_CALL_DELAY", "NEXT_MIN_CALL_DELAY", "MAX_CALL_DELAY"):
        monkeypatch.setattr(myCall, name, 0)
    monkeypatch.setattr(myCall.myCall, "_MyCallsByPdl", {})
    _token(requests_mock)
    enedis = FakeEnedis()
    requests_mock.get(
        re.compile(re.escape(apiDirect.BASE_URL) + "/(contract|comptage).*"),
        json=enedis,
    )
    measures = requests_mock.get(
        re.compile(re.escape(apiDirect.MEASURES_URL) + ".*"),
        status_code=500,
        json={"error": "Internal Server Error",
              "error_description": "Erreur technique. Réessayez plus tard."},
    )

    myE = myClientEnedis(
        SECRET, PRM, heuresCreusesON=True,
        serviceEnedis=_ENEDIS_Direct, clientId=CLIENT_ID,
    )
    myE.setPathArchive(str(tmpdir))
    monkeypatch.setattr(myE, "getHorairePossible", lambda: True)
    myE.getData()

    assert myE.getStatusLastCall() is False
    assert measures.call_count == 1  # arrêt au premier échec
    assert "Erreur technique Enedis" in myE.getErrorLastCall()
    assert myE.getCardErrorLastCall().endswith("(ENEDIS_500-enedis)")
    assert myE.getCallPossible() is False  # pas avant une heure
    myE.updateTimeLastCall(datetime.datetime.now() - datetime.timedelta(minutes=61))
    assert myE.getCallPossible() is True


def test_load_curve_refused_does_not_block_update(requests_mock, monkeypatch, tmpdir):
    """Courbe de charge refusée faute de quota : le reste de la mise à jour
    continue (jour, mois, puissance max...), sans heures creuses / pleines."""
    for name in ("INITIAL_CALL_DELAY", "NEXT_MIN_CALL_DELAY", "MAX_CALL_DELAY"):
        monkeypatch.setattr(myCall, name, 0)
    monkeypatch.setattr(myCall.myCall, "_MyCallsByPdl", {})
    _token(requests_mock)
    enedis = FakeEnedis()
    requests_mock.get(
        re.compile(re.escape(apiDirect.BASE_URL) + "/(mesures|contract|comptage).*"),
        json=enedis,
    )
    requests_mock.get(
        re.compile(re.escape(apiDirect.MEASURES_URL) + "/courbe_de_charge.*"),
        status_code=429, json={},
    )

    myE = myClientEnedis(
        SECRET, PRM, heuresCreusesON=True,
        serviceEnedis=_ENEDIS_Direct, clientId=CLIENT_ID,
    )
    myE.setPathArchive(str(tmpdir))
    monkeypatch.setattr(myE, "getHorairePossible", lambda: True)
    myE.getData()

    assert myE.getStatusLastCall() is True
    assert myE.getErrorLastCall() == ""
    assert myE.getYesterday().getValue() == 1000
    assert myE.getCurrentMonth().getValue() > 0
    assert myE.getYesterdayConsumptionMaxPower().getValue() == 3000
    assert myE.getYesterdayHCHP().getHC() == 0
    # simple avertissement dans le journal, pas d'erreur sur la carte
    assert myE.getCardErrorLastCall() == ""


def _update_without_load_curve(requests_mock, monkeypatch, tmpdir, heuresCreusesON):
    for name in ("INITIAL_CALL_DELAY", "NEXT_MIN_CALL_DELAY", "MAX_CALL_DELAY"):
        monkeypatch.setattr(myCall, name, 0)
    monkeypatch.setattr(myCall.myCall, "_MyCallsByPdl", {})
    _token(requests_mock)
    requests_mock.get(
        re.compile(re.escape(apiDirect.BASE_URL) + "/(mesures|contract|comptage).*"),
        json=FakeEnedis(),
    )
    requests_mock.get(
        re.compile(re.escape(apiDirect.MEASURES_URL) + "/courbe_de_charge.*"),
        status_code=429, json={},
    )
    myE = myClientEnedis(
        SECRET, PRM, heuresCreusesON=heuresCreusesON,
        heuresCreusesCost=0.15, heuresPleinesCost=0.20,
        serviceEnedis=_ENEDIS_Direct, clientId=CLIENT_ID,
    )
    myE.setPathArchive(str(tmpdir))
    monkeypatch.setattr(myE, "getHorairePossible", lambda: True)
    myE.getData()
    mSS = manageSensorState()
    mSS.init(myE, version="test")
    status, _ = mSS.getStatus()
    return myE, mSS, status


def test_card_values_without_load_curve_base_contract(
    requests_mock, monkeypatch, tmpdir
):
    """Contrat sans heures creuses et courbe de charge refusée : la carte
    affiche quand même les 7 derniers jours et le coût, tout en heures pleines."""
    myE, mSS, status = _update_without_load_curve(
        requests_mock, monkeypatch, tmpdir, heuresCreusesON=False
    )
    assert myE.getStatusLastCall() is True
    for n in range(1, 8):
        assert status[f"day_{n}"] == "1.00"
        assert status[f"day_{n}_HP"] == 1000
        assert status[f"day_{n}_HC"] == 0
    assert status["daily"] == ["1.00"] * 7
    assert status["dailyweek_HP"] == ["1.000"] * 7
    assert status["dailyweek_cost"] == ["0.20"] * 7
    assert status["yesterday_HP"] == "1.000"
    assert status["yesterday_HC"] == "0.000"
    assert status["daily_cost"] == "0.20"
    assert status["peak_offpeak_percent"] == "100.00"
    assert status["errorLastCall"] == ""
    dataAvailable, _, cost, state = mSS.getStatusYesterdayCost()
    assert dataAvailable is True and state == "0.20"


def test_card_values_without_load_curve_offpeak_contract(
    requests_mock, monkeypatch, tmpdir
):
    """Contrat heures creuses et courbe de charge refusée : total de chaque
    jour affiché, répartition heures creuses / pleines inconnue."""
    _, _, status = _update_without_load_curve(
        requests_mock, monkeypatch, tmpdir, heuresCreusesON=True
    )
    for n in range(1, 8):
        assert status[f"day_{n}"] == "1.00"
        assert status[f"day_{n}_HP"] == -1
        assert status[f"day_{n}_HC"] == -1
    assert status["dailyweek_cost"] == [-1] * 7
    assert status["yesterday_HCHP"] == "0.000"
    assert status["errorLastCall"] == ""


@pytest.mark.parametrize(
    ("code", "blocks"),
    [("ENEDIS_RATE_LIMITED", False), ("RATE_LIMITED", False),
     (apiDirect.SERVER_ERROR, True)],
)
def test_optional_load_curve(code, blocks):
    """Seul un refus faute de quota est ignoré ; toute autre erreur remonte."""
    myE = myClientEnedis(SECRET, PRM)

    def refused():
        raise Exception("call", "error", code)

    if blocks:
        with pytest.raises(Exception, match=code) as err:
            myE._optionalLoadCurve(refused)
        assert err.value.args == ("call", "error", code)
    else:
        myE._myCalli.setLastAnswer(
            {"alert_user": True, "description": "Quota", "tag": "enedis",
             "error_code": code}
        )
        myE._optionalLoadCurve(refused)
        # simple avertissement : la carte n'affiche pas le refus
        assert myE.getCardErrorLastCall() == ""


def test_no_production_does_not_fail_update(requests_mock, monkeypatch, tmpdir):
    """Compteur sans production (ADAM-ERR0123) : production à 0, mise à jour
    réussie, et non retentée toutes les heures."""
    for name in ("INITIAL_CALL_DELAY", "NEXT_MIN_CALL_DELAY", "MAX_CALL_DELAY"):
        monkeypatch.setattr(myCall, name, 0)
    monkeypatch.setattr(myCall.myCall, "_MyCallsByPdl", {})
    _token(requests_mock)
    requests_mock.get(
        re.compile(re.escape(apiDirect.BASE_URL) + "/(mesures|contract|comptage).*"),
        json=FakeEnedis(),
    )
    requests_mock.get(
        f"{apiDirect.MEASURES_URL}/production_quotidienne",
        status_code=400,
        json={"error": "ADAM-ERR0123",
              "error_description": "Période antérieure à la mise en service"},
    )

    myE = myClientEnedis(
        SECRET, PRM, heuresCreusesON=True,
        serviceEnedis=_ENEDIS_Direct, clientId=CLIENT_ID,
    )
    myE.setPathArchive(str(tmpdir))
    monkeypatch.setattr(myE, "getHorairePossible", lambda: True)
    myE.getData()

    assert myE.getStatusLastCall() is True
    assert myE.getErrorLastCall() == ""
    assert myE.getYesterday().getValue() == 1000
    assert myE.getProductionYesterday().getValue() == 0


def test_list_pdls_other_layout(requests_mock):
    """PRM ailleurs que dans query_parameters : retrouvés quand même."""
    _token(requests_mock)
    requests_mock.post(apiDirect.PERIMETER_URL, json={
        "usage_points": [{"usage_point_id": PRM}, {"usage_point_id": 30000000000002}],
        "total": 2,
    })
    pdls = apiDirect.list_pdls(CLIENT_ID, SECRET, VERSION)
    assert [p["usage_point_id"] for p in pdls] == [PRM, "30000000000002"]


def test_list_pdls_empty_retries_with_segments(requests_mock, caplog):
    _token(requests_mock)
    perimeter = requests_mock.post(apiDirect.PERIMETER_URL, [
        {"json": {"query_parameters": {"page_total_count": 0,
                                       "usage_point_id": []}}},
        {"json": {"query_parameters": {"page_total_count": 1,
                                       "usage_point_id": [PRM]}}},
    ])
    pdls = apiDirect.list_pdls(CLIENT_ID, SECRET, VERSION)
    assert [p["usage_point_id"] for p in pdls] == [PRM]
    assert perimeter.request_history[1].json()["segment"][-1] == "P4"
    # La réponse vide est décrite dans le journal, sans le jeton
    assert "query_parameters: {page_total_count: int" in caplog.text
    assert "jeton" not in caplog.text


def test_list_pdls_empty_is_not_an_error(requests_mock):
    _token(requests_mock)
    requests_mock.post(apiDirect.PERIMETER_URL, [
        {"json": {"query_parameters": {"usage_point_id": []}}},
        {"status_code": 400, "json": {"code": "400", "libelle": "segment"}},
    ])
    assert apiDirect.list_pdls(CLIENT_ID, SECRET, VERSION) == []


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (403, NOT_SUBSCRIBED, apiDirect.NotSubscribedError),
        (403, {"code": "403", "libelle": "non autorisé"}, PermissionError),
        (404, {"code": "404", "libelle": "PRM non existant"}, LookupError),
        (500, {}, ConnectionError),
    ],
)
def test_check_pdl_errors(requests_mock, status, body, error):
    _token(requests_mock)
    requests_mock.get(
        f"{apiDirect.CONTRACT_SUMMARY_URL}/{PRM}", status_code=status, json=body
    )
    with pytest.raises(error):
        apiDirect.check_pdl(CLIENT_ID, SECRET, VERSION, PRM)


def test_check_pdl_ok(requests_mock):
    _token(requests_mock)
    requests_mock.get(f"{apiDirect.CONTRACT_SUMMARY_URL}/{PRM}", json={"segments": []})
    apiDirect.check_pdl(CLIENT_ID, SECRET, VERSION, PRM)


def test_error_detail_logged_without_token(requests_mock, caplog):
    _token(requests_mock)
    requests_mock.get(
        f"{apiDirect.MEASURES_URL}/consommation_quotidienne",
        status_code=500,
        json={"error": "technical_error", "error_description": "Erreur SI"},
    )
    answer = apiDirect.fetch(
        "daily_consumption",
        {"type": "daily_consumption", "usage_point_id": PRM,
         "start": "2026-12-01", "end": "2026-12-02"},
        PRM, CLIENT_ID, SECRET, VERSION,
    )
    assert answer["error_code"] == apiDirect.SERVER_ERROR
    assert "/mesures/v3/consommation_quotidienne" in caplog.text
    assert "'dateDebut': '2026-12-01'" in caplog.text
    assert "Erreur SI" in caplog.text
    assert "jeton" not in caplog.text and SECRET not in caplog.text
