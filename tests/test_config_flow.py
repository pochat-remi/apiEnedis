"""Écrans de configuration, migration v1 → v2 et installation multi-PDL."""
from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.myenedis.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_MANUAL_PDLS,
    CONF_MIGRATED_FROM,
    CONF_SOURCE,
    CONF_PDL_SETTINGS,
    CONF_PDLS,
    CONF_TOKEN,
    DOMAIN,
    HC_COST,
    HEURES_CREUSES,
    HEURESCREUSES_ON,
    HP_COST,
    OLD_DOMAIN,
    SOURCE_ENEDIS,
)
from custom_components.myenedis.apiDirect import NotSubscribedError

PDL_A = "19108393604794"
PDL_B = "12345678901234"
PDLS = [
    {"usage_point_id": PDL_A, "name": "Maison"},
    {"usage_point_id": PDL_B, "name": ""},
]
LIST_PDLS = "custom_components.myenedis.apiV2.list_pdls"
LIST_PRMS = "custom_components.myenedis.apiDirect.list_pdls"
CHECK_PRM = "custom_components.myenedis.apiDirect.check_pdl"
PRM_BASE = "30000000000001"
PRM_HPHC = "30000000000002"
PRMS = [
    {"usage_point_id": PRM_BASE, "name": ""},
    {"usage_point_id": PRM_HPHC, "name": ""},
]
UPDATE_DATA = "custom_components.myenedis.sensorEnedisCoordinator.update_data"

pytestmark = pytest.mark.usefixtures("auto_enable_custom_integrations")


def _settings(hc="0.0", hp="0.0", on=True, hours=""):
    return {HC_COST: hc, HP_COST: hp, HEURESCREUSES_ON: on, HEURES_CREUSES: hours}


async def _start(hass, source):
    """Ajout de l'intégration : menu, puis choix de la source."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["myelectricaldata", "enedis"]
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": source}
    )


@pytest.fixture
def no_update():
    """Pas d'appel réseau pendant la mise à jour des capteurs."""
    with patch(UPDATE_DATA, return_value=True):
        yield


async def test_user_flow_two_pdls(hass, no_update):
    with patch(LIST_PDLS, return_value=PDLS):
        result = await _start(hass, "myelectricaldata")
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: " secret "}
        )
        assert result["step_id"] == "pdls"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PDLS: [PDL_A, PDL_B]}
        )
        assert result["step_id"] == "pdl_settings"
        assert result["description_placeholders"] == {"pdl": f"Maison ({PDL_A})"}
        # Erreur de saisie : prix et plages invalides
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            _settings(hc="abc", hours="[[pas une liste"),
        )
        assert result["errors"] == {
            HC_COST: "invalid_price",
            HEURES_CREUSES: "invalid_offpeak",
        }
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            _settings(hc="0,1612", hp="0.2068", hours="[['22:00','06:00']]"),
        )
        assert result["step_id"] == "pdl_settings"
        assert result["description_placeholders"] == {"pdl": PDL_B}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], _settings(on=False)
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "MyElectricalData (2 PDL)"
    entry = result["result"]
    assert entry.version == 2
    assert entry.options[CONF_TOKEN] == "secret"
    assert entry.options[CONF_PDLS] == [PDL_A, PDL_B]
    assert entry.options[CONF_PDL_SETTINGS][PDL_A] == _settings(
        hc="0.1612", hp="0.2068", hours="[['22:00','06:00']]"
    )
    assert entry.options[CONF_PDL_SETTINGS][PDL_B] == _settings(on=False)
    assert entry.state is ConfigEntryState.LOADED

    # Un appareil par PDL, avec ses capteurs
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert {next(iter(d.identifiers))[1] for d in devices} == {PDL_A, PDL_B}
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    ids = {e.unique_id for e in entities}
    assert f"myEnedis.{PDL_A}" in ids and f"myEnedis.{PDL_B}" in ids
    assert len(entities) == 2 * 11


