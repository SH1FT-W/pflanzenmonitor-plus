"""Pflanzen aus den Unterpunkten des Eintrags und wo ihre Entitäten stehen."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir

from . import care, health
from .const import (
    AI_KEYS,
    CARE_KEYS,
    CONF_AREA,
    CONF_GRACE,
    CONF_IMAGE,
    CONF_KEY,
    CONF_NAME,
    CONF_OUTDOOR,
    CONF_PROBLEMS,
    CONF_SPECIES,
    DOMAIN,
    OUTDOOR_KEYS,
    SENSOR_KEYS,
    SUBENTRY_PLANT,
)

# Notice under Repairs: plants share one soil moisture sensor
ISSUE_SHARED_MOISTURE: Final = "shared_moisture"


def sensor_key(measurement: str) -> str:
    """Feld des Sensors im Unterpunkt."""
    return f"{measurement}_sensor"


@dataclass(frozen=True, slots=True)
class Plant:
    """Eine Pflanze mit ihren Sensoren (echte Sensoren, nicht die Spiegel von Plus)."""

    key: str
    subentry_id: str
    name: str
    species: str | None = None
    image: str | None = None
    # Raum beim Anlegen (Name); danach gilt der Raum des Geräts
    area: str | None = None
    outdoor: bool = False
    sensors: dict[str, str] = field(default_factory=dict)
    # Messgrößen, die als Problem zählen
    problems: frozenset[str] = frozenset(health.DEFAULT_PROBLEMS)
    # Wartezeit nach dem Gießen in Sekunden (so lange zählt „zu nass“ nicht)
    grace: int = 0
    # Care plan as set in the plant dialog or by an accepted AI suggestion (missing = default plan)
    care: dict[str, Any] = field(default_factory=dict)

    @property
    def moisture(self) -> str | None:
        return self.sensors.get("moisture")

    def has(self, measurement: str) -> bool:
        return health.measured(measurement, self.sensors)


def from_subentry(subentry: ConfigSubentry) -> Plant:
    """Pflanze aus einem Unterpunkt.

    Schlüssel ist die Unterpunkt-ID, nach einem Umzug mit einer früheren Version die Eintrags-ID aus dem Plant Monitor.
    """
    data: Mapping[str, Any] = subentry.data
    sensors = {m: str(data[sensor_key(m)]) for m in health.SOURCES if data.get(sensor_key(m))}
    problems = data.get(CONF_PROBLEMS)
    return Plant(
        key=str(data.get(CONF_KEY) or subentry.subentry_id),
        subentry_id=subentry.subentry_id,
        name=str(data.get(CONF_NAME) or subentry.title),
        species=str(data.get(CONF_SPECIES) or "").strip() or None,
        image=str(data.get(CONF_IMAGE) or "").strip() or None,
        area=str(data.get(CONF_AREA) or "") or None,
        outdoor=bool(data.get(CONF_OUTDOOR)),
        sensors=sensors,
        problems=frozenset(problems) if isinstance(problems, list) else frozenset(health.DEFAULT_PROBLEMS),
        grace=int(data.get(CONF_GRACE) or 0),
        care={name: data[name] for name in care.FIELDS if data.get(name) is not None},
    )


def find_plants(entry: ConfigEntry) -> dict[str, Plant]:
    """Alle Pflanzen des Eintrags, nach Schlüssel."""
    plants = [from_subentry(s) for s in entry.subentries.values() if s.subentry_type == SUBENTRY_PLANT]
    return {p.key: p for p in plants}


def shared_moisture(plants: Mapping[str, Plant]) -> dict[str, list[str]]:
    """Soil moisture sensors used by more than one plant: sensor → plant names (sorted)."""
    users: dict[str, list[str]] = {}
    for plant in plants.values():
        if plant.moisture:
            users.setdefault(plant.moisture, []).append(plant.name)
    return {sensor: sorted(names) for sensor, names in sorted(users.items()) if len(names) > 1}


def sync_shared_moisture(hass: HomeAssistant, plants: Mapping[str, Plant]) -> None:
    """Notice under Repairs while plants share one soil moisture sensor.

    Only a notice, nothing is blocked: two plants in one pot share a sensor on purpose. But both then learn the
    same watering and are watered together, so a wrong pick (copied plant) is worth pointing out.
    """
    if shared := shared_moisture(plants):
        lines = [f"- {sensor}: {', '.join(names)}" for sensor, names in shared.items()]
        ir.async_create_issue(
            hass,
            DOMAIN,
            ISSUE_SHARED_MOISTURE,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_SHARED_MOISTURE,
            translation_placeholders={"plants": "\n".join(lines)},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, ISSUE_SHARED_MOISTURE)


def status_id(key: str) -> str:
    """unique_id der Zustands-Entität (Ersatz für plant.* des Plant Monitor)."""
    return f"{key}-status"


def calendar_id(entry_id: str) -> str:
    """unique_id of the care calendar (one for all plants)."""
    return f"{entry_id}-care"


def unique_ids(plant: Plant, *, ai: bool, weather: bool, care: bool) -> dict[str, str]:
    """Alle Entitäten, die Plus für die Pflanze anlegt: unique_id → Domain."""
    key = plant.key
    ids = {status_id(key): "sensor"}
    ids |= {f"{key}-current-{m.replace('_', '-')}": "sensor" for m in plant.sensors}
    if plant.has("vpd"):
        ids[f"{key}-current-vpd"] = "sensor"
    if plant.has("dli"):
        ids |= dict.fromkeys((f"{key}-current-ppfd", f"{key}-ppfd-integral", f"{key}-dli", f"{key}-dli-24h"), "sensor")
    ids |= {f"{key}-{name.replace('_', '-')}": "number" for name in health.limit_fields(plant.sensors)}
    if care:
        ids |= {f"{key}_{k}": "button" for k in CARE_KEYS}
    if plant.moisture:
        ids |= {f"{key}_{k}": "sensor" for k in SENSOR_KEYS}
        if ai:
            ids |= {f"{key}_suggestion": "sensor"} | {f"{key}_{k}": "button" for k in AI_KEYS if k != "suggestion"}
    # Frost and rain matter for every plant outdoors, also without a soil moisture sensor
    if plant.outdoor and weather:
        ids |= {f"{key}_{k}": "binary_sensor" for k in OUTDOOR_KEYS}
    return ids


def entity_id(hass: HomeAssistant, domain: str, unique_id: str) -> str | None:
    """Entitäts-ID einer Entität von Plus."""
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, unique_id)


def device(hass: HomeAssistant, entry_id: str, plant: Plant) -> dr.DeviceEntry | None:
    """Gerät der Pflanze."""
    return dr.async_get(hass).async_get_device_by_identifier((DOMAIN, plant.key), entry_id)
