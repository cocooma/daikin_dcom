# Daikin Altherma 3 – DCOM-LT/MB (Modbus TCP) for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Validate](https://github.com/cocooma/daikin_dcom/actions/workflows/validate.yml/badge.svg)](https://github.com/cocooma/daikin_dcom/actions/workflows/validate.yml)

Custom integration for a Daikin Altherma 3 heat pump with a Voytech **DCOM-LT/MB** module, reached through
a Modbus TCP gateway. It exposes the DCOM's registers as Home Assistant entities and can optionally run its
own heating curve with mild-day scheduling (**smart heating control**).

Requires Home Assistant 2024.4 or newer and `pymodbus` 3.6.9 or newer (installed automatically).

## Install

**HACS (recommended):**

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/cocooma/daikin_dcom`, type *Integration*.
2. Find *Daikin Altherma 3 (DCOM-LT/MB Modbus TCP)* in HACS, download it and restart Home Assistant.
3. Updates then show up in HACS (and under Settings → Updates). HACS offers the latest
   [GitHub releases](https://github.com/cocooma/daikin_dcom/releases); without a release it follows `main`.

HACS only works with public GitHub repositories.

**Manual:** copy `custom_components/daikin_dcom` into your `config/custom_components/` and restart.

Then: Settings → Devices & services → Add integration → *Daikin Altherma 3 (DCOM-LT/MB Modbus TCP)*.

The integration ships its own icon (`custom_components/daikin_dcom/brand/`), shown by Home Assistant 2026.3 and
newer.

## Setup

| Field | Meaning |
|---|---|
| Host / Port | Modbus TCP gateway (default port 502) |
| Modbus address | Set with DIP switches SW1.3–SW1.8 on the DCOM (1–63, see manual p.3) |
| Framing | `Modbus TCP` for gateways that convert to Modbus RTU; `RTU over TCP` for transparent serial-to-Ethernet bridges (RTU frames inside TCP) |
| Temperature control | `Leaving water temperature` uses registers 1/2 (heating 25–55 °C, cooling 5–22 °C). `Room thermostat` uses registers 6/7 (heating 12–30 °C, cooling 15–35 °C) |

The DCOM's RS485 side is fixed at 9600 baud, 8N1.

**Options** (Configure on the integration): temperature control, polling interval (10–600 s, default 30 s) and
the smart heating thresholds and room correction settings described below. Saving the options reloads the integration.

## Entities

### Climate – Space heating/cooling

One entity for both heating and cooling.

| HVAC mode | Registers written |
|---|---|
| off | 4 = 0 |
| heat | 3 = 1, 4 = 1 |
| cool | 3 = 2, 4 = 1 |
| auto | 3 = 0, 4 = 1 |

The target temperature changes the heating or the cooling setpoint, depending on the active mode (in auto,
the mode the unit is running in, input 38). Current temperature is the LWT (input 40) or the Remocon room
temperature (input 50), depending on the temperature control setting.

With *Leaving water temperature* control and weather dependent mode active (reg 53 = 1 or 3), the unit follows
its own curve and the DCOM has no register for the calculated setpoint. The target temperature then shows and
sets the weather dependent offset instead (reg 54 heating / 55 cooling, −10 to +10 °C); the attribute
`weather_dependent: true` indicates this.

### Climate – Domestic hot water

off / heat = DHW reheat (reg 12), target = DHW reheat setpoint 30–60 °C (reg 10), current = DHW temperature
(input 43), preset `boost` = DHW booster mode (reg 13).

### Other entities

| Type | Entities |
|---|---|
| Sensor | Leaving water (pre PHE, pre BUH), return water, DHW, outside air, liquid refrigerant and Remocon room temperatures; flow rate (l/min); unit error code and sub code |
| Binary sensor | Unit error, circulation pump, compressor, booster heater, disinfection, defrost/startup, hot start, 3-way valve (on = DHW) |
| Switch | Quiet mode (reg 9) |
| Select | Weather dependent mode (reg 53): fixed, weather dependent, fixed + scheduled, weather dependent + scheduled |
| Number | Weather dependent heating / cooling LWT offset (regs 54 / 55, −10 to +10 °C) |
| Smart heating | See the next section: control switch, heating curve points, mild-day window switch and times, target LWT and status sensors, heating curve image |

## Smart heating control (optional)

Runs a heating curve and mild-day scheduling inside Home Assistant instead of the unit's two-point weather
curve. It is aimed at oversized units on underfloor heating, where the compressor's minimum output is more
than the house needs on mild days: rather than short cycling all day, the unit heats in one long block during
the warmest hours and the floor slab carries the heat.

Turn it on with the **Smart heating control** switch. While it is on and the unit is heating, the controller:

1. sets the setpoint mode to *fixed* (reg 53 = 0); the previous mode is restored when you switch it off,
2. writes the leaving water setpoint (reg 1) from its own curve, using the outdoor temperature (input 44)
   averaged over about an hour, plus an optional room correction,
3. pauses space heating (reg 4 = 0) on mild days outside the time window and on warm days, and resumes it;
   optionally it also pauses whenever no thermostat is calling for heat
   ([Heat only on thermostat demand](#heat-only-on-thermostat-demand-optional)).

The full decision logic (pause order, overrides, thermostats, compressor rest) is drawn in
[docs/smart-heating-logic.md](docs/smart-heating-logic.md).

### Settings (integration options)

| Option | Default | Meaning |
|---|---|---|
| Maximum LWT | 40 °C | Safety cap |
| Mild day above | 12 °C | Above this, heat only inside the mild-day window |
| No space heating above | 16 °C | Heating paused |
| Rooms / room target / room mode / pause when all thermostats off / max correction | – / 22 °C / coldest / on / 3 °C | Optional room correction, see [Room correction](#room-correction-optional) |

### Room correction (optional)

The curve sets the leaving water from the outdoor temperature only. Room correction adds feedback from real
room temperatures, so the controller can make up for sun, wind, internal gains or a curve that is slightly off.
It shifts the leaving water setpoint in whole degrees on top of the curve.

You can select **one or more** rooms, as plain temperature sensors, room thermostats (climate entities, e.g.
the Daikin EKRTCTRL1 / EKWHCTRL1 wall controls) or a mix of both.

#### Setting it up

1. Pick the rooms. Good choices represent the house, e.g. the living room and bedrooms. Avoid rooms with a
   fireplace or strong sun and sensors near windows, doors or other heat sources.
2. Settings → Devices & services → *Daikin Altherma 3 (DCOM-LT/MB)* → **Configure**.
3. Fill in:

   | Option | Range / values | Meaning |
   |---|---|---|
   | Room temperature sensors and/or thermostats | – | Any number of `sensor` entities with the *temperature* device class (°C) and/or `climate` entities. Empty = room correction off |
   | Room target | 15–28 °C (default 22) | Target for **plain sensors**. Thermostats use their own target temperature |
   | Room that drives the correction | coldest (default), average, warmest | How the rooms are combined, see below |
   | Pause heating when all selected thermostats are off | on (default) / off | See [Thermostats switched off](#thermostats-switched-off) |
   | Maximum room correction | 0–5 °C (default 3) | How far the leaving water may be shifted up or down. 0 = room correction off |

4. Save. The integration reloads, and the correction runs whenever **Smart heating control** is on.

#### How rooms are read

| Entity | Temperature | Target | Counted when |
|---|---|---|---|
| `sensor.*` | its state | *Room target* option | always (if it has a number) |
| `climate.*` | `current_temperature` attribute | its `temperature` attribute (or `target_temp_low`; else the *Room target* option) | its mode is `heat`, `auto` or `heat_cool` |

For each counted room the controller works out the **shortfall** = target − temperature (positive = too cold).
The rooms are then combined according to *Room that drives the correction*:

* **coldest** – the room with the largest shortfall decides. Every room gets to its target; rooms that warm up
  faster may run a little above theirs. Best when all rooms must be comfortable.
* **average** – the average shortfall of all counted rooms decides. Smoother, but one cold room can stay below
  its target if the others are warm.
* **warmest** – the room with the smallest shortfall decides. Avoids overheating any room; colder rooms may
  stay below target.

Unavailable entities, switched-off thermostats and rooms without a reading are left out. If no room is left, the
correction holds its value.

#### How the correction moves

* On each evaluation (every poll and once a minute) the combined shortfall is checked:
  * 0.5 °C or more **too cold** → correction **+1 °C**,
  * 0.5 °C or more **too warm** → correction **−1 °C**,
  * within ±0.5 °C → the correction stays where it is (it does not drift back to 0 by itself).
* After a step it waits at least **45 minutes** before the next one, because underfloor heating reacts slowly.
  Steps accumulate up to the maximum: with a 3 °C maximum, a cold room goes +1 → +2 → +3 over about 1.5 hours.
* The setpoint written to the unit is `curve value + correction`, rounded to whole degrees and then limited to
  25 °C (register minimum) … *maximum LWT*. Near the warm end of the curve a negative correction can therefore
  have no effect.
* The correction keeps being evaluated while the controller has paused heating (mild-day window, warm
  cut-off). After a long pause in a cooling room it may therefore resume one or two degrees higher. It is not
  evaluated in cooling mode, during defrost or while space heating is switched off by you.
* The correction is kept across restarts and reset to 0 when smart heating control is switched off.

Example, mode *coldest*, three rooms:

| Room | Temperature | Target | Shortfall |
|---|---|---|---|
| Living room (sensor) | 23.2 °C | 24 °C (option) | +0.8 |
| Bedroom (sensor) | 24.4 °C | 24 °C (option) | −0.4 |
| Bathroom (thermostat, heat) | 23.0 °C | 25 °C (its own) | **+2.0** ← drives |

The bathroom is 2 °C short, so the correction steps up. With *average* the shortfall would be +0.8 (still a
step up); with *warmest* it would be −0.4 (no change).

#### Thermostats switched off

A thermostat in mode `off` (or `cool`) is **left out** of the correction: a room you switched off doesn't ask
for heat.

With *Switch space heating off at once when all selected thermostats are off* enabled (on by default), space
heating is **paused** (reg 4 = 0, status `paused_rooms_off`) while **every** selected thermostat that can be read
is off, and resumes as soon as one is switched back on. Notes:

* It is checked at every poll and at least once a minute, and acts **at once**: it does not wait for the usual
  30 min minimum run. If space heating is switched back on elsewhere (climate entity, Daikin interface) while
  all thermostats are still off, it is switched off again at the next check.
* Resuming still waits for the usual 20 min minimum pause.

* Only thermostats count for this rule. Plain sensors have no on/off and don't prevent the pause, so if you mix
  sensors with a single thermostat, switching that thermostat off pauses the heating.
* Unavailable thermostats are ignored. If none can be read, the pause is not applied.
* The pause comes before the warm and mild-day rules, and like them it only resumes heating that the
  controller paused itself.
* Turn the option off if you only want switched-off rooms ignored, without pausing the heat pump.

#### Cooling mode

The controller never touches the heat pump in cooling mode. With *Keep the selected thermostats off while the heat
pump is in cooling mode* enabled (on by default), it does check the selected thermostats every minute and switches
any that is on (`heat`, `auto`, `cool`, …) to `off`, with a logbook entry such as "Cooling mode: thermostats
switched off (climate.bedroom)". They are not switched back on when the unit returns to heating: with all of them
off, heating stays paused (`paused_rooms_off`) until you switch a thermostat on.

#### Where to see it

* **Smart heating target LWT** sensor attributes: `room_offset` (current correction), `room_mode`,
  `room_error` (the combined shortfall), `room_driver` (the room that decides in coldest/warmest mode),
  `rooms` (each room's temperature, target and on/off), `curve_lwt` (the curve value before the correction),
  for early start `early_start`, `early_start_room` and `cold_room_since`, and for the cloudy-day override
  `cloudy_override`, `cloudy` and `rooms_calling_for_heat` (each room in `rooms` also has `calling`), and for
  heat only on demand `demand_only` and `last_heat_demand`.
* **Smart heating status**: `paused_rooms_off` while paused because all thermostats are off.
* **Heating curve** image: the dashed line and the "now" label show the correction, e.g. `now 9.4° → 29° (room +1)`.

#### Tips

* **Tune the curve first.** The correction is for fine-tuning. If it sits at the maximum (or minimum) for days,
  the curve itself is off: move the curve's LWT points by that amount and the correction will settle near 0.
* **Coldest room always at the maximum:** that room may need more flow on its manifold loop rather than a
  hotter house. Check its flow meter before raising the curve.
* **Room overshoots and undershoots around the target:** reduce the maximum to 1–2 °C. A large correction on a
  slow floor makes the rooms swing.
* **Mild-day window:** expect the correction to rise during long pauses. A maximum of 2 °C keeps the start of
  the next run from being too hot.
* **Turning it off:** clear the room list or set the maximum to 0 in the options.

### Heating curve (dashboard)

The two curve points are number entities, so the curve can be tuned from the dashboard. Changes apply
immediately (the new setpoint is written straight away while smart heating is on), are redrawn in the
**Heating curve** image and are kept across restarts.

| Entity | Default | Range | Meaning |
|---|---|---|---|
| Heating curve cold point outdoor | −5 °C | −25 to 10 °C | Outdoor temperature of the cold point; the LWT stays flat below it |
| Heating curve cold point LWT | 34 °C | 25 to 55 °C | Leaving water at the cold point |
| Heating curve warm point outdoor | 15 °C | 0 to 25 °C | Outdoor temperature of the warm point; the LWT stays flat above it |
| Heating curve warm point LWT | 26 °C | 25 to 55 °C | Leaving water at the warm point (reg 1 minimum is 25 °C) |

The warm point's outdoor temperature must stay above the cold point's; other values are refused.
Tuning: if rooms are too cold everywhere, raise both LWT points by 1 °C; if only on cold days, raise the
cold point LWT; if only on mild days, raise the warm point LWT. Wait a day between changes with underfloor
heating.

### Mild-day window (dashboard)

Set from the dashboard rather than the options; changes apply immediately and are kept across restarts.

| Entity | Default | Meaning |
|---|---|---|
| Smart heating window start / end (time) | 11:00 / 17:00 | On mild days heating runs only in this window. Pick the warmest hours for the best COP. May cross midnight; start = end means all day |
| Smart heating mild-day window (switch) | on | Off: no time restriction on mild days; only the "no space heating above" limit applies |
| Smart heating heat only on thermostat demand (switch) | off | On: space heating only runs while a selected thermostat calls for heat, see [Heat only on thermostat demand](#heat-only-on-thermostat-demand-optional) |
| Smart heating soft stop (switch) | on | On: before a no-demand pause the setpoint drops to 25 °C and the pumps circulate for 10 min, then space heating goes off; off: it goes off at once. See [Heat only on thermostat demand](#heat-only-on-thermostat-demand-optional) |
| Smart heating soft landing (switch) | off | Ends a run early when the rooms will reach target from the floor's stored heat, see [Soft landing](#soft-landing-optional) |
| Smart heating soft landing tolerance (number) | 0.5 °C | How far the rooms may head above / fall below target before soft landing acts |
| Smart heating evening slab charge (switch) | off | Charges the floor in the evening for the night, see [Evening slab charge](#evening-slab-charge-optional) |
| Smart heating slab charge end (time) | 22:00 | When the evening charge must be finished |
| Smart heating cloudy-day override (switch) | on | On: cloudy **and** a thermostat calling for heat lifts the window (needs the weather entity option, see [Cloudy-day override](#cloudy-day-override-optional)) |

### Early start for cold rooms (optional)

On mild days heating only runs inside the window. With **early start** enabled, a room that gets too cold can
start the heating outside the window instead of waiting for it.

| Option | Default | Range | Meaning |
|---|---|---|---|
| Early start for cold rooms | off | on / off | Enables the rule below |
| Early start when a room is this far below target | 1.0 °C | 0.5–3 °C | Shortfall that counts as "too cold" |
| … for at least | 30 min | 10–120 min | How long the room must stay that cold before heating starts |
| Minimum early-start run | 45 min | 30–180 min | Shortest early run, so the floor slab takes up heat and the compressor doesn't short-cycle |

How it works:

* It only applies while heating is paused because it is a **mild day outside the window**. It does not override
  the warm cut-off or the pause when all thermostats are off.
* It uses the rooms selected for [room correction](#room-correction-optional) (switched-off thermostats and
  unavailable entities are left out) and always looks at the **coldest** room, whatever the room mode.
* When that room has been at least the set shortfall below its target for the set time, heating resumes (after
  the usual 20 min minimum pause). Status: `heating_early_start`.
* It runs on the curve (plus room correction) and ends once the coldest room is within **0.3 °C** of its target and
  the minimum early-start run has passed. Heating then pauses again until the window opens or another room is
  too cold. If the window opens during an early run, normal heating simply continues.

Example: 13 °C outside, window 11:00–17:00, bedroom thermostat at 24 °C.

| Time | Bedroom | What happens |
|---|---|---|
| 06:29 | 23.0 °C (1.0 below) | the 30 min count starts (`cold_room_since` 06:29) |
| 06:59 | 22.9 °C | **early start**, heating on (`early_start_room`: the bedroom) |
| 08:08 | 23.7 °C, within 0.3 | ran 69 min → **pauses** again |
| 11:00 | – | window opens, normal heating |

Without early start the same room would have dropped to about 22 °C by 11:00. The cost is an extra compressor
start or two on mild days.

### Cloudy-day override (optional)

The mild-day window exists to heat in the warmest, sunniest hours. On an overcast day there is no sun to wait
for, so if a room is asking for heat, holding it back until the window opens only makes the house colder.
Set **Smart heating: weather entity for the cloudy-day override** (for example `weather.forecast_home`) and the
window is not enforced while **both** hold:

* **It is cloudy**: the weather entity's state is `cloudy`, `fog`, `rainy`, `pouring`, `snowy`, `snowy-rainy`,
  `hail`, `lightning` or `lightning-rainy`, or its `cloud_coverage` attribute is at least the
  **Smart heating: cloud coverage that counts as cloudy** option (default **80 %**, 10–100 %), so a grey
  `partlycloudy` counts too. Lower it to let thinner cloud count.
* **A thermostat is calling for heat**: one of the `climate` entities selected for
  [room correction](#room-correction-optional) is switched on and its `hvac_action` is `heating`. Thermostats
  that don't report `hvac_action` count as calling when they are **0.3 °C** or more below their target. Plain
  temperature sensors are not used for this.

How it works:

* It only lifts the **mild-day pause outside the window**. The warm cut-off ("no space heating above") and the
  pause when all thermostats are off still apply.
* Heating resumes as soon as both conditions hold (after the usual 20 min minimum pause). Status:
  `heating_cloudy_override`.
* It ends once it has not been cloudy with a thermostat calling for **15 min** in a row (thermostats cycle and the
  weather state flips, so it doesn't stop on the first change), and after the usual 30 min minimum run. Heating then
  pauses again until the window opens.
* Start and end are written to the logbook with the reason, e.g. "Mild-day window not enforced: cloudy and
  climate.bedroom calling for heat".
* Turn it on and off from the dashboard with the **Smart heating cloudy-day override** switch (on by default, state
  restored after a restart). Off, or no weather entity set: the window is always enforced.
* It works alongside [early start](#early-start-for-cold-rooms-optional):
  the override reacts to any thermostat calling on a cloudy day; early start reacts to a room that is clearly too
  cold, whatever the weather.

### Heat only on thermostat demand (optional)

With the **Smart heating heat only on thermostat demand** switch on, space heating only runs while at least one of
the thermostats selected for [room correction](#room-correction-optional) is calling for heat, and is paused
(reg 4 = 0) when none is. Hot water is not affected.

* "Calling for heat" is the same test as for the cloudy-day override: the thermostat is on and its `hvac_action`
  is `heating`, or (without `hvac_action`) it is 0.3 °C or more below its target.
* It comes **on top of** the other rules: it never starts heating that the warm cut-off, the mild-day window or
  the all-thermostats-off pause would stop. Inside those limits it pauses once no thermostat has called for
  **10 min**, and resumes as soon as one calls. The usual 30 min minimum run and 20 min minimum pause still apply,
  so the compressor doesn't short-cycle when a thermostat flips on and off.
* If no selected thermostat can be read (none configured, or all unavailable), it does nothing and heating runs as
  usual rather than leaving the house cold.
* While the controller itself holds the thermostats off for warm weather, it is skipped, so heating can restart
  and switch them back on.
* **Soft stop** (switch *Smart heating soft stop*, on by default; switching it off during a soft stop ends it).
  Space heating doesn't go off at once: the LWT setpoint is first lowered to 25 °C, so the compressor
  stops, while space heating, the unit's pump and the floor circulation pumps keep the water moving for **10 min**.
  Then space heating goes off (status *Stopping (no demand)* meanwhile, `soft_stop_until` attribute). A thermostat
  calling during those 10 minutes cancels it and the curve setpoint goes straight back. The soft stop survives a
  restart: if Home Assistant was down past its end, heating is switched off on the next evaluation. Each step is in
  the logbook.
* Every thermostat that starts or stops calling for heat gets a logbook entry on *Smart heating status* (room,
  temperature and target).
* Status: `paused_no_demand`. The target LWT sensor shows `demand_only`, `last_heat_demand` (time a thermostat
  last called) and `rooms_calling_for_heat`.
* The state of the switch is restored after a restart. Off by default.

With underfloor heating the room responds slowly, so expect fewer, longer runs, each ending some time after the
thermostats are satisfied. Thermostats with a small hysteresis (0.2–0.3 °C) will start the heat pump often; a
larger one gives longer runs.

### Floor zones, room thermostats and circulation pumps (optional)

A **floor zone** is an underfloor manifold with its circulation pump (e.g. ground floor and first floor). Each room
gets a **virtual thermostat** created by the integration, fed by the room's temperature sensor. In **Configure**,
for **Floor zone 1** and **Floor zone 2** set:

* a **name** (e.g. *Ground floor*, *First floor*);
* the **circulation pump** of that manifold (a `switch`, `input_boolean` or `light`, e.g. an ESPHome relay);
* the **room temperature sensors** on that floor: **each sensor becomes one room thermostat** (e.g. Bedroom 1,
  Bedroom 2, Bedroom 3 and Chillout room on the ground floor; one for an open first floor). Climate entities can be
  used as sensors too (their current temperature).

Each room thermostat is a climate entity on the Daikin device, named after the sensor's area (or the sensor's name
without "temperature"), e.g. *Bedroom 1 thermostat*:

* **Current temperature** = the room's sensor.
* **Target** and **mode** (heat / off) are yours, per room; both are restored after a restart. Default target = the
  room target from the options.
* It **calls for heat** (`hvac_action: heating`) when the room is 0.3 °C below target and keeps calling until it
  reaches target. While any room calls, both floors' pumps run: the heat pump is too big for one floor on its own.

The loops stay open and both pumps run together, so a calling room heats the whole house: the per-room targets decide *when* the floors heat and,
through room correction (coldest / average / warmest), how warm the water is - they can't keep one room cooler than
its neighbours on the same manifold.

The room thermostats take part in smart heating automatically, like selected thermostats: room correction, heat
only on demand, cloudy-day override, early start, the all-thermostats-off pause, and switching thermostats off in
warm weather or cooling. Remove old real thermostats from the room correction list if they cover the same rooms.

**Pump state check.** Every minute each pump is compared with the state it should be in. A pump that isn't
(a lost command, the relay board restarted, switched by hand) is switched again and the logbook says so. If it is
still wrong after 3 more attempts, or its switch has been unavailable for 5 minutes, that is a **fault**: a logbook
entry, a Home Assistant notification, and the *Circulation pumps* sensor shows `fault` (attribute `fault` per
floor). While faulty it is retried every 10 minutes; the fault and the notification clear when the pump is right
again.

**Manifold sensors (optional).** For each floor zone you can also set a **manifold supply** and **manifold return**
pipe temperature sensor (e.g. DS18B20 clamped to the pipes next to the manifold, on bare metal, insulated over).
With them the integration reads each floor's slab temperature directly: once a floor pump has run for 3 minutes
with the heat pump quiet (compressor off, after-run over), the manifold water (average of supply and return) has the
floor's temperature. If no reading is newer than 2 hours while the heat pump is idle, both pumps run for a 5-minute
**slab sample**; the heat pump is not touched. The per-floor values are in the attributes of **Floor slab
temperature (estimated)** and **Circulation pumps**; the slab sensor itself (used by the evening charge and soft
landing) uses the average of the floors' recent readings, and falls back to the heat pump's return water without
manifold sensors.

**When a pump runs** (first match wins; the reason is in the attributes of the **Circulation pumps** sensor and in
the logbook):

| Reason | Pumps |
|---|---|
| **Circulation pump control** switch off | both on (hand-over / fail-safe: heat can always reach the floor) |
| evening slab charge running | both |
| soft landing (coasting) | both, to spread the stored heat |
| compressor running for space heating or cooling, and 10 min after it stops | both (hot water runs don't count) |
| a room thermostat on **either** floor calls for heat | both (the heat pump is too big to heat one floor alone) |
| manifold sensors set, heat pump idle, no slab reading for 2 h | both, 5 min slab sample |
| idle for 24 h | 3 min anti-seize run |
| otherwise | off |

A pump changes state at most every 3 minutes. The slab temperature estimate is only taken while a pump runs.

**ESPHome side.** Remove any automation on the board that switches the pumps from the thermostats, or the two will
fight over the relays. Keep the relays as plain switches, and add a fail-safe so the pumps run if Home Assistant is
gone, for example:

```yaml
switch:
  - platform: gpio
    id: pump_downstairs
    name: "Pump downstairs"
    pin: GPIO16
    restore_mode: ALWAYS_ON      # after a power cut: on until Home Assistant decides
  - platform: gpio
    id: pump_upstairs
    name: "Pump upstairs"
    pin: GPIO17
    restore_mode: ALWAYS_ON

