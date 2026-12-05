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

from custom_components.apiEnedis.const import (
    CONF_PDL_SETTINGS,
    CONF_PDLS,
    CONF_TOKEN,
    DOMAIN,
    HC_COST,
    HEURES_CREUSES,
    HEURESCREUSES_ON,
    HP_COST,
)

PDL_A = "19108393604794"
PDL_B = "12345678901234"
PDLS = [
    {"usage_point_id": PDL_A, "name": "Maison"},
    {"usage_point_id": PDL_B, "name": ""},
]
LIST_PDLS = "custom_components.apiEnedis.apiV2.list_pdls"
UPDATE_DATA = "custom_components.apiEnedis.sensorEnedisCoordinator.update_data"

pytestmark = pytest.mark.usefixtures("auto_enable_custom_integrations")


def _settings(hc="0.0", hp="0.0", on=True, hours=""):
    return {HC_COST: hc, HP_COST: hp, HEURESCREUSES_ON: on, HEURES_CREUSES: hours}


@pytest.fixture
def no_update():
    """Pas d'appel réseau pendant la mise à jour des capteurs."""
    with patch(UPDATE_DATA, return_value=True):
        yield


async def test_user_flow_two_pdls(hass, no_update):
    with patch(LIST_PDLS, return_value=PDLS):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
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
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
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
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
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