async def test_user_flow_errors(hass):
    result = await _start(hass, "myelectricaldata")
    with patch(LIST_PDLS, side_effect=PermissionError):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: "bad"}
        )
    assert result["errors"] == {"base": "invalid_auth"}
    with patch(LIST_PDLS, side_effect=ConnectionError("down")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: "x"}
        )
    assert result["errors"] == {"base": "cannot_connect"}
    with patch(LIST_PDLS, return_value=[]):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: "x"}
        )
    assert result["errors"] == {"base": "no_pdl"}


async def test_pdl_already_followed_is_hidden(hass, no_update):
    MockConfigEntry(
        domain=DOMAIN,
        version=2,
        options={CONF_TOKEN: "a", CONF_PDLS: [PDL_A], CONF_PDL_SETTINGS: {}},
    ).add_to_hass(hass)
    with patch(LIST_PDLS, return_value=PDLS):
        result = await _start(hass, "myelectricaldata")
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: "b"}
        )
    schema = result["data_schema"].schema
    selector = next(iter(schema.values()))
    values = [o["value"] for o in selector.config["options"]]
    assert values == [PDL_B]


async def test_migration_then_reauth(hass, no_update):
    """L'entrée actuelle (v1, ancienne passerelle) garde son PDL et ses capteurs."""
    old = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        unique_id=PDL_A,
        title=PDL_A,
        data={},
        options={
            "token": "ancien-jeton",
            "code": PDL_A,
            "enedisGateway": "myElectricalData",
            HC_COST: "0.1612",
            HP_COST: "0.2068",
            HEURESCREUSES_ON: True,
            HEURES_CREUSES: "[]",
        },
    )
    old.add_to_hass(hass)
    # Capteur existant, pour vérifier qu'il est conservé
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"myEnedis.{PDL_A}", config_entry=old,
        suggested_object_id=f"myenedis_{PDL_A}",
    )

    await hass.config_entries.async_setup(old.entry_id)
    await hass.async_block_till_done()

    assert old.version == 2
    assert old.options == {
        CONF_TOKEN: "",
        CONF_PDLS: [PDL_A],
        CONF_PDL_SETTINGS: {PDL_A: _settings(hc="0.1612", hp="0.2068")},
    }
    # Pas de clé v2 : Home Assistant demande la réauthentification
    assert old.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1 and flows[0]["context"]["source"] == "reauth"

    # Clé d'un compte qui n'a pas ce PDL : refusée
    with patch(LIST_PDLS, return_value=[PDLS[1]]):
        result = await hass.config_entries.flow.async_configure(
            flows[0]["flow_id"], {CONF_TOKEN: "autre"}
        )
    assert result["errors"] == {"base": "pdl_not_in_account"}

    with patch(LIST_PDLS, return_value=PDLS):
        result = await hass.config_entries.flow.async_configure(
            flows[0]["flow_id"], {CONF_TOKEN: "nouvelle"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert old.options[CONF_TOKEN] == "nouvelle"
    assert old.state is ConfigEntryState.LOADED
    state = hass.states.get(f"sensor.myenedis_{PDL_A}")
    assert state is not None


async def test_options_flow_add_pdl_and_change_settings(hass, no_update):
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        options={
            CONF_TOKEN: "secret",
            CONF_PDLS: [PDL_A],
            CONF_PDL_SETTINGS: {PDL_A: _settings(hc="0.1")},
        },
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    with patch(LIST_PDLS, return_value=PDLS) as list_pdls:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        # Clé vide : la clé actuelle est gardée
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {}
        )
        assert list_pdls.call_args[0][0] == "secret"
        assert result["step_id"] == "pdls"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_PDLS: [PDL_A, PDL_B]}
        )
        # Réglages existants proposés par défaut
        schema = result["data_schema"]({})
        assert schema[HC_COST] == "0.1"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], _settings(hc="0.2")
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], _settings()
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_PDLS] == [PDL_A, PDL_B]
    assert entry.options[CONF_PDL_SETTINGS][PDL_A][HC_COST] == "0.2"
    assert entry.options[CONF_TOKEN] == "secret"
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 2

    # Retirer un PDL retire son appareil et ses capteurs
    with patch(LIST_PDLS, return_value=PDLS):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_PDLS: [PDL_B]}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], _settings()
        )
        await hass.async_block_till_done()
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert [next(iter(d.identifiers))[1] for d in devices] == [PDL_B]
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert all(PDL_A not in e.unique_id for e in entities)