interval:
  - interval: 1min
    then:
      - if:
          condition:
            not:
              api.connected:
          then:
            - switch.turn_on: pump_downstairs
            - switch.turn_on: pump_upstairs
```

(Pins and names are examples; use your board's.)

### Floor slab temperature (estimated)

The **Floor slab temperature (estimated)** sensor shows how warm the floor is, without a floor probe. With the pump
running continuously ([F-0D] = 0), the water coming back from the floor has the floor's temperature once the
compressor has been off for 10 minutes; the sensor takes the return water temperature then. It is only measured
while water circulates with space heating on (between runs, during a compressor rest or soft landing), so it keeps
its last value in between: the `measured` / `age_minutes` attributes say when. Decisions ignore values older than
3 hours. It also learns the heat output while the compressor runs (`heat_output_while_running_kw` on the target LWT
sensor), used to plan the evening charge.

### Soft landing (optional)

Underfloor heating keeps releasing heat for hours after a run, so the rooms tend to overshoot after the thermostats
are satisfied. With the **Smart heating soft landing** switch on, the controller watches how fast the rooms are
warming (trend over the last hour) and, once they have reached target and are heading more than the **tolerance**
(default 0.5 °C) above it within 2 hours, holds the setpoint at 25 °C and lets the floor finish the job, like a
compressor rest: space heating and the pump stay on, so the floor keeps evening out. Normal heating resumes when
the rooms fall the tolerance below target (or after 3 hours). Status `paused_coasting`, with logbook entries.

The unit can't run below about 5 kW, so every early stop means one more start later. In a simulation of this house
at 8 °C outside, soft landing kept the rooms within 22.4–23.1 °C instead of 22.4–24.0 °C and used about 11 % less
heat, but the compressor started 7 times a day instead of 4. A larger tolerance means fewer starts and a wider band.

### Evening slab charge (optional)

On a mild night the controller may keep heating paused until the window opens next day. The rooms stay warm for a
while, but the floor cools down. With the **Smart heating evening slab charge** switch on, the controller charges
the floor in the evening so it lasts the night:

* It plans a charge that ends at **Smart heating slab charge end** (default 22:00). The length comes from the [heat
  demand forecast](#heat-demand-forecast): the heat the house needs from the end time until the window opens next
  day (or for 9 hours when the window is off), divided by the average output of earlier charges, 30 min to 4 hours.
  That average includes compressor rests and hot water, so a charge starts earlier when the unit stops often
  (attribute `heat_output_over_charge_kw`; until a charge of 30 min has been measured, the output while the
  compressor runs is used). Until the forecast has learnt, it uses a fixed 90 minutes (below *no space heating
  above*). The plan is shown in the `slab_charge_plan` attribute of the target LWT sensor.
* No charge when the floor is already warm (estimated slab temperature at least 2.5 °C above the room target) or
  the night needs little heat.
* During the charge heating runs even on a mild day outside the window, and the setpoint is at least the room
  target + 6 °C (capped at max LWT); otherwise, at mild temperatures, the curve is too close to the floor
  temperature for the unit to start. It also lifts soft landing and the "no demand" pause, but not the warm cut-off
  or the all-thermostats-off pause. The [compressor rest](#compressor-rest-on-by-default) still applies, so the unit
  doesn't short cycle; the end time stays the same, so the first charges with rests deliver less than planned.
* It holds while the rooms are more than 1 °C above target and continues when they cool, until the end time.
* Status `heating_slab_charge`, with logbook entries.

In a simulation of a mild night (11.5–14.5 °C outside, window 11:00–17:00) the floor was 1.6 °C warmer at 06:00 and
the coldest room temperature 20.7 °C instead of 19.4 °C, for 14 kWh more heat and two more compressor starts.

### Thermostats off in warm weather (optional)

With **Smart heating: switch the selected thermostats off while heating is paused for warm weather** enabled,
the controller switches your thermostats off when it pauses heating because it is warmer than **no space heating
above**, and switches them back on when it restarts heating.

* It uses the `climate` entities selected for [room correction](#room-correction-optional). Thermostats that are
  already off are left alone; plain temperature sensors are not affected.
* Each thermostat goes back to the mode it had before (`heat`, `auto`, …). One you switch on or change yourself
  in the meantime is left as you set it.
* They come back on when heating **restarts**, not merely when it gets cooler. If the warm pause turns into a
  mild-day pause outside the window, they stay off until the window opens (or the controller is switched off).
* While the controller has them off, the "all thermostats off" pause is skipped, so it can't block the restart.
* Switching smart heating off also switches them back on. Which thermostats were switched off survives a restart.
* Both steps are written to the logbook, e.g. "Warm weather pause: thermostats switched off (climate.bedroom,
  climate.living)". The target LWT sensor shows `thermostats_off_by_controller`.

### Compressor rest (on by default)

On mild days the unit's minimum output is more than the house needs, so the water overshoots its target and
the unit stops the compressor by itself, then restarts it a few minutes later. The compressor rest stretches
those pauses to limit starts to about two or three an hour.

The rest is switched on and off in the options (**Rest the compressor after the unit stops it**, default on).
Its length follows the outdoor temperature on a **two-point rest curve**, set on the dashboard like the heating
curve (changes apply to the next rest, no reload, kept across restarts):

| Entity | Default | Range | Meaning |
|---|---|---|---|
| Compressor rest cold point outdoor | 0 °C | −20 to 15 °C | Below this, the cold point's rest time applies |
| Compressor rest cold point time | 20 min | 5–60 min | Rest on cold days |
| Compressor rest mild point outdoor | 15 °C | 0 to 25 °C | Above this, the mild point's rest time applies |
| Compressor rest mild point time | 20 min | 5–60 min | Rest on mild days |

Between the points the rest time is interpolated from the hour-averaged outdoor temperature (the same one the
heating curve uses). Both times start at the old *Compressor rest time* option value (20 min), so nothing
changes until you adjust them. A good starting point is **10 min at 0 °C and 30 min at 15 °C** (≈ 17 min at
+5 °C, ≈ 23 min at +10 °C): on cold days the house needs most of the output and the water cools quickly anyway;
on mild days the unit makes about twice what the house needs and a long rest saves the most starts. The mild
point's outdoor temperature must stay above the cold point's.

How it works:

* When the compressor goes from running to stopped **in space heating** (not while making hot water, not while
  space heating is off and not because the controller paused heating), the rest starts. The unit's
  *defrost / startup* flag (input 35) does not block it: it is also set during compressor start-up, and a short
  run that stops during start-up is exactly what the rest is for.
* **Space heating stays on** and the leaving water target is lowered to **25 °C** (register 1 minimum). The water
  is warmer than that, so the unit stays in thermo-off and doesn't restart, while the circulation pump keeps
  running (with [F-0D] = 0, see below).
* After the rest time the curve target is written back straight away and the unit restarts once the water has
  cooled below it. Status during the rest: `compressor_rest`.
* If the water cools to 25 °C before the rest is over (cold day, all loops open), the unit restarts by itself;
  the rest then simply ends and the curve target comes back. The house needed the heat.
* Hot water is never held back.
* If smart heating **pauses space heating** (mild day outside the window, warm, thermostats off, no demand)
  while a rest is running, the rest simply ends with the pause: no "rest over" entry and no setpoint change. While
  smart heating holds space heating off, the leaving water setpoint is not written at all; the curve target is
  written just before heating is switched back on.

**Unit setting – circulation pump:** set **[F-0D] pump operation mode = 0 (Continuous)** in *Overview field
settings*. Daikin switches the pump off whenever space heating is off, and in *Sample* mode (1) it only runs
every 5 minutes during thermo-off, which can trigger early restarts. Continuous keeps the warm water moving into
the slab and the temperature readings valid during the rest, for a few tens of watts of pump power.

**Compressor starts today** (sensor) counts every start since midnight, whether or not smart heating is on.
Attributes: `space_heating_starts`, `hot_water_starts` and `compressor_rest_until`; the current rest
length is the `compressor_rest_minutes` attribute of **Smart heating target LWT**, and
`last_compressor_stop` there shows the last stop and what was done with it (e.g. `21:30 rest`,
`21:52 ignored (hot water)`, `ignored (paused by controller)`, `ignored (smart heating off)`).

Every setpoint change made by the rest is written to the **Logbook** (and the **Activity** of
**Smart heating status**), e.g.:

* `Compressor stopped at 21:30: resting 23 min until 21:53; LWT target lowered from 29 °C to 25 °C`
* `Compressor rest over; LWT target back to 29 °C`
* `Unit restarted the compressor during the rest (water below 25 °C); LWT target back to 29 °C`
* `Compressor rest switched off; LWT target back to 29 °C`

The same lines go to the Home Assistant log at info level (`custom_components.daikin_dcom.smart`).

If the target doesn't drop to 25 °C during a rest, check the unit's minimum heating LWT **[9-01]**: the DCOM
clamps written setpoints to the unit's configured range, so a minimum above 25 °C is written instead. Compare days with the rest
on and off to see its effect.

### Status entities

| Entity | Meaning |
|---|---|
| Smart heating control (switch) | Enables the controller; its state is restored after a restart. Attribute `status` |
| Smart heating target LWT (sensor) | Setpoint the controller writes to reg 1. Attributes: averaged outdoor temperature, curve value, room correction, thresholds, window and `curve_points` |
| Smart heating status (sensor) | `heating`, `compressor_rest` (holding off a restart after the unit's own stop), `heating_early_start` (a cold room started heating outside the window), `heating_cloudy_override` (cloudy and a thermostat calling, window not enforced), `paused_mild_outside_window`, `paused_warm`, `paused_rooms_off` (all selected thermostats off), `paused_no_demand` (no thermostat calling, demand-only switch on), `paused_coasting` (soft landing: setpoint held at 25 °C), `heating_slab_charge` (evening slab charge), `space_heating_off` (switched off by you), `cooling_mode`, `defrost`, `waiting_for_data` or `disabled` |
| Heating curve (image) | The curve drawn as a picture; see below |

The status sensor's icon follows its state:

| Status | Icon | Status | Icon |
|---|---|---|---|
| `heating` | `mdi:radiator` | `paused_warm` | `mdi:weather-sunny` |
| `heating_early_start` | `mdi:clock-fast` | `paused_mild_outside_window` | `mdi:sun-clock` |
| `heating_cloudy_override` | `mdi:weather-cloudy-clock` | `paused_rooms_off` | `mdi:thermometer-off` |
| `compressor_rest` | `mdi:sleep` | `paused_no_demand` | `mdi:pause-circle-outline` |
| `defrost` | `mdi:snowflake-melt` | `space_heating_off` | `mdi:radiator-off` |
| `cooling_mode` | `mdi:snowflake` | `waiting_for_data` | `mdi:timer-sand` |
| `disabled` | `mdi:power-off` | | |

An icon you set yourself on the entity (Settings → Entities) overrides these.

The status survives a Home Assistant restart: the last status is shown until the controller has been restored
and has read the unit (at most 2 min), instead of a brief `disabled` or `waiting_for_data`. The reason for a
pause (warm, mild, thermostats off, no demand) is saved too.


### Behaviour and limits

* Thresholds use 0.5 °C hysteresis. The controller keeps heating on for at least 30 min and off for at least
  20 min, and writes the setpoint at most every 10 min (immediately if it changes by 2 °C or more).
* It only resumes heating it paused itself: if you switch space heating off, it stays off.
  If you switch heating back **on** while it was paused, the controller notices and carries on managing it.
* It does not touch the heat pump in cooling mode or during defrost (in cooling it only keeps the selected
  thermostats off, see [Cooling mode](#cooling-mode)).
* While it is on, setpoint and weather mode changes made elsewhere (climate entity, select, Daikin user
  interface) are overwritten. Switch it off to take manual control.
* Overshoot ([9-04]) and the unit's own curve ([1-00]–[1-03]) are field settings with no DCOM register, so
  they cannot be changed from here. Set them on the unit's user interface.

### Heating curve on a dashboard

The **Heating curve** image entity is an SVG drawn by the integration: the curve with its two points, the
mild-day window and "off" zones, and the current operating point (averaged outdoor temperature → setpoint
written to the unit, with any room correction). While a room correction is active, the curve shifted by that
correction is drawn as a dashed line: that is what the unit actually gets at each outdoor temperature. While the
compressor rest is on, the **rest curve** is drawn dotted in teal against a minutes scale on the right. The
operating point's values are written in a row under the chart (e.g. `now 9.4 °C outside → 29 °C water
(room +1) · rest 23 min`), followed by a legend row naming the lines. It is redrawn whenever one of these changes and works with
light and dark themes. Use the built-in Picture entity card:

```yaml
type: picture-entity
entity: image.daikin_altherma_3_heating_curve
show_name: false
show_state: false
```

To plot the curve with another card, use the `curve_points` attribute of **Smart heating target LWT**
(`[outdoor, LWT]` pairs from −15 to +20 °C; not stored in the recorder).

## COP

The DCOM has no power or energy registers, so the electricity comes from your own sensor. In the options, set
**COP: heat pump electricity sensor** to either a **power** sensor (W or kW) or an **energy meter** (Wh, kWh or
MWh) on the heat pump's supply. The unit of the sensor decides how it is read: energy as deltas between polls
(most accurate), power integrated over time. Without a sensor only *Thermal power* is created.

| Entity | Meaning |
|---|---|
| **COP** | Rolling 15 min COP of the mode the unit is in now. Attributes: `mode`, the sensor used and its kind, and per mode (`heating_`, `cooling_`, `dhw_`): `cop_15min`, `cop_today`, `cop_lifetime`, `today_thermal_kwh`, `today_electrical_kwh` |
| **Thermal power** | kW of heat delivered (heating / hot water) or extracted (cooling), from flow × ΔT. Works without a meter |
| **Heat pump electrical power** | kW as read from your sensor |

How it counts:

* Heat = flow (input 49) × 4.186 × ΔT; heating and hot water use LWT (input 41, falling back to 40) − return,
  cooling return − LWT. Defrost gives negative heat, which correctly lowers the heating total. Heat from the
  hot water tank's booster heater is not measured, so the hot water COP looks low during disinfection.
* Electricity is assigned to the mode the unit is in: 3-way valve on hot water → `dhw`, cooling → `cooling`,
  otherwise `heating`. Standby counts too, so the daily COP is the real one.
* The 15 min COP is empty while a mode hardly ran (less than 0.02 kWh of electricity in the window). Gaps over
  5 min (restart, outage) are skipped. Totals survive restarts; "today" resets at local midnight.
* At a 3 °C ΔT, a 0.3 °C error in either water sensor is about 10 % on the COP: read the daily values as a trend.

## Heat demand forecast

Two sensors predict how much heat the house needs for **space heating**: **Heat demand forecast today** and
**Heat demand forecast tomorrow** (kWh of heat delivered, not electricity). They only predict; nothing is
controlled by them (yet).

Setup, in **Configure**:

* **Heat demand forecast: weather entity**: a weather entity with an hourly forecast, e.g. `weather.forecast_home`.
  Empty = the cloudy-day override's weather entity.
* **Solar forecast today / tomorrow** (optional): energy sensors in kWh, e.g. Solcast's *forecast today* and
  *forecast tomorrow*. Sunny days need less heat (solar gain through the windows).

How it learns:

* Every day it records the heat delivered for space heating (from *Thermal power*, so heating mode only; hot water
  and cooling are left out) and what drove it: **degree-hours** (room minus outdoor temperature, summed over the
  day), **wind** (speed × temperature difference, also split by wind direction: N, E, S, W), the day's **solar
  forecast**, and a daily constant (internal gains, standing losses).
* Outdoor temperature and wind come from the weather entity, the same source as the forecast, so history and
  forecast match. Room temperature is the average of the rooms used for room correction (thermostats switched on,
  sensors), otherwise the room target.
* It fits *heat = a·degree-hours + b·wind·degree-hours − c·solar + d* (least squares). The model grows with the
  data: temperature (+ sun) from **7 days**, + wind from **14 days**, + wind direction from **28 days**. Until 7 days
  are collected the sensors are *unknown* and the `model` attribute says `learning: n of 7 days`.
* Days with fewer than 20 measured hours, space heating switched off by hand for more than 2 hours, cooling, or no
  space heating at all (e.g. paused for warm weather all day) are not learnt from: a day without heating says
  nothing about how much heat cold weather needs. Two years of days are kept (across restarts), so each heating
  season starts with the previous one already learnt. The running day survives a reload or restart: gaps of
  up to 60 minutes are bridged (heat at the day's average rate so far, weather and room temperature as on return),
  so updating the integration or restarting Home Assistant no longer costs a day. The `last_days` attribute of the
  forecast sensors shows each day's measured hours, bridged hours and, for a day not learnt from, the reason.
* In a simulation with 7 % random day-to-day noise the forecast error went from about 20 % after a week to about
  10 % after three weeks and 6–7 % after four. Real houses add effects the model doesn't see (open windows, guests,
  cooking), so expect a few percent more.

Attributes:

* **today**: `delivered_so_far_kwh`, `remaining_kwh`, and the inputs used (degree-hours, mean temperature
  difference, mean wind, solar). Today's value combines what was measured so far with the forecast for the rest of
  the day.
* **tomorrow**: the inputs, what the model has learnt about the house (`kwh_per_degree_day`, extra heat per m/s of
  wind overall or per direction, `kwh_saved_per_solar_kwh`), `mean_error_kwh` / `mean_error_pct` (forecast made the
  day before against what was actually delivered, last 14 days) and `last_days`.

Heat delivered ÷ COP gives the electricity, so with the COP sensor you can estimate tomorrow's consumption.

#### Graphs: predicted vs actual

Two ways to see how well the forecast does:

**Chart image.** **Heat demand forecast chart** is an image entity (like the heating curve): one orange bar
(predicted the day before) and one blue bar (actual) per day for the last 14 days, the error above each day, today
(delivered so far, highlighted) and tomorrow (dashed). Days not learnt from are grey. Show it with a *Picture entity*
card:

```yaml
type: picture-entity
entity: image.daikin_altherma_3_heat_demand_forecast_chart
show_state: false
show_name: false
```

**Sensors for a Statistics graph.**

| Sensor | Meaning |
|---|---|
| **Heat delivered today** | kWh delivered for space heating so far today (resets at midnight) |
| **Heat predicted for today** | the forecast for today made the day before (fixed for the day) |
| **Heat demand forecast error** | yesterday's error in %: (actual − predicted) / predicted, positive = the house needed more; attributes with the kWh and the 14-day mean error |

Daily bars side by side:

```yaml
type: statistics-graph
title: Heat per day – predicted vs actual
entities:
  - sensor.daikin_altherma_3_heat_predicted_for_today
  - sensor.daikin_altherma_3_heat_delivered_today
