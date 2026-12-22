"""Einrichten, Einstellungen, Pflanzen anlegen und ändern, Diagnose."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.pflanzenmonitor_plus.const import (
    CONF_AI_TASK,
    CONF_RAIN_SENSOR,
    CONF_WEATHER,
    DOMAIN,
    SUBENTRY_PLANT,
)

from .conftest import INSIDE, OUTSIDE, RAIN, setup


def suggestions(result: Any) -> dict[str, Any]:
    """Vorgeschlagene bzw. voreingestellte Werte eines Formulars."""
    found: dict[str, Any] = {}
    for key in result["data_schema"].schema:
        if key.description and "suggested_value" in key.description:
            found[str(key)] = key.description["suggested_value"]
        elif key.default is not None and callable(key.default):
            found[str(key)] = key.default()
    return found


@pytest.mark.usefixtures("forecast")
async def test_user_flow_suggests_weather(hass: HomeAssistant) -> None:
    """Ohne Pflanzen einrichtbar; Wetter wird vorgeschlagen."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert suggestions(result) == {
        CONF_AI_TASK: None,
        CONF_WEATHER: "weather.haus",
        CONF_RAIN_SENSOR: None,
        "todo_list": None,
        "care_calendar": False,
    }

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_WEATHER: "weather.haus"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Pflanzenmonitor Plus"
    assert result["data"] == {}
    assert result["options"] == {CONF_WEATHER: "weather.haus", "care_calendar": False}

    # Nur ein Eintrag
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "single_instance_allowed"


@pytest.mark.usefixtures("forecast")
async def test_weather_without_hourly_forecast_is_not_suggested(hass: HomeAssistant) -> None:
    """It would never give rain or frost; it is not suggested although it comes first in the alphabet."""
    hass.states.async_set("weather.daily_only", "sunny", {"supported_features": 1})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert suggestions(result)[CONF_WEATHER] == "weather.haus"


async def test_user_flow_without_weather(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Nichts gewählt = nichts gespeichert (die Vorschläge kommen nur ins Formular); care calendar off by default
    assert result["options"] == {"care_calendar": False}


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_options_reload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await setup(hass, entry)
    assert hass.states.get("binary_sensor.terrasse_olivenbaum_regen_erwartet") is not None
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert suggestions(result)[CONF_RAIN_SENSOR] == RAIN
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"care_calendar": False}
    # Neu geladen: ohne Wetter keine Regen- und Frost-Sensoren mehr
    assert hass.states.get("binary_sensor.terrasse_olivenbaum_regen_erwartet") is None


