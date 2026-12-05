from __future__ import annotations

try:
    from .const import (  # isort:skip
        __nameMyEnedis__,
    )

except ImportError:
    from const import (  # type: ignore[no-redef]
        __nameMyEnedis__,
    )

import datetime
import logging
import re
import sys

from . import apiconst as API
from . import apiV2

_LOGGER = logging.getLogger(__nameMyEnedis__)

# Min and Max Delays for initial call and subsequent calls.
# The purpose is to make some random distribution between client calls
# so that clients do not sollicit the gateway at the sime time.
INITIAL_CALL_DELAY = 1.0  # Minimum time to wait for first call
NEXT_MIN_CALL_DELAY = 5.0  # Minimum Time to wait for second call and next calls
MAX_CALL_DELAY = 20.0  # Maximum Time to wait for call

if any(re.findall(r"pytest|py.test|testEnedis", sys.argv[0])):
    # Shorter delays during test
    INITIAL_CALL_DELAY = 0.250
    NEXT_MIN_CALL_DELAY = 0.5
    MAX_CALL_DELAY = 1.0

# Nombre maximum d'appels par jour et par PDL
MAX_CALLS = 50
# In seconds - delay required since previous timeout to try a new call
MAX_PREVIOUS_TIMEOUT = 3600


# Enregistre chaque réponse de l'API dans myEnedis/test_data/ (génération de
# données de test). Désactivé par défaut : ces fichiers contiennent des données
# de consommation personnelles.
SAVE_API_RETURNS = False