def _old_domain_entry(hass):
    """Entrée et capteurs laissés par l'ancienne version (domaine « myEnedis »)."""
    old = MockConfigEntry(
        domain=OLD_DOMAIN,
        version=1,
        unique_id=PDL_A,
        title=PDL_A,
        data={},
        options={
            "token": "ancien-jeton",
            "code": PDL_A,
            HC_COST: "0.1612",
            HP_COST: "0.2068",
            HEURESCREUSES_ON: True,
            HEURES_CREUSES: "[]",
        },
    )
    old.add_to_hass(hass)
    registry = er.async_get(hass)
    for unique_id, object_id in (
        (f"myEnedis.{PDL_A}", f"myenedis_{PDL_A}"),
        (f"myEnedis.{PDL_A}.Tempo", f"myenedis_{PDL_A}_tempo"),
    ):
        registry.async_get_or_create(
            "sensor", OLD_DOMAIN, unique_id, config_entry=old,
            suggested_object_id=object_id,
        )
    # Renommage fait par l'utilisateur : doit être conservé
    registry.async_update_entity(f"sensor.myenedis_{PDL_A}", name="Linky maison")
    return old


async def test_old_domain_entry_is_taken_over(hass, no_update):
    """Domaine « myEnedis » → « myenedis » : l'ajout de l'intégration reprend
    l'ancienne entrée, ses réglages et ses capteurs (même historique).

    Comme dans un vrai Home Assistant, l'intégration n'est chargée par rien
    d'autre que cet ajout : aucune entrée « myenedis » n'existe au départ.
    """
    old = _old_domain_entry(hass)
    await hass.async_block_till_done()
    assert DOMAIN not in hass.config.components

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "takeover"
    assert result["description_placeholders"] == {"pdls": PDL_A}
    with patch(LIST_PDLS, return_value=PDLS):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: "nouvelle"}
        )
    assert result["step_id"] == "pdls"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PDLS: [PDL_A]}
    )
    # Réglages de l'ancienne version proposés par défaut
    assert result["step_id"] == "pdl_settings"
    defaults = result["data_schema"]({})
    assert defaults[HC_COST] == "0.1612" and defaults[HP_COST] == "0.2068"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], defaults
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    new = result["result"]
    assert new.data == {CONF_MIGRATED_FROM: [old.entry_id]}
    assert new.options[CONF_TOKEN] == "nouvelle"
    assert new.options[CONF_PDL_SETTINGS][PDL_A] == _settings(
        hc="0.1612", hp="0.2068"
    )
    assert new.state is ConfigEntryState.LOADED
    assert hass.config_entries.async_get_entry(old.entry_id) is None

    registry = er.async_get(hass)
    main = registry.async_get(f"sensor.myenedis_{PDL_A}")
    assert main.platform == DOMAIN
    assert main.config_entry_id == new.entry_id
    assert main.name == "Linky maison"
    assert registry.async_get(f"sensor.myenedis_{PDL_A}_tempo").platform == DOMAIN
    assert hass.states.get(f"sensor.myenedis_{PDL_A}") is not None
    entity_ids = {
        e.entity_id for e in er.async_entries_for_config_entry(registry, new.entry_id)
    }
    assert not any(eid.endswith("_2") for eid in entity_ids)
    assert hass.config_entries.flow.async_progress() == []

    # Rechargement : rien à reprendre une seconde fois
    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()
    assert new.state is ConfigEntryState.LOADED
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_old_domain_still_installed(hass, no_update):
    old = _old_domain_entry(hass)
    with patch(
        "custom_components.myenedis.migration.async_get_integration",
        return_value=object(),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "old_version_installed"
    assert hass.config_entries.async_get_entry(old.entry_id) is not None


async def test_enedis_direct_flow(hass, no_update):
    """Application de l'espace entreprise : deux compteurs, Base et HP/HC."""
    result = await _start(hass, "enedis")
    assert result["step_id"] == "enedis"
    with patch(LIST_PRMS, side_effect=PermissionError):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CLIENT_ID: "app", CONF_CLIENT_SECRET: "mauvais"}
        )
    assert result["errors"] == {"base": "invalid_auth_enedis"}
    with patch(LIST_PRMS, side_effect=NotSubscribedError):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CLIENT_ID: "app", CONF_CLIENT_SECRET: "s"}
        )
    assert result["errors"] == {"base": "not_subscribed"}
    with patch(LIST_PRMS, side_effect=ConnectionError("down")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CLIENT_ID: "app", CONF_CLIENT_SECRET: "s"}
        )
    assert result["errors"] == {"base": "cannot_connect_enedis"}
    with patch(LIST_PRMS, return_value=PRMS) as list_prms:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_CLIENT_ID: " app ", CONF_CLIENT_SECRET: " secret "},
        )
        assert list_prms.call_args[0][:2] == ("app", "secret")
        assert result["step_id"] == "pdls"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PDLS: [PRM_BASE, PRM_HPHC]}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], _settings(hp="0.18", on=False)
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], _settings(hc="0.14", hp="0.19")
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Enedis (2 PDL)"
    entry = result["result"]
    assert entry.options == {
        CONF_SOURCE: SOURCE_ENEDIS,
        CONF_CLIENT_ID: "app",
        CONF_CLIENT_SECRET: "secret",
        CONF_PDLS: [PRM_BASE, PRM_HPHC],
        CONF_PDL_SETTINGS: {
            PRM_BASE: _settings(hp="0.18", on=False),
            PRM_HPHC: _settings(hc="0.14", hp="0.19"),
        },
    }
    assert entry.state is ConfigEntryState.LOADED
    coordinators = hass.data[DOMAIN][entry.entry_id]["coordinators_enedis"]
    client = coordinators[PRM_HPHC].clientEnedis
    assert client.hasRte is False
    assert client._myCalli._clientId == "app"
    # Pas de capteurs Tempo ni EcoWatt (données RTE) en accès direct
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert len(entities) == 2 * 9
    assert not any(
        e.unique_id.endswith((".Tempo", ".EcoWatt")) for e in entities
    )
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert {d.configuration_url for d in devices} == {
        "https://mon-compte-entreprise.enedis.fr"
    }


