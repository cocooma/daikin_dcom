"""Floor zones and room thermostats.

A floor zone is an underfloor manifold with its circulation pump. Each temperature
sensor assigned to a floor becomes a room with a virtual thermostat (a climate
entity created by this integration): the sensor's temperature, a target and a mode
(heat / off) set by the user; it calls for heat at target - CALL_BAND, until
target. A floor's pump runs while any of its rooms calls (pumps.py).

All loops stay open, so a calling room heats its whole floor; the per-room targets
decide when the floor heats and, through smart heating's room correction, how warm
the water is.

The room thermostats take part in smart heating like any thermostat (room
correction, heat only on demand, cloudy-day override, early start,
all-thermostats-off, warm / cooling switch-off).
"""
from __future__ import annotations

from collections.abc import Callable
import math
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er

from .const import (
    CONF_ZONE_1_NAME,
    CONF_ZONE_1_PUMP,
    CONF_ZONE_1_RETURN,
    CONF_ZONE_1_SENSORS,
    CONF_ZONE_1_SUPPLY,
    CONF_ZONE_2_NAME,
    CONF_ZONE_2_PUMP,
    CONF_ZONE_2_RETURN,
    CONF_ZONE_2_SENSORS,
    CONF_ZONE_2_SUPPLY,
)

CALL_BAND = 0.3  # degC below target before a zone calls for heat; it calls until target
TARGET_MIN, TARGET_MAX, TARGET_STEP = 15.0, 28.0, 0.5
DEFAULT_NAMES = ("Ground floor", "First floor")


def _float(value: Any) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


class RoomThermostat:
    """A room's virtual thermostat: one temperature sensor, its own target and mode."""

    def __init__(self, zone: "FloorZone", sensor: str, target: float) -> None:
        self.zone = zone
        self.sensor = sensor
        self.key = "room_" + sensor.replace(".", "_")
        self.name = sensor  # replaced by the area / friendly name when the entity is added
        self.mode = "heat"  # "heat" / "off" (restored by the climate entity)
        self.target = target
        self.temperature: float | None = None
        self.calling = False
        self.entity_id: str | None = None
        self._listeners: list[Callable[[], None]] = []

    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    def notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    def update(self, hass: HomeAssistant) -> bool:
        """Read the sensor and update the call (hysteresis). True when the call changed."""
        state = hass.states.get(self.sensor)
        value = None
        if state is not None and state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            if self.sensor.startswith("climate."):
                value = _float(state.attributes.get("current_temperature"))
            else:
                value = _float(state.state)
        self.temperature = value
        before = self.calling
        if self.mode != "heat" or value is None:
            self.calling = False
        elif self.calling:
            self.calling = value < self.target
        else:
            self.calling = value <= self.target - CALL_BAND
        return self.calling != before


class FloorZone:
    """A manifold: its circulation pump and the rooms (virtual thermostats) on it."""

    def __init__(self, idx: int, name: str, pump: str, sensors: list[str], target: float,
                 supply: str = "", ret: str = "") -> None:
        self.idx = idx
        self.key = f"zone_{idx}"
        self.name = name
        self.pump = pump
        self.sensors = sensors
        self.rooms = [RoomThermostat(self, s, target) for s in sensors]
        # manifold pipe sensors (optional): slab temperature of this floor
        self.supply_sensor = supply
        self.return_sensor = ret
        self.supply_temp: float | None = None
        self.return_temp: float | None = None
        self.slab_temp: float | None = None
        self.slab_measured = None  # datetime (UTC) of the last slab reading

    def read_manifold(self, hass: HomeAssistant) -> None:
        def read(entity_id: str) -> float | None:
            state = hass.states.get(entity_id) if entity_id else None
            if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
                return None
            return _float(state.state)

        self.supply_temp = read(self.supply_sensor)
        self.return_temp = read(self.return_sensor)

    def manifold_water(self) -> float | None:
        """Mean water temperature in the manifold (supply/return average, or return)."""
        if self.supply_temp is not None and self.return_temp is not None:
            return round((self.supply_temp + self.return_temp) / 2, 1)
        return self.return_temp if self.return_temp is not None else self.supply_temp

    @property
    def calling(self) -> bool:
        return any(r.calling for r in self.rooms)

    @property
    def calling_rooms(self) -> list[RoomThermostat]:
        return [r for r in self.rooms if r.calling]

    def update(self, hass: HomeAssistant) -> list[RoomThermostat]:
        """Update every room; returns the rooms whose call changed."""
        return [r for r in self.rooms if r.update(hass)]


def build_zones(options: dict[str, Any], default_target: float) -> list[FloorZone]:
    zones = []
    for idx, (name_key, pump_key, sensors_key, supply_key, return_key) in enumerate(
        ((CONF_ZONE_1_NAME, CONF_ZONE_1_PUMP, CONF_ZONE_1_SENSORS, CONF_ZONE_1_SUPPLY, CONF_ZONE_1_RETURN),
         (CONF_ZONE_2_NAME, CONF_ZONE_2_PUMP, CONF_ZONE_2_SENSORS, CONF_ZONE_2_SUPPLY, CONF_ZONE_2_RETURN)),
        start=1,
    ):
        sensors = [s for s in (options.get(sensors_key) or []) if s]
        pump = options.get(pump_key) or ""
        if not sensors and not pump:
            continue
        name = (options.get(name_key) or "").strip() or DEFAULT_NAMES[idx - 1]
        zones.append(FloorZone(idx, name, pump, sensors, default_target,
                               options.get(supply_key) or "", options.get(return_key) or ""))
    return zones


def room_name(hass: HomeAssistant, sensor: str) -> str:
    """The sensor's area name, else its friendly name without a trailing 'temperature'."""
    try:
        entry = er.async_get(hass).async_get(sensor)
        area_id = entry.area_id if entry else None
        if area_id is None and entry is not None and entry.device_id:
            from homeassistant.helpers import device_registry as dr

            device = dr.async_get(hass).async_get(entry.device_id)
            area_id = device.area_id if device else None
        if area_id:
            area = ar.async_get(hass).async_get_area(area_id)
            if area is not None:
                return area.name
    except Exception:  # noqa: BLE001 - naming must never break setup
        pass
    state = hass.states.get(sensor)
    name = (state.attributes.get("friendly_name") if state else None) or sensor.split(".", 1)[-1]
    for suffix in (" temperature", " Temperature", " temp", " Temp"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name.strip() or sensor
