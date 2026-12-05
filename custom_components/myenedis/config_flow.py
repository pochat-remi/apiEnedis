"""Écrans de configuration de myEnedis.

Une entrée de configuration = une source de données et les PDL qu'elle suit :

- un compte MyElectricalData (sa clé API, le « secret client » du compte
  www.v2.myelectricaldata.fr) ;
- ou une application de l'espace client entreprise Enedis (identifiant et
  secret), pour les compteurs du titulaire que MyElectricalData ne suit pas
  (compteurs professionnels).

Chaque PDL a ses propres réglages (prix HC/HP, heures creuses). Pour un autre
compte ou une autre application, on ajoute l'intégration une seconde fois.
"""
from __future__ import annotations

import ast
import logging
import re
from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import apiDirect, apiV2
from .migration import old_domain_pdls, old_version_installed
from .const import (  # isort:skip
    CONF_MANUAL_PDLS,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_MIGRATED_FROM,
    CONF_SOURCE,
    SOURCE_ENEDIS,
    SOURCE_MED,
    CONF_PDLS,
    CONF_PDL_SETTINGS,
    CONF_TOKEN,
    CONFIG_VERSION,
    DOMAIN,
    HC_COST,
    HEURES_CREUSES,
    HEURESCREUSES_ON,
    HP_COST,
    __VERSION__,
)

_LOGGER = logging.getLogger(__name__)

DEFAULT_SETTINGS: dict[str, Any] = {
    HC_COST: "0.0",
    HP_COST: "0.0",
    HEURESCREUSES_ON: True,
    HEURES_CREUSES: "",
}

_SECRET_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


async def _fetch_pdls(hass, token: str) -> tuple[list[dict[str, Any]], str | None]:
    """PDL du compte, et clé d'erreur du formulaire si l'appel échoue."""
    try:
        pdls = await hass.async_add_executor_job(apiV2.list_pdls, token, __VERSION__)
    except PermissionError:
        return [], "invalid_auth"
    except ConnectionError as exc:
        _LOGGER.warning("MyElectricalData injoignable : %s", exc)
        return [], "cannot_connect"
    if not pdls:
        return [], "no_pdl"
    return pdls, None


async def _fetch_enedis_pdls(
    hass, client_id: str, secret: str
) -> tuple[list[dict[str, Any]], str | None]:
    """PRM de l'application Enedis, et clé d'erreur si l'appel échoue."""
    try:
        pdls = await hass.async_add_executor_job(
            apiDirect.list_pdls, client_id, secret, __VERSION__
        )
    except apiDirect.NotSubscribedError:
        return [], "not_subscribed"
    except PermissionError:
        return [], "invalid_auth_enedis"
    except ConnectionError as exc:
        _LOGGER.warning("Enedis injoignable : %s", exc)
        return [], "cannot_connect_enedis"
    if not pdls:
        return [], "no_pdl_enedis"
    return pdls, None


async def _check_enedis_pdls(
    hass, client_id: str, secret: str, prms: list[str]
) -> tuple[str | None, str]:
    """Vérifie l'accès de l'application à chaque PRM : (clé d'erreur, PRM)."""
    for prm in prms:
        try:
            await hass.async_add_executor_job(
                apiDirect.check_pdl, client_id, secret, __VERSION__, prm
            )
        except apiDirect.NotSubscribedError:
            return "contract_not_subscribed", prm
        except PermissionError:
            return "prm_refused", prm
        except LookupError:
            return "prm_unknown", prm
        except ConnectionError as exc:
            _LOGGER.warning("Enedis injoignable : %s", exc)
            return "cannot_connect_enedis", prm
    return None, ""


def _parse_prms(text: str) -> list[str] | None:
    """PRM saisis (séparés par des espaces, virgules...), None si invalide."""
    prms = re.findall(r"\d+", text or "")
    if not prms or any(len(prm) != 14 for prm in prms):
        return None
    return list(dict.fromkeys(prms))


