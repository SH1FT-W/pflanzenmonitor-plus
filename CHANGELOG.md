# Changelog

## Unreleased

## 26.12.5 – 22.12.2026

- **New: silent sensors show up under Repairs.** A sensor that has had no value for a day, or whose device has sent
  nothing at all for a day, is listed with its plant and since when. The notice goes away once the sensor reports
  again. More than three plants at once (a gateway is down) share one notice. Time in which Home Assistant was off does
  not count, and after a restart sensors get an hour to report. A notice can be ignored for one plant (sensor put away
  for the winter) without hiding the others.
- **New: "Sensor device" when adding a plant.** Choosing it fills in soil moisture, temperature, humidity, illuminance,
  conductivity and CO2 in the next step, instead of picking each one. A reading the device has twice stays empty.
- Plant dialog: the readings of Plus itself are no longer offered as sensors.
- Setup and options: only weather entities with an hourly forecast are offered and suggested. The others never gave
  "Rain expected" or "Frost risk". A weather entity chosen before stays.
- README and notices name the gear next to a plant for changing it, as Home Assistant shows it.

## 26.12.4 – 22.12.2026

- **Fixed: frost risk and rain expected with °F or inches.** The forecast comes in the units of the weather entity;
  Plus compared 30 °F with a limit in °C and inches with 1 mm, so frost was never reported and rain hardly ever.
  Both are now converted; the attributes are in °C and mm.
- **Fixed: "Water in" stood still when the moisture sensor went silent.** With an empty battery the days started anew
  from the last value on every run, so the plant never became due. Now they count down from the last reading; after
  7 days without one the value is unknown.
- **Fixed: a short sensor gap ended a problem and reported it again.** A sensor that drops out (Bluetooth) now keeps
  its status for 10 minutes, so "problem detected" does not fire again after every gap. A gap right after watering no
  longer cuts the wait short either. The reading itself still shows unknown at once.
- **Fixed: "Rain expected" said "no" without a forecast.** It is now unknown while the weather entity gives none, like
  "Frost risk".
- **Frost risk and rain expected for every plant outdoors,** also without a soil moisture sensor (a weather entity is
  enough; without a temperature sensor the limit is 0 °C). Such plants get these two entities with the update.
- Plant dialog: a room called "Wintergarten" or "winter garden" is no longer preselected as outdoors.
- Action `replace_sensor` is for administrators only, like the plant dialog. Automations are not affected.
- Care plan texts: a season of twelve months reads "all year" instead of "pause in winter", one year "every year".

## 26.12.3 – 20.12.2026

- Plant dialog: the picture must be a web address (https://...) or a path starting with `/` (for example
  `/local/images/plants/yucca.jpg` for a file in `config/www`). A bare file name like `yucca.jpg` was accepted
  before and showed no picture; the form now says so at the field and keeps what was entered. A stored bare name
  is asked for again the next time the plant is edited.
- Diagnostics no longer contain the plant's picture address (it can carry a host name or a token).
- Action `replace_sensor`: an entity that is not a sensor (for example a light) is now reported as "not a sensor
  or does not exist" instead of "does not exist".
- README: the development checks name the Ruff version the CI uses.

## 26.12.2 – 20.12.2026

