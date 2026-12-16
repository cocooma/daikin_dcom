"""Circulation pump control: the integration switches the floor circulation pumps.

One pump per floor zone (zones.py: one underfloor manifold each), any switch-like
entity (switch, input_boolean, light). Demand comes from the zone's room
thermostats (virtual, one per temperature sensor; zones.py).

A zone's pump runs when (first match is the reason):

* the controller is switched off or something is unclear -> ON (fail-safe: heat
  must always be able to reach the floor)
* evening slab charge running                        -> both pumps
* soft landing (coasting)                            -> both pumps (spread the stored heat)
* soft stop before a no-demand pause                 -> both pumps
* compressor running for space heating or cooling    -> both pumps, and for
  OVERRUN after it stops (the heat in the pipes goes into the floor)
* a room thermostat on any floor calls for heat     -> both pumps (the heat pump is
  too big for one floor: it always gets both manifolds)
* manifold sensors and no slab reading for SAMPLE_EVERY while the heat pump is
  idle                                              -> both pumps for SAMPLE_RUN (slab sample)
* idle for EXERCISE_EVERY                            -> EXERCISE_RUN (anti-seize)

With manifold supply / return sensors, a floor's slab temperature is read from the
manifold water once its pump has run SAMPLE_SETTLE with the heat pump quiet
(compressor off, after-run over); the heat pump itself is not touched.
* otherwise off.

A pump changes state at most every MIN_SWITCH (no chatter). Hot water runs
(3-way valve on the tank) don't need the floor pumps and don't start them.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import I_COMPRESSOR, I_THREE_WAY_VALVE
from .zones import FloorZone

_LOGGER = logging.getLogger(__name__)

MIN_SWITCH = timedelta(minutes=3)  # a pump changes state at most this often
OVERRUN = timedelta(minutes=10)  # keep circulating after the compressor stops
EXERCISE_EVERY = timedelta(hours=24)  # anti-seize: run an idle pump ...
EXERCISE_RUN = timedelta(minutes=3)  # ... for this long
SAMPLE_EVERY = timedelta(hours=2)  # slab sample when the last manifold reading is older
SAMPLE_RUN = timedelta(minutes=5)  # pumps run this long for a sample
SAMPLE_STARTUP = timedelta(minutes=2)  # after a (re)start: the restored readings come back first
SAMPLE_SETTLE = timedelta(minutes=3)  # pump running this long before the manifold water counts
# state check: a pump that is not in the state it was switched to (command lost, relay or
# board restarted, switched by hand) is switched again; after CHECK_RETRIES it is a fault
CHECK_GRACE = timedelta(minutes=1)  # time a command gets to show in the switch state
CHECK_RETRIES = 3  # re-sends (one per CHECK_GRACE) before a fault is raised
FAULT_RETRY = timedelta(minutes=10)  # while faulty, try again this often
UNAVAILABLE_FAULT = timedelta(minutes=5)  # switch unavailable this long -> fault


class PumpState:
    """Switching state of one zone's pump."""

    def __init__(self, zone: FloorZone) -> None:
        self.zone = zone
        self.switch = zone.pump
        self.want: bool | None = None
        self.reason = ""
        self.last_change: datetime | None = None
        self.last_on: datetime | None = None
        self.exercise_until: datetime | None = None
        self.on_since: datetime | None = None
        # state check
        self.commanded: bool | None = None  # last state we switched it to (or found it in)
        self.commanded_at: datetime | None = None
        self.retries = 0
        self.mismatch_since: datetime | None = None
        self.unavailable_since: datetime | None = None
        self.fault: str | None = None


