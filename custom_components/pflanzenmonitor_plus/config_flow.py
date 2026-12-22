"""Einrichtung: ein Eintrag (KI, Wetter, Regensensor – alles optional), darunter je Pflanze ein Unterpunkt."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.components.weather import WeatherEntityFeature
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import ATTR_SUPPORTED_FEATURES
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.selector import (
    AreaSelector,
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    EntityWithDeviceFilterSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
import voluptuous as vol

from . import care, health
from .const import (
    CONF_AI_TASK,
    CONF_AREA,
    CONF_CARE,
    CONF_GRACE,
    CONF_IMAGE,
    CONF_NAME,
    CONF_OUTDOOR,
    CONF_PROBLEMS,
    CONF_RAIN_SENSOR,
    CONF_SPECIES,
    CONF_TODO,
    CONF_WEATHER,
    DOMAIN,
    INDOOR_WORDS,
    OUTDOOR_WORDS,
    SUBENTRY_PLANT,
)
from .plants import sensor_key
from .util import own_entity

# Geräteklasse je Sensor (Auswahl nur passender Sensoren); Licht auch ohne Klasse (PPFD-Sensoren haben keine)
DEVICE_CLASSES: dict[str, list[str] | None] = {
    "moisture": [SensorDeviceClass.MOISTURE],
    "temperature": [SensorDeviceClass.TEMPERATURE],
    "soil_temperature": [SensorDeviceClass.TEMPERATURE],
    "humidity": [SensorDeviceClass.HUMIDITY],
    "illuminance": None,
    "conductivity": [SensorDeviceClass.CONDUCTIVITY],
    "co2": [SensorDeviceClass.CO2],
}


HOURLY_WEATHER = EntityWithDeviceFilterSelectorConfig(
    domain="weather", supported_features=["weather.WeatherEntityFeature.FORECAST_HOURLY"]
)
# Only in the dialog, not stored: the device whose sensors fill in the next step
CONF_SENSOR_DEVICE = "sensor_device"


def _own_sensors(hass: HomeAssistant, shown: dict[str, Any]) -> list[str]:
    """Sensors of Plus itself: not offered as a source.

    One that is already chosen (stored by an old version) stays valid for the selector, so that the form can say what
    is wrong instead of failing with a bare validation error.
    """
    chosen = {value for value in shown.values() if isinstance(value, str)}
    return sorted(
        e.entity_id
        for e in er.async_get(hass).entities.values()
        if e.platform == DOMAIN and e.domain == "sensor" and e.entity_id not in chosen
    )


def _device_class(item: er.RegistryEntry) -> str | None:
    return item.device_class or item.original_device_class


def _sensor_devices(hass: HomeAssistant) -> list[SelectOptionDict]:
    """Devices with exactly one soil moisture sensor (a gateway with one per plant names no single plant)."""
    count: dict[str, int] = {}
    for item in er.async_get(hass).entities.values():
        if (
            item.device_id
            and item.domain == "sensor"
            and item.platform != DOMAIN
            and not item.disabled_by
            and _device_class(item) == SensorDeviceClass.MOISTURE
        ):
            count[item.device_id] = count.get(item.device_id, 0) + 1
    devices = dr.async_get(hass)
    options = [
        SelectOptionDict(value=device.id, label=device.name_by_user or device.name or device.id)
        for device_id, sensors in count.items()
        if sensors == 1 and (device := devices.async_get(device_id))
    ]
    return sorted(options, key=lambda option: option["label"].lower())


def _device_sensors(hass: HomeAssistant, device_id: str) -> dict[str, str]:
    """The device's sensor per reading; a reading the device has more than once is left to the user."""
    items = [
        e for e in er.async_entries_for_device(er.async_get(hass), device_id) if e.domain == "sensor" and not e.hidden
    ]
    found: dict[str, str] = {}
    for m, classes in DEVICE_CLASSES.items():
        if m == "soil_temperature":
            # Same device class as the air temperature, a plant sensor with one of them measures the air
            continue
        wanted = classes or [SensorDeviceClass.ILLUMINANCE]
        if len(ids := [e.entity_id for e in items if _device_class(e) in wanted]) == 1:
            found[sensor_key(m)] = ids[0]
    return found


def _own_sources(hass: HomeAssistant, user_input: dict[str, Any]) -> dict[str, str]:
    """Errors for weather and rain sensor that are entities of Plus itself (no source, it would feed on itself)."""
    return {
        key: "own_entity"
        for key in (CONF_WEATHER, CONF_RAIN_SENSOR)
        if (chosen := user_input.get(key)) and own_entity(hass, chosen)
    }


