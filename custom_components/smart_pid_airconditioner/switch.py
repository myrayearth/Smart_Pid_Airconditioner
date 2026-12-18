"""Config switch platform for Smart PID Air Conditioner (Sunrise Saving)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .config_utils import SmartPIDRuntimeEntityMixin
from .const import CONF_AI_SUPPORT, is_heating_type, is_humidity_type
from .runtime import SmartPIDRuntime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up config switches for Smart PID Air Conditioner."""
    runtime: SmartPIDRuntime = entry.runtime_data
    entities: list[SwitchEntity] = [SmartPIDAutoApplySwitch(entry, runtime)]
    if is_heating_type(runtime.thermostat_type):
        entities.append(SmartPIDSunriseSavingSwitch(entry, runtime))
        entities.append(SmartPIDVentRecoverySwitch(entry, runtime))
    if not is_humidity_type(runtime.thermostat_type):
        entities.append(SmartPIDPredictiveOnSwitch(entry, runtime))
    if not runtime.is_humidity and entry.options.get(CONF_AI_SUPPORT, False):
        entities.extend([
            SmartPIDAISwitch(entry, runtime, "ai_recommendations_enabled"),
            SmartPIDAISwitch(entry, runtime, "ai_pid_enabled"),
        ])
    if entities:
        async_add_entities(entities, True)


class SmartPIDSunriseSavingSwitch(SmartPIDRuntimeEntityMixin, SwitchEntity):
    """Live toggle switch for Sunrise Saving mode on heating controllers."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        self._init_runtime_entity(entry, runtime, "sunrise_saving")

    @property
    def is_on(self) -> bool:
        return self._runtime.sunrise_saving_enabled

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        window = self._runtime.get_sunrise_saving_window()
        return {
            "sunrise_saving_active": window["active"],
            "start_offset_min": self._runtime.sunrise_start_offset_min,
            "end_offset_min": self._runtime.sunrise_end_offset_min,
            **{
                key: window[key][11:16] if window[key] else None
                for key in ("today_sunrise", "today_sunset", "effective_start", "effective_end")
            },
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._runtime.async_set_sunrise_saving_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._runtime.async_set_sunrise_saving_enabled(False)


class SmartPIDPredictiveOnSwitch(SmartPIDRuntimeEntityMixin, SwitchEntity):
    """Live toggle switch for Predictive ON (pre-heat/pre-cool) on temperature controllers."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        self._init_runtime_entity(entry, runtime, "predictive_on")

    @property
    def is_on(self) -> bool:
        return self._runtime.predictive_on_enabled

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        coasting = self._runtime.snapshot.coasting
        return {
            "predicted_preheat_drop": round(
                coasting.predict_preheat_drop(self._runtime._obs_outdoor), 4
            ),
            "effective_dead_time_min": round(coasting.get_effective_dead_time(), 2),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._runtime.async_set_predictive_on_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._runtime.async_set_predictive_on_enabled(False)


class SmartPIDVentRecoverySwitch(SmartPIDRuntimeEntityMixin, SwitchEntity):
    """Live toggle switch for post-ventilation recovery heating cap on heating controllers."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        self._init_runtime_entity(entry, runtime, "vent_recovery_control")

    @property
    def is_on(self) -> bool:
        return self._runtime.vent_recovery_control_enabled

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        vl = self._runtime.snapshot.vent_learner
        return {
            "rebound_ratio": (
                round(vl.rebound_ratio, 4) if vl.rebound_ratio is not None else None
            ),
            "vent_heat_min_per_c": (
                round(vl.vent_heat_min_per_c, 2)
                if vl.vent_heat_min_per_c is not None
                else None
            ),
            "learned_episodes": vl.total_learned_episodes,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._runtime.async_set_vent_recovery_control_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._runtime.async_set_vent_recovery_control_enabled(False)


class SmartPIDAutoApplySwitch(SmartPIDRuntimeEntityMixin, SwitchEntity):
    """Allow learned PID gains to be applied in automatic control mode."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        self._init_runtime_entity(entry, runtime, "auto_apply_pid")

    @property
    def is_on(self) -> bool:
        return self._runtime.auto_apply_pid

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._runtime.async_set_auto_apply_pid(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._runtime.async_set_auto_apply_pid(False)


class SmartPIDAISwitch(SmartPIDRuntimeEntityMixin, SwitchEntity):
    """Opt in to external recommendations or their numeric PID candidates."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime, key: str) -> None:
        self._key = key
        self._init_runtime_entity(entry, runtime, key)

    @property
    def is_on(self) -> bool:
        return bool(self._runtime.entry.options.get(self._key, False))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "last_recommendation": self._runtime.last_ai_recommendation,
            "last_applied_recommendation": self._runtime.entry.options.get("last_ai_applied"),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._runtime.async_set_ai_option(self._key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._runtime.async_set_ai_option(self._key, False)
