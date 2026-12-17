"""Config number platform for Smart PID Air Conditioner (Sunrise Saving schedule)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .config_utils import SmartPIDRuntimeEntityMixin
from .const import (
    MAX_SUNRISE_OFFSET_MIN,
    MIN_SUNRISE_OFFSET_MIN,
    STEP_SUNRISE_OFFSET_MIN,
    is_heating_type,
)
from .runtime import SmartPIDRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up config number entities for Sunrise Saving (heating types only)."""
    runtime: SmartPIDRuntime = entry.runtime_data
    if not is_heating_type(runtime.thermostat_type):
        return
    async_add_entities(
        [
            SmartPIDSunriseStartOffsetNumber(entry, runtime),
            SmartPIDSunriseEndOffsetNumber(entry, runtime),
        ],
        True,
    )


class _BaseSmartPIDConfigNumber(SmartPIDRuntimeEntityMixin, NumberEntity):
    """Base config number entity subscribed to SmartPIDRuntime."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = float(MIN_SUNRISE_OFFSET_MIN)
    _attr_native_max_value = float(MAX_SUNRISE_OFFSET_MIN)
    _attr_native_step = float(STEP_SUNRISE_OFFSET_MIN)
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime, key: str) -> None:
        self._init_runtime_entity(entry, runtime, key)


class SmartPIDSunriseStartOffsetNumber(_BaseSmartPIDConfigNumber):
    """Start offset for Sunrise Saving."""

    _attr_icon = "mdi:weather-sunset-up"

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "sunrise_saving_start_offset")

    @property
    def native_value(self) -> float:
        return self._runtime.sunrise_start_offset_min

    async def async_set_native_value(self, value: float) -> None:
        await self._runtime.async_set_sunrise_start_offset_min(value)


class SmartPIDSunriseEndOffsetNumber(_BaseSmartPIDConfigNumber):
    """End offset for Sunrise Saving."""

    _attr_icon = "mdi:weather-sunset-down"

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "sunrise_saving_end_offset")

    @property
    def native_value(self) -> float:
        return self._runtime.sunrise_end_offset_min

    async def async_set_native_value(self, value: float) -> None:
        await self._runtime.async_set_sunrise_end_offset_min(value)