def _schema(current: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(CONF_AI_TASK, description={"suggested_value": current.get(CONF_AI_TASK)}): EntitySelector(
                EntitySelectorConfig(domain="ai_task")
            ),
            vol.Optional(CONF_WEATHER, description={"suggested_value": current.get(CONF_WEATHER)}): EntitySelector(
                # Only weather with an hourly forecast; the others never gave rain or frost
                EntitySelectorConfig(filter=HOURLY_WEATHER)
            ),
            vol.Optional(CONF_RAIN_SENSOR, description={"suggested_value": current.get(CONF_RAIN_SENSOR)}): (
                EntitySelector(
                    # Nur Regenintensität (mm/h): Mengen-Sensoren zählen hoch bzw. bleiben bis Mitternacht > 0
                    EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.PRECIPITATION_INTENSITY)
                )
            ),
            vol.Optional(CONF_TODO, description={"suggested_value": current.get(CONF_TODO)}): EntitySelector(
                EntitySelectorConfig(domain="todo")
            ),
            vol.Optional(CONF_CARE, default=bool(current.get(CONF_CARE))): BooleanSelector(),
        }
    )


class PlusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ein Eintrag; Pflanzen kommen als Unterpunkte dazu („Pflanze hinzufügen“)."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if not (errors := _own_sources(self.hass, user_input)):
                return self.async_create_entry(title="Pflanzenmonitor Plus", data={}, options=user_input)
            # After an error the form shows what was entered
            return self.async_show_form(step_id="user", data_schema=_schema(user_input), errors=errors)
        weathers = sorted(
            state.entity_id
            for state in self.hass.states.async_all("weather")
            if state.attributes.get(ATTR_SUPPORTED_FEATURES, 0) & WeatherEntityFeature.FORECAST_HOURLY
        )
        tasks = sorted(self.hass.states.async_entity_ids("ai_task"))
        suggestion = {CONF_AI_TASK: tasks[0] if tasks else None, CONF_WEATHER: weathers[0] if weathers else None}
        return self.async_show_form(step_id="user", data_schema=_schema(suggestion))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> PlusOptionsFlow:
        return PlusOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_PLANT: PlantFlow}


