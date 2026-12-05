""" Constants """
from __future__ import annotations

import json
import logging
import os

LOGGER = logging.getLogger(__name__)
# version is fetched from manifest

__VERSION__: str
__name__ = "custom_components.myenedis"  # nom des journaux
VERSION_TIME: float
MANIFEST: dict[str, str | list[str]]


try:
    pass
except ImportError:
    # si py test
    class homeassistant:
        def __init__(self):
            # nothing to do
            pass


GITHUB_PRJ = "pochat-remi/apiEnedis"
GITHUB_URL = f"https://github.com/{GITHUB_PRJ}"
ISSUE_URL = f"{GITHUB_URL}/issues"

# nom du repertoire
DOMAIN = "myenedis"
# Ancien domaine (avec majuscule), refusé par Home Assistant : entrées à migrer
OLD_DOMAIN = "myEnedis"
DATA_UPDATED = f"{DOMAIN}_data_updated"

# Base component constants
PLATFORM = "sensor"

# Configuration
# Version des entrées de configuration :
# 1 = un PDL par entrée, ancienne passerelle (token + code)
# 2 = un compte MyElectricalData v2 par entrée, plusieurs PDL
CONFIG_VERSION = 2
CONF_TOKEN = "token"  # v2 : secret client (clé API) MyElectricalData
CONF_CODE = "code"  # v1 seulement : numéro de PDL
CONF_PDLS = "pdls"  # v2 : liste des PDL suivis
CONF_PDL_SETTINGS = "pdl_settings"  # v2 : {pdl: {prix HC/HP, heures creuses}}
CONF_MIGRATED_FROM = "migrated_from"  # entrée de l'ancien domaine reprise
# Source des données d'une entrée : MyElectricalData (défaut) ou accès direct
# aux API Enedis avec une application de l'espace client entreprise
CONF_SOURCE = "source"
SOURCE_MED = "myelectricaldata"
SOURCE_ENEDIS = "enedis"
CONF_CLIENT_ID = "client_id"  # accès direct : identifiant de l'application
CONF_CLIENT_SECRET = "client_secret"  # accès direct : secret de l'application
CONF_MANUAL_PDLS = "manual_pdls"  # accès direct : PRM saisis à la main
# defaut
CONF_SERVICE_ENEDIS = "enedisGateway"

# 60 secondes verifications du coordinator
CONF_SCAN_INTERVAL = "conf_scan_interval"

HP_COST = "hp_cout"
HC_COST = "hc_cout"
HEURES_CREUSES = "heures_creuses"

DEFAULT_REPRISE_ERR = 60 * 60  # verification enedis toutes les heures
DEFAULT_SCAN_INTERVAL = 2 * 60  # verification enedis toutes les 60 secondes
DEFAULT_SCAN_INTERVAL_HISTORIQUE = 60 * 10  # 1 fois toutes les 10 minutes

HEURESCREUSES_ON = "heuresCreusesON"
UNDO_UPDATE_LISTENER = "undo_update_listener"
UPDATE_LISTENER = "update_listener"
EVENT_UPDATE_ENEDIS = "update_enedis"
COORDINATOR_ENEDIS = "coordinator_enedis"
COORDINATORS_ENEDIS = "coordinators_enedis"  # {pdl: coordinateur}

__nameMyEnedis__ = "custom_components.myenedis"
_consommation = "consommation"
_production = "production"

_ENEDIS_MyElectricData = "myElectricalData"
_ENEDIS_EnedisGateway = "enedisGateway"
_ENEDIS_Direct = "enedisDirect"

PLATFORMS = ["sensor"]

_formatDateYmd = "%Y-%m-%d"
_formatDateYmdHMS = "%Y-%m-%d %H:%M:%S"

ENTITY_NAME = "name"
ENTITY_DELAI = "delai"

SENSOR_TYPES: dict[str, dict[str, int | str]] = {
    "principal": {
        ENTITY_NAME: "principal",
        ENTITY_DELAI: 60,
    },
    "principal_production": {
        ENTITY_NAME: "principal_production",
        ENTITY_DELAI: 60,
    },
    "history_all": {
        ENTITY_NAME: "history_all",
        ENTITY_DELAI: 60,
    },
    "history_hp": {
        ENTITY_NAME: "history_hp",
        ENTITY_DELAI: 60,
    },
    "history_hc": {
        ENTITY_NAME: "history_hc",
        ENTITY_DELAI: 60,
    },
    "yesterdayCost": {
        ENTITY_NAME: "yesterdayCost",
        ENTITY_DELAI: 60,
    },
    "energy": {
        ENTITY_NAME: "energy",
        ENTITY_DELAI: 60,
    },
    "energyDetailHours": {
        ENTITY_NAME: "energyDetailHours",
        ENTITY_DELAI: 60,
    },
    "energyDetailHoursCost": {
        ENTITY_NAME: "energyDetailHoursCost",
        ENTITY_DELAI: 60,
    },
    "ecowatt": {
        ENTITY_NAME: "ecowatt",
        ENTITY_DELAI: 60,
    },
    "tempo": {
        ENTITY_NAME: "tempo",
        ENTITY_DELAI: 60,
    },
}


def getVersion() -> str:
    # Set name with regards to local path
    global VERSION_TIME
    global __VERSION__
    global MANIFEST

    fname = os.path.dirname(__file__) + "/manifest.json"

    ftime: float = 0
    try:
        VERSION_TIME
    except NameError:
        VERSION_TIME = 0
        __VERSION__ = "Unknown"
        MANIFEST = {}

    try:
        ftime = os.path.getmtime(fname)
        if ftime != ftime:
            __VERSION__ = "Unknown"
            MANIFEST = {}
    except Exception:
        MANIFEST = {}

    if (__VERSION__ is None and ftime != 0) or (ftime != VERSION_TIME):
        # No version, or file change -> get version again
        LOGGER.debug(f"Read version from {fname} {ftime}<>{VERSION_TIME}")

        with open(fname) as f:
            VERSION_TIME = ftime
            MANIFEST = json.load(f)

        if MANIFEST is not None:
            if "version" in MANIFEST.keys():
                v = MANIFEST["version"]
                __VERSION__ = v if isinstance(v, str) else "Invalid manifest"
                if __VERSION__ == "0.0.0":
                    __VERSION__ = "dev"

    return __VERSION__


getVersion()
