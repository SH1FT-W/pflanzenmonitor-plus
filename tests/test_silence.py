"""Sensors silent for a day show up under Repairs: with plant, sensor and since when; no false alarm, no flood."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.pflanzenmonitor_plus.const import DOMAIN
from custom_components.pflanzenmonitor_plus.silence import ISSUE_MANY, ISSUE_PLANT, _load

from .conftest import INSIDE, OUTSIDE, add_plant, setup

pytestmark = pytest.mark.usefixtures("stats", "forecast")

MOISTURE = "sensor.bogenhanf_bodenfeuchtigkeit"
TEMPERATURE = "sensor.bogenhanf_temperatur"


async def later(hass: HomeAssistant, freezer: Any, **delta: float) -> None:
    freezer.tick(timedelta(**delta))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def issues(hass: HomeAssistant) -> dict[str, ir.IssueEntry]:
    return {i: e for (d, i), e in ir.async_get(hass).issues.items() if d == DOMAIN and e.active and "silent" in i}


def text(hass: HomeAssistant, issue_id: str, name: str) -> str:
    return (issues(hass)[issue_id].translation_placeholders or {})[name]


def register(hass: HomeAssistant, entity_id: str, **details: Any) -> None:
    """Entity registry entry for a sensor of the house (its ID must be free for that)."""
    state = hass.states.get(entity_id)
    assert state is not None
    hass.states.async_remove(entity_id)
    item = er.async_get(hass).async_get_or_create(
        "sensor", "mqtt", entity_id, suggested_object_id=entity_id.split(".")[1], **details
    )
    assert item.entity_id == entity_id
    hass.states.async_set(entity_id, state.state, state.attributes)


@pytest.fixture
def one_device(hass: HomeAssistant, house: None) -> None:
    """Soil moisture and temperature of the snake plant belong to one real device."""
    owner = MockConfigEntry(domain="mqtt")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=owner.entry_id, identifiers={("mqtt", "x")})
    for entity_id in (MOISTURE, TEMPERATURE):
        register(hass, entity_id, config_entry=owner, device_id=device.id)


@pytest.mark.usefixtures("house")
async def test_appears_after_a_day_and_goes_away(hass: HomeAssistant, entry: MockConfigEntry, freezer: Any) -> None:
    await setup(hass, entry)
    await later(hass, freezer, minutes=10)
    hass.states.async_set(MOISTURE, "unavailable")
    await later(hass, freezer, hours=23, minutes=30)
    assert not issues(hass)
    await later(hass, freezer, minutes=30)
    assert list(issues(hass)) == [f"{ISSUE_PLANT}{INSIDE}"]
    assert text(hass, f"{ISSUE_PLANT}{INSIDE}", "plant") == "Bogenhanf"
    assert text(hass, f"{ISSUE_PLANT}{INSIDE}", "sensors") == (
        f"- **Bodenfeuchte** (`{MOISTURE}`): seit 16.10.2026, 14:10 Uhr"
    )
    # Reports again: gone at once, not only with the next tick
    hass.states.async_set(MOISTURE, "42")
    await hass.async_block_till_done()
    assert not issues(hass)


@pytest.mark.usefixtures("one_device")
async def test_steady_value(hass: HomeAssistant, entry: MockConfigEntry, freezer: Any) -> None:
    """MQTT writes a state only when it changes: a steady value is fine while the device is alive."""
    hass.config.language = "en"
    await setup(hass, entry)
    for i in range(5):
        await later(hass, freezer, hours=10)
        hass.states.async_set(TEMPERATURE, str(20 + i))
    await later(hass, freezer, minutes=10)
    assert not issues(hass)
    # Nothing at all from the device: both are silent although they still show a value
    await later(hass, freezer, hours=24)
    assert text(hass, f"{ISSUE_PLANT}{INSIDE}", "sensors").splitlines() == [
        f"- **Soil moisture** (`{MOISTURE}`): since 2026-10-18 16:00",
        f"- **Temperature** (`{TEMPERATURE}`): since 2026-10-18 16:00",
    ]


async def _restart(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Home Assistant starts again: the notices are gone from view, Plus is set up before the start is finished."""
    hass.set_state(CoreState.not_running)
    for key, issue in list(ir.async_get(hass).issues.items()):
        if key[0] == DOMAIN:
            ir.async_get(hass).issues[key] = type(issue)(
                **{f: getattr(issue, f) for f in issue.__dataclass_fields__} | {"active": False}  # type: ignore[attr-defined]
            )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.usefixtures("house")
async def test_restart_after_a_long_break(hass: HomeAssistant, entry: MockConfigEntry, freezer: Any) -> None:
    """Switched off for two weeks, sensors not back yet: no alarm, the time off does not count."""
    await setup(hass, entry)
    await later(hass, freezer, minutes=10)
    assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.tick(timedelta(days=14))
    hass.states.async_set(MOISTURE, "unavailable")
    await _restart(hass, entry)
    await later(hass, freezer, hours=2)
    assert not issues(hass)
    await later(hass, freezer, hours=23)
    assert list(issues(hass)) == [f"{ISSUE_PLANT}{INSIDE}"]