class PlusOptionsFlow(OptionsFlow):
    """Dieselben Felder wie beim Einrichten (Plus lädt danach neu)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = _own_sources(self.hass, user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            return self.async_create_entry(data=user_input)
        shown = user_input if user_input is not None else dict(self.config_entry.options)
        return self.async_show_form(step_id="init", data_schema=_schema(shown), errors=errors)


def _picture_ok(value: Any) -> bool:
    """Empty, a path from the root (/local/...) or a web URL; a bare file name would load relative to the page."""
    text = str(value or "").strip()
    return not text or text.startswith(("/", "http://", "https://"))


def _outdoor(hass: HomeAssistant, area_id: str | None) -> bool:
    """Räume wie Terrasse, Balkon, Garten gelten als draußen."""
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    if area is None:
        return False
    name = area.name.lower()
    # A winter garden is a room, although its name contains "garden"
    return not any(word in name for word in INDOOR_WORDS) and any(word in name for word in OUTDOOR_WORDS)


class PlantFlow(ConfigSubentryFlow):
    """Pflanze anlegen oder ändern: Name und Art, Sensoren, was als Problem zählt."""

    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._step_plant(user_input, area=True)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if not self.data:
            self.data = dict(self._get_reconfigure_subentry().data)
        return await self._step_plant(user_input, area=False)

    async def _step_plant(self, user_input: dict[str, Any] | None, *, area: bool) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not str(user_input[CONF_NAME]).strip():
                # Only spaces would give a plant (device, entities) without a name
                errors[CONF_NAME] = "name_empty"
            if not _picture_ok(user_input.get(CONF_IMAGE)):
                errors[CONF_IMAGE] = "image_invalid"
            if not errors:
                self.data |= {CONF_SPECIES: "", CONF_IMAGE: ""} | user_input
                if device := self.data.pop(CONF_SENSOR_DEVICE, None):
                    self.data |= _device_sensors(self.hass, device)
                self.data[CONF_NAME] = str(user_input[CONF_NAME]).strip()
                return await self.async_step_sensors()
        shown = user_input if user_input is not None else self.data
        fields: dict[Any, Any] = {
            vol.Required(CONF_NAME, description={"suggested_value": shown.get(CONF_NAME)}): TextSelector(),
            vol.Optional(CONF_SPECIES, description={"suggested_value": shown.get(CONF_SPECIES)}): TextSelector(),
        }
        if area and (devices := _sensor_devices(self.hass)):
            fields[vol.Optional(CONF_SENSOR_DEVICE, description={"suggested_value": shown.get(CONF_SENSOR_DEVICE)})] = (
                SelectSelector(SelectSelectorConfig(options=devices, mode=SelectSelectorMode.DROPDOWN))
            )
        if area:
            fields[vol.Optional(CONF_AREA, description={"suggested_value": shown.get(CONF_AREA)})] = AreaSelector()
        fields[vol.Optional(CONF_IMAGE, description={"suggested_value": shown.get(CONF_IMAGE)})] = TextSelector()
        return self.async_show_form(
            step_id="reconfigure" if not area else "user", data_schema=vol.Schema(fields), errors=errors
        )

    async def async_step_sensors(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            # A reading of Plus shows up next to the real sensor in the picker but is no source
            errors = {
                sensor_key(m): "own_sensor"
                for m in health.SOURCES
                if (chosen := user_input.get(sensor_key(m))) and own_entity(self.hass, chosen)
            }
            if not errors:
                self.data |= {sensor_key(m): user_input.get(sensor_key(m)) for m in health.SOURCES}
                self.data[CONF_OUTDOOR] = bool(user_input.get(CONF_OUTDOOR))
                return await self.async_step_problems()
        # After an error the form shows what was entered
        shown = user_input if user_input is not None else self.data
        fields: dict[Any, Any] = {}
        own = _own_sensors(self.hass, shown)
        for m in health.SOURCES:
            key = sensor_key(m)
            config = EntitySelectorConfig(domain="sensor", exclude_entities=own)
            if classes := DEVICE_CLASSES[m]:
                config["device_class"] = classes
            fields[vol.Optional(key, description={"suggested_value": shown.get(key)})] = EntitySelector(config)
        outdoor = shown.get(CONF_OUTDOOR, _outdoor(self.hass, self.data.get(CONF_AREA)))
        fields[vol.Optional(CONF_OUTDOOR, default=outdoor)] = BooleanSelector()
        return self.async_show_form(step_id="sensors", data_schema=vol.Schema(fields), errors=errors)

    async def async_step_problems(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            self.data[CONF_PROBLEMS] = list(user_input.get(CONF_PROBLEMS) or [])
            self.data[CONF_GRACE] = int(float(user_input.get(CONF_GRACE) or 0) * 60)
            # Care plan only with the care calendar on (a stored plan stays in the subentry)
            if self._get_entry().options.get(CONF_CARE):
                return await self.async_step_care()
            return self._finish()
        problems = self.data.get(CONF_PROBLEMS, list(health.DEFAULT_PROBLEMS))
        schema = vol.Schema(
            {
                vol.Optional(CONF_PROBLEMS, default=problems): SelectSelector(
                    SelectSelectorConfig(
                        options=list(health.MEASUREMENTS), multiple=True, translation_key="measurement"
                    )
                ),
                vol.Optional(CONF_GRACE, default=int(self.data.get(CONF_GRACE) or 0) // 60): NumberSelector(
                    NumberSelectorConfig(
                        min=0, max=1440, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="min"
                    )
                ),
            }
        )
        return self.async_show_form(step_id="problems", data_schema=schema)

    async def async_step_care(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Care plan: fertilizing season and interval, repotting (prefilled with the current or default plan)."""
        if user_input is not None:
            self.data |= care.plan(user_input, south=False).as_data()
            return self._finish()
        current = care.plan(self.data, south=self.hass.config.latitude < 0).as_data()
        months = SelectSelector(SelectSelectorConfig(options=[str(m) for m in range(1, 13)], translation_key="month"))

        def number(name: str, unit: str) -> NumberSelector:
            low, high = care.RANGE[name]
            return NumberSelector(
                NumberSelectorConfig(min=low, max=high, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement=unit)
            )

        schema = vol.Schema(
            {
                vol.Required("fertilize_interval", default=current["fertilize_interval"]): number(
                    "fertilize_interval", "d"
                ),
                vol.Required("fertilize_from", default=str(current["fertilize_from"])): months,
                vol.Required("fertilize_to", default=str(current["fertilize_to"])): months,
                vol.Required("repot_years", default=current["repot_years"]): number("repot_years", "a"),
            }
        )
        return self.async_show_form(step_id="care", data_schema=schema)

    def _finish(self) -> SubentryFlowResult:
        name = self.data[CONF_NAME]
        # Raum als Name: HA legt das Gerät damit gleich im Raum an (danach gilt der Raum des Geräts)
        if self.source != SOURCE_RECONFIGURE and (area_id := self.data.pop(CONF_AREA, None)):
            area = ar.async_get(self.hass).async_get_area(area_id)
            self.data[CONF_AREA] = area.name if area else None
        if self.source == SOURCE_RECONFIGURE:
            subentry = self._get_reconfigure_subentry()
            return self.async_update_and_abort(self._get_entry(), subentry, title=name, data=self.data)
        return self.async_create_entry(title=name, data=self.data)