- Options and setup: an entity of Pflanzenmonitor Plus itself can no longer be chosen as the weather or the rain
  sensor (same check as for a plant's sensors); the form says so at the field and keeps what was entered.
- Plants that share one soil moisture sensor get a notice under Repairs listing them. Nothing is blocked (two plants
  in one pot share a sensor on purpose); the notice goes away once each sensor belongs to one plant. The sensor step
  of the plant dialog mentions it.

## 26.12.1 – 20.12.2026

- Plant dialog: a name of only spaces is no longer accepted (it made a plant without a name); the form asks for
  a name.
- Plant dialog and action `replace_sensor`: a reading of Pflanzenmonitor Plus itself (it shows up in the sensor
  picker next to the real sensor, e.g. "Yucca Soil moisture") can no longer be chosen as a plant's sensor; it would
  only mirror itself. The dialog now says so at the field and keeps what was entered.
- Tests: files Home Assistant writes into the test configuration are no longer part of the repository.
- Checked with Home Assistant 2026.12: Plus runs unchanged. The tests now open repair dialogs the way Home Assistant
  expects since 2026.12 (the old way stops working in 2027.12).

## 26.11.5 – 20.11.2026

- A weather integration that never answers the hourly forecast no longer stalls Plus: after 30 seconds the run
  goes on without forecast (rain expected and frost risk stay unknown), so learning, "Water in", watering tasks and
  AI suggestions keep updating.

## 26.11.4 – 05.11.2026

- README and project page: new layout, shorter and easier to scan, with one table at the core.

## 26.11.3 – 04.11.2026

- **Breaking: no more automatic move from Plant Monitor.** Pflanzenmonitor Plus no longer reads, changes or removes
  anything of Plant Monitor (HACS review hacs/default). The repair "Move plants over from Plant Monitor" is gone;
  while Plant Monitor is still set up, a notice under Repairs links to the new guide
  ([Moving from Plant Monitor](README.md#moving-from-plant-monitor)): note the plant's settings, delete it in Plant
  Monitor first (frees its entity IDs), add it in Plus with the same name, the real sensors and no room, replace
  `plant.<name>` with `sensor.<name>` (and readings whose IDs differ). Plants moved with an earlier version stay as they are, and the notice
  about automations that still use old `plant.*` IDs stays too. Plus also no longer follows renames of `plant.*`
  entities.
- README, project page and title picture: moving over is described as a few steps per plant.
- NOTICE and the bug form follow: Plus is an alternative to Plant Monitor, not a takeover.
- Tests: notice while Plant Monitor is set up (its entry, device and entity stay untouched), no code reads Plant
  Monitor's data, the old `outdoor` list no longer follows renames, old IDs after an earlier move.

## 26.11.2 – 02.11.2026

- **Care calendar is now an option, off by default.** Turn it on under *Configure → Care calendar*. Off means no
  calendar "Plant care", no buttons "Fertilized"/"Repotted", no AI care plan requests and no care plan repairs; the
  action `care_done` reports that the care calendar is off, and the plant dialog skips the step "Care". **If you
  installed 26.11.1, the calendar and the buttons disappear after this update** (their entities are removed from the
  entity registry); turn the option on to get them back (with the same entity IDs; custom names or icons set on these entities are
  not kept). The stored care dates and AI suggestions (`<entry>.care`)
  and the care plan of each plant stay, so turning it on again loses nothing.

## 26.11.1 – 02.11.2026

- **Watering tasks (optional, off by default):** choose a to-do list in the options. When a plant is due ("Water in"
  reaches today), Plus adds a task like "Water Yucca" (with the due date if the list supports it),
  at most one open task per plant, also across restarts. Plus completes it once the soil moisture rises again
  (confirmed by the hourly statistics, so one outlier reading does not count); if you
  check it off or delete it, no new task comes until the plant has been watered and is due again. Stored in a new
  store `<entry>.tasks`.
- **Care calendar "Plant care":** fertilizing (every N days within the season, winter pause) and repotting (every N
  years in the first month of the season) for every plant, as all-day events. New buttons "Fertilized" and "Repotted"
  per plant and the action `pflanzenmonitor_plus.care_done` (with an optional date) move the dates on. The plan is set
  in a new step "Care" of the plant dialog (default March to September every 21 days, repot every 2 years; southern
  hemisphere September to March). Dates are kept in a new store `<entry>.care`; existing data is unchanged.
- **AI care plan:** with an AI task entity, Plus asks once per season and plant for a care plan for the species; a
  differing plan shows up under Repairs with Accept / Reject. Values are clamped in code.

- **Open AI suggestions no longer block a plant forever.** A suggestion nobody accepts or rejects now expires after
  30 days (the same cadence as the regular check, and the suggestion's data is fully outdated by then); the plant is
  then assessed again. The replaced suggestion is kept in the stored record, the AI suggestion entity shows when it was
  asked (attribute `expired`). If the new request fails, the open suggestion stays. A repair dialog whose suggestion
  was replaced meanwhile does not accept the new one unseen.
- **Accepting or undoing a suggestion of a removed plant** no longer fails with an error: it stops cleanly and the
  suggestion's repair is removed. Repairs of plants that no longer exist are cleaned up.

## 26.10.1 – 22.10.2026

First public release. Pflanzenmonitor Plus is now a complete plant integration of its own and no longer needs
Plant Monitor.

- **Plants of its own:** add each plant under *Pflanzenmonitor Plus → Add plant* (name, species, room, picture,
  sensors, outdoors, which readings count as a problem, wait after watering). Every plant is its own device.
- **Status like `plant.*`:** one status entity per plant (`ok` / `problem`) with the attributes cards and templates
  know: `problems`, `<measurement>_status` (`Low` / `High` / `ok`), `species`. 5 % hysteresis at the limits,
  illuminance only counts when too bright, daily light is checked against yesterday, an optional wait after watering
  keeps "too wet" quiet.
- **Readings and light:** the real sensors are mirrored on the plant's device (unit from the source, last value held
  for up to 10 minutes after a restart), plus VPD, PPFD, total light integral and daily light integral (today,
  yesterday, last 24 hours). Light sensors that already measure PPFD are supported.
- **Limits:** min/max for every measurement and the lux-to-PPFD factor as number entities, stored by Plus,
  temperatures in °C and shown in your unit system.
- **Logbook:** start and end of every problem.
- **Automations:** 43 triggers (problem detected/cleared, every measurement became low/high/OK, a sensor became stale
  or reports again) and 35 conditions, targeting plants directly or by area and label. Stale means unavailable or no
  report for a while; a report with the same value counts.
- **Action `pflanzenmonitor_plus.replace_sensor`** gives a reading another sensor or removes it.
- **Move from Plant Monitor:** a repair takes over all plants with their sensors, the limits currently set, options,
  room, labels, names, icons, display and voice-assistant settings and the live state (light sums, problems). Entity
  IDs stay the same, so history continues; only `plant.<name>` becomes `sensor.<name>`. What Plus has learned and the
  AI history stay. Automations and scripts that still use the old entities or devices are listed under Repairs.
- **AI suggestions** write to the plant's own limits; temperature limits now also work with °F systems.

## Before the public release

Pflanzenmonitor Plus started as a private companion to Plant Monitor (versions 1.0.0 to 26.10.6, October 2026). The
version count starts again with the public repository; everything from that time is part of 26.10.1:

- Learning from the soil moisture history when a plant was watered, how fast it dries out and when it needs water
  again ("Water in", "Watering due", "Last watered", drying rate, learning status); spikes and gaps are ignored.
- AI suggestions for all limits that have a sensor, with safety rules in code, step limits, approval, undo and a
  repair dialog; checked against the species, with a frost floor and summer light rules for plants outdoors.
- Plants outdoors: rain does not count as watering; "Rain expected" and "Frost risk".