stat_types: [max]
period: day
days_to_show: 30
chart_type: bar
```

(The entity IDs depend on your device name; pick the sensors in the card editor if they differ.) Add **Heat demand
forecast error** in a second Statistics graph (stat type *mean*) or a History graph card to see the error per day.

## Notes

* Register numbers are used as Modbus addresses directly (manual: "Register Base 0"). If every value looks
  shifted by one, your gateway adds a +1 offset; please open an issue.
* The DCOM returns 32765 / 32766 / 32767 for "wait for value", "unavailable" and "unsupported"; these are
  shown as *unavailable*. Right after power-up the DCOM can need up to about 8 minutes to synchronise with the
  Altherma master (status LED).
* Only documented, contiguous register blocks are read, so no undocumented addresses are requested.
* Setpoints written outside the unit's configured range are clamped by the DCOM; other out-of-range writes
  are ignored.
* Written values are shown straight away and confirmed on the next poll.
* The DCOM has no power or energy registers; the COP needs your own electricity sensor (see [COP](#cop)).

## Testing status

Built from the DCOM-LT/MB reference manual (534-252-A3). The smart heating logic and the curve drawing have
been checked with simulated data; please report anything that behaves differently on your unit.

## License

[MIT](LICENSE). Not affiliated with or endorsed by Daikin or Voytech.
