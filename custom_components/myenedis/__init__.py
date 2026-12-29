"""myEnedis : données Linky via MyElectricalData (domaine « myenedis »).

Une entrée de configuration = un compte MyElectricalData v2 et ses PDL suivis,
ou une application de l'espace client entreprise Enedis (accès direct) et ses
PRM suivis. Chaque PDL a son propre coordinateur et son propre client
(myClientEnedis).
"""
from __future__ import annotations

import ast
import logging
import os
import shutil
import traceback
from datetime import timedelta

import homeassistant.helpers.config_validation as cv
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from . import myClientEnedis
from .migration import v1_to_v2_options

from .const import (  # isort:skip
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_MIGRATED_FROM,
    CONF_SOURCE,
    SOURCE_ENEDIS,
    _ENEDIS_Direct,
    CONF_PDLS,
    CONF_PDL_SETTINGS,
    CONF_TOKEN,
    CONFIG_VERSION,
    COORDINATORS_ENEDIS,
    DOMAIN,
    HP_COST,
    HC_COST,
    DEFAULT_SCAN_INTERVAL,
    __VERSION__,
    __name__,
    HEURESCREUSES_ON,
    HEURES_CREUSES,
    UNDO_UPDATE_LISTENER,
    UPDATE_LISTENER,
    EVENT_UPDATE_ENEDIS,
    PLATFORMS,
    DEFAULT_REPRISE_ERR,
    _ENEDIS_MyElectricData,
)

_LOGGER = logging.getLogger(__name__)

SCAN_INTERVAL = timedelta(
    hours=3, minutes=00
)  # delai de lancement pour savoir si update à faire


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Entrée v1 → v2 : le PDL et ses réglages sont gardés, la clé est demandée."""
    if entry.version > CONFIG_VERSION:
        return False
    if entry.version == 1:
        options = v1_to_v2_options(entry)
        for pdl in options[CONF_PDLS]:
            # Le cache contient les réponses (en erreur) de l'ancienne passerelle
            await hass.async_add_executor_job(_clear_archive, hass, pdl)
        hass.config_entries.async_update_entry(
            entry, data={}, options=options, version=CONFIG_VERSION
        )
        _LOGGER.info(
            "Entrée myEnedis migrée en version %s (PDL %s)",
            CONFIG_VERSION,
            options[CONF_PDLS],
        )
    return True


async def _adopt_old_entries(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Rattache à cette entrée les capteurs des entrées « myEnedis » reprises,
    puis supprime celles-ci. Les entity_id ne changent pas : historique,
    statistiques et tableau de bord Énergie continuent."""
    old_ids = entry.data.get(CONF_MIGRATED_FROM) or []
    if isinstance(old_ids, str):
        old_ids = [old_ids]
    for old_id in old_ids:
        if hass.config_entries.async_get_entry(old_id) is not None:
            await _adopt_old_entry(hass, entry, old_id)


async def _adopt_old_entry(hass: HomeAssistant, entry: ConfigEntry, old_id: str):
    ent_reg = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(ent_reg, old_id):
        try:
            ent_reg.async_update_entity_platform(
                ent.entity_id,
                DOMAIN,
                new_config_entry_id=entry.entry_id,
                new_device_id=None,
            )
        except ValueError as exc:
            _LOGGER.warning("Capteur %s non repris : %s", ent.entity_id, exc)
    dev_reg = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(dev_reg, old_id):
        dev_reg.async_update_device(device.id, remove_config_entry_id=old_id)
    await hass.config_entries.async_remove(old_id)
    _LOGGER.info("Entrée myEnedis %s reprise depuis l'ancien domaine", entry.title)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a MyElectricalData account from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    await _adopt_old_entries(hass, entry)

    direct = entry.options.get(CONF_SOURCE) == SOURCE_ENEDIS
    if direct:
        token = entry.options.get(CONF_CLIENT_SECRET, "")
        client_id = entry.options.get(CONF_CLIENT_ID, "")
        if not token or not client_id:
            raise ConfigEntryAuthFailed(
                "Identifiant ou secret de l'application Enedis manquant"
            )
    else:
        client_id = ""
        token = entry.options.get(CONF_TOKEN, "")
        if not token:
            raise ConfigEntryAuthFailed(
                "Clé API MyElectricalData v2 manquante : saisissez le secret client"
                " de votre compte www.v2.myelectricaldata.fr"
            )

    _remove_unfollowed_devices(hass, entry)

    coordinators: dict[str, sensorEnedisCoordinator] = {}
    all_settings = entry.options.get(CONF_PDL_SETTINGS, {})
    for pdl in entry.options.get(CONF_PDLS, []):
        coordinator = sensorEnedisCoordinator(
            hass, entry, pdl, token, all_settings.get(pdl, {}),
            client_id=client_id,
        )
        await hass.async_add_executor_job(coordinator.update_OptionsMyEnedis)
        coordinators[pdl] = coordinator

    async def _enable_scheduled_myEnedis(*_):
        """Activate the data update coordinators."""
        for coordinator in coordinators.values():
            coordinator.update_interval = timedelta(seconds=DEFAULT_SCAN_INTERVAL)
            await coordinator.async_refresh()

    async def _update(call):
        _LOGGER.info("Event received: %s", call.data)
        for coordinator in coordinators.values():
            await coordinator._async_update_data_enedis()

    if hass.state == CoreState.running:
        # En arrière-plan : une mise à jour enchaîne une vingtaine d'appels
        # espacés de plusieurs secondes par PDL ; l'attendre ici bloquerait la
        # mise en place de l'entrée jusqu'à ce que Home Assistant l'annule.
        entry.async_create_background_task(
            hass, _enable_scheduled_myEnedis(), name=f"myenedis {entry.title}"
        )
    else:
        hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STARTED, _enable_scheduled_myEnedis
        )

    undo_listener = entry.add_update_listener(_async_update_listener)
    update_listener = hass.bus.async_listen(EVENT_UPDATE_ENEDIS, _update)
    hass.data[DOMAIN][entry.entry_id] = {
        COORDINATORS_ENEDIS: coordinators,
        UNDO_UPDATE_LISTENER: undo_listener,
        UPDATE_LISTENER: update_listener,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN][entry.entry_id][UNDO_UPDATE_LISTENER]()
        hass.data[DOMAIN][entry.entry_id][UPDATE_LISTENER]()
        hass.data[DOMAIN].pop(entry.entry_id)
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN)

    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry):
    """Handle options update."""
    await hass.config_entries.async_reload(entry.entry_id)


