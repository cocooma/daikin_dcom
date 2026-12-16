"""Climate entities: combined space heating/cooling and domestic hot water."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
    PRESET_BOOST,
    PRESET_NONE,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, MAJOR_VERSION, MINOR_VERSION, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    CONTROL_LWT,
    DHW_RANGE,
    DOMAIN,
    H_DHW_BOOSTER,
    H_DHW_ONOFF,
    H_DHW_SP,
    H_LWT_COOL_SP,
    H_LWT_HEAT_SP,
    H_OPERATION_MODE,
    H_ROOM_COOL_SP,
    H_ROOM_HEAT_SP,
    H_SPACE_ONOFF,
    H_WEATHER_COOL_OFFSET,
    H_WEATHER_HEAT_OFFSET,
    H_WEATHER_MODE,
    I_BOOSTER_HEATER,
    I_COMPRESSOR,
    I_DEFROST,
    I_DHW_TEMP,
    I_LWT_PRE_PHE,
    I_OPERATION_MODE,
    I_ROOM_TEMP,
    I_THREE_WAY_VALVE,
    RANGES,
    WEATHER_DEPENDENT_MODES,
    WEATHER_OFFSET_RANGE,
)
from .coordinator import DcomCoordinator
from .entity import DcomEntity
from .zones import TARGET_MAX, TARGET_MIN, TARGET_STEP, room_name


if (MAJOR_VERSION, MINOR_VERSION) >= (2026, 11):

    class _NativeTemperature:
        """HA 2026.11+ reads the native_ temperature properties itself."""

else:

    class _NativeTemperature:
        """Older HA only knows the old names: map them to the native_ ones."""

        @property
        def temperature_unit(self) -> str:
            return self._attr_native_temperature_unit

        @property
        def current_temperature(self) -> float | None:
            return self.native_current_temperature

        @property
        def target_temperature(self) -> float | None:
            return self.native_target_temperature


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: DcomCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [DcomSpaceClimate(coordinator), DcomDhwClimate(coordinator)]
        + [DcomRoomClimate(coordinator, room, room_name(hass, room.sensor))
           for zone in coordinator.zones for room in zone.rooms]
    )


class DcomSpaceClimate(DcomEntity, _NativeTemperature, ClimateEntity):
    """Space heating + cooling in a single climate entity.

    HVAC modes map to registers 3 (operation mode) and 4 (space on/off):
      off  -> reg4 = 0
      heat -> reg3 = 1, reg4 = 1
      cool -> reg3 = 2, reg4 = 1
      auto -> reg3 = 0, reg4 = 1
    The target temperature written is the heating or cooling setpoint that is
    currently active (LWT regs 1/2 or room thermostat regs 6/7, selectable
    in the integration options).

    In LWT control with weather dependent mode active (reg 53 = 1 or 3) the
    fixed LWT setpoints are not used by the unit and the DCOM exposes no
    register for the curve-calculated setpoint. The target temperature then
    is the weather dependent setpoint offset (regs 54/55, -10..10 degC), like
    the shift shown on the Daikin user interface.
    """

    _attr_name = "Space heating/cooling"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT, HVACMode.COOL, HVACMode.AUTO]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_target_temperature_step = 1

    def __init__(self, coordinator: DcomCoordinator) -> None:
        super().__init__(coordinator, "space_climate")
        lwt = coordinator.control_mode == CONTROL_LWT
        self._heat_reg = H_LWT_HEAT_SP if lwt else H_ROOM_HEAT_SP
        self._cool_reg = H_LWT_COOL_SP if lwt else H_ROOM_COOL_SP
        self._ranges = RANGES[coordinator.control_mode]

    @property
    def available(self) -> bool:
        c = self.coordinator
        return (
            super().available
            and c.value("h", H_SPACE_ONOFF) is not None
            and c.value("h", H_OPERATION_MODE) is not None
        )

    @property
    def _cooling_active(self) -> bool:
        """True if the cooling setpoint is the relevant one right now."""
        mode = self.coordinator.value("h", H_OPERATION_MODE)
        if mode == 2:
            return True
        if mode == 1:
            return False
        return self.coordinator.value("i", I_OPERATION_MODE) == 2  # auto

    @property
    def _weather_dependent(self) -> bool:
        """True if the target is the weather dependent offset."""
        c = self.coordinator
        return (
            c.control_mode == CONTROL_LWT
            and c.value("h", H_WEATHER_MODE) in WEATHER_DEPENDENT_MODES
        )

    @property
    def _target_reg(self) -> int:
        cooling = self._cooling_active
        if self._weather_dependent:
            return H_WEATHER_COOL_OFFSET if cooling else H_WEATHER_HEAT_OFFSET
        return self._cool_reg if cooling else self._heat_reg

    @property
    def hvac_mode(self) -> HVACMode | None:
        c = self.coordinator
        if c.value("h", H_SPACE_ONOFF) == 0:
            return HVACMode.OFF
        return {0: HVACMode.AUTO, 1: HVACMode.HEAT, 2: HVACMode.COOL}.get(
            c.value("h", H_OPERATION_MODE)
        )

    @property
    def hvac_action(self) -> HVACAction | None:
        c = self.coordinator
        if self.hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        if c.value("i", I_DEFROST) == 1:
            return HVACAction.DEFROSTING
        if c.value("i", I_THREE_WAY_VALVE) == 1:  # producing DHW
            return HVACAction.IDLE
        if c.value("i", I_COMPRESSOR) == 1 or c.value("i", I_BOOSTER_HEATER) == 1:
            if c.value("i", I_OPERATION_MODE) == 2:
                return HVACAction.COOLING
            return HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def native_current_temperature(self) -> float | None:
        c = self.coordinator
        if c.control_mode == CONTROL_LWT:
            return c.temp("i", I_LWT_PRE_PHE)
        return c.temp("i", I_ROOM_TEMP)

    @property
    def native_target_temperature(self) -> float | None:
        return self.coordinator.value("h", self._target_reg)

    @property
    def _range(self) -> tuple[int, int]:
        if self._weather_dependent:
            return WEATHER_OFFSET_RANGE
        return self._ranges["cool" if self._cooling_active else "heat"]

    @property
    def min_temp(self) -> float:
        return self._range[0]

    @property
    def max_temp(self) -> float:
        return self._range[1]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        op = c.value("i", I_OPERATION_MODE)
        return {
            "active_operation": {1: "heating", 2: "cooling"}.get(op),
            "control_mode": c.control_mode,
            "weather_dependent": self._weather_dependent,
            "heating_setpoint": c.value("h", self._heat_reg),
            "cooling_setpoint": c.value("h", self._cool_reg),
            "heating_weather_offset": c.value("h", H_WEATHER_HEAT_OFFSET),
            "cooling_weather_offset": c.value("h", H_WEATHER_COOL_OFFSET),
        }

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        c = self.coordinator
        if hvac_mode == HVACMode.OFF:
            await c.async_write(H_SPACE_ONOFF, 0)
            return
        op = {HVACMode.AUTO: 0, HVACMode.HEAT: 1, HVACMode.COOL: 2}[hvac_mode]
        await c.async_write(H_OPERATION_MODE, op)
        await c.async_write(H_SPACE_ONOFF, 1)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        # negative offsets are written as two's complement by the coordinator
        await self.coordinator.async_write(self._target_reg, int(round(temp)))


class DcomDhwClimate(DcomEntity, _NativeTemperature, ClimateEntity):
    """Domestic hot water as a separate climate entity.

    off  -> DHW reheat off (reg 12 = 0)
    heat -> DHW reheat on  (reg 12 = 1)
    preset 'boost' -> DHW booster mode (reg 13)
    """

    _attr_name = "Domestic hot water"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_preset_modes = [PRESET_NONE, PRESET_BOOST]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_target_temperature_step = 1
    _attr_min_temp = DHW_RANGE[0]
    _attr_max_temp = DHW_RANGE[1]

    def __init__(self, coordinator: DcomCoordinator) -> None:
        super().__init__(coordinator, "dhw_climate")

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.value("h", H_DHW_ONOFF) is not None
        )

    @property
    def hvac_mode(self) -> HVACMode | None:
        return (
            HVACMode.HEAT
            if self.coordinator.value("h", H_DHW_ONOFF) == 1
            else HVACMode.OFF
        )

    @property
    def hvac_action(self) -> HVACAction | None:
        c = self.coordinator
        if self.hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        if c.value("i", I_THREE_WAY_VALVE) == 1 and (
            c.value("i", I_COMPRESSOR) == 1 or c.value("i", I_BOOSTER_HEATER) == 1
        ):
            return HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def native_current_temperature(self) -> float | None:
        return self.coordinator.temp("i", I_DHW_TEMP)

    @property
    def native_target_temperature(self) -> float | None:
        return self.coordinator.value("h", H_DHW_SP)

    @property
    def preset_mode(self) -> str | None:
        booster = self.coordinator.value("h", H_DHW_BOOSTER)
        if booster is None:
            return None
        return PRESET_BOOST if booster == 1 else PRESET_NONE

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self.coordinator.async_write(
            H_DHW_ONOFF, 1 if hvac_mode == HVACMode.HEAT else 0
        )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        await self.coordinator.async_write(H_DHW_SP, int(round(temp)))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self.coordinator.async_write(
            H_DHW_BOOSTER, 1 if preset_mode == PRESET_BOOST else 0
        )


class DcomRoomClimate(DcomEntity, _NativeTemperature, ClimateEntity, RestoreEntity):
    """Virtual thermostat of a room (one temperature sensor) on a floor zone.

    It calls for heat (hvac_action heating) at target - 0.3 °C, until target; that
    runs its floor's circulation pump and counts as demand for smart heating.
    """

    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_icon = "mdi:home-thermometer"
    _attr_min_temp = TARGET_MIN
    _attr_max_temp = TARGET_MAX
    _attr_target_temperature_step = TARGET_STEP

    def __init__(self, coordinator: DcomCoordinator, room, name: str) -> None:
        super().__init__(coordinator, room.key)
        self._room = room
        room.name = name
        self._attr_name = f"{name} thermostat"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            if last.state in (HVACMode.HEAT, HVACMode.OFF):
                self._room.mode = last.state
            target = last.attributes.get(ATTR_TEMPERATURE)
            if target is not None:
                try:
                    self._room.target = float(target)
                except (TypeError, ValueError):
                    pass
        self._room.entity_id = self.entity_id
        self._room.update(self.hass)
        self.async_on_remove(self._room.add_listener(self.async_write_ha_state))
        self.async_on_remove(
            async_track_state_change_event(self.hass, [self._room.sensor], self._on_sensor)
        )
        self.coordinator.smart.add_zone_entity(self.entity_id)

    async def _on_sensor(self, _event) -> None:
        if self._room.update(self.hass) and self.coordinator.pumps is not None:
            self.coordinator.pumps.request()
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return True  # virtual: independent of the Modbus connection

    @property
    def native_current_temperature(self) -> float | None:
        return self._room.temperature

    @property
    def native_target_temperature(self) -> float:
        return self._room.target

    @property
    def hvac_mode(self) -> HVACMode:
        return HVACMode(self._room.mode)

    @property
    def hvac_action(self) -> HVACAction:
        if self._room.mode == HVACMode.OFF:
            return HVACAction.OFF
        return HVACAction.HEATING if self._room.calling else HVACAction.IDLE

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        z = self._room.zone
        return {"floor": z.name, "sensor": self._room.sensor, "pump": z.pump or None}

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (t := kwargs.get(ATTR_TEMPERATURE)) is not None:
            self._room.target = float(t)
            self._changed()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self._room.mode = str(hvac_mode)
        self._changed()

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    def _changed(self) -> None:
        self._room.update(self.hass)
        self.async_write_ha_state()
        if self.coordinator.pumps is not None:
            self.coordinator.pumps.request()
        self.coordinator.smart._schedule()