@pytest.mark.usefixtures("stats", "forecast")
async def test_add_plant(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Name, Art, Raum → Sensoren (draußen nach Raum vorgewählt) → Probleme und Wartezeit → care plan."""
    hass.config_entries.async_update_entry(entry, options={**entry.options, "care_calendar": True})
    await setup(hass, entry)
    terrace = ar.async_get(hass).async_get_or_create("Balkon")
    hass.states.async_set("sensor.feige_feuchte", "40", {"unit_of_measurement": "%", "device_class": "moisture"})
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PLANT), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": " Feige ", "species": "Ficus carica", "area": terrace.id}
    )
    assert result["step_id"] == "sensors"
    assert suggestions(result)["outdoor"] is True
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"moisture_sensor": "sensor.feige_feuchte", "outdoor": True}
    )
    assert result["step_id"] == "problems"
    assert suggestions(result)["moisture_grace"] == 0
    assert "vpd" not in suggestions(result)["problems"]
    assert "moisture" in suggestions(result)["problems"]
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"problems": ["moisture"], "moisture_grace": 30}
    )
    # Care plan: prefilled with the default plan (northern hemisphere)
    assert result["step_id"] == "care"
    assert suggestions(result) == {
        "fertilize_interval": 21,
        "fertilize_from": "3",
        "fertilize_to": "9",
        "repot_years": 2,
    }
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"fertilize_interval": 28, "fertilize_from": "4", "fertilize_to": "8", "repot_years": 3}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    subentry = next(s for s in entry.subentries.values() if s.title == "Feige")
    assert subentry.data["moisture_grace"] == 1800
    assert subentry.data["problems"] == ["moisture"]
    assert subentry.data["area"] == "Balkon"
    assert subentry.data["temperature_sensor"] is None
    assert [subentry.data[k] for k in ("fertilize_interval", "fertilize_from", "fertilize_to", "repot_years")] == [
        28,
        4,
        8,
        3,
    ]
    # Neu geladen: Gerät im Raum, Entitäten da
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, subentry.subentry_id), entry.entry_id)
    assert device is not None
    assert device.area_id == terrace.id
    assert device.model == "Ficus carica"
    state = hass.states.get("sensor.balkon_feige_bodenfeuchtigkeit")
    assert state is not None
    assert state.state == "40.0"
    assert hass.states.get("binary_sensor.balkon_feige_regen_erwartet") is not None


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_reconfigure_plant(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    hass.config_entries.async_update_entry(entry, options={**entry.options, "care_calendar": True})
    await setup(hass, entry)
    subentry_id = entry.runtime_data.plants[OUTSIDE].subentry_id
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PLANT), context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id}
    )
    assert result["step_id"] == "reconfigure"
    assert "area" not in suggestions(result)
    assert suggestions(result)["name"] == "Olivenbaum"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Olive", "species": "Olea europaea"}
    )
    assert suggestions(result)["moisture_sensor"] == "sensor.olivenbaum_bodenfeuchtigkeit"
    assert suggestions(result)["outdoor"] is True
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"moisture_sensor": "sensor.olivenbaum_bodenfeuchtigkeit", "outdoor": False}
    )
    # Southern hemisphere: the default season runs September to March
    hass.config.latitude = -33.9
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"problems": []})
    assert suggestions(result)["fertilize_from"] == "9"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"fertilize_interval": 21, "fertilize_from": "9", "fertilize_to": "3", "repot_years": 2}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    subentry = entry.subentries[subentry_id]
    assert subentry.title == "Olive"
    assert subentry.data["area"] == "Terrasse"
    assert subentry.data["key"] == OUTSIDE
    plant = entry.runtime_data.plants[OUTSIDE]
    assert (plant.name, plant.species, plant.outdoor) == ("Olive", "Olea europaea", False)
    # Keine Probleme gewählt = keine; nicht mehr draußen → keine Regen- und Frost-Sensoren
    assert plant.problems == frozenset()
    assert plant.care == {"fertilize_interval": 21, "fertilize_from": 9, "fertilize_to": 3, "repot_years": 2}
    assert hass.states.get("binary_sensor.terrasse_olivenbaum_regen_erwartet") is None


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_plant_without_care_step(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Care calendar off: no care plan step; a plan stored earlier stays in the plant."""
    await setup(hass, entry)
    subentry_id = entry.runtime_data.plants[INSIDE].subentry_id
    hass.config_entries.async_update_subentry(
        entry, entry.subentries[subentry_id], data={**entry.subentries[subentry_id].data, "repot_years": 4}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PLANT), context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id}
    )
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Bogenhanf"})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"moisture_sensor": "sensor.bogenhanf_bodenfeuchtigkeit", "outdoor": False}
    )
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"problems": ["moisture"]})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries[subentry_id].data["repot_years"] == 4


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_diagnostics(hass: HomeAssistant, entry: MockConfigEntry, hass_client: ClientSessionGenerator) -> None:
    await setup(hass, entry)
    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diag["options"][CONF_RAIN_SENSOR] == RAIN
    inside = diag["plants"][INSIDE]
    assert inside["source"] == "sensor.bogenhanf_bodenfeuchtigkeit"
    assert inside["hours"] > 500
    assert inside["learned"]["stage"] == "bereit"
    assert inside["learned"]["rises"][0]["kind"] == "gegossen"
    assert inside["rain"] is None
    assert inside["limits"]["min_moisture"] == 25.0
    assert inside["live"]["state"] == "ok"
    assert inside["live"]["values"]["moisture"] == [50.0, "%"]
    outside = diag["plants"][OUTSIDE]
    assert outside["plant"]["outdoor"] is True
    assert outside["frost"]["limit"] == 2.0