class PumpController:
    def __init__(self, hass: HomeAssistant, entry, coordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.zones: list[PumpState] = [PumpState(z) for z in coordinator.zones if z.pump]
        self.enabled = True  # "Circulation pump control" switch (restored)
        self._comp_stopped: datetime | None = None
        self._sample_until: datetime | None = None
        self._started_at: datetime | None = None  # no slab sample until the saved readings are back
        self._comp_prev: int | None = None
        self._dhw_prev = False
        self._unsubs: list[Callable[[], None]] = []
        self._listeners: list[Callable[[], None]] = []

    @property
    def configured(self) -> bool:
        return bool(self.zones)

    # --- lifecycle -------------------------------------------------------------
    def start(self) -> None:
        if not self.zones:
            return
        self._unsubs.append(self.coordinator.async_add_listener(self._schedule))
        self._unsubs.append(async_track_time_interval(self.hass, self._tick, timedelta(minutes=1)))

    def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self._schedule()

    def request(self) -> None:
        """Re-evaluate soon (a virtual thermostat changed)."""
        if self.zones:
            self._schedule()

    @callback
    def _tick(self, _now: datetime) -> None:
        # must be a @callback: HA runs a plain function (like a lambda) in a worker thread
        self._schedule()

    @callback
    def _schedule(self) -> None:
        self.hass.async_create_task(self.async_evaluate())

    # --- helpers ---------------------------------------------------------------
    def pump_on(self, zone: PumpState) -> bool | None:
        state = self.hass.states.get(zone.switch)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        return state.state == STATE_ON

    @property
    def any_on(self) -> bool:
        """Water flows through the floor (used by the slab estimate)."""
        if not self.zones:
            return True  # pumps not managed here: assume circulation as before
        return any(self.pump_on(z) for z in self.zones)

    def _compressor(self, now: datetime) -> bool:
        """Compressor running for space heating / cooling, or within OVERRUN after."""
        c = self.coordinator
        comp = c.value("i", I_COMPRESSOR)
        dhw = c.value("i", I_THREE_WAY_VALVE) == 1
        running = comp == 1 and not dhw
        # after-run only when a space heating / cooling run ends, not a hot water run
        if self._comp_prev == 1 and comp == 0 and not self._dhw_prev:
            self._comp_stopped = now
        self._comp_prev, self._dhw_prev = comp, dhw
        if running:
            return True
        return self._comp_stopped is not None and now - self._comp_stopped < OVERRUN

    # --- the decision ----------------------------------------------------------
    async def async_evaluate(self) -> None:
        if not self.zones:
            return
        now = dt_util.utcnow()
        smart = self.coordinator.smart
        compressor = self._compressor(now)
        # all rooms first: a call on one floor runs both pumps
        for zone in self.zones:
            for room in zone.zone.update(self.hass):
                room.notify()  # the room thermostat's call changed
        calling_rooms = [r for z in self.zones for r in z.zone.calling_rooms]
        # slab sample: manifold sensors, heat pump quiet, no recent reading
        sampled = [z.zone for z in self.zones if z.zone.return_sensor or z.zone.supply_sensor]
        if self._started_at is None:
            self._started_at = now
        if (sampled and not compressor and self._sample_until is None
                and now - self._started_at >= SAMPLE_STARTUP
                and any(z.slab_measured is None or now - z.slab_measured >= SAMPLE_EVERY for z in sampled)):
            self._sample_until = now + SAMPLE_RUN
        if self._sample_until is not None and (now >= self._sample_until or compressor):
            self._sample_until = None
        for zone in self.zones:
            is_on = self.pump_on(zone)
            if is_on:
                zone.last_on = now
            calling = bool(calling_rooms)
            if not self.enabled:
                want, why = True, "pump control off: pumps left on"
            elif getattr(smart, "charge_active", False):
                want, why = True, "evening slab charge"
            elif getattr(smart, "coasting", False):
                want, why = True, "soft landing: spreading the stored heat"
            elif getattr(smart, "soft_stop_until", None) is not None:
                want, why = True, "soft stop: circulating before the heat pump goes off"
            elif compressor:
                want, why = True, "after-run" if self._comp_prev == 0 else "heat pump running"
            elif calling:
                want, why = True, "calling: " + ", ".join(
                    f"{r.name} {r.temperature:.1f} °C < {r.target:.1f} °C" for r in calling_rooms
                )
            elif self._sample_until is not None:
                want, why = True, "slab sample"
            elif zone.exercise_until is not None and now < zone.exercise_until:
                want, why = True, "anti-seize run"
            elif zone.last_on is not None and now - zone.last_on >= EXERCISE_EVERY:
                zone.exercise_until = now + EXERCISE_RUN
                want, why = True, "anti-seize run"
            else:
                want, why = False, "no demand"
            zone.reason = why
            zone.want = want
            if zone.last_on is None and is_on is False:
                zone.last_on = now  # start the idle clock at startup
            # manifold reading: pump running long enough, heat pump quiet
            if is_on and zone.on_since is None:
                zone.on_since = now
            elif not is_on:
                zone.on_since = None
            if is_on and not compressor and zone.on_since is not None and now - zone.on_since >= SAMPLE_SETTLE:
                zone.zone.read_manifold(self.hass)
                water = zone.zone.manifold_water()
                if water is not None:
                    zone.zone.slab_temp = water
                    zone.zone.slab_measured = now
            if await self._check(zone, is_on, want, why, now):
                continue
            fail_safe = want and not self.enabled
            if (not fail_safe and zone.last_change is not None
                    and now - zone.last_change < MIN_SWITCH):
                continue
            await self._switch(zone, want, why)
            zone.last_change = now
        for cb in list(self._listeners):
            cb()

    async def _check(self, zone: PumpState, is_on: bool | None, want: bool, why: str,
                     now: datetime) -> bool:
        """Compare the pump with the state it should be in.

        Returns True when nothing more is to be done for this pump in this evaluation
        (state as expected, unavailable, waiting for a command to show, or re-sent here).
        """
        name = self._name(zone)
        if is_on is None:  # switch unavailable / unknown
            if zone.unavailable_since is None:
                zone.unavailable_since = now
            elif zone.fault is None and now - zone.unavailable_since >= UNAVAILABLE_FAULT:
                await self._raise_fault(zone, f"{name} is unavailable")
            return True
        zone.unavailable_since = None
        if is_on == want:
            zone.commanded, zone.retries, zone.mismatch_since = want, 0, None
            if zone.commanded_at is None:
                zone.commanded_at = now
            if zone.fault is not None:
                await self._clear_fault(zone, f"{name} is {'on' if want else 'off'} as expected again")
            return True
        if zone.commanded != want or zone.commanded_at is None:
            return False  # a new decision: normal switching (MIN_SWITCH applies)
        # it was switched (or found) in the wanted state but is not in it now
        if now - zone.commanded_at < CHECK_GRACE:
            return True  # give the command time to show
        if zone.mismatch_since is None:
            zone.mismatch_since = now
            self._log(f"Circulation pump {name} is {'on' if is_on else 'off'}, expected "
                      f"{'on' if want else 'off'} ({why}): switching it again")
        if zone.fault is None and zone.retries >= CHECK_RETRIES:
            await self._raise_fault(
                zone, f"{name} stays {'on' if is_on else 'off'} although it was switched "
                      f"{'on' if want else 'off'} {CHECK_RETRIES + 1} times")
        if zone.fault is not None and now - zone.commanded_at < FAULT_RETRY:
            return True
        zone.retries += 1
        await self._switch(zone, want, why, quiet=True)
        return True

    async def _raise_fault(self, zone: PumpState, text: str) -> None:
        zone.fault = text
        self._log(f"Circulation pump fault: {text}")
        _LOGGER.warning("Circulation pump fault: %s", text)
        try:
            await self.hass.services.async_call(
                "persistent_notification", "create",
                {"title": "Circulation pump fault", "message": text,
                 "notification_id": f"daikin_dcom_pump_{zone.zone.key}"},
                blocking=False,
            )
        except Exception:  # noqa: BLE001
            pass

    async def _clear_fault(self, zone: PumpState, text: str) -> None:
        zone.fault = None
        self._log(f"Circulation pump fault cleared: {text}")
        try:
            await self.hass.services.async_call(
                "persistent_notification", "dismiss",
                {"notification_id": f"daikin_dcom_pump_{zone.zone.key}"}, blocking=False,
            )
        except Exception:  # noqa: BLE001
            pass

    def _log(self, text: str) -> None:
        smart = self.coordinator.smart
        if hasattr(smart, "_log"):
            smart._log(text)

    @property
    def faults(self) -> list[str]:
        return [z.fault for z in self.zones if z.fault]

    async def _switch(self, zone: PumpState, on: bool, why: str, quiet: bool = False) -> None:
        zone.commanded, zone.commanded_at = on, dt_util.utcnow()
        try:
            await self.hass.services.async_call(
                "homeassistant", "turn_on" if on else "turn_off",
                {"entity_id": zone.switch}, blocking=True,
            )
        except Exception as err:  # noqa: BLE001 - a relay problem must not stop the rest
            _LOGGER.warning("Pump control: switching %s failed: %s", zone.switch, err)
            return
        if not quiet:
            self._log(f"Circulation pump {self._name(zone)} {'on' if on else 'off'}: {why}")

    def _name(self, zone: PumpState) -> str:
        state = self.hass.states.get(zone.switch)
        return (state.attributes.get("friendly_name") if state else None) or zone.switch

    @property
    def attributes(self) -> dict[str, Any]:
        return {
            "pump_control": self.enabled,
            **{
                z.zone.key: {
                    "name": z.zone.name, "pump": z.switch, "on": self.pump_on(z), "wanted": z.want,
                    "reason": z.reason, "calling": [r.name for r in z.zone.calling_rooms],
                    "fault": z.fault, "retries": z.retries,
                    "supply": z.zone.supply_temp, "return": z.zone.return_temp, "slab": z.zone.slab_temp,
                    "slab_measured": None if z.zone.slab_measured is None
                    else dt_util.as_local(z.zone.slab_measured).strftime("%H:%M"),
                }
                for z in self.zones
            },
        }