async def test_enedis_direct_options_and_reauth(hass, no_update):
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        options={
            CONF_SOURCE: SOURCE_ENEDIS,
            CONF_CLIENT_ID: "app",
            CONF_CLIENT_SECRET: "",
            CONF_PDLS: [PRM_HPHC],
            CONF_PDL_SETTINGS: {PRM_HPHC: _settings()},
        },
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    # Secret manquant : réauthentification
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"])
    assert result["step_id"] == "reauth_enedis"
    with patch(LIST_PRMS, return_value=[PRMS[0]]):
        result = await hass.config_entries.flow.async_configure(
            flows[0]["flow_id"], {CONF_CLIENT_ID: "app", CONF_CLIENT_SECRET: "s"}
        )
    assert result["errors"] == {"base": "pdl_not_in_application"}
    with patch(LIST_PRMS, return_value=PRMS):
        result = await hass.config_entries.flow.async_configure(
            flows[0]["flow_id"], {CONF_CLIENT_ID: "app", CONF_CLIENT_SECRET: "s"}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.options[CONF_CLIENT_SECRET] == "s"
    assert entry.state is ConfigEntryState.LOADED

    # Options : mot de passe vide = mot de passe actuel ; ajout d'un compteur
    with patch(LIST_PRMS, return_value=PRMS) as list_prms:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "init_enedis"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_CLIENT_ID: "app"}
        )
        assert list_prms.call_args[0][:2] == ("app", "s")
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_PDLS: [PRM_BASE, PRM_HPHC]}
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], _settings(on=False)
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], _settings()
        )
        await hass.async_block_till_done()
    assert entry.options[CONF_SOURCE] == SOURCE_ENEDIS
    assert entry.options[CONF_CLIENT_SECRET] == "s"
    assert entry.options[CONF_PDLS] == [PRM_BASE, PRM_HPHC]
    assert CONF_TOKEN not in entry.options


