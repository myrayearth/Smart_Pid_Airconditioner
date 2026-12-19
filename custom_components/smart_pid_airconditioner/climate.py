"""Climate platform for Smart PID Thermostat."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.components.climate.const import (
    ATTR_FAN_MODE,
    ATTR_HUMIDITY,
    ATTR_HVAC_MODE,
    SERVICE_SET_FAN_MODE,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_TEMPERATURE,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
import homeassistant.util.dt as dt_util

from .const import (
    DOMAIN,
    ALL_FAN_MODES,
    ALL_HVAC_MODES,
    CONF_AVAILABLE_FAN_MODES,
    CONF_AVAILABLE_HVAC_MODES,
    CONF_INITIAL_TARGET_TEMP,
    CONF_MIN_TEMP,
    CONF_MAX_TEMP,
    CONF_INDOOR_SENSOR,
    CONF_KD,
    CONF_KE,
    CONF_KI,
    CONF_KP,
    CONF_MAX_I,
    CONF_OFF_TEMP_ACTION,
    CONF_OUTDOOR_SENSOR,
    CONF_PWM_DURATION,
    CONF_SAMPLE_PERIOD,
    CONF_SEC1_APPLY_TEMP,
    CONF_SEC1_APPLY_DELTA,
    CONF_SEC1_APPLY_FAN,
    CONF_SEC1_APPLY_HVAC_MODE,
    CONF_SEC1_DELTA,
    CONF_SEC1_FAN,
    CONF_SEC1_HVAC_MODE,
    CONF_SEC1_MAX,
    CONF_SEC2_APPLY_TEMP,
    CONF_SEC2_APPLY_DELTA,
    CONF_SEC2_APPLY_FAN,
    CONF_SEC2_APPLY_HVAC_MODE,
    CONF_SEC2_DELTA,
    CONF_SEC2_FAN,
    CONF_SEC2_HVAC_MODE,
    CONF_SEC2_MAX,
    CONF_SEC3_APPLY_TEMP,
    CONF_SEC3_APPLY_DELTA,
    CONF_SEC3_APPLY_FAN,
    CONF_SEC3_APPLY_HVAC_MODE,
    CONF_SEC3_DELTA,
    CONF_SEC3_FAN,
    CONF_SEC3_HVAC_MODE,
    CONF_SEC3_MAX,
    CONF_SEC4_APPLY_TEMP,
    CONF_SEC4_APPLY_DELTA,
    CONF_SEC4_APPLY_FAN,
    CONF_SEC4_APPLY_HVAC_MODE,
    CONF_SEC4_DELTA,
    CONF_SEC4_FAN,
    CONF_SEC4_HVAC_MODE,
    CONF_SYNC_SLAVE_STATE,
    CONF_TARGET_CLIMATE,
    CONF_TARGET_DEVICE,
    CONF_TARGET_DEVICE_COOL,
    CONF_TARGET_DEVICE_HEAT,
    CONF_TARGET_DEVICE_DEHUMIDITY,
    CONF_TARGET_DEVICE_HUMIDITY,
    CONF_TEMP_STEP,
    CONF_THERMOSTAT_TYPE,
    CONF_CONTROL_MODE,
    CONF_DYNAMIC_MIN_OFF_MULTIPLIER,
    CONF_KEEP_ALIVE,
    CONF_MIN_OFF_TIME,
    CONF_MIN_ON_TIME,
    CONF_OUTPUT_SAFETY,
    CONTROL_MODES,
    CONTROL_MODE_CLIMATE_DELTA,
    CONTROL_MODE_SWITCH_PWM,
    DEFAULT_AVAILABLE_FAN_MODES,
    DEFAULT_AVAILABLE_HVAC_MODES,
    DEFAULT_AVAILABLE_HUMIDITY_MODES,
    DEFAULT_DYNAMIC_MIN_OFF_MULTIPLIER,
    DEFAULT_CONTROL_MODE,
    DEFAULT_INITIAL_TARGET_TEMP,
    DEFAULT_INITIAL_TARGET_HUMIDITY,
    DEFAULT_KEEP_ALIVE,
    DEFAULT_MIN_OFF_TIME,
    DEFAULT_MIN_ON_TIME,
    DEFAULT_MIN_TEMP,
    DEFAULT_MAX_TEMP,
    DEFAULT_MIN_HUMIDITY,
    DEFAULT_MAX_HUMIDITY,
    DEFAULT_HUMIDITY_STEP,
    DEFAULT_SLAVE_MIN_HUMIDITY,
    DEFAULT_SLAVE_MAX_HUMIDITY,
    DEFAULT_KD,
    DEFAULT_KE,
    DEFAULT_KI,
    DEFAULT_KP,
    DEFAULT_MAX_I,
    DEFAULT_OFF_TEMP_ACTION,
    DEFAULT_OUTPUT_SAFETY,
    DEFAULT_PWM_DURATION,
    DEFAULT_PWM_DURATION_SWITCH,
    DEFAULT_SAMPLE_PERIOD,
    DEFAULT_SEC1_DELTA,
    DEFAULT_SEC1_FAN,
    DEFAULT_SEC1_MAX,
    DEFAULT_SEC2_DELTA,
    DEFAULT_SEC2_FAN,
    DEFAULT_SEC2_MAX,
    DEFAULT_SEC3_DELTA,
    DEFAULT_SEC3_FAN,
    DEFAULT_SEC3_MAX,
    DEFAULT_SEC4_DELTA,
    DEFAULT_SEC4_FAN,
    DEFAULT_SEC_APPLY_TEMP,
    DEFAULT_SEC_APPLY_DELTA,
    DEFAULT_SEC_APPLY_FAN,
    DEFAULT_SEC_APPLY_HVAC_MODE,
    DEFAULT_SEC_HVAC_MODE,
    DEFAULT_SLAVE_MAX_TEMP,
    DEFAULT_SLAVE_MIN_TEMP,
    DEFAULT_SYNC_SLAVE_STATE,
    DEFAULT_TAU_D,
    DEFAULT_TEMP_STEP,
    DEFAULT_THERMOSTAT_TYPE,
    FAIL_SAFE_OUTPUT,
    HYSTERESIS_BAND,
    MIN_DERIVATIVE_EVENT_DT,
    OFF_ACTION_SYNC_ONLY,
    OFF_ACTION_TURN_ON,
    OVERHEAT_LATCH_TEMP_C,
    OVERHEAT_RESET_TEMP_C,
    SUPPORTED_HVAC_MODES,
    THERMOSTAT_TYPE_COOLER,
    THERMOSTAT_TYPE_HEATER,
    THERMOSTAT_TYPE_HEAT_COOL,
    THERMOSTAT_TYPE_DEHUMIDIFIER,
    THERMOSTAT_TYPE_HUMIDIFIER,
    THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY,
    ALL_HUMIDITY_MODES,
    MODE_OFF,
    MODE_AUTO,
    MODE_HUMIDITY,
    MODE_DEHUMIDITY,
    MODE_FAN_ONLY,
    MODE_SILENT,
    CONF_SEC0_ACTION,
    CONF_SEC0_DELTA,
    CONF_SEC0_THRESHOLD,
    CONF_VENT_COOLDOWN_MIN,
    CONF_VENT_DEBOUNCE_SEC,
    CONF_VENT_LOGIC,
    CONF_VENT_MODE,
    CONF_VENT_SENSORS,
    CONF_VENT_SWITCH,
    DEFAULT_SEC0_ACTION,
    DEFAULT_SEC0_DELTA_COOL,
    DEFAULT_SEC0_DELTA_DEHUMIDIFY,
    DEFAULT_SEC0_DELTA_HEAT,
    DEFAULT_SEC0_DELTA_HUMIDIFY,
    DEFAULT_SEC0_THRESHOLD,
    DEFAULT_VENT_COOLDOWN_MIN,
    DEFAULT_VENT_DEBOUNCE_SEC,
    DEFAULT_VENT_LOGIC,
    DEFAULT_VENT_MODE,
    MIN_DWELL_ACTIVE,
    MIN_DWELL_SEC0,
    SEC0_ACTION_FAN_ONLY,
    SEC0_ACTION_OFF,
    SEC0_ACTION_SETBACK,
    CONF_MANUAL_OVERRIDE_MIN,
    CONF_MAX_RUN_MIN,
    CONF_SAFETY_REST_MIN,
    CONF_SENSOR_STALE_TIMEOUT_MIN,
    DEFAULT_MANUAL_OVERRIDE_MIN,
    DEFAULT_MAX_RUN_MIN,
    DEFAULT_SAFETY_REST_MIN,
    DEFAULT_SENSOR_STALE_TIMEOUT_MIN,
    DUAL_MIN_DEADBAND_HUMIDITY,
    DUAL_MIN_DEADBAND_TEMP,
    is_humidity_type,
    is_dual_controller,
    duration_to_seconds,
    resolve_thermostat_type,
)
from .actuator import SwitchCommandGuard
from .config_utils import (
    bounded_value,
    SmartPIDExtraStoredData,
    _normalize_temp_unit,
    async_subscribe_state_reported,
    build_device_info,
    build_ventilation_guard,
    convert_temperature_from_celsius,
    get_entry_setting,
    get_state_report_time,
    is_state_unavailable,
    normalize_temperature_value,
    parse_humidity_state,
    parse_sensor_stale_timeout_min,
    parse_temperature_state,
    resolve_sensor_stale_timeout_sec,
    run_async_on_loop,
)
from .pid_core import (
    compute_effective_min_off,
    compute_pid_step,
    determine_active_section,
    evaluate_sensor_recovery,
)
from .ventilation import VentState, VentStatus, VentilationGuard

_LOGGER = logging.getLogger(__name__)

FAN_ALIAS_MAP: dict[str, list[str]] = {
    "turbo": [
        "turbo", "max", "highest", "strong", "high", "터보", "파워", "파워풍", "강력", "3", "4", "5",
    ],
    "high": [
        "high", "max", "strong", "turbo", "강", "강풍", "3단", "3", "2",
    ],
    "medium": [
        "medium", "med", "mid", "middle", "normal", "중", "중풍", "2단", "2", "1",
    ],
    "mid": [
        "mid", "medium", "med", "middle", "normal", "중", "중풍", "2단", "2", "1",
    ],
    "med": [
        "med", "medium", "mid", "middle", "normal", "중", "중풍", "2단", "2", "1",
    ],
    "middle": [
        "middle", "medium", "med", "mid", "normal", "중", "중풍", "2단", "2", "1",
    ],
    "low": [
        "low", "min", "quiet", "silent", "soft", "약", "약풍", "미풍", "1단", "1", "0",
    ],
    "auto": [
        "auto", "smart", "automatic", "자동", "스마트", "인공지능",
    ],
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Smart PID Thermostat climate entity from a config entry."""
    thermostat_type = resolve_thermostat_type(entry)

    # If this entry is for humidifier/dehumidifier, remove any stale climate entity and exit
    if is_humidity_type(thermostat_type):
        registry = er.async_get(hass)
        old_id = registry.async_get_entity_id(
            Platform.CLIMATE, DOMAIN, f"{entry.entry_id}_thermostat"
        )
        if old_id:
            registry.async_remove(old_id)
        return

    async_add_entities([SmartPIDThermostatEntity(hass, entry)], True)