def _enedis_schema(client_id: str = "", secret_required: bool = True) -> vol.Schema:
    secret = vol.Required if secret_required else vol.Optional
    return vol.Schema(
        {
            vol.Required(CONF_CLIENT_ID, default=client_id): cv.string,
            secret(CONF_CLIENT_SECRET): _SECRET_SELECTOR,
        }
    )


def _pdls_in_other_entries(hass, current_entry_id: str | None) -> set[str]:
    used: set[str] = set()
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id != current_entry_id:
            used.update(entry.options.get(CONF_PDLS, []))
    return used


def _pdl_label(pdl: dict[str, Any]) -> str:
    name = pdl.get("name")
    return f"{name} ({pdl['usage_point_id']})" if name else pdl["usage_point_id"]


def _pdls_schema(pdls, selected) -> vol.Schema:
    options = [
        SelectOptionDict(value=p["usage_point_id"], label=_pdl_label(p)) for p in pdls
    ]
    return vol.Schema(
        {
            vol.Required(CONF_PDLS, default=list(selected)): SelectSelector(
                SelectSelectorConfig(
                    options=options, multiple=True, mode=SelectSelectorMode.LIST
                )
            )
        }
    )


def _settings_schema(settings: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(HC_COST, default=str(settings[HC_COST])): cv.string,
            vol.Optional(HP_COST, default=str(settings[HP_COST])): cv.string,
            vol.Optional(
                HEURESCREUSES_ON, default=bool(settings[HEURESCREUSES_ON])
            ): cv.boolean,
            vol.Optional(
                HEURES_CREUSES, default=str(settings[HEURES_CREUSES] or "")
            ): cv.string,
        }
    )