def test_translations_have_no_tags() -> None:
    """Die Oberfläche liest Texte als ICU-Nachrichten: „<…>“ gilt als Tag und bricht die Anzeige ab."""
    from pathlib import Path

    folder = Path(__file__).parent.parent / "custom_components" / "pflanzenmonitor_plus"
    for path in [folder / "strings.json", *(folder / "translations").glob("*.json")]:
        assert "<" not in path.read_text(encoding="utf-8"), path.name


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_plant_name_must_not_be_blank(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """A name of only spaces would make a plant without a name; the form asks again."""
    await setup(hass, entry)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PLANT), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "   "})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"name": "name_empty"}
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Feige"})
    assert result["step_id"] == "sensors"


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_own_readings_are_no_source(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """A reading of Plus is not offered as a plant's sensor; one stored by an old version is named in the form."""
    await setup(hass, entry)
    subentry_id = entry.runtime_data.plants[INSIDE].subentry_id
    own = "sensor.schlafzimmer_bogenhanf_bodenfeuchtigkeit"
    subentry = entry.subentries[subentry_id]
    hass.config_entries.async_update_subentry(entry, subentry, data={**subentry.data, "moisture_sensor": own})
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PLANT), context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id}
    )
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Bogenhanf"})
    excluded = result["data_schema"].schema["temperature_sensor"].config["exclude_entities"]
    assert "sensor.schlafzimmer_bogenhanf_temperatur" in excluded
    assert own not in excluded
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"moisture_sensor": own, "temperature_sensor": "sensor.bogenhanf_temperatur"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "sensors"
    assert result["errors"] == {"moisture_sensor": "own_sensor"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"moisture_sensor": "sensor.bogenhanf_bodenfeuchtigkeit"}
    )
    assert result["step_id"] == "problems"


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_sensor_device_fills_in_the_sensors(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """One device instead of a pick per reading; ambiguous readings stay empty, nothing of the device is stored."""
    owner = MockConfigEntry(domain="ble")
    owner.add_to_hass(hass)

    def device(name: str, *classes: str) -> str:
        found = dr.async_get(hass).async_get_or_create(
            config_entry_id=owner.entry_id, identifiers={("ble", name)}, name=name
        )
        for i, device_class in enumerate(classes):
            er.async_get(hass).async_get_or_create(
                "sensor", "ble", f"{name}{i}", suggested_object_id=f"{name}_{i}_{device_class}", config_entry=owner,
                device_id=found.id, original_device_class=device_class,
            )  # fmt: skip
        return found.id

    flower = device("Flower", "moisture", "temperature", "illuminance", "conductivity", "battery")
    twice = device("Extra", "moisture", "temperature", "temperature")
    device("Gateway", "moisture", "moisture")
    device("Climate", "temperature", "humidity")
    await setup(hass, entry)

    async def sensors(chosen: str) -> dict[str, Any]:
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, SUBENTRY_PLANT), context={"source": SOURCE_USER}
        )
        options = result["data_schema"].schema["sensor_device"].config["options"]
        # Neither the plants of Plus nor devices without exactly one soil moisture sensor
        assert [o["label"] for o in options] == ["Extra", "Flower"]
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {"name": "Neu", "sensor_device": chosen}
        )
        assert result["step_id"] == "sensors"
        filled = {k: v for k, v in suggestions(result).items() if v}
        if chosen == flower:
            result = await hass.config_entries.subentries.async_configure(result["flow_id"], filled)
            result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})
            assert result["type"] is FlowResultType.CREATE_ENTRY
            assert "sensor_device" not in result["data"]
            assert result["data"]["illuminance_sensor"] == "sensor.flower_2_illuminance"
        return filled

    assert await sensors(twice) == {"moisture_sensor": "sensor.extra_0_moisture"}
    assert await sensors(flower) == {
        "moisture_sensor": "sensor.flower_0_moisture",
        "temperature_sensor": "sensor.flower_1_temperature",
        "illuminance_sensor": "sensor.flower_2_illuminance",
        "conductivity_sensor": "sensor.flower_3_conductivity",
    }


