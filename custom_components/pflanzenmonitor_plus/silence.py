"""Notice under Repairs for sensors that have been silent for a day (empty battery, out of range, removed).

Silent means: no value (missing, unknown, unavailable), or a value nobody confirms anymore. Many integrations (MQTT,
templates) only write a state when it changes, so dry soil at a steady 12 % says nothing about the sensor. A value
therefore only counts as silent when nothing at all has come from its device; a sensor without a device is given the
benefit of the doubt.

Only time in which Plus was running counts, and nothing is shown right after a start of Home Assistant: after two
weeks switched off no sensor has been "silent for two weeks".
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from homeassistant.core import CALLBACK_TYPE, CoreState, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import DOMAIN, UPDATE_INTERVAL
from .plants import Plant
from .util import number_state

SILENT_AFTER: Final = timedelta(hours=24)
# Integrations write restored or retained values while Home Assistant starts; that is no sign of life
SETTLE: Final = timedelta(minutes=10)
# Sensors get this long after a start of Home Assistant to report before anything is shown
START_HOLD: Final = timedelta(hours=1)
# Up to this many plants get a notice each (can be ignored one by one), more share one (a gateway is down)
MAX_SINGLE: Final = 3

ISSUE_PLANT: Final = "silent_sensor_"
ISSUE_MANY: Final = "silent_sensors"


@dataclass(slots=True)
class Seen:
    """Last sign of life of a sensor, and how long Plus was not running since then."""

    at: datetime
    away: timedelta = timedelta()


class Silence:
    """Watches the real sensors of all plants. Stored with the live data (additional key, older versions ignore it)."""

    def __init__(
        self, hass: HomeAssistant, plants: Mapping[str, Plant], saved: Any, words: Callable[[], dict[str, str]]
    ) -> None:
        self.hass = hass
        self.plants = plants
        self._words = words
        self._sensors = {s for plant in plants.values() for s in plant.sensors.values()}
        self._seen = _load(saved, self._sensors, dt_util.utcnow())
        # While Home Assistant starts: unknown until it has started; after a mere reload there is nothing to wait for
        self._starting = hass.state is not CoreState.running
        self._settled: datetime | None = None
        self._silent: set[str] = set()

    @callback
    def async_start(self) -> list[CALLBACK_TYPE]:
        @callback
        def started(_hass: HomeAssistant) -> None:
            if self._starting:
                self._starting = False
                self._settled = dt_util.utcnow() + SETTLE
            self.async_check()

        @callback
        def tick(_now: datetime) -> None:
            self.async_check()

        @callback
        def changed(event: Event[EventStateChangedData]) -> None:
            # Back again: do not leave the notice standing until the next tick
            if event.data["entity_id"] in self._silent and number_state(self.hass, event.data["entity_id"]) is not None:
                self.async_check()

        unsubs = [async_at_started(self.hass, started), async_track_time_interval(self.hass, tick, UPDATE_INTERVAL)]
        if self._sensors:
            unsubs.append(async_track_state_change_event(self.hass, self._sensors, changed))
        return unsubs

    def _sign(self, sensor: str, now: datetime) -> datetime | None:
        """Last sign of life visible in the states right now; None while the sensor has no value."""
        if number_state(self.hass, sensor) is None:
            return None
        registry = er.async_get(self.hass)
        item = registry.async_get(sensor)
        if item is None or item.device_id is None:
            return now
        signs = [
            state.last_reported
            for other in er.async_entries_for_device(registry, item.device_id)
            if other.config_entry_id == item.config_entry_id
            and other.domain in ("sensor", "binary_sensor")
            and (state := self.hass.states.get(other.entity_id)) is not None
            and state.state not in ("unknown", "unavailable")
        ]
        return min(now, max(signs, default=now))

    @callback
    def async_check(self) -> None:
        """Update the last signs of life and bring the notices in line."""
        if self._starting:
            return
        now = dt_util.utcnow()
        for sensor in self._sensors:
            sign = self._sign(sensor, now)
            seen = self._seen.get(sensor)
            if seen is None:
                state = self.hass.states.get(sensor)
                self._seen[sensor] = Seen(sign or (state.last_changed if state else now))
            elif sign is not None and sign > seen.at and (self._settled is None or sign >= self._settled):
                self._seen[sensor] = Seen(sign)
        self._silent = {s for s, seen in self._seen.items() if now - seen.at - seen.away >= SILENT_AFTER}
        if self._settled is None or now >= self._settled - SETTLE + START_HOLD:
            self._sync_issues()

    def _sync_issues(self) -> None:
        issues = ir.async_get(self.hass)
        silent = {
            key: found
            for key, plant in self.plants.items()
            if (found := {m: self._seen[s].at for m, s in plant.sensors.items() if s in self._silent})
        }
        # A plant whose notice was ignored (sensor put away for the winter) keeps it and does not count for the rest
        ignored = {
            key
            for key in silent
            if (issue := issues.async_get_issue(DOMAIN, f"{ISSUE_PLANT}{key}")) and issue.dismissed_version
        }
        many = len(silent) - len(ignored) > MAX_SINGLE
        wanted = {f"{ISSUE_PLANT}{key}" for key in silent if key in ignored or not many}
        if many:
            wanted.add(ISSUE_MANY)
            lines = [
                f"- **{self.plants[key].name}**: {self._names(found)} ({self._since(min(found.values()))})"
                for key, found in sorted(silent.items(), key=lambda item: self.plants[item[0]].name.lower())
                if key not in ignored
            ]
            self._create(ISSUE_MANY, ISSUE_MANY, {"count": str(len(lines)), "plants": "\n".join(lines)})
        for key, found in silent.items():
            if f"{ISSUE_PLANT}{key}" not in wanted:
                continue
            plant = self.plants[key]
            lines = [f"- **{self._words()[m]}** (`{plant.sensors[m]}`): {self._since(at)}" for m, at in found.items()]
            self._create(f"{ISSUE_PLANT}{key}", "silent_sensor", {"plant": plant.name, "sensors": "\n".join(lines)})
        for domain, issue_id in list(issues.issues):
            if domain == DOMAIN and issue_id.startswith("silent_sensor") and issue_id not in wanted:
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    def _create(self, issue_id: str, key: str, placeholders: dict[str, str]) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=key,
            translation_placeholders=placeholders,
        )

    def _names(self, found: Mapping[str, datetime]) -> str:
        return ", ".join(self._words()[m] for m in found)

    def _since(self, at: datetime) -> str:
        local = dt_util.as_local(at)
        if self.hass.config.language == "de":
            return f"seit {local:%d.%m.%Y, %H:%M} Uhr"
        return f"since {local:%Y-%m-%d %H:%M}"

    def rename(self, old: str, new: str) -> None:
        """A sensor got another entity ID: it is still the same sensor."""
        if seen := self._seen.pop(old, None):
            self._seen[new] = seen

    def dump(self) -> dict[str, Any]:
        return {
            "saved": dt_util.utcnow().isoformat(),
            "seen": {s: [seen.at.isoformat(), seen.away.total_seconds()] for s, seen in self._seen.items()},
        }


def _load(saved: Any, sensors: set[str], now: datetime) -> dict[str, Seen]:
    """Stored signs of life; the time since they were saved does not count (Plus was not running)."""
    if not isinstance(saved, dict) or not isinstance(stored := saved.get("seen"), dict):
        return {}
    until = dt_util.parse_datetime(str(saved.get("saved")))
    if until is None:
        return {}
    away = max(now - until, timedelta())
    result: dict[str, Seen] = {}
    for sensor, item in stored.items():
        if sensor not in sensors or not isinstance(item, list) or len(item) != 2:
            continue
        at = dt_util.parse_datetime(str(item[0]))
        if at is not None and isinstance(item[1], int | float):
            result[sensor] = Seen(min(at, now), timedelta(seconds=item[1]) + away)
    return result