def _check_settings(user_input: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    for key in (HC_COST, HP_COST):
        try:
            float(str(user_input.get(key, "0")).replace(",", "."))
        except ValueError:
            errors[key] = "invalid_price"
    heures = str(user_input.get(HEURES_CREUSES) or "").strip()
    if heures:
        try:
            value = ast.literal_eval(heures)
            if not isinstance(value, (list, tuple)):
                raise ValueError
        except (ValueError, SyntaxError):
            errors[HEURES_CREUSES] = "invalid_offpeak"
    return errors


def _clean_settings(user_input: dict[str, Any]) -> dict[str, Any]:
    return {
        HC_COST: str(user_input.get(HC_COST, "0.0")).replace(",", "."),
        HP_COST: str(user_input.get(HP_COST, "0.0")).replace(",", "."),
        HEURESCREUSES_ON: bool(user_input.get(HEURESCREUSES_ON, True)),
        HEURES_CREUSES: str(user_input.get(HEURES_CREUSES) or "").strip(),
    }


class _PdlSettingsMixin:
    """Étapes communes : choix des PDL puis réglages de chaque PDL."""

    _token: str
    _source: str
    _client_id: str
    _pdls: list[dict[str, Any]]
    _selected: list[str]
    _settings: dict[str, dict[str, Any]]
    _pending: list[str]

    def _names(self) -> dict[str, str]:
        return {p["usage_point_id"]: _pdl_label(p) for p in self._pdls}

    def _used_elsewhere(self) -> set[str]:
        """PDL suivis par les autres entrées."""
        raise NotImplementedError

    def _manual_default(self) -> str:
        return ""

    async def async_step_enedis_manual(self, user_input=None):
        """PRM saisis à la main : Enedis n'en a listé aucun pour l'application."""
        errors: dict[str, str] = {}
        text = self._manual_default()
        bad = ""
        if user_input is not None:
            text = user_input.get(CONF_MANUAL_PDLS, "")
            prms = _parse_prms(text)
            if prms is None:
                errors[CONF_MANUAL_PDLS] = "invalid_prm"
            else:
                used = [prm for prm in prms if prm in self._used_elsewhere()]
                if used:
                    errors[CONF_MANUAL_PDLS], bad = "prm_already_followed", used[0]
                else:
                    error, bad = await _check_enedis_pdls(
                        self.hass, self._client_id, self._token, prms
                    )
                    if error is None:
                        self._pdls = [{"usage_point_id": p, "name": ""} for p in prms]
                        return await self.async_step_pdls()
                    errors["base"] = error
        return self.async_show_form(
            step_id="enedis_manual",
            data_schema=vol.Schema(
                {vol.Required(CONF_MANUAL_PDLS, default=text): cv.string}
            ),
            errors=errors,
            description_placeholders={"prm": bad},
        )

    async def _next_settings_step(self):
        if self._pending:
            return await self.async_step_pdl_settings()
        return await self._finish()

    async def async_step_pdl_settings(self, user_input=None):
        pdl = self._pending[0]
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _check_settings(user_input)
            if not errors:
                self._settings[pdl] = _clean_settings(user_input)
                self._pending.pop(0)
                return await self._next_settings_step()
        current = {**DEFAULT_SETTINGS, **self._settings.get(pdl, {})}
        if user_input is not None:
            current.update(user_input)
        return self.async_show_form(
            step_id="pdl_settings",
            data_schema=_settings_schema(current),
            errors=errors,
            description_placeholders={"pdl": self._names().get(pdl, pdl)},
        )

    def _options(self) -> dict[str, Any]:
        if self._source == SOURCE_ENEDIS:
            credentials = {
                CONF_SOURCE: SOURCE_ENEDIS,
                CONF_CLIENT_ID: self._client_id,
                CONF_CLIENT_SECRET: self._token,
            }
        else:
            credentials = {CONF_TOKEN: self._token}
        return {
            **credentials,
            CONF_PDLS: list(self._selected),
            CONF_PDL_SETTINGS: {
                pdl: self._settings.get(pdl, dict(DEFAULT_SETTINGS))
                for pdl in self._selected
            },
        }


class myEnedisFlowHandler(  # type: ignore[call-arg]
    _PdlSettingsMixin, config_entries.ConfigFlow, domain=DOMAIN
):
    """Ajout d'un compte MyElectricalData ou d'une application Enedis."""

    VERSION = CONFIG_VERSION

    def __init__(self):
        self._token = ""
        self._source = SOURCE_MED
        self._client_id = ""
        self._pdls = []
        self._selected = []
        self._settings = {}
        self._pending = []
        self._old: dict[str, tuple[str, dict[str, Any]]] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return myEnedisOptionsFlowHandler()

    async def async_step_user(self, user_input=None):
        # Configuration d'une ancienne version (domaine « myEnedis ») : reprise
        self._old = old_domain_pdls(self.hass)
        if self._old:
            if await old_version_installed(self.hass):
                return self.async_abort(reason="old_version_installed")
            return await self.async_step_takeover(user_input)
        return self.async_show_menu(
            step_id="user", menu_options=[SOURCE_MED, SOURCE_ENEDIS]
        )

    async def async_step_myelectricaldata(self, user_input=None):
        """Compte MyElectricalData : sa clé API."""
        return await self._token_step(SOURCE_MED, user_input)

    async def async_step_enedis(self, user_input=None):
        """Application de l'espace client entreprise Enedis."""
        errors: dict[str, str] = {}
        client_id = ""
        if user_input is not None:
            client_id = user_input[CONF_CLIENT_ID].strip()
            secret = user_input[CONF_CLIENT_SECRET].strip()
            pdls, error = await _fetch_enedis_pdls(self.hass, client_id, secret)
            if error in (None, "no_pdl_enedis"):
                self._source = SOURCE_ENEDIS
                self._client_id, self._token = client_id, secret
            if error == "no_pdl_enedis":
                # Application acceptée, mais aucun PRM listé : saisie manuelle
                return await self.async_step_enedis_manual()
            if error is None:
                used = self._used_elsewhere()
                pdls = [p for p in pdls if p["usage_point_id"] not in used]
                if not pdls:
                    return self.async_abort(reason="already_configured")
                self._pdls = pdls
                return await self.async_step_pdls()
            errors["base"] = error
        return self.async_show_form(
            step_id=SOURCE_ENEDIS,
            data_schema=_enedis_schema(client_id),
            errors=errors,
        )

    def _used_elsewhere(self) -> set[str]:
        return _pdls_in_other_entries(self.hass, None)

    async def async_step_takeover(self, user_input=None):
        """Comme « user », en reprenant les PDL et réglages de l'ancienne version."""
        return await self._token_step(
            "takeover",
            user_input,
            {"pdls": ", ".join(sorted(self._old))},
        )

    async def _token_step(self, step_id, user_input, placeholders=None):
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            pdls, error = await _fetch_pdls(self.hass, token)
            if error is None:
                used = _pdls_in_other_entries(self.hass, None)
                pdls = [p for p in pdls if p["usage_point_id"] not in used]
                if not pdls:
                    return self.async_abort(reason="already_configured")
                self._token, self._pdls = token, pdls
                # Réglages de l'ancienne version proposés par défaut
                for pdl, (_, settings) in self._old.items():
                    self._settings.setdefault(pdl, settings)
                return await self.async_step_pdls()
            errors["base"] = error
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): _SECRET_SELECTOR}),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_pdls(self, user_input=None):
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get(CONF_PDLS):
                self._selected = list(user_input[CONF_PDLS])
                self._pending = list(self._selected)
                return await self._next_settings_step()
            errors["base"] = "no_pdl_selected"
        return self.async_show_form(
            step_id="pdls",
            data_schema=_pdls_schema(
                self._pdls, [p["usage_point_id"] for p in self._pdls]
            ),
            errors=errors,
        )

    async def _finish(self):
        names = self._names()
        if len(self._selected) == 1:
            title = names[self._selected[0]]
        elif self._source == SOURCE_ENEDIS:
            title = f"Enedis ({len(self._selected)} PDL)"
        else:
            title = f"MyElectricalData ({len(self._selected)} PDL)"
        # Entrées de l'ancienne version dont un PDL est repris : leurs capteurs
        # seront rattachés à cette entrée (même entity_id, même historique)
        taken_over = sorted(
            {self._old[pdl][0] for pdl in self._selected if pdl in self._old}
        )
        data = {CONF_MIGRATED_FROM: taken_over} if taken_over else {}
        return self.async_create_entry(title=title, data=data, options=self._options())

    async def async_step_reauth(self, entry_data):
        """Nouvelle clé API : entrée migrée de l'ancienne passerelle, clé révoquée."""
        # entry_data = entry.data ; la source est dans les options
        if self._get_reauth_entry().options.get(CONF_SOURCE) == SOURCE_ENEDIS:
            return await self.async_step_reauth_enedis()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_enedis(self, user_input=None):
        """Application Enedis : nouveau secret (ou nouvelle application)."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        client_id = entry.options.get(CONF_CLIENT_ID, "")
        if user_input is not None:
            client_id = user_input[CONF_CLIENT_ID].strip()
            secret = user_input[CONF_CLIENT_SECRET].strip()
            followed = entry.options.get(CONF_PDLS, [])
            pdls, error = await _fetch_enedis_pdls(self.hass, client_id, secret)
            if error == "no_pdl_enedis":
                # Aucun PRM listé : on vérifie l'accès à chaque PRM suivi
                error, _ = await _check_enedis_pdls(
                    self.hass, client_id, secret, followed
                )
                pdls = [{"usage_point_id": p} for p in followed] if error is None else []
            if error is None:
                available = {p["usage_point_id"] for p in pdls}
                if all(pdl in available for pdl in followed):
                    return self.async_update_reload_and_abort(
                        entry,
                        options={
                            **entry.options,
                            CONF_CLIENT_ID: client_id,
                            CONF_CLIENT_SECRET: secret,
                        },
                    )
                errors["base"] = "pdl_not_in_application"
            else:
                errors["base"] = error
        return self.async_show_form(
            step_id="reauth_enedis",
            data_schema=_enedis_schema(client_id),
            errors=errors,
            description_placeholders={
                "pdls": ", ".join(entry.options.get(CONF_PDLS, []))
            },
        )

    async def async_step_reauth_confirm(self, user_input=None):
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            pdls, error = await _fetch_pdls(self.hass, token)
            if error is None:
                available = {p["usage_point_id"] for p in pdls}
                missing = [
                    pdl for pdl in entry.options.get(CONF_PDLS, [])
                    if pdl not in available
                ]
                if missing:
                    errors["base"] = "pdl_not_in_account"
                else:
                    return self.async_update_reload_and_abort(
                        entry, options={**entry.options, CONF_TOKEN: token}
                    )
            else:
                errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): _SECRET_SELECTOR}),
            errors=errors,
            description_placeholders={
                "pdls": ", ".join(entry.options.get(CONF_PDLS, []))
            },
        )


class myEnedisOptionsFlowHandler(_PdlSettingsMixin, config_entries.OptionsFlow):
    """Changer de clé, de PDL suivis ou de réglages."""

    def __init__(self):
        # Depuis HA 2025.12, self.config_entry est fourni par Home Assistant
        # et ne peut plus être affecté ici.
        self._token = ""
        self._source = SOURCE_MED
        self._client_id = ""
        self._pdls = []
        self._selected = []
        self._settings = {}
        self._pending = []

    async def async_step_init(self, user_input=None):
        options = self.config_entry.options
        if options.get(CONF_SOURCE) == SOURCE_ENEDIS:
            return await self.async_step_init_enedis(user_input)
        errors: dict[str, str] = {}
        if user_input is not None:
            # Champ vide : on garde la clé actuelle
            token = (user_input.get(CONF_TOKEN) or "").strip() or options.get(
                CONF_TOKEN, ""
            )
            pdls, error = await _fetch_pdls(self.hass, token)
            if error is None:
                used = _pdls_in_other_entries(self.hass, self.config_entry.entry_id)
                self._token = token
                self._pdls = [p for p in pdls if p["usage_point_id"] not in used]
                self._settings = dict(options.get(CONF_PDL_SETTINGS, {}))
                return await self.async_step_pdls()
            errors["base"] = error
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Optional(CONF_TOKEN): _SECRET_SELECTOR}),
            errors=errors,
        )

    async def async_step_init_enedis(self, user_input=None):
        """Application Enedis : secret vide = secret actuel."""
        errors: dict[str, str] = {}
        options = self.config_entry.options
        client_id = options.get(CONF_CLIENT_ID, "")
        if user_input is not None:
            client_id = user_input[CONF_CLIENT_ID].strip()
            secret = (user_input.get(CONF_CLIENT_SECRET) or "").strip() or options.get(
                CONF_CLIENT_SECRET, ""
            )
            pdls, error = await _fetch_enedis_pdls(self.hass, client_id, secret)
            if error in (None, "no_pdl_enedis"):
                self._source = SOURCE_ENEDIS
                self._client_id, self._token = client_id, secret
                self._settings = dict(options.get(CONF_PDL_SETTINGS, {}))
            if error == "no_pdl_enedis":
                return await self.async_step_enedis_manual()
            if error is None:
                used = self._used_elsewhere()
                self._pdls = [p for p in pdls if p["usage_point_id"] not in used]
                return await self.async_step_pdls()
            errors["base"] = error
        return self.async_show_form(
            step_id="init_enedis",
            data_schema=_enedis_schema(client_id, secret_required=False),
            errors=errors,
        )

    async def async_step_pdls(self, user_input=None):
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get(CONF_PDLS):
                self._selected = list(user_input[CONF_PDLS])
                self._pending = list(self._selected)
                return await self._next_settings_step()
            errors["base"] = "no_pdl_selected"
        current = self.config_entry.options.get(CONF_PDLS, [])
        available = {p["usage_point_id"] for p in self._pdls}
        return self.async_show_form(
            step_id="pdls",
            data_schema=_pdls_schema(
                self._pdls, [pdl for pdl in current if pdl in available]
            ),
            errors=errors,
        )

    def _used_elsewhere(self) -> set[str]:
        return _pdls_in_other_entries(self.hass, self.config_entry.entry_id)

    def _manual_default(self) -> str:
        return ", ".join(self.config_entry.options.get(CONF_PDLS, []))

    async def _finish(self):
        return self.async_create_entry(title="", data=self._options())