@pytest.mark.usefixtures("forecast")
async def test_own_entities_are_no_weather_or_rain(hass: HomeAssistant) -> None:
    """An entity of Plus itself cannot be the weather or the rain sensor, at setup and in the options."""
    registry = er.async_get(hass)
    own_rain = registry.async_get_or_create("sensor", DOMAIN, "fake-rain").entity_id
    own_weather = registry.async_get_or_create("weather", DOMAIN, "fake-weather").entity_id
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_WEATHER: own_weather, CONF_RAIN_SENSOR: own_rain}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_WEATHER: "own_entity", CONF_RAIN_SENSOR: "own_entity"}
    # What was entered stays in the form
    assert suggestions(result)[CONF_RAIN_SENSOR] == own_rain
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_WEATHER: "weather.haus"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = hass.config_entries.async_entries(DOMAIN)[0]

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_RAIN_SENSOR: own_rain})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_RAIN_SENSOR: "own_entity"}
    assert suggestions(result)[CONF_RAIN_SENSOR] == own_rain
    result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_RAIN_SENSOR: RAIN})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_RAIN_SENSOR] == RAIN


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_shared_moisture_sensor_notice(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Two plants on one soil moisture sensor: a notice under Repairs (not blocked), gone once they differ."""
    await setup(hass, entry)
    issues = ir.async_get(hass)
    assert issues.async_get_issue(DOMAIN, "shared_moisture") is None
    subentry = entry.subentries[entry.runtime_data.plants[OUTSIDE].subentry_id]
    original = dict(subentry.data)
    hass.config_entries.async_update_subentry(
        entry, subentry, data={**original, "moisture_sensor": "sensor.bogenhanf_bodenfeuchtigkeit"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    issue = issues.async_get_issue(DOMAIN, "shared_moisture")
    assert issue is not None
    assert issue.translation_placeholders == {"plants": "- sensor.bogenhanf_bodenfeuchtigkeit: Bogenhanf, Olivenbaum"}
    # Both plants still use it
    plants = entry.runtime_data.plants
    assert plants[INSIDE].moisture == plants[OUTSIDE].moisture == "sensor.bogenhanf_bodenfeuchtigkeit"

    hass.config_entries.async_update_subentry(entry, entry.subentries[subentry.subentry_id], data=original)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issues.async_get_issue(DOMAIN, "shared_moisture") is None


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_plant_picture_must_be_url_or_path(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """A bare file name gives a broken picture; the form asks for a URL or a path from the root."""
    await setup(hass, entry)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PLANT), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Feige", "image": "feige.jpg"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"image": "image_invalid"}
    # What was entered stays in the form
    assert suggestions(result)["name"] == "Feige"
    for picture in ("/local/images/feige.jpg", " https://example.com/feige.jpg ", "http://example.com/feige.jpg"):
        flow = await hass.config_entries.subentries.async_init(
            (entry.entry_id, SUBENTRY_PLANT), context={"source": SOURCE_USER}
        )
        flow = await hass.config_entries.subentries.async_configure(
            flow["flow_id"], {"name": "Feige", "image": picture}
        )
        assert flow["step_id"] == "sensors", picture
        hass.config_entries.subentries.async_abort(flow["flow_id"])


@pytest.mark.usefixtures("house", "stats", "forecast")
async def test_diagnostics_hide_the_picture(
    hass: HomeAssistant, entry: MockConfigEntry, hass_client: ClientSessionGenerator
) -> None:
    """A picture URL can carry a host name or a token; diagnostics are attached to public issues."""
    await setup(hass, entry)
    subentry = entry.subentries[entry.runtime_data.plants[INSIDE].subentry_id]
    hass.config_entries.async_update_subentry(
        entry, subentry, data={**subentry.data, "image": "https://nas.example/photo.jpg?token=secret"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diag["plants"][INSIDE]["plant"]["image"] == "**REDACTED**"
    assert "secret" not in str(diag)


@pytest.mark.parametrize(("room", "outdoor"), [("Wintergarten", False), ("Garten", True), ("Winter Garden", False)])
async def test_winter_garden_is_a_room(hass: HomeAssistant, entry: MockConfigEntry, room: str, outdoor: bool) -> None:
    await setup(hass, entry)
    area = ar.async_get(hass).async_get_or_create(room)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PLANT), context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Zitrone", "area": area.id}
    )
    assert suggestions(result)["outdoor"] is outdoor