class myCall:
    # Compteurs d'appels du jour, par PDL : {pdl: nombre}
    _MyCallsByPdl: dict[str, int] = {}
    _MyCallsUpdateDay = ""
    _lastTimeout = 0.0
    _noRecentTimeout = True

    def __init__(self):
        self._lastAnswer = None
        self._PDL_ID = ""
        self._token = ""
        self._version = ""
        self._serviceEnedis = None

    @staticmethod
    def sanitizeCounter(pdl: str = "") -> int:
        # Check if new day to reset the counters
        day = datetime.date.today().strftime("%Y-%m-%d")
        if day != myCall._MyCallsUpdateDay:
            # New day, reset counters
            myCall._MyCallsByPdl = {}
            myCall._MyCallsUpdateDay = day

        return myCall._MyCallsByPdl.get(pdl, 0)

    @staticmethod
    def increaseCallCounter(pdl: str = "") -> int:
        """Increase an get the number of service calls for this PDL"""
        myCall.sanitizeCounter(pdl)
        myCall._MyCallsByPdl[pdl] = myCall._MyCallsByPdl.get(pdl, 0) + 1
        return myCall._MyCallsByPdl[pdl]

    def setParam(self, PDL_ID: str, token: str, version: str, serviceEnedis: str):
        self._PDL_ID, self._token, self._version, self._serviceEnedis = \
            PDL_ID, token, version, serviceEnedis

    def getDefaultHeader(self) -> dict[str, str]:
        return apiV2.default_headers(self._token, self._version)

    def getServiceEnedis(self):
        return self._serviceEnedis

    def setLastAnswer(self, lastanswer):
        self._lastAnswer = lastanswer

    def getLastAnswer(self):
        return self._lastAnswer

    @staticmethod
    def isAvailable(pdl: str = "") -> bool:
        """Return true if the service is available"""
        # The serice is considered not available when:
        # - There were too many recent Timeouts
        # - The number of daily requests is exceeded
        if myCall.sanitizeCounter(pdl) >= MAX_CALLS:
            _LOGGER.debug("Nombre d'appels maximum journalier dépassé")
            return False

        if not myCall._noRecentTimeout:
            timestamp = datetime.datetime.now().timestamp()
            _LOGGER.debug(
                f"Ancien timeout? {timestamp}-{myCall._lastTimeout}"
                f"={timestamp - myCall._lastTimeout}"
                f"> {MAX_PREVIOUS_TIMEOUT} ?"
            )
            if timestamp - myCall._lastTimeout > MAX_PREVIOUS_TIMEOUT:
                myCall._noRecentTimeout = True

        return myCall._noRecentTimeout

    @staticmethod
    def handleTimeout():
        timestamp = datetime.datetime.now().timestamp()
        if timestamp - myCall._lastTimeout < MAX_PREVIOUS_TIMEOUT:
            myCall._noRecentTimeout = False

        myCall._lastTimeout = timestamp

    def saveApiReturn(self, idx: int, data: str):
        """Save return from API to index file to produce test data"""
        import os

        fname = os.path.dirname(__file__) + f"/myEnedis/test_data/data_{idx}.txt"
        os.makedirs(os.path.dirname(fname), exist_ok=True)
        with open(fname, "w") as f:
            f.write(data)

    def post_and_get_json(self, serviceEnedis=None, params=None,
                          data=None, headers=None):
        """Appelle l'API MyElectricalData v2 et rend la réponse au format hérité.

        ``data`` est le « payload » historique ({"type", "usage_point_id",
        "start", "end"}) : apiV2 en déduit l'adresse et convertit la réponse.
        """
        import random
        import time

        import requests

        maxTriesToGo: int = 2  # Une seconde tentative, seulement après un timeout
        dataAnswer = None
        minDelay: float = INITIAL_CALL_DELAY
        kind = data["type"]
        url, query = apiV2.build_request(data)
        logPrefix = "====== Appel http "
        while maxTriesToGo > 0:
            maxTriesToGo -= 1
            hasError = True  # Suppose error, will be set to False if no exception
            if not myCall.isAvailable(self._PDL_ID):
                _LOGGER.warning(
                    "Nombre d'appels à l'API dépassé,"
                    " ou dernière erreur trop récente"
                )
                dataAnswer = apiV2.error_answer(
                    "UNAVAILABLE", "Indisponible, essayez plus tard"
                )
                self.setLastAnswer(dataAnswer)
                break

            # Wait some random time so that clients are not making requests
            # in the same second.
            sleepDuration = random.uniform(minDelay, MAX_CALL_DELAY)
            _LOGGER.debug(f"Sleeping {sleepDuration}s")
            time.sleep(sleepDuration)
            minDelay = NEXT_MIN_CALL_DELAY

            counter = myCall.increaseCallCounter(self._PDL_ID)
            logPrefix = f"====== Appel http #{counter} ({kind}) "
            _LOGGER.info(f"{logPrefix}=====")
            try:
                response = requests.get(
                    url,
                    params=query,
                    headers=headers,
                    timeout=60,
                )
            except requests.exceptions.Timeout:
                myCall.handleTimeout()
                _LOGGER.error(f"{logPrefix}timeout")
                dataAnswer = apiV2.error_answer("UNKERROR_TIMEOUT", "Timeout")
                self.setLastAnswer(dataAnswer)
                continue
            except requests.exceptions.RequestException as exc:
                _LOGGER.error(f"{logPrefix}erreur réseau : {exc}")
                dataAnswer = apiV2.error_answer(500, f"Erreur réseau : {exc}")
                self.setLastAnswer(dataAnswer)
                break

            # Write API result to file (test generation, debug only:
            # the files contain personal consumption data)
            if SAVE_API_RETURNS:
                self.saveApiReturn(counter, response.text)

            try:
                body = response.json()
            except ValueError:
                body = response.text

            if response.status_code >= 400:
                dataAnswer = apiV2.http_error_answer(response.status_code, body)
                _LOGGER.error(
                    f"{logPrefix}HTTP {response.status_code} : "
                    f"{dataAnswer[API.ERROR_CODE]} - {dataAnswer[API.DESCRIPTION]}"
                )
            else:
                dataAnswer = apiV2.convert_answer(kind, body, self._PDL_ID)
                hasError = API.ERROR_CODE in dataAnswer
                if hasError:
                    _LOGGER.warning(
                        f"{logPrefix}{dataAnswer[API.ERROR_CODE]} - "
                        f"{dataAnswer[API.DESCRIPTION]}"
                    )
            self.setLastAnswer(dataAnswer)
            break

        # Log result as error in case of exception, or as debug otherwise
        _LOGGER.log(
            logging.WARNING if hasError else logging.DEBUG,
            "%sréponse : %r",
            logPrefix,
            dataAnswer,
        )
        return dataAnswer

    def getDataPeriod(self, deb: str, fin: str | None) -> tuple[str, bool]:
        if fin is not None:
            _LOGGER.info(f"--get dataPeriod : {deb} => {fin} --")
            payload = {
                "type": "daily_consumption",
                "usage_point_id": self._PDL_ID,
                "start": str(deb),
                "end": str(fin),
            }
            headers = self.getDefaultHeader()
            dataAnswer = self.post_and_get_json(
                self.getServiceEnedis(), data=payload, headers=headers
            )
            callDone = True
        else:
            # pas de donnée
            callDone = False
            dataAnswer = ""
        self.setLastAnswer(dataAnswer)
        return dataAnswer, callDone

    def getDataPeriodConsumptionMaxPower(self, deb, fin):
        if fin is not None:
            _LOGGER.info(f"--get dataPeriod : {deb} => {fin} --")
            payload = {
                "type": "daily_consumption_max_power",
                "usage_point_id": self._PDL_ID,
                "start": str(deb),
                "end": str(fin),
            }
            headers = self.getDefaultHeader()
            dataAnswer = self.post_and_get_json(
                self.getServiceEnedis(), data=payload, headers=headers
            )
            callDone = True
        else:
            # pas de donnée
            callDone = False
            dataAnswer = ""
        self.setLastAnswer(dataAnswer)
        return dataAnswer, callDone

    def getDataProductionPeriod(self, deb, fin):
        if fin is not None:
            payload = {
                "type": "daily_production",
                "usage_point_id": self._PDL_ID,
                "start": str(deb),
                "end": str(fin),
            }
            headers = self.getDefaultHeader()
            dataAnswer = self.post_and_get_json(
                self.getServiceEnedis(), data=payload, headers=headers
            )
            callDone = True
        else:
            # pas de donnée
            callDone = False
            dataAnswer = ""
        self.setLastAnswer(dataAnswer)
        return dataAnswer, callDone

    def getDataEcoWatt(self, deb, fin):
        if fin is not None:
            payload = {
                "type": "rte/ecowatt",
                "usage_point_id": self._PDL_ID,
                "start": str(deb),
                "end": str(fin),
            }
            headers = self.getDefaultHeader()
            dataAnswer = self.post_and_get_json(
                self.getServiceEnedis(), data=payload, headers=headers
            )
            callDone = True
        else:
            # pas de donnée
            callDone = False
            dataAnswer = ""
        self.setLastAnswer(dataAnswer)
        return dataAnswer, callDone

    def getDataTempo(self, deb, fin):
        if fin is not None:
            payload = {
                "type": "rte/tempo",
                "usage_point_id": self._PDL_ID,
                "start": str(deb),
                "end": str(fin),
            }
            headers = self.getDefaultHeader()
            dataAnswer = self.post_and_get_json(
                self.getServiceEnedis(), data=payload, headers=headers
            )
            callDone = True
        else:
            # pas de donnée
            callDone = False
            dataAnswer = ""
        self.setLastAnswer(dataAnswer)
        return dataAnswer, callDone

    def getDataPeriodCLC(self, deb, fin):
        if fin is not None:
            payload = {
                "type": "consumption_load_curve",
                "usage_point_id": self._PDL_ID,
                "start": str(deb),
                "end": str(fin),
            }
            headers = self.getDefaultHeader()
            dataAnswer = self.post_and_get_json(
                self.getServiceEnedis(), data=payload, headers=headers
            )
            callDone = True
        else:
            # pas de donnée
            callDone = False
            dataAnswer = ""
        self.setLastAnswer(dataAnswer)
        return dataAnswer, callDone

    def getDataContract(self):
        payload = {
            "type": "contracts",
            "usage_point_id": self._PDL_ID,
        }
        headers = self.getDefaultHeader()
        dataAnswer = self.post_and_get_json(
            self.getServiceEnedis(), data=payload, headers=headers
        )
        return dataAnswer
