"""Daikin Altherma 3 via DCOM-LT/MB (Modbus TCP)."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import (
    CONF_FRAMING,
    CONF_SLAVE,
    DEFAULT_FRAMING,
    DEFAULT_PORT,
    DEFAULT_SLAVE,
    DOMAIN,
)
from .coordinator import DcomCoordinator
from .modbus_client import DcomClient
from .cop import CopTracker
from .forecast import HeatForecaster
from .pumps import PumpController
from .zones import build_zones
from .smart import SmartHeatingController

PLATFORMS = [
    Platform.CLIMATE,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.TIME,
    Platform.IMAGE,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = DcomClient(
        entry.data[CONF_HOST],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        entry.data.get(CONF_SLAVE, DEFAULT_SLAVE),
        entry.data.get(CONF_FRAMING, DEFAULT_FRAMING),
    )
    coordinator = DcomCoordinator(hass, entry, client)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception as err:
        await client.close()
        raise ConfigEntryNotReady(str(err)) from err

    coordinator.smart = SmartHeatingController(hass, entry, coordinator)
    coordinator.smart.start()
    coordinator.cop = CopTracker(hass, entry.options, coordinator)
    coordinator.cop.start()
    coordinator.forecast = HeatForecaster(hass, entry, coordinator)
    await coordinator.forecast.async_load()
    coordinator.forecast.start()
    coordinator.zones = build_zones(entry.options, coordinator.smart.settings.room_target)
    coordinator.pumps = PumpController(hass, entry, coordinator)
    coordinator.pumps.start()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        coordinator: DcomCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        coordinator.smart.stop()
        coordinator.cop.stop()
        await coordinator.forecast.async_stop()
        coordinator.pumps.stop()
        await coordinator.client.close()
    return unload_ok