async def test_enedis_direct_manual_prms(hass, no_update):
    """Aucun PRM listé par Enedis : saisie manuelle, vérifiée PRM par PRM."""
    MockConfigEntry(
        domain=DOMAIN,
        version=2,
        options={CONF_TOKEN: "a", CONF_PDLS: [PDL_A], CONF_PDL_SETTINGS: {}},
    ).add_to_hass(hass)
    result = await _start(hass, "enedis")
    with patch(LIST_PRMS, return_value=[]):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CLIENT_ID: "app", CONF_CLIENT_SECRET: "s"}
        )
    assert result["step_id"] == "enedis_manual"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MANUAL_PDLS: "3000000000000"}
    )
    assert result["errors"] == {CONF_MANUAL_PDLS: "invalid_prm"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MANUAL_PDLS: PDL_A}
    )
    assert result["errors"] == {CONF_MANUAL_PDLS: "prm_already_followed"}
    assert result["description_placeholders"] == {"prm": PDL_A}

    def refuse_second(client_id, secret, version, prm):
        if prm == PRM_HPHC:
            raise PermissionError(prm)

    with patch(CHECK_PRM, side_effect=refuse_second):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_MANUAL_PDLS: f"{PRM_BASE}, {PRM_HPHC}"}
        )
    assert result["errors"] == {"base": "prm_refused"}
    assert result["description_placeholders"] == {"prm": PRM_HPHC}

    with patch(CHECK_PRM, return_value=None) as check:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_MANUAL_PDLS: f"{PRM_BASE} ; {PRM_HPHC}"}
        )
    assert [c.args[3] for c in check.call_args_list] == [PRM_BASE, PRM_HPHC]
    assert check.call_args_list[0].args[:2] == ("app", "s")
    assert result["step_id"] == "pdls"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PDLS: [PRM_BASE, PRM_HPHC]}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _settings(on=False)
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _settings()
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].options[CONF_PDLS] == [PRM_BASE, PRM_HPHC]
    assert result["result"].options[CONF_CLIENT_SECRET] == "s"


async def test_enedis_direct_reauth_without_perimeter(hass, no_update):
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        options={
            CONF_SOURCE: SOURCE_ENEDIS,
            CONF_CLIENT_ID: "app",
            CONF_CLIENT_SECRET: "",
            CONF_PDLS: [PRM_HPHC],
            CONF_PDL_SETTINGS: {PRM_HPHC: _settings()},
        },
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    flow_id = hass.config_entries.flow.async_progress()[0]["flow_id"]
    with patch(LIST_PRMS, return_value=[]), patch(CHECK_PRM, side_effect=LookupError):
        result = await hass.config_entries.flow.async_configure(
            flow_id, {CONF_CLIENT_ID: "app", CONF_CLIENT_SECRET: "s"}
        )
    assert result["errors"] == {"base": "prm_unknown"}
    with patch(LIST_PRMS, return_value=[]), patch(CHECK_PRM, return_value=None):
        result = await hass.config_entries.flow.async_configure(
            flow_id, {CONF_CLIENT_ID: "app", CONF_CLIENT_SECRET: "s"}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.state is ConfigEntryState.LOADED


async def test_setup_does_not_wait_for_first_update(hass):
    """La première mise à jour (longue) se fait en arrière-plan."""
    import threading

    release = threading.Event()
    started = threading.Event()
    finished = threading.Event()

    def slow_update(self):
        started.set()
        release.wait(5)
        finished.set()
        return True

    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        options={
            CONF_SOURCE: SOURCE_ENEDIS,
            CONF_CLIENT_ID: "app",
            CONF_CLIENT_SECRET: "s",
            CONF_PDLS: [PRM_HPHC],
            CONF_PDL_SETTINGS: {PRM_HPHC: _settings()},
        },
    )
    entry.add_to_hass(hass)
    with patch(UPDATE_DATA, slow_update):
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert entry.state is ConfigEntryState.LOADED
        assert not finished.is_set()
        await hass.async_add_executor_job(started.wait, 5)
        assert started.is_set() and not release.is_set()
        release.set()
        # Les tâches d'arrière-plan ne sont pas attendues par block_till_done
        await hass.async_add_executor_job(finished.wait, 5)
        await hass.async_block_till_done()
    assert finished.is_set()