class SmartPIDThermostatEntity(ClimateEntity, RestoreEntity):
    """Smart PID Thermostat Climate Entity."""

    _attr_has_entity_name = True
    _attr_translation_key = DOMAIN
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the thermostat entity."""
        self.hass = hass
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_thermostat"
        self._attr_name = None
        self._attr_device_info = build_device_info(entry)

        # Lock to prevent concurrent calculation loops and race conditions
        self._calc_lock = asyncio.Lock()

        # Read config / options
        self._load_config()

        # Target temperature & HVAC mode
        self._target_temp: float = self._initial_target_temp
        self._attr_hvac_mode = HVACMode.OFF

        # Sensor readings & timestamps
        self._indoor_temp: float | None = None
        self._outdoor_temp: float | None = None
        self._indoor_humidity: float | None = None
        self._outdoor_humidity: float | None = None
        self._last_indoor_update: datetime | None = None
        self._last_outdoor_update: datetime | None = None

        # PID algorithm state
        self._last_calc_time: datetime | None = None
        self._last_d_calc_time: datetime | None = None
        self._prev_room_temp: float | None = None
        self._prev_room_humidity: float | None = None
        self._prev_error: float | None = None
        self._filtered_d: float = 0.0
        self._integral: float = 0.0
        self._pid_error: float | None = None
        self._pid_p: float = 0.0
        self._pid_i: float = 0.0
        self._pid_d: float = 0.0
        self._pid_e: float = 0.0
        self._pid_output: float = 0.0
        self._active_section: int = 1
        self._section_entered_at: datetime | None = None
        self._vent_status: VentStatus = VentStatus(VentState.NORMAL, False, False, 0, False)
        self._raw_target_temperature: float = self._target_temp
        self._dispatched_temperature: int | None = None
        self._dispatched_fan_mode: str | None = None
        self._last_dispatched_temp: int | None = None
        self._last_dispatched_fan_mode: str | None = None
        self._last_dispatched_section: int | None = None
        self._fail_safe_active: bool = False
        self._is_heating: bool = (self._thermostat_type in (THERMOSTAT_TYPE_HEATER, THERMOSTAT_TYPE_HUMIDIFIER))

        # PWM & Anti-Short-Cycling control state
        self._pwm_timer_cancel: CALLBACK_TYPE | None = None
        self._pwm_turn_on_cancel: CALLBACK_TYPE | None = None
        self._pwm_turn_off_cancel: CALLBACK_TYPE | None = None
        self._pwm_cycle_cancel: CALLBACK_TYPE | None = None
        self._keep_alive_cancel: CALLBACK_TYPE | None = None
        self._pwm_state: bool = False
        self._pwm_cycle_start: datetime | None = None
        self._cycle_start_time: datetime | None = None
        self._cycle_end_time: datetime | None = None
        self._cycle_turn_off_time: datetime | None = None
        self._last_switch_on_time: datetime | None = None
        self._last_switch_off_time: datetime | None = None
        self._last_switch_on_times: dict[str, datetime] = {}
        self._last_switch_off_times: dict[str, datetime] = {}
        self._last_run_durations: dict[str, float] = {}
        self._pwm_duty_cycle: float = 0.0
        self._pwm_on_time: float = 0.0
        self._pwm_cycle_accumulated_on_sec: float = 0.0
        self._pwm_cycle_segment_started_at: datetime | None = None
        self._sensor_stale_count: int = 0
        self._sensor_fault_active: bool = False
        self._sensor_recovery_first_at: datetime | None = None
        self._internal_pwm_slave_off: bool = False

        # Event tracking unsubscribers
        self._unsub_sensor_track: CALLBACK_TYPE | None = None
        self._unsub_state_reported: CALLBACK_TYPE | None = None
        self._unsub_interval_tick: CALLBACK_TYPE | None = None

        # Guard flags & Stage 4/5/11 runtime, manual override, watchdog, overheat latch
        self._runtime: Any = getattr(entry, "runtime_data", None)
        self._switch_guard = SwitchCommandGuard(hass)
        self._device_unavailable: bool = False
        self._unsub_runtime: CALLBACK_TYPE | None = None
        self._manual_override_until: datetime | None = None
        self._continuous_run_start: datetime | None = None
        self._watchdog_rest_until: datetime | None = None
        self._overheat_latched: bool = False
        self._reload_min_off_deadlines: dict[str, datetime] = {}
        self._is_dispatching: bool = False
        self._is_dispatching_hvac_mode: bool = False
        self._last_mode_change_time: datetime | None = None
        self._last_mode_dispatch_time: datetime | None = None
        self._expected_slave_mode: HVACMode | None = None
        self._shutting_down: bool = False
        self._shutdown_lock = asyncio.Lock()
        self._shutdown_done: bool = False
        self._unsub_stop_event: CALLBACK_TYPE | None = None
        self._unverified_off_devices: dict[str, float] = {}
        self._pwm_cycle_id: int = 0
        self._short_pwm_warned: bool = False

    def _run_async(self, coro) -> None:
        """Execute a coroutine safely on the Home Assistant event loop."""
        run_async_on_loop(self.hass, coro)

    def _get_setting(self, key: str, default: Any) -> Any:
        """Helper to get value from options first, then entry data, then default, checking nested sections."""
        return get_entry_setting(self._entry, key, default)

    def _load_config(self) -> None:
        """Load configuration parameters."""
        self._target_device_id: str = str(
            self._get_setting(
                CONF_TARGET_DEVICE, self._get_setting(CONF_TARGET_CLIMATE, "")
            )
        )
        self._target_device_cool_id: str = str(
            self._get_setting(CONF_TARGET_DEVICE_COOL, "")
        )
        self._target_device_heat_id: str = str(
            self._get_setting(CONF_TARGET_DEVICE_HEAT, "")
        )
        self._target_device_dehumidity_id: str = str(
            self._get_setting(CONF_TARGET_DEVICE_DEHUMIDITY, "")
        )
        self._target_device_humidity_id: str = str(
            self._get_setting(CONF_TARGET_DEVICE_HUMIDITY, "")
        )
        self._target_climate_id: str = self._target_device_id
        self._control_mode: str = str(
            self._get_setting(CONF_CONTROL_MODE, DEFAULT_CONTROL_MODE)
        )
        self._thermostat_type: str = str(
            self._get_setting(CONF_THERMOSTAT_TYPE, DEFAULT_THERMOSTAT_TYPE)
        )
        self._indoor_sensor_id: str = self._get_setting(CONF_INDOOR_SENSOR, "")
        self._outdoor_sensor_id: str = self._get_setting(CONF_OUTDOOR_SENSOR, "")

        is_hum = is_humidity_type(self._thermostat_type)
        def_initial_target = DEFAULT_INITIAL_TARGET_HUMIDITY if is_hum else DEFAULT_INITIAL_TARGET_TEMP
        def_min_temp = DEFAULT_MIN_HUMIDITY if is_hum else DEFAULT_MIN_TEMP
        def_max_temp = DEFAULT_MAX_HUMIDITY if is_hum else DEFAULT_MAX_TEMP
        def_temp_step = DEFAULT_HUMIDITY_STEP if is_hum else DEFAULT_TEMP_STEP
        def_modes = DEFAULT_AVAILABLE_HUMIDITY_MODES if is_hum else DEFAULT_AVAILABLE_HVAC_MODES

        self._min_temp: float = float(
            self._get_setting(CONF_MIN_TEMP, def_min_temp)
        )
        self._max_temp: float = float(
            self._get_setting(CONF_MAX_TEMP, def_max_temp)
        )
        initial = bounded_value(
            self._get_setting(CONF_INITIAL_TARGET_TEMP, def_initial_target),
            self._min_temp,
            self._max_temp,
        )
        self._initial_target_temp = (
            initial if initial is not None
            else max(self._min_temp, min(self._max_temp, def_initial_target))
        )
        self._temp_step: float = float(
            self._get_setting(CONF_TEMP_STEP, def_temp_step)
        )
        self._off_temp_action: str = str(
            self._get_setting(CONF_OFF_TEMP_ACTION, DEFAULT_OFF_TEMP_ACTION)
        )
        self._sync_slave_state: bool = bool(
            self._get_setting(CONF_SYNC_SLAVE_STATE, DEFAULT_SYNC_SLAVE_STATE)
        )
        self._kp: float = float(self._get_setting(CONF_KP, DEFAULT_KP))
        self._ki: float = float(self._get_setting(CONF_KI, DEFAULT_KI))
        self._max_i: float = float(self._get_setting(CONF_MAX_I, DEFAULT_MAX_I))
        self._kd: float = float(self._get_setting(CONF_KD, DEFAULT_KD))
        self._ke: float = float(self._get_setting(CONF_KE, DEFAULT_KE))
        self._min_on_time: int = duration_to_seconds(
            self._get_setting(CONF_MIN_ON_TIME, DEFAULT_MIN_ON_TIME),
            DEFAULT_MIN_ON_TIME,
        )
        self._min_off_time: int = duration_to_seconds(
            self._get_setting(CONF_MIN_OFF_TIME, DEFAULT_MIN_OFF_TIME),
            DEFAULT_MIN_OFF_TIME,
        )
        self._dynamic_min_off_multiplier: float = max(
            0.0,
            min(
                3.0,
                float(
                    self._get_setting(
                        CONF_DYNAMIC_MIN_OFF_MULTIPLIER,
                        DEFAULT_DYNAMIC_MIN_OFF_MULTIPLIER,
                    )
                ),
            ),
        )
        self._last_run_duration_sec: float = 0.0
        self._keep_alive: int = duration_to_seconds(
            self._get_setting(CONF_KEEP_ALIVE, DEFAULT_KEEP_ALIVE),
            DEFAULT_KEEP_ALIVE,
        )
        self._output_safety: float = float(
            self._get_setting(CONF_OUTPUT_SAFETY, DEFAULT_OUTPUT_SAFETY)
        )
        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            self._pwm_duration: int = duration_to_seconds(
                self._get_setting(CONF_PWM_DURATION, DEFAULT_PWM_DURATION_SWITCH),
                DEFAULT_PWM_DURATION_SWITCH,
            )
        else:
            self._pwm_duration = 0
        self._sample_period: int = int(
            self._get_setting(CONF_SAMPLE_PERIOD, DEFAULT_SAMPLE_PERIOD)
        )

        # Available modes
        self._available_hvac_modes: list[str] = list(
            self._get_setting(
                CONF_AVAILABLE_HVAC_MODES, def_modes
            )
        )
        self._available_fan_modes: list[str] = list(
            self._get_setting(
                CONF_AVAILABLE_FAN_MODES, DEFAULT_AVAILABLE_FAN_MODES
            )
        )
        if self._control_mode == CONTROL_MODE_CLIMATE_DELTA and self._target_device_id:
            slave_state = self.hass.states.get(self._target_device_id)
            if slave_state:
                if "hvac_modes" in slave_state.attributes:
                    h_modes = slave_state.attributes.get("hvac_modes")
                    if isinstance(h_modes, list) and h_modes:
                        self._available_hvac_modes = list(dict.fromkeys(str(m) for m in h_modes))
                if "fan_modes" in slave_state.attributes:
                    f_modes = slave_state.attributes.get("fan_modes")
                    if isinstance(f_modes, list) and f_modes:
                        self._available_fan_modes = list(dict.fromkeys(str(m) for m in f_modes))

        # Sections 1..4
        _sec_defaults = (
            (1, DEFAULT_SEC1_MAX, DEFAULT_SEC1_DELTA, DEFAULT_SEC1_FAN),
            (2, DEFAULT_SEC2_MAX, DEFAULT_SEC2_DELTA, DEFAULT_SEC2_FAN),
            (3, DEFAULT_SEC3_MAX, DEFAULT_SEC3_DELTA, DEFAULT_SEC3_FAN),
            (4, None, DEFAULT_SEC4_DELTA, DEFAULT_SEC4_FAN),
        )
        for idx, def_max, def_delta, def_fan in _sec_defaults:
            if def_max is not None:
                setattr(self, f"_sec{idx}_max", float(self._get_setting(f"sec{idx}_max", def_max)))
            apply_temp = bool(self._get_setting(f"sec{idx}_apply_temp", DEFAULT_SEC_APPLY_TEMP))
            setattr(self, f"_sec{idx}_apply_temp", apply_temp)
            setattr(self, f"_sec{idx}_apply_delta", apply_temp)
            setattr(self, f"_sec{idx}_delta", float(self._get_setting(f"sec{idx}_delta", def_delta)))
            setattr(self, f"_sec{idx}_apply_fan", bool(self._get_setting(f"sec{idx}_apply_fan", DEFAULT_SEC_APPLY_FAN)))
            setattr(self, f"_sec{idx}_fan", str(self._get_setting(f"sec{idx}_fan", def_fan)))
            setattr(
                self,
                f"_sec{idx}_apply_hvac_mode",
                bool(self._get_setting(f"sec{idx}_apply_hvac_mode", DEFAULT_SEC_APPLY_HVAC_MODE)),
            )
            setattr(
                self,
                f"_sec{idx}_hvac_mode",
                str(self._get_setting(f"sec{idx}_hvac_mode", DEFAULT_SEC_HVAC_MODE)),
            )

        # Section 0 (Standby / Early-Stop) settings
        self._sec0_action: str = str(
            self._get_setting(CONF_SEC0_ACTION, DEFAULT_SEC0_ACTION)
        )
        self._sec0_threshold: float = float(
            self._get_setting(CONF_SEC0_THRESHOLD, DEFAULT_SEC0_THRESHOLD)
        )
        if self._thermostat_type == THERMOSTAT_TYPE_HEATER:
            default_sec0_delta = DEFAULT_SEC0_DELTA_HEAT
        elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDIFIER:
            default_sec0_delta = DEFAULT_SEC0_DELTA_HUMIDIFY
        elif self._thermostat_type in (THERMOSTAT_TYPE_DEHUMIDIFIER, THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY):
            default_sec0_delta = DEFAULT_SEC0_DELTA_DEHUMIDIFY
        else:
            default_sec0_delta = DEFAULT_SEC0_DELTA_COOL
        self._sec0_delta: float = float(
            self._get_setting(CONF_SEC0_DELTA, default_sec0_delta)
        )

        # Ventilation Guard settings
        self._vent_guard = build_ventilation_guard(self._get_setting)

        # Stage 5: Manual override grace & safety watchdog
        self._manual_override_min: int = int(
            float(self._get_setting(CONF_MANUAL_OVERRIDE_MIN, DEFAULT_MANUAL_OVERRIDE_MIN))
        )
        self._max_run_min: int = int(
            float(self._get_setting(CONF_MAX_RUN_MIN, DEFAULT_MAX_RUN_MIN))
        )
        self._safety_rest_min: int = int(
            float(self._get_setting(CONF_SAFETY_REST_MIN, DEFAULT_SAFETY_REST_MIN))
        )
        self._sensor_stale_timeout_min: int = parse_sensor_stale_timeout_min(
            self._get_setting(
                CONF_SENSOR_STALE_TIMEOUT_MIN, DEFAULT_SENSOR_STALE_TIMEOUT_MIN
            )
        )
        self._sensor_stale_timeout_sec: float = resolve_sensor_stale_timeout_sec(
            self._sensor_stale_timeout_min, self._sample_period
        )

    @property
    def _is_active_hvac_mode(self) -> bool:
        """Return True if thermostat is in an active controlling mode."""
        mode_str = (
            self._attr_hvac_mode.value
            if hasattr(self._attr_hvac_mode, "value")
            else str(self._attr_hvac_mode)
        ).lower().strip()
        return mode_str in ("cool", "heat", "auto", "humidity", "dehumidity", "silent")

    @property
    def _active_target_device_id(self) -> str:
        """Return the active target device entity ID."""
        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            if self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                if getattr(self, "_is_heating", False):
                    return self._target_device_heat_id or self._target_device_id
                return self._target_device_cool_id or self._target_device_id
            if self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
                if getattr(self, "_is_heating", False):
                    return self._target_device_humidity_id or self._target_device_id
                return self._target_device_dehumidity_id or self._target_device_id
        return self._target_device_id

    def _inactive_target_device_id(self, active_dev: str | None = None) -> str | None:
        """Return the opposing inactive switch entity ID in dual PWM mode."""
        if self._control_mode != CONTROL_MODE_SWITCH_PWM:
            return None
        cur_active = active_dev if active_dev is not None else self._active_target_device_id
        inactive_dev: str | None = None
        if self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
            inactive_dev = (
                self._target_device_cool_id
                if getattr(self, "_is_heating", False)
                else self._target_device_heat_id
            )
        elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
            inactive_dev = (
                self._target_device_dehumidity_id
                if getattr(self, "_is_heating", False)
                else self._target_device_humidity_id
            )
        if inactive_dev and inactive_dev != cur_active:
            return inactive_dev
        return None

    @property
    def min_temp(self) -> float:
        """Return the minimum target temperature."""
        return self._min_temp

    @property
    def max_temp(self) -> float:
        """Return the maximum target temperature."""
        return self._max_temp

    @property
    def min_humidity(self) -> float | None:
        """Return the minimum target humidity."""
        if is_humidity_type(self._thermostat_type):
            return self._min_temp
        return None

    @property
    def max_humidity(self) -> float | None:
        """Return the maximum target humidity."""
        if is_humidity_type(self._thermostat_type):
            return self._max_temp
        return None

    @property
    def target_humidity(self) -> float | None:
        """Return the target humidity."""
        if is_humidity_type(self._thermostat_type):
            return self._target_temp
        return None

    @property
    def current_humidity(self) -> float | None:
        """Return the current indoor humidity."""
        return self._indoor_humidity

    @property
    def target_temperature_step(self) -> float:
        """Return the target temperature step."""
        return self._temp_step

    @property
    def native_current_temperature(self) -> float | None:
        """Return the current indoor temperature/humidity."""
        if is_humidity_type(self._thermostat_type):
            return self._indoor_humidity
        return self._indoor_temp

    @property
    def native_target_temperature(self) -> float:
        """Return the target temperature."""
        return self._target_temp

    if not hasattr(ClimateEntity, "native_temperature_unit"):
        _attr_temperature_unit = _attr_native_temperature_unit
        current_temperature = native_current_temperature
        target_temperature = native_target_temperature

    @property
    def supported_features(self) -> ClimateEntityFeature:
        """Return the list of supported features."""
        features = (
            ClimateEntityFeature.TARGET_TEMPERATURE
            | ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
        )
        if is_humidity_type(self._thermostat_type):
            features |= ClimateEntityFeature.TARGET_HUMIDITY
        if self._control_mode == CONTROL_MODE_CLIMATE_DELTA:
            features |= ClimateEntityFeature.FAN_MODE
        return features

    @property
    def hvac_modes(self) -> list[HVACMode | str]:
        """Return the list of available HVAC modes configured for this thermostat."""
        if is_humidity_type(self._thermostat_type):
            if self._control_mode == CONTROL_MODE_SWITCH_PWM:
                if self._thermostat_type == THERMOSTAT_TYPE_HUMIDIFIER:
                    return [HVACMode.OFF, MODE_HUMIDITY]
                if self._thermostat_type == THERMOSTAT_TYPE_DEHUMIDIFIER:
                    return [HVACMode.OFF, MODE_DEHUMIDITY]
                return [HVACMode.OFF, MODE_DEHUMIDITY, MODE_HUMIDITY, HVACMode.AUTO]

            modes: list[HVACMode | str] = []
            for m in self._available_hvac_modes:
                if m not in modes:
                    modes.append(m)
            if HVACMode.OFF not in modes and "off" not in modes:
                modes.append(HVACMode.OFF)
            if self._thermostat_type == THERMOSTAT_TYPE_HUMIDIFIER and MODE_HUMIDITY not in modes:
                modes.append(MODE_HUMIDITY)
            elif self._thermostat_type == THERMOSTAT_TYPE_DEHUMIDIFIER and MODE_DEHUMIDITY not in modes:
                modes.append(MODE_DEHUMIDITY)
            elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY and HVACMode.AUTO not in modes and "auto" not in modes:
                modes.append(HVACMode.AUTO)
            return modes

        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            if self._thermostat_type == THERMOSTAT_TYPE_HEATER:
                return [HVACMode.OFF, HVACMode.HEAT]
            if self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                return [HVACMode.OFF, HVACMode.COOL, HVACMode.HEAT, HVACMode.AUTO]
            return [HVACMode.OFF, HVACMode.COOL]

        modes: list[HVACMode | str] = []
        for m in self._available_hvac_modes:
            try:
                modes.append(HVACMode(m))
            except ValueError:
                if m not in modes:
                    modes.append(m)
        if HVACMode.OFF not in modes:
            modes.append(HVACMode.OFF)
        if self._thermostat_type == THERMOSTAT_TYPE_COOLER and HVACMode.COOL not in modes:
            modes.append(HVACMode.COOL)
        elif self._thermostat_type == THERMOSTAT_TYPE_HEATER and HVACMode.HEAT not in modes:
            modes.append(HVACMode.HEAT)
        elif self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL and HVACMode.AUTO not in modes:
            modes.append(HVACMode.AUTO)
        return modes

    @property
    def fan_mode(self) -> str | None:
        """Return the current fan mode (None in switch PWM mode)."""
        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            return None
        if self._dispatched_fan_mode in ("mid", "middle", "med"):
            return "medium"
        return self._dispatched_fan_mode

    @property
    def fan_modes(self) -> list[str] | None:
        """Return the list of available fan modes configured for this thermostat."""
        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            return None
        modes: list[str] = []
        for m in self._available_fan_modes:
            norm = "medium" if m in ("mid", "middle", "med") else m
            if norm not in modes:
                modes.append(norm)
        for sec_fan in (
            getattr(self, "_sec1_fan", None),
            getattr(self, "_sec2_fan", None),
            getattr(self, "_sec3_fan", None),
            getattr(self, "_sec4_fan", None),
        ):
            if sec_fan:
                norm = "medium" if sec_fan in ("mid", "middle", "med") else sec_fan
                if norm not in modes:
                    modes.append(norm)
        if self._dispatched_fan_mode:
            disp_norm = (
                "medium"
                if self._dispatched_fan_mode in ("mid", "middle", "med")
                else self._dispatched_fan_mode
            )
            if disp_norm not in modes:
                modes.append(disp_norm)
        return modes

    @property
    def hvac_action(self) -> HVACAction | None:
        """Return the current running action."""
        mode_str = (
            self._attr_hvac_mode.value
            if hasattr(self._attr_hvac_mode, "value")
            else str(self._attr_hvac_mode)
        ).lower().strip()
        if mode_str in ("off", ""):
            return HVACAction.OFF
        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            if not self._pwm_state:
                return HVACAction.IDLE
            if is_humidity_type(self._thermostat_type):
                return HVACAction.HEATING if self._is_heating else HVACAction.DRYING
            if self._thermostat_type == THERMOSTAT_TYPE_HEATER:
                return HVACAction.HEATING
            if self._thermostat_type == THERMOSTAT_TYPE_COOLER:
                return HVACAction.COOLING
            if self._is_heating:
                return HVACAction.HEATING
            return HVACAction.COOLING

        if is_humidity_type(self._thermostat_type):
            if self._pwm_duration > 0 and not self._pwm_state:
                return HVACAction.IDLE
            if self._pid_output <= 0.0:
                return HVACAction.IDLE
            return HVACAction.HEATING if self._is_heating else HVACAction.DRYING

        if self._attr_hvac_mode == HVACMode.DRY:
            return HVACAction.DRYING
        if self._attr_hvac_mode == HVACMode.FAN_ONLY:
            return HVACAction.FAN
        if self._pwm_duration > 0 and not self._pwm_state:
            return HVACAction.IDLE
        if self._pid_output <= 0.0:
            return HVACAction.IDLE
        if self._thermostat_type == THERMOSTAT_TYPE_HEATER:
            return HVACAction.HEATING
        if self._thermostat_type == THERMOSTAT_TYPE_COOLER:
            return HVACAction.COOLING
        # THERMOSTAT_TYPE_HEAT_COOL:
        if self._is_heating:
            return HVACAction.HEATING
        return HVACAction.COOLING

    def _reset_pwm_cycle_tracking(self, *, active_since: datetime | None = None) -> None:
        """Reset current PWM cycle actual ON-time accumulator."""
        self._pwm_cycle_accumulated_on_sec = 0.0
        self._pwm_cycle_segment_started_at = active_since

    def _mark_pwm_segment_on(self, started_at: datetime) -> None:
        """Start tracking an active ON segment in the current PWM cycle."""
        if self._pwm_cycle_segment_started_at is None:
            self._pwm_cycle_segment_started_at = started_at

    def _mark_pwm_segment_off(self, ended_at: datetime) -> None:
        """Close the active ON segment and add its duration to the cycle accumulator."""
        if self._pwm_cycle_segment_started_at is not None:
            self._pwm_cycle_accumulated_on_sec += max(
                0.0, (ended_at - self._pwm_cycle_segment_started_at).total_seconds()
            )
            self._pwm_cycle_segment_started_at = None

    @property
    def _pwm_actual_on_time(self) -> float:
        """Return actual accumulated switch ON seconds in the current PWM cycle."""
        total = self._pwm_cycle_accumulated_on_sec
        if self._pwm_state and self._pwm_cycle_segment_started_at is not None:
            total += max(0.0, (dt_util.utcnow() - self._pwm_cycle_segment_started_at).total_seconds())
        return round(total, 1)

    @property
    def _pwm_actual_duty_cycle(self) -> float:
        """Return actual accumulated switch ON duty (%) in the current PWM cycle."""
        pwm_duration = (
            float(self._pwm_duration)
            if self._pwm_duration > 0
            else float(DEFAULT_PWM_DURATION_SWITCH)
        )
        return round((self._pwm_actual_on_time / pwm_duration) * 100.0, 1)

    @property
    def _time_to_next_switch(self) -> int:
        """Return remaining seconds until next ON/OFF switch transition."""
        if not self._is_active_hvac_mode or self._control_mode != CONTROL_MODE_SWITCH_PWM:
            return 0
        now = dt_util.utcnow()
        if self._pwm_state:
            if self._cycle_turn_off_time is not None:
                return max(0, int((self._cycle_turn_off_time - now).total_seconds()))
            if self._cycle_end_time is not None:
                return max(0, int((self._cycle_end_time - now).total_seconds()))
        else:
            if self._cycle_end_time is not None:
                return max(0, int((self._cycle_end_time - now).total_seconds()))
        return 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return device specific state attributes."""
        attrs: dict[str, Any] = {
            "control_mode": self._control_mode,
            "thermostat_type": self._thermostat_type,
            "is_heating": self._is_heating,
            "pid_error": self._pid_error,
            "pid_p": self._pid_p,
            "pid_i": self._pid_i,
            "max_i": self._max_i,
            "pid_d": self._pid_d,
            "pid_e": self._pid_e,
            "pid_output": self._pid_output,
            "indoor_temperature": self._indoor_temp,
            "outdoor_temperature": self._outdoor_temp,
            "indoor_humidity": self._indoor_humidity,
            "outdoor_humidity": self._outdoor_humidity,
            "fail_safe_active": self._fail_safe_active,
            "overheat_latched": self._overheat_latched,
            "ventilation_state": self._vent_status.state.value,
            "ventilation_cooldown_remaining_sec": self._vent_status.cooldown_remaining_sec,
            "learning_blocked": self._vent_status.should_block_learning,
        }

        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            attrs.update(
                {
                    "pwm_duty_cycle": self._pwm_duty_cycle,
                    "pwm_on_time": self._pwm_on_time,
                    "pwm_actual_duty_cycle": self._pwm_actual_duty_cycle,
                    "pwm_actual_on_time": self._pwm_actual_on_time,
                    "pwm_duration": self._pwm_duration,
                    "min_on_time": self._min_on_time,
                    "min_off_time": self._min_off_time,
                    "switch_state": "on" if self._pwm_state else "off",
                    "time_to_next_switch": self._time_to_next_switch,
                    "active_target_device": self._active_target_device_id,
                }
            )
            if self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                attrs.update(
                    {
                        "target_device_cool": self._target_device_cool_id,
                        "target_device_heat": self._target_device_heat_id,
                    }
                )
            elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
                attrs.update(
                    {
                        "target_device_dehumidity": self._target_device_dehumidity_id,
                        "target_device_humidity": self._target_device_humidity_id,
                    }
                )
        else:
            attrs.update(
                {
                    "active_section": self._active_section,
                    "raw_target_temperature": self._raw_target_temperature,
                    "dispatched_temperature": self._dispatched_temperature,
                    "dispatched_fan_mode": self._dispatched_fan_mode,
                    "off_temp_action": self._off_temp_action,
                    "sync_slave_state": self._sync_slave_state,
                    "sec1_apply_temp": self._sec1_apply_temp,
                    "sec1_apply_delta": self._sec1_apply_delta,
                    "sec1_delta": self._sec1_delta,
                    "sec1_apply_fan": self._sec1_apply_fan,
                    "sec1_fan": self._sec1_fan,
                    "sec1_apply_hvac_mode": self._sec1_apply_hvac_mode,
                    "sec1_hvac_mode": self._sec1_hvac_mode,
                    "sec2_apply_temp": self._sec2_apply_temp,
                    "sec2_apply_delta": self._sec2_apply_delta,
                    "sec2_delta": self._sec2_delta,
                    "sec2_apply_fan": self._sec2_apply_fan,
                    "sec2_fan": self._sec2_fan,
                    "sec2_apply_hvac_mode": self._sec2_apply_hvac_mode,
                    "sec2_hvac_mode": self._sec2_hvac_mode,
                    "sec3_apply_temp": self._sec3_apply_temp,
                    "sec3_apply_delta": self._sec3_apply_delta,
                    "sec3_delta": self._sec3_delta,
                    "sec3_apply_fan": self._sec3_apply_fan,
                    "sec3_fan": self._sec3_fan,
                    "sec3_apply_hvac_mode": self._sec3_apply_hvac_mode,
                    "sec3_hvac_mode": self._sec3_hvac_mode,
                    "sec4_apply_temp": self._sec4_apply_temp,
                    "sec4_apply_delta": self._sec4_apply_delta,
                    "sec4_delta": self._sec4_delta,
                    "sec4_apply_fan": self._sec4_apply_fan,
                    "sec4_fan": self._sec4_fan,
                    "sec4_apply_hvac_mode": self._sec4_apply_hvac_mode,
                    "sec4_hvac_mode": self._sec4_hvac_mode,
                }
            )
        return attrs

    @property
    def extra_restore_state_data(self) -> SmartPIDExtraStoredData:
        """Return entity specific state data to be restored."""
        return SmartPIDExtraStoredData(
            last_switch_on_times={
                k: v.isoformat() for k, v in self._last_switch_on_times.items()
            },
            last_switch_off_times={
                k: v.isoformat() for k, v in self._last_switch_off_times.items()
            },
            active_section=self._active_section,
            integral=self._integral,
            last_run_duration_sec=self._last_run_duration_sec,
            overheat_latched=self._overheat_latched,
            last_run_durations=dict(self._last_run_durations),
        )

    def _persist_overheat_latch(self) -> None:
        """Persist overheat latch across config entry reloads in hass.data."""
        if self.hass is None:
            return
        domain_data = self.hass.data.setdefault(DOMAIN, {})
        if isinstance(domain_data, dict):
            latches = domain_data.setdefault("overheat_latched", {})
            if isinstance(latches, dict):
                latches[self._entry.entry_id] = bool(self._overheat_latched)

    async def async_added_to_hass(self) -> None:
        """Run when entity is added to Home Assistant."""
        await super().async_added_to_hass()

        restored_latch = False
        # Restore previous state if available
        old_state = await self.async_get_last_state()
        if old_state is not None:
            valid_modes = [
                (m.value if hasattr(m, "value") else str(m)) for m in self.hvac_modes
            ]
            if old_state.state in valid_modes:
                try:
                    self._attr_hvac_mode = HVACMode(old_state.state)
                except ValueError:
                    self._attr_hvac_mode = old_state.state
            old_target = old_state.attributes.get(ATTR_TEMPERATURE)
            if old_target is not None:
                if not is_humidity_type(self._thermostat_type):
                    old_unit = (
                        old_state.attributes.get("temperature_unit")
                        or old_state.attributes.get("unit_of_measurement")
                        or self._get_hass_temp_unit()
                    )
                    old_target = normalize_temperature_value(old_target, old_unit)
                restored = bounded_value(old_target, self._min_temp, self._max_temp)
                if restored is not None:
                    self._target_temp = restored
            old_fan = old_state.attributes.get(ATTR_FAN_MODE)
            if old_fan is not None:
                self._dispatched_fan_mode = str(old_fan)
            old_i = old_state.attributes.get("pid_i")
            if old_i is not None and self._is_active_hvac_mode:
                self._integral = bounded_value(old_i, -self._max_i, self._max_i) or 0.0
            if old_state.attributes.get("overheat_latched"):
                restored_latch = True

        # Restore extra stored data (protection timers, active section, integral)
        raw_extra = await self.async_get_last_extra_data()
        extra_data: SmartPIDExtraStoredData | None = None
        if isinstance(raw_extra, SmartPIDExtraStoredData):
            extra_data = raw_extra
        elif raw_extra is not None and hasattr(raw_extra, "as_dict"):
            extra_data = SmartPIDExtraStoredData.from_dict(raw_extra.as_dict())
        elif isinstance(raw_extra, Mapping):
            extra_data = SmartPIDExtraStoredData.from_dict(raw_extra)

        if extra_data is not None:
            for dev_id, ts_str in extra_data.last_switch_on_times.items():
                parsed_dt = dt_util.parse_datetime(ts_str)
                if parsed_dt is not None:
                    self._last_switch_on_times[dev_id] = parsed_dt
            for dev_id, ts_str in extra_data.last_switch_off_times.items():
                parsed_dt = dt_util.parse_datetime(ts_str)
                if parsed_dt is not None:
                    self._last_switch_off_times[dev_id] = parsed_dt
            if self._last_switch_on_times:
                self._last_switch_on_time = max(self._last_switch_on_times.values())
            if self._last_switch_off_times:
                self._last_switch_off_time = max(self._last_switch_off_times.values())
            if extra_data.active_section in (0, 1, 2, 3, 4):
                self._active_section = extra_data.active_section
            if self._is_active_hvac_mode:
                self._integral = bounded_value(extra_data.integral, -self._max_i, self._max_i) or 0.0
            self._last_run_duration_sec = max(0.0, float(extra_data.last_run_duration_sec))
            if extra_data.last_run_durations:
                self._last_run_durations.update(extra_data.last_run_durations)
            if extra_data.overheat_latched:
                restored_latch = True

        if self.hass is not None:
            domain_data = self.hass.data.get(DOMAIN)
            if isinstance(domain_data, Mapping):
                latches = domain_data.get("overheat_latched")
                if isinstance(latches, Mapping) and latches.get(self._entry.entry_id):
                    restored_latch = True
        self._overheat_latched = restored_latch
        self._persist_overheat_latch()

        # Restore reload min-off carry-over before initial calculation
        self._restore_reload_off()

        # Read initial sensor values
        self._update_sensor_values()

        # Listen for sensor and slave climate state changes
        monitored_entities = [
            s
            for s in [
                self._indoor_sensor_id,
                self._outdoor_sensor_id,
                self._target_climate_id,
                self._target_device_id,
                self._target_device_cool_id,
                self._target_device_heat_id,
                self._target_device_dehumidity_id,
                self._target_device_humidity_id,
                *self._vent_guard.tracked_entities,
            ]
            if s
        ]
        monitored_entities = list(dict.fromkeys(monitored_entities))
        if monitored_entities:
            self._unsub_sensor_track = async_track_state_change_event(
                self.hass, monitored_entities, self._async_entity_changed
            )

        # Listen for HA state_reported events (unchanged sensor heartbeat updates)
        self._unsub_state_reported = async_subscribe_state_reported(
            self.hass,
            (self._indoor_sensor_id, self._outdoor_sensor_id),
            self._async_state_reported,
        )

        # Periodic evaluation loop
        self._unsub_interval_tick = async_track_time_interval(
            self.hass,
            self._async_interval_tick,
            timedelta(seconds=self._sample_period),
        )

        if self._control_mode == CONTROL_MODE_SWITCH_PWM and self._keep_alive > 0:
            self._keep_alive_cancel = async_track_time_interval(
                self.hass,
                self._async_keep_alive_handler,
                timedelta(seconds=self._keep_alive),
            )

        if self._runtime is not None:
            self._unsub_runtime = self._runtime.subscribe(self.async_write_ha_state)

        bus = getattr(self.hass, "bus", None)
        if bus is not None:
            listen_once = getattr(bus, "async_listen_once", None)
            listen = getattr(bus, "async_listen", None)
            if callable(listen_once):
                self._unsub_stop_event = listen_once(
                    EVENT_HOMEASSISTANT_STOP, self._async_handle_hass_stop
                )
            elif callable(listen):
                self._unsub_stop_event = listen(
                    EVENT_HOMEASSISTANT_STOP, self._async_handle_hass_stop
                )

        # Initial calculation to populate P, I, D and output diagnostics immediately
        await self._async_calculate_and_control(force=True)

    @callback
    def _prepare_shutdown(self) -> None:
        """Synchronously block new ON cycles and release timers/subscriptions on shutdown."""
        self._shutting_down = True
        self._pwm_cycle_id += 1
        if self._unsub_stop_event is not None:
            self._unsub_stop_event()
            self._unsub_stop_event = None
        if self._unsub_runtime is not None:
            self._unsub_runtime()
            self._unsub_runtime = None
        if self._unsub_sensor_track:
            self._unsub_sensor_track()
            self._unsub_sensor_track = None
        if self._unsub_state_reported:
            self._unsub_state_reported()
            self._unsub_state_reported = None
        if self._unsub_interval_tick:
            self._unsub_interval_tick()
            self._unsub_interval_tick = None
        if self._keep_alive_cancel:
            self._keep_alive_cancel()
            self._keep_alive_cancel = None
        self._cancel_pwm_timers()

    @callback
    def _async_handle_hass_stop(self, _event: Event) -> None:
        """Handle Home Assistant shutdown by blocking new ONs and stopping active PWM switches."""
        self._prepare_shutdown()
        if self.hass is None:
            return
        create_task = getattr(self.hass, "async_create_task", None)
        if callable(create_task):
            create_task(self._async_shutdown_pwm(reason="hass_stop"))
        else:
            self._run_async(self._async_shutdown_pwm(reason="hass_stop"))

    async def _async_shutdown_pwm(self, *, reason: str) -> dict[str, tuple[datetime, float]]:
        """Idempotent shutdown routine shared between HA stop and entity removal."""
        self._prepare_shutdown()
        async with self._shutdown_lock:
            if self._shutdown_done and not self._unverified_off_devices:
                return {}
            shutdown_records, unverified_devices = await self._async_safe_shutdown_pwm_on_remove(
                reason=reason
            )
            self._record_reload_off(
                shutdown_records=shutdown_records,
                unverified_devices=unverified_devices,
            )
            self._shutdown_done = True
            return shutdown_records

    async def async_will_remove_from_hass(self) -> None:
        """Run when entity will be removed from Home Assistant."""
        await self._async_shutdown_pwm(reason="remove")
        parent_remove = getattr(super(), "async_will_remove_from_hass", None)
        if callable(parent_remove):
            await parent_remove()

    def _cancel_pwm_timers(self) -> None:
        """Cancel PWM running timers."""
        if hasattr(self, "_pwm_timer_cancel") and self._pwm_timer_cancel:
            self._pwm_timer_cancel()
            self._pwm_timer_cancel = None
        if hasattr(self, "_pwm_turn_off_cancel") and self._pwm_turn_off_cancel:
            self._pwm_turn_off_cancel()
            self._pwm_turn_off_cancel = None
        if hasattr(self, "_pwm_turn_on_cancel") and self._pwm_turn_on_cancel:
            self._pwm_turn_on_cancel()
            self._pwm_turn_on_cancel = None
        if hasattr(self, "_pwm_cycle_cancel") and self._pwm_cycle_cancel:
            self._pwm_cycle_cancel()
            self._pwm_cycle_cancel = None

    def _get_hass_temp_unit(self) -> Any:
        """Return Home Assistant configured temperature unit if available."""
        return getattr(
            getattr(getattr(self.hass, "config", None), "units", None),
            "temperature_unit",
            None,
        )

    def _parse_temperature(self, state_obj: Any, default_unit: Any = None) -> float | None:
        """Safely extract finite Celsius temperature from entity state or attributes."""
        unit = default_unit if default_unit is not None else self._get_hass_temp_unit()
        return parse_temperature_state(state_obj, default_unit=unit)

    @staticmethod
    def _parse_humidity(state_obj: Any) -> float | None:
        """Safely extract finite float humidity from entity state or attributes."""
        return parse_humidity_state(state_obj)

    def _update_sensor_values(self, now: datetime | None = None) -> None:
        """Read and parse sensor values from Home Assistant state machine."""
        if now is None:
            now = dt_util.utcnow()
        is_hum = is_humidity_type(self._thermostat_type)

        # Indoor sensor
        indoor_state = self.hass.states.get(self._indoor_sensor_id)
        parsed: float | None = None
        if indoor_state and indoor_state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            parsed = self._parse_humidity(indoor_state) if is_hum else self._parse_temperature(indoor_state)
            if parsed is None:
                _LOGGER.warning(
                    "Invalid indoor sensor value from %s: %s",
                    self._indoor_sensor_id,
                    indoor_state.state,
                )

        if parsed is not None:
            state_ts = get_state_report_time(indoor_state)
            prev_report_at = self._last_indoor_update
            report_at = prev_report_at
            if state_ts is not None and (report_at is None or state_ts > report_at):
                report_at = state_ts
            if report_at is None:
                report_at = now

            report_age = (now - report_at).total_seconds()
            stale_timeout_enabled = self._sensor_stale_timeout_sec > 0
            if stale_timeout_enabled and report_age > self._sensor_stale_timeout_sec:
                if not self._sensor_fault_active:
                    _LOGGER.warning(
                        "Indoor sensor %s report expired (%.0fs > %.0fs); activating fail-safe",
                        self._indoor_sensor_id,
                        report_age,
                        self._sensor_stale_timeout_sec,
                    )
                self._sensor_fault_active = True
                self._sensor_recovery_first_at = None
                self._sensor_stale_count += 1
                if is_hum:
                    self._indoor_humidity = None
                else:
                    self._indoor_temp = None
            else:
                was_fault = self._sensor_fault_active
                accept, self._sensor_fault_active, self._sensor_recovery_first_at = (
                    evaluate_sensor_recovery(
                        parsed=parsed,
                        fault_active=self._sensor_fault_active,
                        recovery_first_at=self._sensor_recovery_first_at,
                        now=now,
                        report_at=report_at if stale_timeout_enabled else None,
                    )
                )
                self._last_indoor_update = report_at
                if accept:
                    if is_hum:
                        self._indoor_humidity = parsed
                    else:
                        self._indoor_temp = parsed
                    is_new_report = prev_report_at is None or report_at > prev_report_at
                    if is_new_report or was_fault:
                        self._sensor_stale_count = 0
                else:
                    if is_hum:
                        self._indoor_humidity = None
                    else:
                        self._indoor_temp = None
        else:
            _, self._sensor_fault_active, self._sensor_recovery_first_at = (
                evaluate_sensor_recovery(
                    parsed=None,
                    fault_active=self._sensor_fault_active,
                    recovery_first_at=self._sensor_recovery_first_at,
                    now=now,
                )
            )
            self._sensor_stale_count += 1
            if is_hum:
                self._indoor_humidity = None
            else:
                self._indoor_temp = None

        # Outdoor sensor (optional feedforward)
        if self._outdoor_sensor_id:
            outdoor_state = self.hass.states.get(self._outdoor_sensor_id)
            if (
                outdoor_state
                and outdoor_state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            ):
                parsed_out = self._parse_humidity(outdoor_state) if is_hum else self._parse_temperature(outdoor_state)
                if parsed_out is not None:
                    out_ts = get_state_report_time(outdoor_state)
                    out_at = self._last_outdoor_update
                    if out_ts is not None and (out_at is None or out_ts > out_at):
                        out_at = out_ts
                    if out_at is None:
                        out_at = now
                    if self._sensor_stale_timeout_sec > 0 and (now - out_at).total_seconds() > self._sensor_stale_timeout_sec:
                        if is_hum:
                            self._outdoor_humidity = None
                        else:
                            self._outdoor_temp = None
                    else:
                        if is_hum:
                            self._outdoor_humidity = parsed_out
                        else:
                            self._outdoor_temp = parsed_out
                        self._last_outdoor_update = out_at
                else:
                    _LOGGER.debug(
                        "Unable to parse outdoor value from %s (state: %s, attributes: %s)",
                        self._outdoor_sensor_id,
                        outdoor_state.state,
                        outdoor_state.attributes,
                    )
                    if is_hum:
                        self._outdoor_humidity = None
                    else:
                        self._outdoor_temp = None
            else:
                if is_hum:
                    self._outdoor_humidity = None
                else:
                    self._outdoor_temp = None
        else:
            if is_hum:
                self._outdoor_humidity = None
            else:
                self._outdoor_temp = None

    def _is_target_device_unavailable(self) -> bool:
        """Return True if the active target device state is currently unavailable/unknown."""
        unavail = is_state_unavailable(self.hass, self._active_target_device_id)
        if unavail is not None:
            self._device_unavailable = unavail
        return self._device_unavailable

    @callback
    def _async_state_reported(self, event: Event) -> None:
        """Refresh sensor timestamps and reset stale counter on state_reported heartbeats."""
        if self.hass is None or self._shutting_down:
            return
        data = event.data if isinstance(event.data, Mapping) else {}
        entity_id = data.get(ATTR_ENTITY_ID)
        if not entity_id or entity_id not in (self._indoor_sensor_id, self._outdoor_sensor_id):
            return

        new_state = data.get("new_state") or self.hass.states.get(entity_id)
        if new_state is None or new_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return

        is_hum = is_humidity_type(self._thermostat_type)
        parsed = self._parse_humidity(new_state) if is_hum else self._parse_temperature(new_state)
        if parsed is None:
            return

        now = dt_util.utcnow()
        if entity_id == self._indoor_sensor_id:
            if self._sensor_fault_active:
                accept, self._sensor_fault_active, self._sensor_recovery_first_at = (
                    evaluate_sensor_recovery(
                        parsed=parsed,
                        fault_active=True,
                        recovery_first_at=self._sensor_recovery_first_at,
                        now=now,
                        report_at=now,
                    )
                )
                self._last_indoor_update = now
                if accept:
                    if is_hum:
                        self._indoor_humidity = parsed
                    else:
                        self._indoor_temp = parsed
                    self._sensor_stale_count = 0
            else:
                self._last_indoor_update = now
                self._sensor_stale_count = 0
                if is_hum:
                    self._indoor_humidity = parsed
                else:
                    self._indoor_temp = parsed
        elif entity_id == self._outdoor_sensor_id:
            self._last_outdoor_update = now
            if is_hum:
                self._outdoor_humidity = parsed
            else:
                self._outdoor_temp = parsed

    @callback
    def _async_entity_changed(self, event: Event) -> None:
        """Handle state change event for sensors or slave climate/switch."""
        if self.hass is None or self._shutting_down:
            return
        entity_id = event.data.get(ATTR_ENTITY_ID)

        # Immediate reaction to ventilation sensor / switch changes
        if entity_id in self._vent_guard.tracked_entities:
            self._run_async(self._async_calculate_and_control())
            return

        # Handle slave switch / climate state changes
        if entity_id in (
            self._target_device_id,
            self._target_device_cool_id,
            self._target_device_heat_id,
            self._target_device_dehumidity_id,
            self._target_device_humidity_id,
        ):
            if (
                not self._is_dispatching
                and not self._is_dispatching_hvac_mode
                and self._manual_override_min > 0
                and event.context is not None
                and event.context.user_id is not None
            ):
                self._manual_override_until = dt_util.utcnow() + timedelta(
                    minutes=self._manual_override_min
                )
                _LOGGER.info(
                    "External manual override detected on %s; pausing auto control & learning for %d min",
                    entity_id,
                    self._manual_override_min,
                )

            if self._control_mode == CONTROL_MODE_SWITCH_PWM:
                old_state = event.data.get("old_state")
                old_was_on = (
                    old_state is not None
                    and getattr(old_state, "state", None) is not None
                    and str(old_state.state).lower() == STATE_ON
                )
                new_state = event.data.get("new_state")
                cur_st = self.hass.states.get(entity_id)
                cur_lower = (
                    cur_st.state.lower()
                    if cur_st is not None and cur_st.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                    else None
                )
                if entity_id == self._active_target_device_id:
                    if new_state:
                        if new_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                            self._device_unavailable = True
                        else:
                            self._device_unavailable = False
                            was_on = self._pwm_state
                            state_low = new_state.state.lower()
                            is_on_state = state_low == STATE_ON
                            self._pwm_state = (cur_lower if cur_lower is not None else state_low) == STATE_ON
                            now_ev = dt_util.utcnow()
                            if not was_on and self._pwm_state and self._cycle_start_time is not None:
                                self._mark_pwm_segment_on(now_ev)
                            elif was_on and not self._pwm_state:
                                self._mark_pwm_segment_off(now_ev)
                            if is_on_state and cur_lower == STATE_ON:
                                last_on = self._last_switch_on_times.get(entity_id)
                                last_off = self._last_switch_off_times.get(entity_id)
                                if last_on is None or (last_off is not None and last_off >= last_on):
                                    now_on = dt_util.utcnow()
                                    self._last_switch_on_times[entity_id] = now_on
                                    self._last_switch_on_time = now_on
                            elif state_low == STATE_OFF:
                                if entity_id in self._unverified_off_devices:
                                    prior_run_dur = self._unverified_off_devices.get(
                                        entity_id, self._last_run_duration_sec
                                    )
                                    off_at = dt_util.utcnow()
                                    self._record_confirmed_off(
                                        entity_id, off_at, run_dur_override=prior_run_dur
                                    )
                                    eff = self._compute_effective_min_off(
                                        prior_run_dur, device_id=entity_id
                                    )
                                    if eff > 0:
                                        deadline = off_at + timedelta(seconds=eff)
                                        prev_dl = self._reload_min_off_deadlines.get(entity_id)
                                        if prev_dl is None or deadline > prev_dl:
                                            self._reload_min_off_deadlines[entity_id] = deadline
                                else:
                                    last_on = self._last_switch_on_times.get(entity_id)
                                    last_off = self._last_switch_off_times.get(entity_id)
                                    if cur_lower == STATE_OFF and (
                                        (last_on is not None and (last_off is None or last_on > last_off))
                                        or (old_was_on and last_off is None)
                                    ):
                                        self._record_confirmed_off(entity_id, dt_util.utcnow())
                        self.async_write_ha_state()
                elif new_state:
                    state_low = new_state.state.lower()
                    if state_low == STATE_ON and cur_lower == STATE_ON:
                        last_on = self._last_switch_on_times.get(entity_id)
                        last_off = self._last_switch_off_times.get(entity_id)
                        if last_on is None or (last_off is not None and last_off >= last_on):
                            self._last_switch_on_times[entity_id] = dt_util.utcnow()
                    if (
                        (self._thermostat_type in (THERMOSTAT_TYPE_HEAT_COOL, THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY))
                        and self._is_active_hvac_mode
                        and state_low == STATE_ON
                        and cur_lower == STATE_ON
                    ):
                        _LOGGER.warning(
                            "Inactive PWM device %s turned ON unexpectedly during active mode! Forcing it OFF to maintain separation.",
                            entity_id,
                        )
                        self._run_async(self._async_turn_off_specific_device(entity_id))
                    elif state_low == STATE_OFF:
                        if entity_id in self._unverified_off_devices:
                            prior_run_dur = self._unverified_off_devices.get(
                                entity_id, self._last_run_duration_sec
                            )
                            off_at = dt_util.utcnow()
                            self._record_confirmed_off(
                                entity_id, off_at, run_dur_override=prior_run_dur
                            )
                            eff = self._compute_effective_min_off(
                                prior_run_dur, device_id=entity_id
                            )
                            if eff > 0:
                                deadline = off_at + timedelta(seconds=eff)
                                prev_dl = self._reload_min_off_deadlines.get(entity_id)
                                if prev_dl is None or deadline > prev_dl:
                                    self._reload_min_off_deadlines[entity_id] = deadline
                        else:
                            last_on = self._last_switch_on_times.get(entity_id)
                            last_off = self._last_switch_off_times.get(entity_id)
                            if cur_lower == STATE_OFF and (
                                (last_on is not None and (last_off is None or last_on > last_off))
                                or (old_was_on and last_off is None)
                            ):
                                self._record_confirmed_off(entity_id, dt_util.utcnow())
                return

            new_state = event.data.get("new_state")
            if new_state:
                self._device_unavailable = new_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                if self._device_unavailable:
                    self.async_write_ha_state()
                    return

            if not self._sync_slave_state:
                return

            # Guard 1: Ignore if we are currently dispatching an HVAC mode command
            if self._is_dispatching_hvac_mode or self._is_dispatching:
                return

            new_state = event.data.get("new_state")
            if not new_state:
                return

            slave_mode = new_state.state
            now = dt_util.utcnow()

            # Guard 2: Ignore if slave mode matches what we commanded or expected
            expected_mode_val = (
                self._expected_slave_mode.value
                if hasattr(self._expected_slave_mode, "value")
                else str(self._expected_slave_mode)
            ) if self._expected_slave_mode is not None else None

            if expected_mode_val and slave_mode == expected_mode_val:
                self._expected_slave_mode = None
                return

            # Guard 3: Avoid loop if mode is already identical to virtual thermostat
            curr_mode_val = (
                self._attr_hvac_mode.value
                if hasattr(self._attr_hvac_mode, "value")
                else str(self._attr_hvac_mode)
            )
            if slave_mode == curr_mode_val:
                return

            # Guard 4: Grace period check (10 seconds)
            # When the thermostat was recently changed or a mode command dispatched,
            # ignore mismatching slave reports (e.g., slave still reporting OFF while turning ON)
            if self._last_mode_dispatch_time is not None:
                elapsed_dispatch = (now - self._last_mode_dispatch_time).total_seconds()
                if elapsed_dispatch < 10.0:
                    _LOGGER.debug(
                        "Ignoring slave mode '%s' during dispatch grace period (%.1fs < 10.0s)",
                        slave_mode,
                        elapsed_dispatch,
                    )
                    return
            if self._last_mode_change_time is not None:
                elapsed_change = (now - self._last_mode_change_time).total_seconds()
                if elapsed_change < 10.0:
                    _LOGGER.debug(
                        "Ignoring slave mode '%s' during mode change grace period (%.1fs < 10.0s)",
                        slave_mode,
                        elapsed_change,
                    )
                    return

            # Guard 5: Internal PWM off in climate_delta mode
            if getattr(self, "_internal_pwm_slave_off", False) and slave_mode == "off":
                _LOGGER.debug("Ignoring slave 'off' caused by internal PWM off cycle.")
                return

            # Handle external mode transition
            valid_modes = [
                (m.value if hasattr(m, "value") else str(m)) for m in self.hvac_modes
            ]
            if slave_mode in valid_modes:
                _LOGGER.info(
                    "Slave climate mode changed externally from %s to %s. Syncing virtual thermostat.",
                    self._attr_hvac_mode,
                    slave_mode,
                )
                self._run_async(
                    self._async_sync_mode_from_slave(slave_mode)
                )
            return

        # Otherwise indoor or outdoor sensor state changed
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if not new_state:
            return

        # Performance optimization: Ignore attribute-only changes (e.g. battery, rssi, linkquality)
        # if neither the state nor the temperature attribute has changed.
        if old_state and old_state.state == new_state.state:
            old_attrs = old_state.attributes
            new_attrs = new_state.attributes
            temp_attr_changed = False
            for attr in (
                "temperature",
                "native_temperature",
                "current_temperature",
                "temp",
                "target_temperature",
                "apparent_temperature",
            ):
                if attr in new_attrs and new_attrs.get(attr) != old_attrs.get(attr):
                    temp_attr_changed = True
                    break
            if not temp_attr_changed:
                return

        self._update_sensor_values()
        # Trigger calculation safely
        self._run_async(self._async_calculate_and_control())

    async def _async_sync_mode_from_slave(self, new_mode: HVACMode | str) -> None:
        """Synchronize HVAC mode from slave to virtual thermostat safely without loopback."""
        str_new_mode = (
            new_mode.value if hasattr(new_mode, "value") else str(new_mode)
        ).lower().strip()
        str_cur_mode = (
            self._attr_hvac_mode.value
            if hasattr(self._attr_hvac_mode, "value")
            else str(self._attr_hvac_mode)
        ).lower().strip() if self._attr_hvac_mode else ""

        if str_cur_mode == str_new_mode:
            return

        _LOGGER.info(
            "Syncing HVAC mode from slave (%s -> %s). Resetting PID state to 0.",
            self._attr_hvac_mode,
            new_mode,
        )
        try:
            self._attr_hvac_mode = HVACMode(str_new_mode)
        except ValueError:
            self._attr_hvac_mode = str_new_mode
        self._expected_slave_mode = self._attr_hvac_mode
        self._reset_pid_state()

        if str_new_mode == "off":
            # Calculate diagnostics without dispatching turn-off to slave again
            await self._async_calculate_and_control(force=True)
            return

        if str_new_mode in ("cool", "heat", "auto", MODE_HUMIDITY, MODE_DEHUMIDITY, MODE_SILENT):
            # Trigger calculation & temperature/fan dispatch WITHOUT calling set_hvac_mode on slave
            await self._async_calculate_and_control(force=True)
            return

        if str_new_mode in ("dry", "fan_only"):
            self.async_write_ha_state()
            return

    @callback
    def _async_interval_tick(self, now: datetime) -> None:
        """Handle periodic evaluation loop."""
        if self._shutting_down:
            return
        # Always update and calculate to keep diagnostics fresh
        self._run_async(self._async_calculate_and_control(now))

    def _reset_pid_state(self) -> None:
        """Reset PID integral, error history, and PWM state on mode transition."""
        self._integral = 0.0
        self._pid_i = 0.0
        self._prev_error = None
        self._prev_room_temp = None
        self._prev_room_humidity = None
        self._filtered_d = 0.0
        self._last_d_calc_time = None
        self._cancel_pwm_timers()
        self._pwm_state = False
        self._reset_pwm_cycle_tracking()
        self._last_dispatched_temp = None
        self._last_dispatched_fan_mode = None
        self._last_dispatched_section = None

    async def async_turn_on(self) -> None:
        """Turn the entity on (defaulting to appropriate operating mode)."""
        if self._thermostat_type == THERMOSTAT_TYPE_HEATER:
            default_mode = (
                HVACMode.HEAT
                if HVACMode.HEAT in self.hvac_modes
                else self.hvac_modes[0]
            )
        elif self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
            default_mode = (
                HVACMode.AUTO
                if HVACMode.AUTO in self.hvac_modes
                else (
                    HVACMode.COOL
                    if HVACMode.COOL in self.hvac_modes
                    else self.hvac_modes[0]
                )
            )
        elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDIFIER:
            default_mode = (
                MODE_HUMIDITY
                if MODE_HUMIDITY in self.hvac_modes
                else self.hvac_modes[0]
            )
        elif self._thermostat_type == THERMOSTAT_TYPE_DEHUMIDIFIER:
            default_mode = (
                MODE_DEHUMIDITY
                if MODE_DEHUMIDITY in self.hvac_modes
                else self.hvac_modes[0]
            )
        elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
            default_mode = (
                HVACMode.AUTO
                if HVACMode.AUTO in self.hvac_modes
                else (
                    MODE_DEHUMIDITY
                    if MODE_DEHUMIDITY in self.hvac_modes
                    else self.hvac_modes[0]
                )
            )
        else:
            default_mode = (
                HVACMode.COOL
                if HVACMode.COOL in self.hvac_modes
                else self.hvac_modes[0]
            )
        await self.async_set_hvac_mode(default_mode)

    async def async_turn_off(self) -> None:
        """Turn the entity off and immediately power off the physical device."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    def _slave_is_off_or_unavailable(self) -> bool:
        state = self.hass.states.get(self._target_climate_id)
        return state is None or state.state in (STATE_OFF, STATE_UNKNOWN, STATE_UNAVAILABLE)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode | str) -> None:
        """Set new HVAC mode."""
        str_mode = (
            hvac_mode.value if hasattr(hvac_mode, "value") else str(hvac_mode)
        ).lower().strip()
        supported_str_modes = [
            (m.value if hasattr(m, "value") else str(m)).lower().strip()
            for m in self.hvac_modes
        ]
        if str_mode not in supported_str_modes:
            _LOGGER.warning("Unsupported HVAC mode: %s", hvac_mode)
            return

        old_mode = self._attr_hvac_mode
        self._last_mode_change_time = dt_util.utcnow()

        old_mode_str = (
            old_mode.value if hasattr(old_mode, "value") else str(old_mode)
        ).lower().strip() if old_mode else ""

        # Reset PID integral and error history whenever mode changes
        if old_mode_str != str_mode:
            _LOGGER.info(
                "HVAC mode changed from %s to %s. Resetting PID state to 0.",
                old_mode,
                hvac_mode,
            )
            self._reset_pid_state()

        if str_mode == "off":
            # 1. Immediate physical device shutdown & state reset
            self._attr_hvac_mode = HVACMode.OFF
            if self._control_mode == CONTROL_MODE_SWITCH_PWM:
                await self._async_stop_pwm()
            else:
                await self._async_set_slave_hvac_mode(HVACMode.OFF)
                await self._async_calculate_and_control(force=True)
            self.async_write_ha_state()
            return

        try:
            self._attr_hvac_mode = HVACMode(str_mode)
        except ValueError:
            self._attr_hvac_mode = str_mode

        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            await self._async_calculate_and_control(force=True)
            self.async_write_ha_state()
            return

        if self._is_active_hvac_mode and self._slave_is_off_or_unavailable():
            self._update_sensor_values()
            if self._sensor_fault_active:
                await self._async_calculate_and_control(force=True)
                self.async_write_ha_state()
                return

        # Air conditioner / humidifier / dehumidity control mode
        target_domain = (
            self._target_climate_id.split(".")[0]
            if "." in self._target_climate_id
            else "climate"
        )
        if target_domain == "humidifier":
            await self._async_set_slave_hvac_mode(str_mode)
            await self._async_calculate_and_control(force=True)
            self.async_write_ha_state()
            return

        if str_mode in (MODE_HUMIDITY, MODE_DEHUMIDITY, MODE_SILENT):
            await self._async_set_slave_hvac_mode(str_mode)
            await self._async_calculate_and_control(force=True)
            return

        # Check slave supported HVAC modes
        slave_state = self.hass.states.get(self._target_climate_id)
        slave_modes = (
            slave_state.attributes.get("hvac_modes", []) if slave_state else []
        )
        slave_modes_str = [
            (m.value if hasattr(m, "value") else str(m)).lower().strip()
            for m in slave_modes
        ]

        if str_mode == "cool":
            await self._async_set_slave_hvac_mode(HVACMode.COOL)
            await self._async_calculate_and_control(force=True)
            return

        if str_mode == "heat":
            if slave_modes_str and "heat" not in slave_modes_str:
                _LOGGER.warning(
                    "Slave climate %s does not support HEAT mode",
                    self._target_climate_id,
                )
                return
            self._update_sensor_values()
            self._evaluate_overheat_latch(heating_requested=True)
            if not self._overheat_latched:
                await self._async_set_slave_hvac_mode(HVACMode.HEAT)
            await self._async_calculate_and_control(force=True)
            return

        if str_mode == "auto":
            if self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                self._update_sensor_values()
                wants_heat = (
                    self._indoor_temp < self._target_temp
                    if self._indoor_temp is not None and math.isfinite(self._indoor_temp)
                    else bool(getattr(self, "_is_heating", False))
                )
                self._evaluate_overheat_latch(heating_requested=wants_heat)
                if self._overheat_latched:
                    if not wants_heat and (not slave_modes_str or "cool" in slave_modes_str):
                        await self._async_set_slave_hvac_mode(HVACMode.COOL)
                elif slave_modes_str and "auto" not in slave_modes_str:
                    target_slave = HVACMode.HEAT if wants_heat else HVACMode.COOL
                    await self._async_set_slave_hvac_mode(target_slave)
                else:
                    await self._async_set_slave_hvac_mode(HVACMode.AUTO)
            elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
                target_slave = MODE_HUMIDITY if getattr(self, "_is_heating", False) else MODE_DEHUMIDITY
                await self._async_set_slave_hvac_mode(target_slave)
            else:
                if slave_modes_str and "auto" not in slave_modes_str:
                    _LOGGER.warning(
                        "Slave climate %s does not support AUTO mode",
                        self._target_climate_id,
                    )
                    return
                if self._mode_can_heat(HVACMode.AUTO):
                    self._update_sensor_values()
                    wants_heat = (
                        self._indoor_temp is not None
                        and math.isfinite(self._indoor_temp)
                        and self._indoor_temp < self._target_temp
                    )
                    self._evaluate_overheat_latch(heating_requested=wants_heat)
                    if not self._overheat_latched:
                        await self._async_set_slave_hvac_mode(HVACMode.AUTO)
                else:
                    await self._async_set_slave_hvac_mode(HVACMode.AUTO)
            await self._async_calculate_and_control(force=True)
            return

        if str_mode == "dry":
            if slave_modes_str and "dry" not in slave_modes_str:
                _LOGGER.warning(
                    "Slave climate %s does not support DRY mode",
                    self._target_climate_id,
                )
                return
            await self._async_set_slave_hvac_mode(HVACMode.DRY)
            int_target = int(math.floor(self._target_temp + 0.5))
            slave_min, slave_max = self._get_slave_temp_limits()
            safe_temp = max(int(slave_min), min(int(slave_max), int_target))
            await self._async_send_temperature(safe_temp)
            self.async_write_ha_state()
            return

        if str_mode == "fan_only":
            if slave_modes_str and "fan_only" not in slave_modes_str:
                _LOGGER.warning(
                    "Slave climate %s does not support FAN_ONLY mode",
                    self._target_climate_id,
                )
                return
            await self._async_set_slave_hvac_mode(HVACMode.FAN_ONLY)
            self.async_write_ha_state()
            return

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set new fan mode."""
        if self.fan_modes and fan_mode not in self.fan_modes:
            _LOGGER.warning("Unsupported fan mode: %s", fan_mode)
            return

        self._dispatched_fan_mode = fan_mode
        # Send ONLY fan mode command to slave device (without altering temperature or HVAC mode)
        await self._async_send_fan_mode(fan_mode, force=True)
        self.async_write_ha_state()

    async def async_set_humidity(self, humidity: float) -> None:
        """Set new target humidity."""
        await self.async_set_temperature(humidity=humidity)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature/humidity with immediate PID recalculation and dispatch."""
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None:
            temp = kwargs.get(ATTR_HUMIDITY)
        if temp is None:
            temp = kwargs.get("humidity")
        if temp is None:
            return

        temp = bounded_value(temp, self._min_temp, self._max_temp)
        if temp is None:
            return
        self._target_temp = temp
        self._update_sensor_values()

        # Policy handling when currently OFF
        mode_str = (
            self._attr_hvac_mode.value
            if hasattr(self._attr_hvac_mode, "value")
            else str(self._attr_hvac_mode)
        ).lower().strip()

        if mode_str == "off":
            if self._off_temp_action == OFF_ACTION_TURN_ON:
                _LOGGER.info(
                    "Target setpoint changed while OFF. Automatically turning on thermostat."
                )
                if self._thermostat_type == THERMOSTAT_TYPE_HEATER:
                    default_on_mode = (
                        HVACMode.HEAT
                        if HVACMode.HEAT in self.hvac_modes
                        else self.hvac_modes[0]
                    )
                elif self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                    default_on_mode = (
                        HVACMode.AUTO
                        if HVACMode.AUTO in self.hvac_modes
                        else (
                            HVACMode.HEAT
                            if self._indoor_temp is not None and self._target_temp > self._indoor_temp and HVACMode.HEAT in self.hvac_modes
                            else (
                                HVACMode.COOL
                                if HVACMode.COOL in self.hvac_modes
                                else self.hvac_modes[0]
                            )
                        )
                    )
                elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDIFIER:
                    default_on_mode = (
                        MODE_HUMIDITY
                        if MODE_HUMIDITY in self.hvac_modes
                        else self.hvac_modes[0]
                    )
                elif self._thermostat_type == THERMOSTAT_TYPE_DEHUMIDIFIER:
                    default_on_mode = (
                        MODE_DEHUMIDITY
                        if MODE_DEHUMIDITY in self.hvac_modes
                        else self.hvac_modes[0]
                    )
                elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
                    default_on_mode = (
                        HVACMode.AUTO
                        if HVACMode.AUTO in self.hvac_modes
                        else (
                            MODE_HUMIDITY
                            if self._indoor_humidity is not None and self._target_temp > self._indoor_humidity and MODE_HUMIDITY in self.hvac_modes
                            else (
                                MODE_DEHUMIDITY
                                if MODE_DEHUMIDITY in self.hvac_modes
                                else self.hvac_modes[0]
                            )
                        )
                    )
                else:
                    default_on_mode = (
                        HVACMode.COOL
                        if HVACMode.COOL in self.hvac_modes
                        else self.hvac_modes[0]
                    )
                await self.async_set_hvac_mode(default_on_mode)
                return

            # When OFF and sync_only:
            # 1. Recalculate PID and section mapping so diagnostics, active section,
            #    dispatched_temperature (with delta), and dispatched_fan_mode update immediately
            await self._async_calculate_and_control(force=True)

            if self._control_mode != CONTROL_MODE_SWITCH_PWM:
                # 2. Synchronize dispatched temperature with slave device only if section permits temperature control
                sec_apply_temp = self._get_section_parameters(self._active_section)[0]
                if sec_apply_temp and self._dispatched_temperature is not None:
                    await self._async_send_temperature(self._dispatched_temperature, force=True)
            self.async_write_ha_state()
            return

        # If in DRY mode, forward target temperature directly
        if self._attr_hvac_mode == HVACMode.DRY:
            int_target = int(math.floor(self._target_temp + 0.5))
            slave_min, slave_max = self._get_slave_temp_limits()
            safe_temp = max(int(slave_min), min(int(slave_max), int_target))
            self._dispatched_temperature = safe_temp
            await self._async_send_temperature(safe_temp, force=True)
            self.async_write_ha_state()
            return

        # Active operating modes (COOL, HEAT, AUTO):
        await self._async_calculate_and_control(force=True)

    def _mode_can_heat(self, mode: HVACMode | str | None) -> bool:
        """Return True if sending this mode could drive heating on the target device."""
        if is_humidity_type(self._thermostat_type) or mode is None:
            return False
        mode_str = (mode.value if hasattr(mode, "value") else str(mode)).lower().strip()
        if mode_str == "heat":
            return True
        if mode_str == "auto":
            if self._thermostat_type in (THERMOSTAT_TYPE_HEATER, THERMOSTAT_TYPE_HEAT_COOL):
                return True
            if self.hass is not None and self._target_climate_id:
                st = self.hass.states.get(self._target_climate_id)
                if st is not None and isinstance(st.attributes, Mapping):
                    h_modes = [
                        (m.value if hasattr(m, "value") else str(m)).lower().strip()
                        for m in (st.attributes.get("hvac_modes") or [])
                    ]
                    if "heat" in h_modes:
                        return True
        return False

    def _evaluate_overheat_latch(
        self,
        *,
        indoor_val: float | None = None,
        heating_requested: bool = False,
    ) -> bool:
        """Update overheat safety latch from latest temperature and persist across reload."""
        if is_humidity_type(self._thermostat_type):
            return False
        temp = self._indoor_temp if indoor_val is None else indoor_val
        if temp is not None and math.isfinite(temp):
            if self._overheat_latched and temp <= OVERHEAT_RESET_TEMP_C:
                self._overheat_latched = False
                self._persist_overheat_latch()
                _LOGGER.info(
                    "Overheat safety latch cleared on %s (indoor=%.1f°C <= %.1f°C)",
                    self._entry.title,
                    temp,
                    OVERHEAT_RESET_TEMP_C,
                )
            elif heating_requested and temp >= OVERHEAT_LATCH_TEMP_C:
                if not self._overheat_latched:
                    self._overheat_latched = True
                    self._persist_overheat_latch()
                    _LOGGER.critical(
                        "Overheat safety latch triggered on %s (indoor=%.1f°C >= %.1f°C); forcing OFF",
                        self._entry.title,
                        temp,
                        OVERHEAT_LATCH_TEMP_C,
                    )
                    try:
                        from homeassistant.components import persistent_notification

                        persistent_notification.async_create(
                            self.hass,
                            (
                                f"{self._entry.title}: 실내 온도 {temp:.1f}°C가 "
                                f"절대 과열 임계값({OVERHEAT_LATCH_TEMP_C:.1f}°C)에 도달하여 난방을 강제 정지했습니다. "
                                f"{OVERHEAT_RESET_TEMP_C:.1f}°C 이하로 내려가면 차단 래치가 해제됩니다."
                            ),
                            title="Smart PID 과열 안전 차단 알림",
                            notification_id=f"{DOMAIN}_overheat_{self._entry.entry_id}",
                        )
                    except Exception:
                        pass
        return self._overheat_latched

    def _is_physically_running(self) -> bool:
        """Return True when the physical PWM switch or slave device is actively operating."""
        if self.hass is None:
            return bool(self._pwm_state)
        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            saw_concrete = False
            for dev_id in self._pwm_device_ids():
                st = self.hass.states.get(dev_id)
                if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
                    continue
                saw_concrete = True
                if st.state.lower() == STATE_ON:
                    return True
            return False if saw_concrete else bool(self._pwm_state)

        slave_state = self.hass.states.get(self._target_climate_id)
        if slave_state is None or slave_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
            return False
        state_str = slave_state.state.lower().strip()
        if state_str in ("off", "idle"):
            return False
        if isinstance(slave_state.attributes, Mapping):
            raw_action = (
                slave_state.attributes.get("hvac_action")
                or slave_state.attributes.get("action")
            )
            if raw_action is not None and str(raw_action).strip():
                return str(raw_action).lower().strip() in (
                    "cooling",
                    "heating",
                    "drying",
                    "humidifying",
                    "preheating",
                    "defrosting",
                )
        return state_str not in ("off", "fan_only", "idle")

    def _determine_active_section(
        self,
        output: float,
        current_sec: int,
        now: datetime | None = None,
        force_sec0: bool = False,
    ) -> int:
        """Determine active section using hysteresis state machine (±1.5% deadband) and Section 0 dwell."""
        return determine_active_section(
            output=output,
            current_sec=current_sec,
            sec1_max=self._sec1_max,
            sec2_max=self._sec2_max,
            sec3_max=self._sec3_max,
            sec0_threshold=self._sec0_threshold,
            section_entered_at=self._section_entered_at,
            now=now,
            force_sec0=force_sec0,
            allow_sec0=True,
        )

    def _get_section_parameters(
        self, section: int
    ) -> tuple[bool, float, str, str, bool, bool, bool]:
        """Return apply_temp, delta, fan mode, hvac mode, apply_delta, apply_fan, apply_hvac_mode."""
        if section == 0:
            if self._sec0_action == SEC0_ACTION_FAN_ONLY:
                return (False, 0.0, "low", HVACMode.FAN_ONLY.value, False, False, True)
            if self._sec0_action == SEC0_ACTION_OFF:
                return (False, 0.0, "low", HVACMode.OFF.value, False, False, True)
            return (True, self._sec0_delta, "low", "follow", True, False, False)
        idx = section if section in (1, 2, 3) else 4
        return (
            getattr(self, f"_sec{idx}_apply_temp"),
            getattr(self, f"_sec{idx}_delta"),
            getattr(self, f"_sec{idx}_fan"),
            getattr(self, f"_sec{idx}_hvac_mode"),
            getattr(self, f"_sec{idx}_apply_delta"),
            getattr(self, f"_sec{idx}_apply_fan"),
            getattr(self, f"_sec{idx}_apply_hvac_mode"),
        )

    async def _async_calculate_and_control(
        self, now: datetime | None = None, force: bool = False
    ) -> None:
        """Run PID and Ke calculation loop, hysteresis mapping, and slave dispatch."""
        async with self._calc_lock:
            if self._shutting_down:
                return
            try:
                if now is None:
                    now = dt_util.utcnow()

                # Always read fresh sensor values on every evaluation
                self._update_sensor_values(now=now)
                self._vent_status = self._vent_guard.evaluate(self.hass, now)

                # Calculate dt (time delta in seconds) with bounds
                if self._last_calc_time is None or force:
                    dt = float(self._sample_period)
                else:
                    raw_dt = (now - self._last_calc_time).total_seconds()
                    # Bound dt between 1s and 2x sample_period to avoid integral runaway or near-zero division
                    dt = max(1.0, min(float(self._sample_period) * 2.0, raw_dt))
                self._last_calc_time = now

                is_hum = is_humidity_type(self._thermostat_type)
                indoor_val = self._indoor_humidity if is_hum else self._indoor_temp
                outdoor_val = self._outdoor_humidity if is_hum else self._outdoor_temp
                indoor_val_valid = indoor_val is not None and math.isfinite(indoor_val)

                # Fail-Safe check: Indoor sensor unavailable, invalid, or stale (3 consecutive times)
                if not indoor_val_valid or self._sensor_stale_count >= 3:
                    self._fail_safe_active = True
                    _LOGGER.warning(
                        "Fail-safe triggered: Indoor sensor (%s) unavailable, invalid, or stale (stale_count=%d)",
                        self._indoor_sensor_id,
                        self._sensor_stale_count,
                    )
                    final_output = self._output_safety if self._control_mode == CONTROL_MODE_SWITCH_PWM else FAIL_SAFE_OUTPUT
                    self._pid_error = 0.0
                    self._pid_p = 0.0
                    self._pid_i = 0.0
                    self._pid_d = 0.0
                    self._pid_e = 0.0
                    self._pid_output = round(final_output, 2)
                    str_mode = (
                        self._attr_hvac_mode.value
                        if hasattr(self._attr_hvac_mode, "value")
                        else str(self._attr_hvac_mode)
                    ).lower().strip()
                    if self._thermostat_type == THERMOSTAT_TYPE_HEATER:
                        is_heating = True
                    elif self._thermostat_type == THERMOSTAT_TYPE_COOLER:
                        is_heating = False
                    elif self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                        is_heating = (str_mode == "heat")
                    elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDIFIER:
                        is_heating = True
                    elif self._thermostat_type == THERMOSTAT_TYPE_DEHUMIDIFIER:
                        is_heating = False
                    elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
                        is_heating = (str_mode == MODE_HUMIDITY)
                    else:
                        is_heating = False
                else:
                    self._fail_safe_active = False

                    # Determine whether we are heating/humidifying or cooling/dehumidifying
                    str_mode = (
                        self._attr_hvac_mode.value
                        if hasattr(self._attr_hvac_mode, "value")
                        else str(self._attr_hvac_mode)
                    ).lower().strip()

                    if self._thermostat_type == THERMOSTAT_TYPE_COOLER:
                        is_heating = False
                    elif self._thermostat_type == THERMOSTAT_TYPE_HEATER:
                        is_heating = True
                    elif self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                        if str_mode == "auto":
                            half_db = DUAL_MIN_DEADBAND_TEMP / 2.0
                            if self._is_heating:
                                is_heating = indoor_val < (self._target_temp + half_db)
                            else:
                                is_heating = indoor_val < (self._target_temp - half_db)
                        elif str_mode == "heat":
                            is_heating = True
                        else:
                            is_heating = False
                    elif self._thermostat_type == THERMOSTAT_TYPE_DEHUMIDIFIER:
                        is_heating = False
                    elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDIFIER:
                        is_heating = True
                    elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
                        if str_mode == "auto":
                            half_db = DUAL_MIN_DEADBAND_HUMIDITY / 2.0
                            if self._is_heating:
                                is_heating = indoor_val < (self._target_temp + half_db)
                            else:
                                is_heating = indoor_val < (self._target_temp - half_db)
                        elif str_mode == MODE_HUMIDITY:
                            is_heating = True
                        else:
                            is_heating = False
                    else:
                        is_heating = False

                    # If heating/cooling direction changed in AUTO mode, reset PID integral
                    if self._is_heating != is_heating:
                        _LOGGER.info(
                            "Thermostat PID direction switched: %s -> %s. Resetting PID integral.",
                            "HEATING/HUMIDIFYING" if self._is_heating else "COOLING/DEHUMIDIFYING",
                            "HEATING/HUMIDIFYING" if is_heating else "COOLING/DEHUMIDIFYING",
                        )
                        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
                            if self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                                prev_dev = (
                                    self._target_device_heat_id
                                    if self._is_heating
                                    else self._target_device_cool_id
                                )
                                if prev_dev:
                                    await self._async_turn_off_specific_device(prev_dev)
                            elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
                                prev_dev = (
                                    self._target_device_humidity_id
                                    if self._is_heating
                                    else self._target_device_dehumidity_id
                                )
                                if prev_dev:
                                    await self._async_turn_off_specific_device(prev_dev)

                            self._cancel_pwm_timers()
                            self._cycle_start_time = None
                            self._cycle_end_time = None
                            self._cycle_turn_off_time = None
                            self._pwm_state = False
                            self._reset_pwm_cycle_tracking()

                        self._integral = 0.0
                        self._prev_error = None
                        self._prev_room_temp = None
                        self._prev_room_humidity = None
                        self._filtered_d = 0.0
                        self._last_d_calc_time = None
                    self._is_heating = is_heating

                    eff_kp, eff_ki, eff_ke = self._kp, self._ki, self._ke
                    if self._runtime is not None:
                        eff_kp, eff_ki, eff_ke, _ = self._runtime.get_effective_pid_params(
                            self._kp, self._ki, self._ke
                        )

                    prev_val = self._prev_room_humidity if is_hum else self._prev_room_temp
                    step = compute_pid_step(
                        indoor_val=indoor_val,
                        target_val=self._target_temp,
                        outdoor_val=outdoor_val,
                        has_outdoor_sensor=bool(self._outdoor_sensor_id),
                        is_heating=is_heating,
                        kp=eff_kp,
                        ki=eff_ki,
                        kd=self._runtime.get_effective_kd(self._kd) if self._runtime else self._kd,
                        ke=eff_ke,
                        max_i=self._max_i,
                        dt=dt,
                        sample_period=self._sample_period,
                        now=now,
                        force=force,
                        integral=self._integral,
                        filtered_d=self._filtered_d,
                        last_d_calc_time=self._last_d_calc_time,
                        prev_val=prev_val,
                        freeze_integral=(self._vent_status.should_pause_control or self._active_section == 0),
                        per_minute_integral=True,
                    )
                    error = step.error
                    p_term = step.p_term
                    i_term = step.i_term
                    d_term = step.d_term
                    e_term = step.e_term
                    final_output = step.final_output
                    self._integral = step.integral
                    self._filtered_d = step.filtered_d
                    self._last_d_calc_time = step.last_d_calc_time
                    if is_hum:
                        self._prev_room_humidity = step.prev_val
                    else:
                        self._prev_room_temp = step.prev_val
                    self._prev_error = error

                    # Store diagnostics
                    self._pid_error = round(error, 2)
                    self._pid_p = round(p_term, 2)
                    self._pid_i = round(i_term, 2)
                    self._pid_d = round(d_term, 2)
                    self._pid_e = round(e_term, 2)
                    self._pid_output = round(final_output, 2)

                # Stage 11: Absolute overheat safety latch for heating controllers
                is_heating_direction = (not is_hum) and (
                    self._thermostat_type == THERMOSTAT_TYPE_HEATER
                    or (self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL and is_heating)
                )
                if not is_hum and indoor_val_valid:
                    self._evaluate_overheat_latch(
                        indoor_val=indoor_val,
                        heating_requested=is_heating_direction,
                    )
                overheat_blocking = self._overheat_latched and is_heating_direction

                # Stage 5: Manual Override & Safety Watchdog evaluation (physical run state)
                manual_override_active = (
                    self._manual_override_until is not None
                    and now < self._manual_override_until
                )
                if self._manual_override_until is not None and now >= self._manual_override_until:
                    self._manual_override_until = None

                watchdog_resting = (
                    self._watchdog_rest_until is not None
                    and now < self._watchdog_rest_until
                )
                if self._watchdog_rest_until is not None and now >= self._watchdog_rest_until:
                    self._watchdog_rest_until = None
                    self._continuous_run_start = None

                is_currently_running = (
                    self._is_active_hvac_mode
                    and not overheat_blocking
                    and not watchdog_resting
                    and self._is_physically_running()
                )
                if is_currently_running:
                    if self._continuous_run_start is None:
                        self._continuous_run_start = now
                    elif (
                        self._max_run_min > 0
                        and (now - self._continuous_run_start).total_seconds()
                        >= self._max_run_min * 60.0
                    ):
                        _LOGGER.warning(
                            "Safety watchdog triggered after %d min continuous run; resting for %d min",
                            self._max_run_min,
                            self._safety_rest_min,
                        )
                        self._watchdog_rest_until = now + timedelta(minutes=self._safety_rest_min)
                        self._continuous_run_start = None
                        watchdog_resting = True
                else:
                    self._continuous_run_start = None

                sensor_valid = (
                    not self._fail_safe_active
                    and not self._sensor_fault_active
                    and indoor_val_valid
                )
                early_stop_pred = (
                    self._runtime.get_early_stop_prediction()
                    if self._runtime is not None
                    else 0.0
                )
                sunrise_saving_active = (
                    self._runtime.is_sunrise_saving_active()
                    if self._runtime is not None and self._is_heating
                    else False
                )
                vent_recovery_cap = bool(
                    self._is_heating
                    and self._runtime is not None
                    and self._runtime.should_cap_vent_recovery_heating()
                )
                early_stop_triggered = sensor_valid and (
                    (
                        early_stop_pred > 0.0
                        and self._pid_error is not None
                        and self._pid_error <= early_stop_pred
                    )
                    or (
                        sunrise_saving_active
                        and self._pid_error is not None
                        and self._pid_error <= max(0.0, early_stop_pred)
                    )
                    or vent_recovery_cap
                )

                preheat_margin = (
                    self._runtime.get_predictive_on_margin()
                    if (
                        self._runtime is not None
                        and sensor_valid
                        and not is_currently_running
                        and not overheat_blocking
                        and not early_stop_triggered
                        and not watchdog_resting
                        and not self._vent_status.should_pause_control
                        and not manual_override_active
                        and not sunrise_saving_active
                    )
                    else 0.0
                )
                predictive_on_triggered = (
                    sensor_valid
                    and preheat_margin > 0.0
                    and self._pid_error is not None
                    and (self._pid_error + preheat_margin) > 0.0
                )

                def _report_obs(is_act: bool, u_eff: float) -> None:
                    if self._runtime is not None:
                        self._runtime.update_observation(
                            indoor_val=indoor_val,
                            outdoor_val=outdoor_val,
                            target_val=self._target_temp,
                            u_effort=u_eff,
                            is_active=is_act,
                            is_heating=self._is_heating,
                            vent_status=self._vent_status,
                            manual_override=manual_override_active,
                            device_unavailable=self._is_target_device_unavailable(),
                            early_stop_active=early_stop_triggered,
                        )

                if overheat_blocking:
                    final_output = 0.0
                    self._pid_output = 0.0
                    if self._control_mode == CONTROL_MODE_SWITCH_PWM:
                        await self._async_stop_pwm()
                    else:
                        self._active_section = 0
                        self._last_dispatched_section = 0
                        self._pwm_state = False
                        await self._async_set_slave_hvac_mode(HVACMode.OFF)
                    _report_obs(False, 0.0)
                    return

                if watchdog_resting and self._is_active_hvac_mode:
                    if self._control_mode == CONTROL_MODE_SWITCH_PWM:
                        await self._async_stop_pwm()
                    else:
                        self._active_section = 0
                        self._last_dispatched_section = 0
                        self._section_entered_at = now
                        self._pwm_state = False
                        await self._async_set_slave_hvac_mode(HVACMode.OFF)
                    _report_obs(False, 0.0)
                    return

                # Branch for switch PWM mode (no climate sections / delta / fan)
                if self._control_mode == CONTROL_MODE_SWITCH_PWM:
                    if manual_override_active:
                        running = self._is_physically_running()
                        _report_obs(running, 1.0 if running else 0.0)
                        self.async_write_ha_state()
                        return
                    if (
                        self._is_active_hvac_mode
                        and not self._vent_status.should_pause_control
                        and not watchdog_resting
                        and not early_stop_triggered
                    ):
                        await self._async_start_pwm_cycle(
                            force=force,
                            predictive_on_boost=predictive_on_triggered,
                        )
                    else:
                        await self._async_stop_pwm()
                    _report_obs(self._pwm_state, 1.0 if self._pwm_state else 0.0)
                    self.async_write_ha_state()
                    return

                # A fallback output may sustain an active slave, never start an idle one.
                if self._fail_safe_active and self._slave_is_off_or_unavailable():
                    if self._active_section != 0 or self._section_entered_at is None:
                        self._section_entered_at = now
                    self._active_section = 0
                    self._last_dispatched_section = None
                    _report_obs(False, 0.0)
                    self.async_write_ha_state()
                    return

                # Section and Hysteresis mapping (including Section 0 standby, ventilation pause, watchdog & early-stop)
                prev_section = self._active_section
                force_sec0 = (
                    self._vent_status.should_pause_control
                    or watchdog_resting
                    or (
                        early_stop_triggered
                        and self._section_entered_at is not None
                        and (now - self._section_entered_at).total_seconds() >= MIN_DWELL_ACTIVE
                    )
                )
                new_section = self._determine_active_section(
                    final_output,
                    self._active_section,
                    now=now,
                    force_sec0=force_sec0,
                )
                if new_section != prev_section or self._section_entered_at is None:
                    self._section_entered_at = now
                section_changed = (self._last_dispatched_section != new_section)
                self._active_section = new_section
                (
                    sec_apply_temp,
                    sec_delta,
                    sec_fan,
                    sec_hvac_mode,
                    apply_delta,
                    apply_fan,
                    apply_hvac_mode,
                ) = self._get_section_parameters(new_section)

                # 1. Delta & Target Temperature handling:
                if apply_delta:
                    effective_delta = sec_delta
                else:
                    effective_delta = 0.0

                raw_slave_temp = self._target_temp + effective_delta
                self._raw_target_temperature = round(raw_slave_temp, 2)
                int_slave_temp = int(math.floor(raw_slave_temp + 0.5))
                slave_min_temp, slave_max_temp = self._get_slave_temp_limits()
                safe_slave_temp = max(
                    int(slave_min_temp), min(int(slave_max_temp), int_slave_temp)
                )
                self._dispatched_temperature = safe_slave_temp

                # 2. HVAC Mode handling:
                if apply_hvac_mode and sec_hvac_mode and sec_hvac_mode != "follow":
                    try:
                        target_slave_mode = HVACMode(sec_hvac_mode)
                    except ValueError:
                        target_slave_mode = self._attr_hvac_mode
                else:
                    target_slave_mode = self._attr_hvac_mode

                final_can_heat = self._mode_can_heat(target_slave_mode)
                if final_can_heat and self._evaluate_overheat_latch(
                    indoor_val=indoor_val if indoor_val_valid else None,
                    heating_requested=True,
                ):
                    final_output = 0.0
                    self._pid_output = 0.0
                    self._active_section = 0
                    self._last_dispatched_section = 0
                    self._pwm_state = False
                    await self._async_set_slave_hvac_mode(HVACMode.OFF)
                    _report_obs(False, 0.0)
                    return

                # 3. Fan Mode handling:
                matched_fan = self._match_slave_fan_mode(sec_fan)
                if apply_fan and matched_fan:
                    self._dispatched_fan_mode = matched_fan

                # Dispatch control commands to slave climate entity
                if self._is_active_hvac_mode and not manual_override_active:
                    # Active PID control: dispatch according to section parameters
                    _LOGGER.info(
                        "PID active: section %d (output=%.1f%%). Dispatched temp: %s °C (target: %.1f °C, delta: %.1f °C, apply_temp: %s), Dispatched fan: %s (apply_fan: %s)",
                        new_section,
                        final_output,
                        safe_slave_temp,
                        self._target_temp,
                        effective_delta,
                        sec_apply_temp,
                        self._dispatched_fan_mode,
                        apply_fan,
                    )
                    await self._async_dispatch_control(
                        safe_slave_temp,
                        matched_fan,
                        final_output,
                        target_slave_mode,
                        apply_temp=sec_apply_temp,
                        apply_delta=apply_delta,
                        apply_fan=apply_fan,
                        apply_hvac_mode=apply_hvac_mode,
                        force=force or section_changed,
                        section_changed=section_changed,
                    )
                    self._last_dispatched_section = new_section
                else:
                    _LOGGER.debug(
                        "Thermostat not active (%s): active section %d, dispatched temp %s °C (apply_temp: %s), dispatched fan %s (apply_fan: %s)",
                        self._attr_hvac_mode,
                        new_section,
                        safe_slave_temp,
                        sec_apply_temp,
                        self._dispatched_fan_mode,
                        apply_fan,
                    )

                _report_obs(
                    self._is_active_hvac_mode and new_section != 0 and not self._vent_status.should_pause_control,
                    final_output / 100.0 if (self._is_active_hvac_mode and new_section != 0) else 0.0,
                )

            except Exception as err:
                _LOGGER.exception("Unexpected error in calculation and control: %s", err)
            finally:
                self.async_write_ha_state()

    def _get_slave_temp_limits(self) -> tuple[float, float]:
        """Fetch temperature/humidity bounds supported by slave device normalized to internal units."""
        slave_state = self.hass.states.get(self._target_climate_id)
        is_hum = is_humidity_type(self._thermostat_type)
        dev_min = DEFAULT_SLAVE_MIN_HUMIDITY if is_hum else DEFAULT_SLAVE_MIN_TEMP
        dev_max = DEFAULT_SLAVE_MAX_HUMIDITY if is_hum else DEFAULT_SLAVE_MAX_TEMP
        if slave_state:
            slave_unit = None
            if not is_hum and isinstance(slave_state.attributes, Mapping):
                slave_unit = (
                    slave_state.attributes.get("temperature_unit")
                    or slave_state.attributes.get("unit_of_measurement")
                    or self._get_hass_temp_unit()
                )
            val_min = slave_state.attributes.get("min_humidity" if is_hum else "min_temp")
            if val_min is None and is_hum:
                val_min = slave_state.attributes.get("min_temp")
            if val_min is not None:
                if is_hum:
                    try:
                        dev_min = float(val_min)
                    except (ValueError, TypeError):
                        dev_min = DEFAULT_SLAVE_MIN_HUMIDITY
                else:
                    norm_min = normalize_temperature_value(val_min, slave_unit)
                    dev_min = norm_min if norm_min is not None else DEFAULT_SLAVE_MIN_TEMP

            val_max = slave_state.attributes.get("max_humidity" if is_hum else "max_temp")
            if val_max is None and is_hum:
                val_max = slave_state.attributes.get("max_temp")
            if val_max is not None:
                if is_hum:
                    try:
                        dev_max = float(val_max)
                    except (ValueError, TypeError):
                        dev_max = DEFAULT_SLAVE_MAX_HUMIDITY
                else:
                    norm_max = normalize_temperature_value(val_max, slave_unit)
                    dev_max = norm_max if norm_max is not None else DEFAULT_SLAVE_MAX_TEMP

        return dev_min, dev_max

    def _get_slave_current_temp_c(self, slave_state: Any, target_domain: str) -> float | None:
        """Read slave setpoint attribute normalized to internal °C (or %RH)."""
        if not slave_state:
            return None
        if target_domain == "humidifier":
            raw = slave_state.attributes.get("humidity")
            try:
                return float(raw) if raw is not None else None
            except (ValueError, TypeError):
                return None
        raw = slave_state.attributes.get(ATTR_TEMPERATURE)
        if raw is None:
            return None
        if is_humidity_type(self._thermostat_type):
            try:
                return float(raw)
            except (ValueError, TypeError):
                return None
        slave_unit = (
            slave_state.attributes.get("temperature_unit")
            or slave_state.attributes.get("unit_of_measurement")
            or self._get_hass_temp_unit()
        )
        return normalize_temperature_value(raw, slave_unit)

    def _match_slave_fan_mode(self, requested_fan: str) -> str:
        """Match requested fan mode to slave device's supported fan_modes."""
        slave_state = self.hass.states.get(self._target_climate_id)
        if not slave_state:
            return requested_fan

        supported_modes = slave_state.attributes.get("fan_modes")
        if not supported_modes or not isinstance(supported_modes, list):
            return requested_fan

        supported_str_modes = [str(m) for m in supported_modes]

        # 1. Exact match
        if requested_fan in supported_str_modes:
            return requested_fan

        # 2. Case-insensitive match
        req_lower = requested_fan.lower().strip()
        for mode in supported_str_modes:
            if mode.lower().strip() == req_lower:
                return mode

        # 3. Alias / keyword mapping using module constant
        candidates = FAN_ALIAS_MAP.get(req_lower, [req_lower])
        # Pass 3a: Exact candidate match
        for cand in candidates:
            cand_lower = cand.lower().strip()
            for mode in supported_str_modes:
                if cand_lower == mode.lower().strip():
                    return mode

        # Pass 3b: Substring candidate match (min length 2 to avoid single char mismatches)
        for cand in candidates:
            cand_lower = cand.lower().strip()
            if len(cand_lower) < 2:
                continue
            for mode in supported_str_modes:
                target_mode_lower = mode.lower().strip()
                if (
                    cand_lower in target_mode_lower
                    or target_mode_lower in cand_lower
                ):
                    return mode

        # 4. Fallback to requested_fan directly so the command is actually sent
        return requested_fan

    async def _async_set_slave_hvac_mode(self, mode: HVACMode | str) -> None:
        """Call climate.set_hvac_mode or humidifier.turn_on/off on the slave device only when mode actually changes."""
        target_domain = (
            self._target_climate_id.split(".")[0]
            if "." in self._target_climate_id
            else "climate"
        )
        target_mode_str = (
            mode.value if hasattr(mode, "value") else str(mode)
        ).lower().strip()

        slave_state = self.hass.states.get(self._target_climate_id)
        current_slave_state = (
            slave_state.state.lower().strip()
            if slave_state and slave_state.state
            else ""
        )

        if target_domain == "humidifier":
            if target_mode_str == "off":
                if current_slave_state == "off":
                    return
                service = SERVICE_TURN_OFF
            else:
                if current_slave_state == "on":
                    return
                service = SERVICE_TURN_ON
            self._is_dispatching = True
            try:
                await self.hass.services.async_call(
                    "humidifier",
                    service,
                    {ATTR_ENTITY_ID: self._target_climate_id},
                    blocking=True,
                )
            except Exception as err:
                _LOGGER.error("Failed to set humidifier %s to %s: %s", self._target_climate_id, service, err)
            finally:
                self._is_dispatching = False
            return

        slave_modes = (
            slave_state.attributes.get("hvac_modes", []) if slave_state else []
        )
        slave_modes_str = [
            (m.value if hasattr(m, "value") else str(m)).lower().strip()
            for m in slave_modes
        ]

        effective_mode = target_mode_str
        if slave_modes_str and target_mode_str not in slave_modes_str:
            if target_mode_str == MODE_DEHUMIDITY:
                if "dry" in slave_modes_str:
                    effective_mode = "dry"
                elif "cool" in slave_modes_str:
                    effective_mode = "cool"
            elif target_mode_str == MODE_HUMIDITY:
                if "heat" in slave_modes_str:
                    effective_mode = "heat"
            elif target_mode_str == MODE_SILENT:
                if "fan_only" in slave_modes_str:
                    effective_mode = "fan_only"

        if current_slave_state == effective_mode:
            _LOGGER.debug(
                "Slave climate %s is already in %s mode; skipping mode change.",
                self._target_climate_id,
                effective_mode,
            )
            return

        if not is_humidity_type(self._thermostat_type) and effective_mode in ("heat", "auto"):
            if self._mode_can_heat(effective_mode):
                self._evaluate_overheat_latch(heating_requested=(effective_mode == "heat"))
                if self._overheat_latched:
                    _LOGGER.warning(
                        "Blocked slave %s HVAC mode '%s' because overheat latch is active",
                        self._target_climate_id,
                        effective_mode,
                    )
                    return

        was_dispatching = self._is_dispatching
        self._is_dispatching = True
        self._is_dispatching_hvac_mode = True
        try:
            self._expected_slave_mode = HVACMode(effective_mode)
        except ValueError:
            self._expected_slave_mode = None
        self._last_mode_dispatch_time = dt_util.utcnow()
        try:
            _LOGGER.info(
                "Setting slave %s HVAC mode to: %s",
                self._target_climate_id,
                effective_mode,
            )
            await self.hass.services.async_call(
                "climate",
                SERVICE_SET_HVAC_MODE,
                {
                    ATTR_ENTITY_ID: self._target_climate_id,
                    ATTR_HVAC_MODE: effective_mode,
                },
                blocking=True,
            )
        except Exception as err:
            _LOGGER.error(
                "Failed to set slave HVAC mode to %s: %s", effective_mode, err
            )
        finally:
            self._is_dispatching = was_dispatching
            self._is_dispatching_hvac_mode = False

    async def _async_dispatch_control(
        self,
        slave_temp: int,
        fan_mode: str,
        output: float,
        target_mode: HVACMode | None = None,
        apply_temp: bool = True,
        apply_delta: bool = True,
        apply_fan: bool = True,
        apply_hvac_mode: bool = True,
        force: bool = False,
        section_changed: bool = False,
    ) -> None:
        """Dispatch temperature, fan speed, and handle PWM or inverter continuous mode."""
        self._is_dispatching = True
        try:
            if target_mode is None:
                if self._thermostat_type == THERMOSTAT_TYPE_HEATER:
                    target_mode = HVACMode.HEAT
                elif self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                    target_mode = (
                        HVACMode.HEAT if getattr(self, "_is_heating", False) else HVACMode.COOL
                    )
                elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDIFIER:
                    target_mode = MODE_HUMIDITY
                elif self._thermostat_type == THERMOSTAT_TYPE_DEHUMIDIFIER:
                    target_mode = MODE_DEHUMIDITY
                elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
                    target_mode = (
                        MODE_HUMIDITY if getattr(self, "_is_heating", False) else MODE_DEHUMIDITY
                    )
                else:
                    target_mode = HVACMode.COOL
            elif (
                target_mode == HVACMode.AUTO
                and self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL
            ):
                slave_state = self.hass.states.get(self._target_climate_id)
                slave_modes = (
                    slave_state.attributes.get("hvac_modes", []) if slave_state else []
                )
                if (
                    slave_modes
                    and HVACMode.AUTO not in slave_modes
                    and HVACMode.AUTO.value not in slave_modes
                ):
                    target_mode = (
                        HVACMode.HEAT
                        if getattr(self, "_is_heating", False)
                        else HVACMode.COOL
                    )
            elif (
                (target_mode == HVACMode.AUTO or target_mode == "auto")
                and self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY
            ):
                target_mode = (
                    MODE_HUMIDITY
                    if getattr(self, "_is_heating", False)
                    else MODE_DEHUMIDITY
                )

            target_domain = (
                self._target_climate_id.split(".")[0]
                if "." in self._target_climate_id
                else "climate"
            )

            has_sent_command = False

            async def _delay_before_command() -> None:
                nonlocal has_sent_command
                if not has_sent_command:
                    if section_changed:
                        _LOGGER.debug("Section changed -> waiting 1.0s before first command")
                        await asyncio.sleep(1.0)
                    has_sent_command = True
                else:
                    _LOGGER.debug("Multiple commands -> waiting 0.5s between commands")
                    await asyncio.sleep(0.5)

            if target_domain == "humidifier":
                self._cancel_pwm_timers()
                self._pwm_state = True
                slave_state = self.hass.states.get(self._target_climate_id)
                if slave_state and slave_state.state != STATE_ON:
                    await _delay_before_command()
                    await self._async_set_slave_hvac_mode("on")
                if apply_temp:
                    current_slave_temp = (
                        slave_state.attributes.get("humidity") if slave_state else None
                    )
                    is_same_as_slave = (current_slave_temp == slave_temp)
                    is_same_as_last = (self._last_dispatched_temp == slave_temp)
                    if force or not (is_same_as_slave and is_same_as_last):
                        await _delay_before_command()
                        await self._async_send_temperature(slave_temp, force=force)
                return

            async def _ensure_slave_mode(mode: HVACMode | str) -> bool:
                if not apply_hvac_mode:
                    return False

                self._internal_pwm_slave_off = False
                slave_state = self.hass.states.get(self._target_climate_id)
                current_slave_state = (
                    slave_state.state.lower().strip()
                    if slave_state and slave_state.state
                    else ""
                )
                target_mode_str = (
                    mode.value if hasattr(mode, "value") else str(mode)
                ).lower().strip()

                if current_slave_state == target_mode_str:
                    _LOGGER.debug(
                        "Slave %s mode (%s) unchanged; skipping mode service call.",
                        self._target_climate_id,
                        target_mode_str,
                    )
                    return False

                await _delay_before_command()
                await self._async_set_slave_hvac_mode(mode)
                return True

            async def _dispatch_setpoints(force_call: bool = False) -> None:
                if apply_fan and fan_mode:
                    matched_fan = self._match_slave_fan_mode(fan_mode)
                    slave_state = self.hass.states.get(self._target_climate_id)
                    current_slave_fan = (
                        slave_state.attributes.get(ATTR_FAN_MODE)
                        if slave_state
                        else None
                    )
                    is_same_as_slave = (
                        current_slave_fan is not None
                        and str(current_slave_fan).lower().strip()
                        == str(matched_fan).lower().strip()
                    )
                    is_same_as_last = (
                        self._last_dispatched_fan_mode is not None
                        and str(self._last_dispatched_fan_mode).lower().strip()
                        == str(matched_fan).lower().strip()
                    )
                    if force_call or not (is_same_as_slave and is_same_as_last):
                        await _delay_before_command()
                        await self._async_send_fan_mode(fan_mode, force=force_call)

                if apply_temp:
                    slave_state = self.hass.states.get(self._target_climate_id)
                    current_slave_temp = self._get_slave_current_temp_c(
                        slave_state, target_domain
                    )
                    is_same_as_slave = (
                        current_slave_temp is not None
                        and math.isclose(
                            current_slave_temp, float(slave_temp), rel_tol=0.0, abs_tol=0.1
                        )
                    )
                    is_same_as_last = (self._last_dispatched_temp == slave_temp)
                    if force_call or not (is_same_as_slave and is_same_as_last):
                        await _delay_before_command()
                        await self._async_send_temperature(slave_temp, force=force_call)

            # Continuous Inverter Dispatch (Keep slave HVAC mode active; do NOT shut off on low output)
            self._cancel_pwm_timers()
            self._pwm_state = True
            await _ensure_slave_mode(target_mode)
            target_mode_str = (
                target_mode.value if hasattr(target_mode, "value") else str(target_mode)
            ).lower()
            if target_mode_str not in ("off", HVACMode.OFF.value):
                await _dispatch_setpoints(force_call=force)
        finally:
            self._is_dispatching = False

    async def _async_send_temperature(
        self, slave_temp: int, force: bool = False
    ) -> bool:
        """Send target temperature or humidity only when value changes. Returns True if command sent."""
        target_domain = (
            self._target_climate_id.split(".")[0]
            if "." in self._target_climate_id
            else "climate"
        )
        slave_state = self.hass.states.get(self._target_climate_id)
        current_slave_temp = self._get_slave_current_temp_c(slave_state, target_domain)

        # Update dispatched_temperature tracker (always internal °C or %RH)
        self._dispatched_temperature = slave_temp

        is_same_as_slave = (
            current_slave_temp is not None
            and math.isclose(current_slave_temp, float(slave_temp), rel_tol=0.0, abs_tol=0.1)
        )
        is_same_as_last = (self._last_dispatched_temp == slave_temp)

        # Avoid redundant call if slave already has this temperature and was previously dispatched
        if not force and is_same_as_slave and is_same_as_last:
            return False

        was_dispatching = self._is_dispatching
        self._is_dispatching = True
        try:
            if target_domain == "humidifier":
                _LOGGER.info(
                    "Setting slave humidifier humidity to %d %% (slave prev: %s, last dispatched: %s, entity: %s)",
                    slave_temp,
                    current_slave_temp,
                    self._last_dispatched_temp,
                    self._target_climate_id,
                )
                await self.hass.services.async_call(
                    "humidifier",
                    "set_humidity",
                    {
                        ATTR_ENTITY_ID: self._target_climate_id,
                        "humidity": slave_temp,
                    },
                    blocking=True,
                )
            else:
                sys_unit = self._get_hass_temp_unit()
                norm_unit = _normalize_temp_unit(sys_unit)
                if not is_humidity_type(self._thermostat_type) and norm_unit in ("F", "K"):
                    outgoing_temp: int | float = round(
                        convert_temperature_from_celsius(float(slave_temp), sys_unit), 1
                    )
                else:
                    outgoing_temp = int(slave_temp)
                _LOGGER.info(
                    "Setting slave temperature to %s (internal %d °C, slave prev: %s, last dispatched: %s, entity: %s)",
                    outgoing_temp,
                    slave_temp,
                    current_slave_temp,
                    self._last_dispatched_temp,
                    self._target_climate_id,
                )
                await self.hass.services.async_call(
                    "climate",
                    SERVICE_SET_TEMPERATURE,
                    {
                        ATTR_ENTITY_ID: self._target_climate_id,
                        ATTR_TEMPERATURE: outgoing_temp,
                    },
                    blocking=True,
                )
            self._last_dispatched_temp = slave_temp
            return True
        except Exception as err:
            _LOGGER.error(
                "Failed to set slave setpoint to %d for %s: %s",
                slave_temp,
                self._target_climate_id,
                err,
            )
            return False
        finally:
            self._is_dispatching = was_dispatching

    async def _async_send_fan_mode(
        self, fan_mode: str, force: bool = False
    ) -> bool:
        """Send fan mode to slave climate entity. Returns True if command sent."""
        matched_fan = self._match_slave_fan_mode(fan_mode)
        self._dispatched_fan_mode = matched_fan

        slave_state = self.hass.states.get(self._target_climate_id)
        if not slave_state:
            _LOGGER.warning(
                "Target climate entity %s not found in hass states",
                self._target_climate_id,
            )
            return False

        # Check current fan mode on slave and last dispatched to avoid redundant calls
        current_slave_fan = slave_state.attributes.get(ATTR_FAN_MODE)
        is_same_as_slave = (
            current_slave_fan is not None
            and str(current_slave_fan).lower().strip() == str(matched_fan).lower().strip()
        )
        is_same_as_last = (
            self._last_dispatched_fan_mode is not None
            and str(self._last_dispatched_fan_mode).lower().strip() == str(matched_fan).lower().strip()
        )

        if not force and is_same_as_slave and is_same_as_last:
            _LOGGER.debug(
                "Slave climate %s fan mode is already %s (slave: %s, last: %s); skipping redundant call.",
                self._target_climate_id,
                matched_fan,
                current_slave_fan,
                self._last_dispatched_fan_mode,
            )
            return False

        was_dispatching = self._is_dispatching
        self._is_dispatching = True
        try:
            _LOGGER.info(
                "Setting slave fan mode to %s (slave prev: %s, last dispatched: %s, entity: %s)",
                matched_fan,
                current_slave_fan,
                self._last_dispatched_fan_mode,
                self._target_climate_id,
            )
            await self.hass.services.async_call(
                "climate",
                SERVICE_SET_FAN_MODE,
                {
                    ATTR_ENTITY_ID: self._target_climate_id,
                    ATTR_FAN_MODE: matched_fan,
                },
                blocking=True,
            )
            self._last_dispatched_fan_mode = matched_fan
            return True
        except Exception as err:
            _LOGGER.error(
                "Failed to set slave fan mode to %s for %s: %s",
                matched_fan,
                self._target_climate_id,
                err,
            )
            return False
        finally:
            self._is_dispatching = was_dispatching

    # ------------------------------------------------------------------
    # Switch PWM Control Methods
    # ------------------------------------------------------------------
    def _pwm_device_ids(self) -> list[str]:
        """Return unique PWM target device entity IDs configured on this entity."""
        return [
            d
            for d in dict.fromkeys(
                [
                    self._target_device_id,
                    self._target_device_cool_id,
                    self._target_device_heat_id,
                    self._target_device_dehumidity_id,
                    self._target_device_humidity_id,
                ]
            )
            if d
        ]

    def _compute_effective_min_off(
        self, run_duration_sec: float | None = None, *, device_id: str | None = None
    ) -> float:
        """Compute effective minimum OFF protection time in seconds (always honoring physical min_off)."""
        if run_duration_sec is not None:
            run_dur = max(0.0, float(run_duration_sec))
        elif device_id is not None:
            if device_id in self._last_run_durations:
                run_dur = self._last_run_durations[device_id]
            elif device_id == self._active_target_device_id and not is_dual_controller(
                self._thermostat_type
            ):
                run_dur = self._last_run_duration_sec
            else:
                run_dur = 0.0
        else:
            run_dur = self._last_run_duration_sec
        return compute_effective_min_off(
            self._min_off_time,
            run_dur,
            self._dynamic_min_off_multiplier,
        )

    def _record_confirmed_off(
        self,
        dev_id: str,
        off_at: datetime,
        *,
        run_dur_override: float | None = None,
    ) -> float:
        """Record verified OFF timestamp and run duration, clearing any unverified state."""
        last_on = self._last_switch_on_times.get(dev_id)
        last_off = self._last_switch_off_times.get(dev_id)
        if last_on is None and dev_id == self._active_target_device_id and not is_dual_controller(self._thermostat_type):
            last_on = self._last_switch_on_time
        if last_off is None and dev_id == self._active_target_device_id and not is_dual_controller(self._thermostat_type):
            last_off = self._last_switch_off_time

        is_active_target = dev_id == self._active_target_device_id
        if run_dur_override is not None:
            run_dur = max(0.0, float(run_dur_override))
        elif last_on is not None and (last_off is None or last_on > last_off):
            run_dur = max(0.0, (off_at - last_on).total_seconds())
        elif dev_id in self._last_run_durations:
            run_dur = self._last_run_durations[dev_id]
        else:
            run_dur = (
                self._last_run_duration_sec
                if (is_active_target and not is_dual_controller(self._thermostat_type))
                else 0.0
            )

        self._last_run_durations[dev_id] = run_dur
        if is_active_target and (
            run_dur_override is not None
            or (last_on is not None and (last_off is None or last_on > last_off))
        ):
            self._last_run_duration_sec = run_dur

        self._last_switch_off_times[dev_id] = off_at
        if (
            is_active_target
            or self._last_switch_off_time is None
            or off_at > self._last_switch_off_time
        ):
            self._last_switch_off_time = off_at

        self._unverified_off_devices.pop(dev_id, None)
        if self.hass is not None:
            domain_data = self.hass.data.get(DOMAIN)
            if isinstance(domain_data, dict):
                reload_unverified = domain_data.get("reload_unverified_off")
                if isinstance(reload_unverified, dict):
                    reload_unverified.pop(dev_id, None)
        return run_dur

    async def _async_safe_shutdown_pwm_on_remove(
        self, *, reason: str = "remove"
    ) -> tuple[dict[str, tuple[datetime, float]], dict[str, float]]:
        """Safely turn off active/indeterminate/in-flight PWM switches in parallel on shutdown."""
        if self._control_mode != CONTROL_MODE_SWITCH_PWM or self.hass is None:
            return {}, {}
        active_dev = self._active_target_device_id
        controller_active = bool(self._is_active_hvac_mode)
        shutdown_records: dict[str, tuple[datetime, float]] = {}
        unverified_devices: dict[str, float] = {}

        targets: list[tuple[str, bool, float]] = []
        now_before = dt_util.utcnow()
        for dev_id in self._pwm_device_ids():
            st = self.hass.states.get(dev_id)
            state_val = st.state if st is not None else None
            is_active_target = dev_id == active_dev
            internal_active = bool(self._pwm_state and is_active_target)
            state_is_on = state_val == STATE_ON
            state_is_indeterminate = state_val in (
                None,
                "",
                STATE_UNKNOWN,
                STATE_UNAVAILABLE,
            )
            was_unverified = dev_id in self._unverified_off_devices
            has_inflight_on = self._switch_guard.has_inflight_on(dev_id)
            needs_shutdown = (
                state_is_on
                or internal_active
                or was_unverified
                or has_inflight_on
                or (
                    state_is_indeterminate
                    and controller_active
                    and (is_active_target or st is not None)
                )
            )
            if not needs_shutdown:
                continue

            last_on = self._last_switch_on_times.get(dev_id)
            if last_on is None and is_active_target and not is_dual_controller(self._thermostat_type):
                last_on = self._last_switch_on_time
            if was_unverified:
                run_dur = self._unverified_off_devices[dev_id]
            elif last_on is not None:
                run_dur = max(0.0, (now_before - last_on).total_seconds())
            else:
                run_dur = self._last_run_durations.get(
                    dev_id,
                    self._last_run_duration_sec if not is_dual_controller(self._thermostat_type) else 0.0,
                )
            targets.append((dev_id, is_active_target, run_dur))

        if not targets:
            return {}, {}

        shutdown_deadline = min(
            5.0,
            self._switch_guard.service_timeout * (1 + len(self._switch_guard.off_retry_delays))
            + sum(self._switch_guard.off_retry_delays)
            + self._switch_guard.confirm_timeout
            + 0.5,
        )

        async def _shutdown_one(dev_id: str, is_active_target: bool, run_dur: float) -> None:
            was_unverified = dev_id in self._unverified_off_devices
            last_on = self._last_switch_on_times.get(dev_id)
            confirmed_off = False
            try:
                confirmed_off = await self._switch_guard.async_turn_off(
                    dev_id,
                    confirm=True,
                    deadline_timeout=shutdown_deadline,
                )
                if not confirmed_off:
                    _LOGGER.error(
                        "Failed to confirm safe PWM shutdown for %s on %s (reason=%s)",
                        dev_id,
                        reason,
                        self._switch_guard.last_error.get(dev_id, "unknown"),
                    )
            except Exception as err:
                _LOGGER.error(
                    "Safe PWM shutdown raised error for %s on %s: %s",
                    dev_id,
                    reason,
                    err,
                )

            if confirmed_off:
                off_at = dt_util.utcnow()
                if is_active_target:
                    self._pwm_state = False
                    self._mark_pwm_segment_off(off_at)
                recorded_dur = self._record_confirmed_off(
                    dev_id,
                    off_at,
                    run_dur_override=run_dur if (is_active_target and last_on is not None) or was_unverified else None,
                )
                shutdown_records[dev_id] = (off_at, recorded_dur)
            else:
                self._unverified_off_devices[dev_id] = run_dur
                unverified_devices[dev_id] = run_dur
                cur_st = self.hass.states.get(dev_id)
                if is_active_target:
                    self._pwm_state = bool(cur_st is not None and cur_st.state == STATE_ON)

        await asyncio.gather(*(_shutdown_one(d, act, dur) for d, act, dur in targets))
        return shutdown_records, unverified_devices

    def _record_reload_off(
        self,
        shutdown_records: Mapping[str, tuple[datetime, float]] | None = None,
        unverified_devices: Mapping[str, float] | None = None,
    ) -> None:
        """Persist confirmed minimum OFF deadlines and unverified OFF devices across reload."""
        if self._control_mode != CONTROL_MODE_SWITCH_PWM or self.hass is None:
            return
        domain_data = self.hass.data.setdefault(DOMAIN, {})
        reload_off = domain_data.setdefault("reload_off", {})
        reload_unverified = domain_data.setdefault("reload_unverified_off", {})
        now = dt_util.utcnow()

        unverified_map: dict[str, float] = dict(self._unverified_off_devices)
        if unverified_devices:
            unverified_map.update(unverified_devices)

        for dev_id in self._pwm_device_ids():
            if dev_id in unverified_map:
                reload_off.pop(dev_id, None)
                reload_unverified[dev_id] = max(0.0, float(unverified_map[dev_id]))
                continue

            if shutdown_records and dev_id in shutdown_records:
                reload_unverified.pop(dev_id, None)
                off_at, run_dur = shutdown_records[dev_id]
                eff = self._compute_effective_min_off(run_dur, device_id=dev_id)
                deadline = (
                    off_at + timedelta(seconds=eff) if eff > 0 else None
                )
                prev_deadline = self._reload_min_off_deadlines.get(dev_id)
                if prev_deadline is not None and (
                    deadline is None or prev_deadline > deadline
                ):
                    deadline = prev_deadline
                if deadline is not None and deadline > now:
                    reload_off[dev_id] = (off_at, deadline)
                continue

            st = self.hass.states.get(dev_id)
            is_running = (self._pwm_state and dev_id == self._active_target_device_id) or (
                st is not None and st.state == STATE_ON
            )
            if is_running:
                last_on = self._last_switch_on_times.get(dev_id)
                if last_on is None and dev_id == self._active_target_device_id and not is_dual_controller(self._thermostat_type):
                    last_on = self._last_switch_on_time
                run_dur = (
                    max(0.0, (now - last_on).total_seconds())
                    if last_on is not None
                    else self._last_run_durations.get(
                        dev_id,
                        self._last_run_duration_sec if not is_dual_controller(self._thermostat_type) else 0.0,
                    )
                )
                reload_off.pop(dev_id, None)
                reload_unverified[dev_id] = run_dur
                continue

            last_off = self._last_switch_off_times.get(
                dev_id,
                self._last_switch_off_time if dev_id == self._active_target_device_id else None,
            )
            eff = self._compute_effective_min_off(device_id=dev_id)
            deadline = (
                last_off + timedelta(seconds=eff)
                if last_off is not None and eff > 0
                else None
            )
            prev_deadline = self._reload_min_off_deadlines.get(dev_id)
            if prev_deadline is not None and (deadline is None or prev_deadline > deadline):
                deadline = prev_deadline
            if deadline is not None and deadline > now:
                reload_off[dev_id] = (last_off or now, deadline)

    def _restore_reload_off(self) -> None:
        """Inherit minimum OFF deadline and unverified OFF targets across config entry reload."""
        domain_data = self.hass.data.get(DOMAIN)
        if not isinstance(domain_data, Mapping):
            return
        reload_off = domain_data.get("reload_off")
        reload_unverified = domain_data.get("reload_unverified_off")
        now = dt_util.utcnow()
        for dev_id in self._pwm_device_ids():
            if isinstance(reload_unverified, Mapping):
                unv_dur = reload_unverified.pop(dev_id, None)
                if isinstance(unv_dur, (int, float)) and not isinstance(unv_dur, bool):
                    self._unverified_off_devices[dev_id] = max(0.0, float(unv_dur))
            if isinstance(reload_off, Mapping):
                rec = reload_off.pop(dev_id, None)
                if isinstance(rec, tuple) and len(rec) == 2:
                    off_at_utc, deadline_utc = rec
                    if (
                        isinstance(off_at_utc, datetime)
                        and isinstance(deadline_utc, datetime)
                        and deadline_utc > now
                    ):
                        existing = self._last_switch_off_times.get(dev_id)
                        if existing is None or off_at_utc > existing:
                            self._last_switch_off_times[dev_id] = off_at_utc
                        if self._last_switch_off_time is None or off_at_utc > self._last_switch_off_time:
                            self._last_switch_off_time = off_at_utc
                        self._reload_min_off_deadlines[dev_id] = deadline_utc

    async def _async_turn_off_specific_device(self, entity_id: str) -> bool:
        """Turn off a specific switch entity via SwitchCommandGuard and confirm OFF."""
        if not entity_id or self.hass is None:
            return True
        if (
            self._switch_guard.is_confirmed_off(entity_id)
            and not self._switch_guard.is_off_pending(entity_id)
            and entity_id not in self._unverified_off_devices
        ):
            last_on = self._last_switch_on_times.get(entity_id)
            last_off = self._last_switch_off_times.get(entity_id)
            if last_on is not None and (last_off is None or last_on > last_off):
                self._record_confirmed_off(entity_id, dt_util.utcnow())
            return True

        try:
            confirmed = await self._switch_guard.async_turn_off(entity_id, confirm=True)
        except Exception as err:
            _LOGGER.error("Failed to turn off switch %s: %s", entity_id, err)
            confirmed = False

        if confirmed:
            self._record_confirmed_off(entity_id, dt_util.utcnow())
            return True

        _LOGGER.error(
            "Switch %s failed to confirm OFF (reason=%s)",
            entity_id,
            self._switch_guard.last_error.get(entity_id, "unknown"),
        )
        return False

    async def _async_ensure_inactive_off(self, active_dev: str) -> bool:
        """Verify any opposing dual-mode switch is explicitly OFF before enabling active_dev."""
        inactive_dev = self._inactive_target_device_id(active_dev)
        if not inactive_dev:
            return True
        if self._switch_guard.is_off_pending(inactive_dev):
            _LOGGER.warning(
                "Blocked ON for %s because opposing switch %s still has an OFF confirmation pending",
                active_dev,
                inactive_dev,
            )
            return False
        if (
            self._switch_guard.is_confirmed_off(inactive_dev)
            and inactive_dev not in self._unverified_off_devices
        ):
            return True
        confirmed = await self._async_turn_off_specific_device(inactive_dev)
        if not confirmed:
            _LOGGER.error(
                "Blocked ON for %s because opposing switch %s could not be confirmed OFF",
                active_dev,
                inactive_dev,
            )
            return False
        return True

    async def _async_clear_unverified_off_before_on(self) -> bool:
        """Confirm OFF for any post-reload unverified switches and start their min_off on confirmation."""
        if not self._unverified_off_devices or self.hass is None:
            return True
        for dev_id, prior_run_dur in list(self._unverified_off_devices.items()):
            if self._switch_guard.is_off_pending(dev_id):
                return False
            if self._switch_guard.is_confirmed_off(dev_id):
                confirmed = True
            else:
                try:
                    confirmed = await self._switch_guard.async_turn_off(dev_id, confirm=True)
                except Exception as err:
                    _LOGGER.error("Error confirming post-reload OFF for %s: %s", dev_id, err)
                    confirmed = False
            if not confirmed:
                _LOGGER.warning(
                    "Blocking switch ON: prior switch %s has not confirmed OFF",
                    dev_id,
                )
                return False
            off_at = dt_util.utcnow()
            self._record_confirmed_off(dev_id, off_at, run_dur_override=prior_run_dur)
            eff = self._compute_effective_min_off(prior_run_dur, device_id=dev_id)
            if eff > 0:
                deadline = off_at + timedelta(seconds=eff)
                prev_dl = self._reload_min_off_deadlines.get(dev_id)
                if prev_dl is None or deadline > prev_dl:
                    self._reload_min_off_deadlines[dev_id] = deadline
        return True

    @callback
    def _schedule_deferred_turn_on(
        self,
        delay_sec: float,
        cycle_id: int,
        target_dev: str,
        on_deadline: datetime | None,
    ) -> None:
        """Schedule deferred switch turn-on bound to cycle_id, device, and ON window deadline."""
        if self._pwm_turn_on_cancel is not None:
            self._pwm_turn_on_cancel()
            self._pwm_turn_on_cancel = None

        @callback
        def _on_timer(_fired_at: datetime) -> None:
            self._pwm_turn_on_cancel = None
            self._run_async(
                self._async_deferred_turn_on(cycle_id, target_dev, on_deadline)
            )

        self._pwm_turn_on_cancel = async_call_later(self.hass, delay_sec, _on_timer)

    async def _async_deferred_turn_on(
        self,
        cycle_id: int,
        target_dev: str,
        on_deadline: datetime | None,
    ) -> None:
        """Re-validate cycle, window deadline, and safety demand before executing delayed ON."""
        if self._shutting_down or self.hass is None:
            return
        if not self._is_active_hvac_mode or self._overheat_latched or self._vent_status.should_pause_control:
            return
        if self._watchdog_rest_until is not None and dt_util.utcnow() < self._watchdog_rest_until:
            return
        if self._manual_override_until is not None and dt_util.utcnow() < self._manual_override_until:
            return
        if cycle_id != self._pwm_cycle_id or target_dev != self._active_target_device_id:
            return
        now = dt_util.utcnow()
        if on_deadline is not None and now >= on_deadline:
            return
        if self._cycle_turn_off_time is None or now >= self._cycle_turn_off_time:
            return
        await self._async_turn_on_switch(
            force=False,
            expected_cycle_id=cycle_id,
            expected_device=target_dev,
            on_deadline=on_deadline,
        )

    async def _async_turn_on_switch(
        self,
        force: bool = False,
        *,
        expected_cycle_id: int | None = None,
        expected_device: str | None = None,
        on_deadline: datetime | None = None,
    ) -> bool:
        """Turn on the target switch with anti-short-cycling and dual-relay interlock."""
        if self._shutting_down or self.hass is None:
            return False
        active_dev = self._active_target_device_id
        if not active_dev:
            return False
        if expected_cycle_id is not None and expected_cycle_id != self._pwm_cycle_id:
            return False
        if expected_device is not None and expected_device != active_dev:
            return False

        now = dt_util.utcnow()
        if on_deadline is not None and now >= on_deadline:
            if self._pwm_turn_on_cancel is not None:
                self._pwm_turn_on_cancel()
                self._pwm_turn_on_cancel = None
            return False

        if not await self._async_clear_unverified_off_before_on():
            self._pwm_state = False
            self._mark_pwm_segment_off(now)
            return False

        if not await self._async_ensure_inactive_off(active_dev):
            self._pwm_state = False
            self._mark_pwm_segment_off(now)
            return False

        if self._shutting_down or active_dev != self._active_target_device_id:
            return False
        if expected_cycle_id is not None and expected_cycle_id != self._pwm_cycle_id:
            return False

        now = dt_util.utcnow()
        if on_deadline is not None and now >= on_deadline:
            return False

        if is_dual_controller(self._thermostat_type):
            last_off = self._last_switch_off_times.get(active_dev)
        else:
            last_off = self._last_switch_off_times.get(active_dev, self._last_switch_off_time)
        effective_min_off = self._compute_effective_min_off(device_id=active_dev)

        remaining_off = 0.0
        if not force and last_off is not None:
            elapsed_off = (now - last_off).total_seconds()
            if elapsed_off < effective_min_off:
                remaining_off = max(remaining_off, effective_min_off - elapsed_off)

        reload_deadline = self._reload_min_off_deadlines.get(active_dev)
        if reload_deadline is not None:
            if now >= reload_deadline:
                self._reload_min_off_deadlines.pop(active_dev, None)
            elif not force:
                remaining_off = max(remaining_off, (reload_deadline - now).total_seconds())

        if not force and remaining_off > 0.05:
            if on_deadline is not None and (now + timedelta(seconds=remaining_off)) >= on_deadline:
                _LOGGER.info(
                    "Anti-short-cycling: skipping deferred ON for %s (remaining_off %.1fs >= remaining ON window)",
                    active_dev,
                    remaining_off,
                )
                if self._pwm_turn_on_cancel is not None:
                    self._pwm_turn_on_cancel()
                    self._pwm_turn_on_cancel = None
                return False
            _LOGGER.info(
                "Anti-short-cycling: switch %s ON delayed by %.1fs (min_off_time: %.1fs)",
                active_dev,
                remaining_off,
                effective_min_off,
            )
            self._schedule_deferred_turn_on(
                remaining_off,
                expected_cycle_id if expected_cycle_id is not None else self._pwm_cycle_id,
                active_dev,
                on_deadline,
            )
            return False

        if self._pwm_turn_on_cancel is not None:
            self._pwm_turn_on_cancel()
            self._pwm_turn_on_cancel = None

        _LOGGER.info(
            "Turning ON switch %s (duty: %.1f%%, on_time: %.1fs)",
            active_dev,
            self._pwm_duty_cycle,
            self._pwm_on_time,
        )
        if await self._switch_guard.async_turn_on(active_dev, confirm=False):
            on_at = dt_util.utcnow()
            self._pwm_state = True
            self._mark_pwm_segment_on(on_at)
            self._last_switch_on_time = on_at
            self._last_switch_on_times[active_dev] = on_at
            self.async_write_ha_state()
            return True
        self._pwm_state = False
        self._mark_pwm_segment_off(dt_util.utcnow())
        return False

    async def _async_turn_off_switch(self, force: bool = False) -> None:
        """Turn off the target switch with anti-short-cycling delay enforcement."""
        if self._pwm_turn_on_cancel is not None:
            self._pwm_turn_on_cancel()
            self._pwm_turn_on_cancel = None

        active_dev = self._active_target_device_id
        if not active_dev or self.hass is None:
            return

        now = dt_util.utcnow()
        last_on = self._last_switch_on_times.get(active_dev)
        last_off = self._last_switch_off_times.get(active_dev)
        if last_on is None and not is_dual_controller(self._thermostat_type):
            last_on = self._last_switch_on_time
        if last_off is None and not is_dual_controller(self._thermostat_type):
            last_off = self._last_switch_off_time
        effective_min_on = max(0.0, float(self._min_on_time))
        is_running = (
            self._pwm_state
            or (last_on is not None and (last_off is None or last_on > last_off))
        )

        if not force and is_running and last_on is not None:
            elapsed_on = (now - last_on).total_seconds()
            if elapsed_on < effective_min_on:
                remaining_on = effective_min_on - elapsed_on
                _LOGGER.info(
                    "Anti-short-cycling: switch %s OFF delayed by %.1fs (min_on_time: %.1fs)",
                    active_dev,
                    remaining_on,
                    effective_min_on,
                )
                if self._pwm_turn_off_cancel is not None:
                    self._pwm_turn_off_cancel()
                self._pwm_turn_off_cancel = async_call_later(
                    self.hass,
                    remaining_on,
                    lambda _: self._run_async(self._async_turn_off_switch(force=True)),
                )
                return

        if self._pwm_turn_off_cancel is not None:
            self._pwm_turn_off_cancel()
            self._pwm_turn_off_cancel = None

        if (
            not is_running
            and self._switch_guard.is_confirmed_off(active_dev)
            and not self._switch_guard.is_off_pending(active_dev)
            and active_dev not in self._unverified_off_devices
        ):
            if last_on is not None and (last_off is None or last_on > last_off):
                self._record_confirmed_off(active_dev, dt_util.utcnow())
            self._pwm_state = False
            self._mark_pwm_segment_off(dt_util.utcnow())
            self.async_write_ha_state()
            return

        _LOGGER.info("Turning OFF switch %s", active_dev)
        confirmed = await self._switch_guard.async_turn_off(active_dev, confirm=True)
        confirmed_at = dt_util.utcnow()
        if confirmed:
            self._pwm_state = False
            self._mark_pwm_segment_off(confirmed_at)
            self._record_confirmed_off(active_dev, confirmed_at)
        else:
            run_dur = (
                max(0.0, (confirmed_at - last_on).total_seconds())
                if last_on is not None and (last_off is None or last_on > last_off)
                else self._last_run_durations.get(
                    active_dev,
                    self._last_run_duration_sec if not is_dual_controller(self._thermostat_type) else 0.0,
                )
            )
            self._unverified_off_devices[active_dev] = run_dur
            cur_st = self.hass.states.get(active_dev)
            self._pwm_state = bool(cur_st is not None and cur_st.state == STATE_ON)
            if not self._pwm_state:
                self._mark_pwm_segment_off(confirmed_at)
        self.async_write_ha_state()

    async def _async_stop_pwm(self) -> None:
        """Stop PWM operation and ensure target switch is turned OFF."""
        self._pwm_cycle_id += 1
        if self._pwm_cycle_cancel is not None:
            self._pwm_cycle_cancel()
            self._pwm_cycle_cancel = None
        if self._pwm_turn_off_cancel is not None:
            self._pwm_turn_off_cancel()
            self._pwm_turn_off_cancel = None
        if self._pwm_turn_on_cancel is not None:
            self._pwm_turn_on_cancel()
            self._pwm_turn_on_cancel = None

        self._pwm_duty_cycle = 0.0
        self._pwm_on_time = 0.0
        self._pwm_cycle_start = None
        self._cycle_start_time = None
        self._cycle_end_time = None
        self._cycle_turn_off_time = None
        self._pwm_state = False
        self._reset_pwm_cycle_tracking()

        if self._control_mode == CONTROL_MODE_SWITCH_PWM:
            dual_devs: list[str] = []
            if self._thermostat_type == THERMOSTAT_TYPE_HEAT_COOL:
                dual_devs = [
                    d for d in (self._target_device_cool_id, self._target_device_heat_id) if d
                ]
            elif self._thermostat_type == THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY:
                dual_devs = [
                    d
                    for d in (
                        self._target_device_dehumidity_id,
                        self._target_device_humidity_id,
                    )
                    if d
                ]
            if dual_devs:
                await asyncio.gather(
                    *(self._async_turn_off_specific_device(d) for d in dict.fromkeys(dual_devs))
                )
        await self._async_turn_off_switch(force=True)

    async def _async_start_pwm_cycle(
        self, force: bool = False, *, predictive_on_boost: bool = False
    ) -> None:
        """Manage and start/update PWM cycle based on the current PID output."""
        if self._shutting_down:
            return
        if not self._is_active_hvac_mode:
            await self._async_stop_pwm()
            return

        if self._fail_safe_active or self._sensor_fault_active:
            predictive_on_boost = False

        raw_pid_out = float(self._pid_output or 0.0)
        output = max(0.0, min(100.0, raw_pid_out)) if math.isfinite(raw_pid_out) else 0.0
        pwm_duration = float(self._pwm_duration)
        if pwm_duration <= 0:
            pwm_duration = float(DEFAULT_PWM_DURATION_SWITCH)

        calc_on_time = pwm_duration * (output / 100.0)
        calc_off_time = pwm_duration - calc_on_time

        # Always report the genuine proportional duty cycle and on-time to HA state
        self._pwm_duty_cycle = round(output, 1)
        self._pwm_on_time = round(calc_on_time, 1)

        # Preserve configured physical minimum ON/OFF durations unconditionally
        guard_min_on = max(0.0, float(self._min_on_time))
        guard_min_off = max(0.0, float(self._min_off_time))
        if (guard_min_on + guard_min_off) >= pwm_duration and not self._short_pwm_warned:
            self._short_pwm_warned = True
            _LOGGER.warning(
                "PWM duration (%ss) <= min_on_time (%ss) + min_off_time (%ss); preserving physical minimum times (duty below min_on stays OFF)",
                int(pwm_duration),
                int(guard_min_on),
                int(guard_min_off),
            )

        if output <= 0.0 or calc_on_time < guard_min_on:
            effective_on_time = (
                guard_min_on
                if (predictive_on_boost and guard_min_on > 0.0 and guard_min_on <= pwm_duration)
                else 0.0
            )
        elif output >= 100.0 or calc_off_time < guard_min_off:
            effective_on_time = pwm_duration
        else:
            effective_on_time = calc_on_time

        now = dt_util.utcnow()

        _LOGGER.debug(
            "PWM evaluation: output=%.1f%%, effective duty=%.1f%%, on_time=%.1fs (calc=%.1fs), duration=%ds",
            output,
            round((effective_on_time / pwm_duration) * 100.0, 1),
            effective_on_time,
            calc_on_time,
            int(pwm_duration),
        )

        # -------------------------------------------------------------
        # Case 1: 0% duty cycle (fully OFF this cycle)
        # -------------------------------------------------------------
        if effective_on_time <= 0.0:
            self._pwm_cycle_id += 1
            if self._pwm_turn_on_cancel is not None:
                self._pwm_turn_on_cancel()
                self._pwm_turn_on_cancel = None
            if self._pwm_turn_off_cancel is not None:
                self._pwm_turn_off_cancel()
                self._pwm_turn_off_cancel = None

            self._cycle_start_time = None
            self._cycle_end_time = None
            self._cycle_turn_off_time = None

            if self._pwm_state:
                await self._async_turn_off_switch()
            elif self._unverified_off_devices:
                await self._async_clear_unverified_off_before_on()
            if not self._pwm_state:
                self._reset_pwm_cycle_tracking()

            # If output > 0 but suppressed by guard_min_on, schedule next cycle evaluation
            if self._pwm_cycle_cancel is not None:
                self._pwm_cycle_cancel()
                self._pwm_cycle_cancel = None

            if output > 0.0:
                @callback
                def _handle_suppressed_cycle_next(_):
                    self._pwm_cycle_cancel = None
                    self._run_async(self._async_calculate_and_control())

                self._pwm_cycle_cancel = async_call_later(
                    self.hass,
                    pwm_duration,
                    _handle_suppressed_cycle_next,
                )
            return

        # -------------------------------------------------------------
        # Case 2: 100% duty cycle (continuous ON)
        # -------------------------------------------------------------
        if effective_on_time >= pwm_duration:
            self._pwm_cycle_id += 1
            if self._pwm_turn_off_cancel is not None:
                self._pwm_turn_off_cancel()
                self._pwm_turn_off_cancel = None

            self._cycle_start_time = now
            self._cycle_end_time = now + timedelta(seconds=pwm_duration)
            self._cycle_turn_off_time = self._cycle_end_time
            self._reset_pwm_cycle_tracking(active_since=now if self._pwm_state else None)

            if not self._pwm_state:
                await self._async_turn_on_switch(
                    expected_cycle_id=self._pwm_cycle_id,
                    expected_device=self._active_target_device_id,
                    on_deadline=self._cycle_turn_off_time,
                )

            # Schedule periodic refresh for next cycle
            if self._pwm_cycle_cancel is not None:
                self._pwm_cycle_cancel()

            @callback
            def _handle_full_cycle_next(_):
                self._pwm_cycle_cancel = None
                self._run_async(self._async_calculate_and_control())

            self._pwm_cycle_cancel = async_call_later(
                self.hass,
                pwm_duration,
                _handle_full_cycle_next,
            )
            return

        # -------------------------------------------------------------
        # Case 3: Intermediate duty cycle (0 < effective_on_time < pwm_duration)
        # -------------------------------------------------------------
        cycle_running = (
            self._cycle_start_time is not None
            and (now - self._cycle_start_time).total_seconds() < pwm_duration
        )

        if not cycle_running or force:
            # Start a brand new PWM cycle
            self._pwm_cycle_id += 1
            cycle_id = self._pwm_cycle_id
            active_dev = self._active_target_device_id
            self._cycle_start_time = now
            self._cycle_end_time = now + timedelta(seconds=pwm_duration)
            self._cycle_turn_off_time = now + timedelta(seconds=effective_on_time)
            self._reset_pwm_cycle_tracking(active_since=now if self._pwm_state else None)

            turned_on = await self._async_turn_on_switch(
                expected_cycle_id=cycle_id,
                expected_device=active_dev,
                on_deadline=self._cycle_turn_off_time,
            )

            if self._pwm_turn_off_cancel is not None:
                self._pwm_turn_off_cancel()
                self._pwm_turn_off_cancel = None

            if turned_on or self._pwm_turn_on_cancel is not None:
                @callback
                def _handle_turn_off(_):
                    self._pwm_turn_off_cancel = None
                    self._run_async(self._async_turn_off_switch())

                self._pwm_turn_off_cancel = async_call_later(
                    self.hass,
                    effective_on_time,
                    _handle_turn_off,
                )

            if self._pwm_cycle_cancel is not None:
                self._pwm_cycle_cancel()

            @callback
            def _handle_next_cycle(_):
                self._pwm_cycle_cancel = None
                self._cycle_start_time = None
                self._run_async(self._async_calculate_and_control())

            self._pwm_cycle_cancel = async_call_later(
                self.hass,
                pwm_duration,
                _handle_next_cycle,
            )
            return

        # Dynamically adjust current running cycle according to new calculation
        cycle_elapsed = (now - self._cycle_start_time).total_seconds()
        self._cycle_turn_off_time = self._cycle_start_time + timedelta(seconds=effective_on_time)

        if self._pwm_state:
            if cycle_elapsed >= effective_on_time:
                # Target on-time reached; turn off switch
                if self._pwm_turn_off_cancel is not None:
                    self._pwm_turn_off_cancel()
                    self._pwm_turn_off_cancel = None
                await self._async_turn_off_switch()
            else:
                # Adjust remaining on-time
                remaining_on = effective_on_time - cycle_elapsed
                if self._pwm_turn_off_cancel is not None:
                    self._pwm_turn_off_cancel()

                @callback
                def _handle_turn_off_adjusted(_):
                    self._pwm_turn_off_cancel = None
                    self._run_async(self._async_turn_off_switch())

                self._pwm_turn_off_cancel = async_call_later(
                    self.hass,
                    remaining_on,
                    _handle_turn_off_adjusted,
                )
        else:
            if cycle_elapsed >= effective_on_time:
                if self._pwm_turn_on_cancel is not None:
                    self._pwm_turn_on_cancel()
                    self._pwm_turn_on_cancel = None
                if self._pwm_turn_off_cancel is not None:
                    self._pwm_turn_off_cancel()
                    self._pwm_turn_off_cancel = None
            else:
                # Output increased while switch was off; turn back on
                turned_on = await self._async_turn_on_switch(
                    expected_cycle_id=self._pwm_cycle_id,
                    expected_device=self._active_target_device_id,
                    on_deadline=self._cycle_turn_off_time,
                )
                remaining_on = effective_on_time - cycle_elapsed
                if self._pwm_turn_off_cancel is not None:
                    self._pwm_turn_off_cancel()
                    self._pwm_turn_off_cancel = None

                if turned_on or self._pwm_turn_on_cancel is not None:
                    @callback
                    def _handle_turn_off_resume(_):
                        self._pwm_turn_off_cancel = None
                        self._run_async(self._async_turn_off_switch())

                    self._pwm_turn_off_cancel = async_call_later(
                        self.hass,
                        remaining_on,
                        _handle_turn_off_resume,
                    )

    async def _async_keep_alive_handler(self, _now: datetime) -> None:
        """Periodic keep-alive handler to ensure switch state integrity via SwitchCommandGuard."""
        if (
            self._control_mode != CONTROL_MODE_SWITCH_PWM
            or self._shutting_down
            or self.hass is None
        ):
            return

        active_dev = self._active_target_device_id
        if not active_dev:
            return

        desired_is_on = bool(
            self._is_active_hvac_mode
            and self._pwm_state
            and not self._overheat_latched
            and not self._vent_status.should_pause_control
            and (self._watchdog_rest_until is None or dt_util.utcnow() >= self._watchdog_rest_until)
        )
        current_state = self.hass.states.get(active_dev)
        is_on = current_state is not None and current_state.state == STATE_ON

        if is_on != desired_is_on:
            _LOGGER.warning(
                "Keep-alive mismatch for switch %s: actual=%s, desired=%s. Re-asserting.",
                active_dev,
                current_state.state if current_state else "None",
                "on" if desired_is_on else "off",
            )

        if desired_is_on:
            if not await self._async_clear_unverified_off_before_on():
                self._pwm_state = False
                self._mark_pwm_segment_off(dt_util.utcnow())
                self.async_write_ha_state()
                return
            if not await self._async_ensure_inactive_off(active_dev):
                self._pwm_state = False
                self._mark_pwm_segment_off(dt_util.utcnow())
                self.async_write_ha_state()
                return
            if (
                self._shutting_down
                or not self._is_active_hvac_mode
                or not self._pwm_state
                or self._overheat_latched
                or self._vent_status.should_pause_control
                or active_dev != self._active_target_device_id
            ):
                return
            if self._switch_guard.is_off_pending(active_dev):
                return
            if not is_on:
                await self._async_turn_on_switch(
                    expected_cycle_id=self._pwm_cycle_id,
                    expected_device=active_dev,
                    on_deadline=self._cycle_turn_off_time,
                )
                return
            await self._switch_guard.async_turn_on(active_dev, confirm=False)
            return

        # Desired OFF: always enforce confirmed/safe OFF on both active and inactive devices
        if current_state is None or current_state.state != STATE_OFF:
            await self._async_turn_off_specific_device(active_dev)
        else:
            await self._switch_guard.async_turn_off(active_dev, confirm=False)

        inactive_dev = self._inactive_target_device_id(active_dev)
        if inactive_dev:
            inact_state = self.hass.states.get(inactive_dev)
            if inact_state is None or inact_state.state != STATE_OFF:
                _LOGGER.warning(
                    "Inactive switch %s was not confirmed OFF (%s) during %s mode! Turning it OFF.",
                    inactive_dev,
                    inact_state.state if inact_state else "None",
                    "HEATING/HUMIDIFYING" if getattr(self, "_is_heating", False) else "COOLING/DEHUMIDIFYING",
                )
                await self._async_turn_off_specific_device(inactive_dev)

