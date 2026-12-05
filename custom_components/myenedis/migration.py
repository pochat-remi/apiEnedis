"""Reprise des configurations des anciennes versions.

- Entrée v1 (un PDL, ancienne passerelle) → options v2.
- Ancien domaine « myEnedis » (avec majuscule, refusé par Home Assistant
  depuis 2026) : ses entrées sont reprises lors de l'ajout de l'intégration
  « myenedis » (voir config_flow), puis leurs capteurs sont rattachés à la
  nouvelle entrée (voir __init__._adopt_old_entries).
"""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.loader import IntegrationNotFound, async_get_integration

from .const import (  # isort:skip
    CONF_CODE,
    CONF_PDLS,
    CONF_PDL_SETTINGS,
    CONF_TOKEN,
    CONFIG_VERSION,
    HC_COST,
    HEURES_CREUSES,
    HEURESCREUSES_ON,
    HP_COST,
    OLD_DOMAIN,
)


def v1_to_v2_options(entry: ConfigEntry) -> dict[str, Any]:
    """Options v2 d'une entrée v1. L'ancien jeton ne marche pas en v2 : retiré."""
    old = {**entry.data, **entry.options}
    pdl = str(old.get(CONF_CODE, "")).strip()
    settings = {
        HC_COST: str(old.get(HC_COST, "0.0")),
        HP_COST: str(old.get(HP_COST, "0.0")),
        HEURESCREUSES_ON: bool(old.get(HEURESCREUSES_ON, True)),
        HEURES_CREUSES: str(old.get(HEURES_CREUSES, "") or "").strip(),
    }
    if settings[HEURES_CREUSES] == "[]":
        settings[HEURES_CREUSES] = ""
    return {
        CONF_TOKEN: "",
        CONF_PDLS: [pdl] if pdl else [],
        CONF_PDL_SETTINGS: {pdl: settings} if pdl else {},
    }


def old_domain_pdls(hass: HomeAssistant) -> dict[str, tuple[str, dict[str, Any]]]:
    """PDL des entrées de l'ancien domaine : {pdl: (entry_id, réglages)}."""
    found: dict[str, tuple[str, dict[str, Any]]] = {}
    for old in hass.config_entries.async_entries(OLD_DOMAIN):
        if old.version >= CONFIG_VERSION:
            options = dict(old.options)
        else:
            options = v1_to_v2_options(old)
        settings = options.get(CONF_PDL_SETTINGS, {})
        for pdl in options.get(CONF_PDLS, []):
            found.setdefault(pdl, (old.entry_id, dict(settings.get(pdl, {}))))
    return found


async def old_version_installed(hass: HomeAssistant) -> bool:
    """L'ancienne version (domaine « myEnedis ») est-elle encore installée ?"""
    try:
        await async_get_integration(hass, OLD_DOMAIN)
    except IntegrationNotFound:
        return False
    return True