@pytest.mark.usefixtures("one_device")
async def test_restart_with_a_dead_sensor(hass: HomeAssistant, entry: MockConfigEntry, freezer: Any) -> None:
    """The value restored at the start is no sign of life: the notice returns after an hour, with the true date."""
    await setup(hass, entry)
    await later(hass, freezer, hours=25)
    assert "seit 16.10.2026, 14:00" in text(hass, f"{ISSUE_PLANT}{INSIDE}", "sensors")
    assert await hass.config_entries.async_unload(entry.entry_id)
    for entity_id in (MOISTURE, TEMPERATURE):
        hass.states.async_remove(entity_id)
        hass.states.async_set(entity_id, "20")
    await _restart(hass, entry)
    await later(hass, freezer, minutes=50)
    assert not issues(hass)
    await later(hass, freezer, minutes=10)
    assert "seit 16.10.2026, 14:00" in text(hass, f"{ISSUE_PLANT}{INSIDE}", "sensors")


async def test_many_become_one(hass: HomeAssistant, entry: MockConfigEntry, freezer: Any) -> None:
    """A dead gateway silences every plant: one notice. An ignored plant neither counts nor loses its state."""
    names = ["Aloe", "Efeu", "Farn", "Kaktus", "Monstera"]
    for name in names:
        add_plant(hass, f"KEY{name}", name, name.lower(), "Küche")
    await setup(hass, entry)
    hass.states.async_set("sensor.aloe_temperatur", "unavailable")
    await later(hass, freezer, hours=25)
    aloe = f"{ISSUE_PLANT}KEYAloe"
    assert list(issues(hass)) == [aloe]
    ir.async_ignore_issue(hass, DOMAIN, aloe, True)

    for name in names[1:4]:
        for part in ("bodenfeuchtigkeit", "temperatur"):
            hass.states.async_set(f"sensor.{name.lower()}_{part}", "unavailable")
    await later(hass, freezer, hours=25)
    assert set(issues(hass)) == {f"{ISSUE_PLANT}KEY{name}" for name in names[:4]}

    hass.states.async_set("sensor.monstera_temperatur", "unavailable")
    await later(hass, freezer, hours=25)
    assert set(issues(hass)) == {aloe, ISSUE_MANY}
    assert text(hass, ISSUE_MANY, "count") == "4"
    lines = text(hass, ISSUE_MANY, "plants").splitlines()
    assert [line.split("**")[1] for line in lines] == names[1:]
    assert "Bodenfeuchte, Temperatur (seit " in lines[0]

    for name in names[1:]:
        for part in ("bodenfeuchtigkeit", "temperatur"):
            hass.states.async_set(f"sensor.{name.lower()}_{part}", "20")
    await hass.async_block_till_done()
    assert list(issues(hass)) == [aloe]
    assert issues(hass)[aloe].dismissed_version


@pytest.mark.usefixtures("house")
async def test_sensor_or_plant_removed(hass: HomeAssistant, entry: MockConfigEntry, freezer: Any) -> None:
    """Sensor cleared in the dialog, plant deleted: the notice goes with the reload. A renamed sensor stays silent."""
    register(hass, MOISTURE)
    await setup(hass, entry)
    for sensor in (MOISTURE, "sensor.olivenbaum_temperatur"):
        hass.states.async_set(sensor, "unavailable")
    await later(hass, freezer, hours=25)
    assert set(issues(hass)) == {f"{ISSUE_PLANT}{INSIDE}", f"{ISSUE_PLANT}{OUTSIDE}"}

    er.async_get(hass).async_update_entity(MOISTURE, new_entity_id="sensor.neu")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "(`sensor.neu`): seit 16.10.2026, 14:00 Uhr" in text(hass, f"{ISSUE_PLANT}{INSIDE}", "sensors")

    inside, outside = entry.subentries.values()
    hass.config_entries.async_update_subentry(entry, inside, data={**inside.data, "moisture_sensor": None})
    hass.config_entries.async_remove_subentry(entry, outside.subentry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not issues(hass)


def test_load_ignores_broken_data() -> None:
    now = dt_util.utcnow()
    good = now.isoformat()
    assert _load(None, {"a"}, now) == {}
    assert _load({"seen": []}, {"a"}, now) == {}
    assert _load({"seen": {"a": [good, 0]}, "saved": "x"}, {"a"}, now) == {}
    seen = {"a": [good, 5], "b": [good, 0], "c": "x", "d": ["x", 0], "e": [good, None]}
    assert set(_load({"seen": seen, "saved": good}, {"a", "c", "d", "e"}, now)) == {"a"}