def _remove_unfollowed_devices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Retire les appareils (et leurs capteurs) des PDL qui ne sont plus suivis."""
    followed = set(entry.options.get(CONF_PDLS, []))
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        pdls = {ident[1] for ident in device.identifiers if ident[0] == DOMAIN}
        if pdls and not pdls & followed:
            registry.async_update_device(
                device.id, remove_config_entry_id=entry.entry_id
            )


def _archive_path(hass: HomeAssistant, pdl: str) -> str:
    """Répertoire où les données d'un PDL sont gardées : dans la configuration de
    Home Assistant, pour survivre à une mise à jour ou à une réinstallation."""
    path = hass.config.path("myenedis", pdl)
    ancien = os.path.join(os.path.dirname(os.path.realpath(__file__)), "myEnedis", pdl)
    try:
        if not os.path.isdir(path) and os.path.isdir(ancien):
            shutil.copytree(ancien, path)
        os.makedirs(path, exist_ok=True)
    except OSError:
        _LOGGER.error(traceback.format_exc())
    return path


def _clear_archive(hass: HomeAssistant, pdl: str) -> None:
    path = _archive_path(hass, pdl)
    for name in os.listdir(path):
        if name.endswith(".json"):
            try:
                os.remove(os.path.join(path, name))
            except OSError:
                _LOGGER.warning("Impossible de supprimer %s/%s", path, name)


class sensorEnedisCoordinator(DataUpdateCoordinator):
    """Coordinateur d'un PDL."""

    def __init__(self, hass, entry, pdl: str, token: str, settings: dict,
                 client_id: str = ""):
        """``token`` : clé MyElectricalData ; en accès direct, secret de
        l'application Enedis dont ``client_id`` est l'identifiant."""
        self.hass = hass
        self.entry = entry
        self._PDL_ID: str = pdl
        self._token = token
        self._client_id = client_id
        self._settings = settings
        self.clientEnedis: myClientEnedis.myClientEnedis
        super().__init__(
            self.hass,
            _LOGGER,
            name=f"Enedis information for {pdl}",
            update_method=self._async_update_data_enedis,
            update_interval=SCAN_INTERVAL,
            config_entry=entry,
        )

    @property
    def pdl(self) -> str:
        return self._PDL_ID

    @property
    def direct(self) -> bool:
        """Accès direct Enedis (sinon MyElectricalData)."""
        return bool(self._client_id)

    def update_data(self) -> bool:
        """Get the latest data from myEnedis."""
        _LOGGER.info(f"** update_data {self._PDL_ID} **")
        self.clientEnedis.getData()
        return True

    async def _async_update_data_enedis(self, *_):
        """Update myEnedis data."""
        return await self.hass.async_add_executor_job(self.update_data)

    def update_OptionsMyEnedis(self):
        settings = self._settings
        hccost = float(str(settings.get(HC_COST, "0.0")).replace(",", ".") or 0)
        hpcost = float(str(settings.get(HP_COST, "0.0")).replace(",", ".") or 0)
        heurescreusesON = bool(settings.get(HEURESCREUSES_ON, True))
        heurescreusesch = str(settings.get(HEURES_CREUSES, "") or "").strip()
        heurescreuses = ast.literal_eval(heurescreusesch) if heurescreusesch else []
        code = self._PDL_ID
        _LOGGER.info(
            "options PDL %s : prix HC %s, prix HP %s, heures creuses %s %s",
            code,
            hccost,
            hpcost,
            heurescreusesON,
            heurescreuses,
        )

        path = _archive_path(self.hass, code)
        self.clientEnedis = myClientEnedis.myClientEnedis(
            self._token,
            code,
            delay=DEFAULT_REPRISE_ERR,
            heuresCreuses=heurescreuses,
            heuresCreusesCost=hccost,
            heuresPleinesCost=hpcost,
            version=__VERSION__,
            heuresCreusesON=heurescreusesON,
            serviceEnedis=_ENEDIS_Direct if self.direct else _ENEDIS_MyElectricData,
            clientId=self._client_id,
        )
        self.clientEnedis.setPathArchive(path)
        dataJson = self.clientEnedis.readDataJson()
        _LOGGER.info(f"fichier lu {len(dataJson)}")
        self.clientEnedis.setDataJsonDefault(dataJsonDefault=dataJson)
        self.clientEnedis.setDataJsonCopy()
        self.clientEnedis.manageLastCallJson()
