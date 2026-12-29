"""Données gardées en local : une mise à jour par jour, rien au redémarrage."""
import datetime

import pytest

from custom_components.myenedis import apiV2, myCall as module
from custom_components.myenedis.myClientEnedis import myClientEnedis

PDL = "20000000000000"


class Enedis:
    def __init__(self):
        self.appels, self.refus = [], {}

    def __call__(self, kind, data, pdl, headers, timeout=60):
        self.appels.append((kind, data.get("start"), data.get("end")))
        refus = self.refus.get(kind)
        if callable(refus):
            refus = refus(data, len(self.appels))
        if refus:
            return apiV2.error_answer(refus, "refus")
        if kind == "contracts":
            return {"customer": {"usage_points": [{"usage_point": {"usage_point_id": PDL}, "contracts": {
                "subscribed_power": "9 kVA", "offpeak_hours": "", "last_activation_date": "2015-01-01+02:00"}}]}}
        if kind.startswith("rte"):
            return {}
        jour, fin, valeurs = (datetime.date.fromisoformat(data[k]) for k in ("start", "end")), None, []
        debut, fin = jour
        while debut < fin:
            valeurs.append({"date": f"{debut} 00:00:00" if "load" in kind or "max" in kind else str(debut), "value": "1000", "interval_length": "PT60M"})
            debut += datetime.timedelta(days=1)
        return {"meter_reading": {"interval_reading": valeurs}}


@pytest.fixture
def enedis(monkeypatch):
    for nom in ("INITIAL_CALL_DELAY", "NEXT_MIN_CALL_DELAY", "MAX_CALL_DELAY"):
        monkeypatch.setattr(module, nom, 0)
    monkeypatch.setattr(module.myCall, "_MyCallsByPdl", {})
    monkeypatch.setattr(module.myCall, "_noRecentTimeout", True)
    faux = Enedis()
    monkeypatch.setattr(module.apiV2, "fetch", faux)
    return faux


def demarrer(dossier):
    c = myClientEnedis("cle", PDL, heuresCreusesON=False)
    c.getHorairePossible = lambda: True
    c.setPathArchive(str(dossier))
    c.setDataJsonDefault(c.readDataJson())
    c.setDataJsonCopy()
    c.manageLastCallJson()
    return c


def valeurs(c):
    return (c.getYesterday().getValue(), c.getCurrentMonth().getValue(), c.getCurrentYear().getValue(),
            c.getLastYear().getValue(), c.getCurrentMonthLastYear().getValue(), c.getYesterday().getDateDeb())


def hier(c):
    c.updateTimeLastCall(datetime.datetime.now() - datetime.timedelta(days=1))


def test_one_update_a_day_even_with_restarts(enedis, tmp_path):
    c = demarrer(tmp_path)
    c.getData()
    n, attendu = len(enedis.appels), valeurs(c)
    assert n > 10 and attendu[2] > 0 and c.getStatusLastCall()
    for _ in range(5):
        c.getData()
    for _ in range(3):
        c = demarrer(tmp_path)
        c.getData(); c.getData()
        assert valeurs(c) == attendu
    assert len(enedis.appels) == n


def test_next_day_asks_once(enedis, tmp_path):
    demarrer(tmp_path).getData()
    c = demarrer(tmp_path); c.getData(); hier(c)
    for clef in list(c.getDataJsonKeys()):
        if clef.endswith("_Req"):
            c.setDataJsonValue(clef, {"deb": "2020-01-01", "fin": "2020-01-02", "callok": True})
    n = len(enedis.appels)
    c.getData(); c.getData()
    assert 10 < len(enedis.appels) - n < 20


def test_refused_update_keeps_yesterdays_values(enedis, tmp_path):
    c = demarrer(tmp_path); c.getData(); attendu = valeurs(c)
    for clef in list(c.getDataJsonKeys()):
        if clef.endswith("_Req"):
            c.setDataJsonValue(clef, {**c.getDataJsonValue(clef), "fin": "2020-01-02"})
    hier(c); enedis.refus = dict.fromkeys(("daily_consumption", "consumption_load_curve"), "RATE_LIMITED")
    n = len(enedis.appels)
    c.getData(); c.getData()
    assert len(enedis.appels) == n + 1
    assert valeurs(c)[:5] == attendu[:5] and not c.getStatusLastCall()
    c = demarrer(tmp_path); c.getData()
    assert valeurs(c)[:5] == attendu[:5] and len(enedis.appels) == n + 1


def test_missing_day_last_year_blocks_nothing(enedis, tmp_path):
    vieux = str(datetime.date.today().year - 1)
    enedis.refus["daily_consumption"] = lambda d, _n: "no_data_found" if d["start"].startswith(vieux) and (
        datetime.date.fromisoformat(d["end"]) - datetime.date.fromisoformat(d["start"])).days == 1 else None
    c = demarrer(tmp_path); c.getData()
    assert c.getStatusLastCall() and c.getCurrentMonthLastYear().getValue() > 0


def test_restart_in_the_middle(enedis, tmp_path):
    def coupure(_d, n):
        if n > 5:
            raise KeyboardInterrupt
    enedis.refus["daily_consumption"] = coupure
    with pytest.raises(KeyboardInterrupt):
        demarrer(tmp_path).getData()
    n = len(enedis.appels); enedis.refus = {}
    c = demarrer(tmp_path); c.getData(); c.getData()
    assert len(enedis.appels) == n


@pytest.mark.parametrize("jour", ["2026-12-29", "2027-01-02", "2027-01-05", "2028-02-29", "2020-12-31"])
def test_every_day_of_the_calendar(enedis, tmp_path, monkeypatch, jour):
    import custom_components.myenedis.myClientEnedis as m

    class Jour(datetime.date):
        @classmethod
        def today(cls):
            return datetime.date.fromisoformat(jour)
    faux = type("dt", (), {"date": Jour, "datetime": datetime.datetime, "timedelta": datetime.timedelta, "time": datetime.time})
    monkeypatch.setattr(m, "datetime", faux)
    c = demarrer(tmp_path); c.getData()
    assert c.getStatusLastCall(), c.getErrorLastCall()
