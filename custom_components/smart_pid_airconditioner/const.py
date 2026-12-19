"""Constants for the Smart PID Thermostat integration."""

from collections.abc import Mapping
import math
from typing import Any

from homeassistant.components.climate import HVACMode
from homeassistant.const import Platform


DOMAIN = "smart_pid_airconditioner"
PLATFORMS = [
    Platform.CLIMATE,
    Platform.HUMIDIFIER,
    Platform.SENSOR,
    Platform.BUTTON,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.NUMBER,
]

# Config & Option Keys - Step 1: Base settings
CONF_CONTROL_MODE = "control_mode"
CONTROL_MODE_CLIMATE_DELTA = "climate_delta"
CONTROL_MODE_SWITCH_PWM = "switch_pwm"
CONTROL_MODES = [
    CONTROL_MODE_CLIMATE_DELTA,
    CONTROL_MODE_SWITCH_PWM,
]
DEFAULT_CONTROL_MODE = CONTROL_MODE_CLIMATE_DELTA

CONF_AI_SUPPORT = "ai_support_enabled"
CONF_TARGET_DEVICE = "target_device"
CONF_TARGET_CLIMATE = "target_climate"
CONF_TARGET_DEVICE_COOL = "target_device_cool"
CONF_TARGET_DEVICE_HEAT = "target_device_heat"
CONF_TARGET_DEVICE_DEHUMIDITY = "target_device_dehumidity"
CONF_TARGET_DEVICE_HUMIDITY = "target_device_humidity"
CONF_THERMOSTAT_TYPE = "thermostat_type"
CONF_INDOOR_SENSOR = "indoor_sensor"
CONF_OUTDOOR_SENSOR = "outdoor_sensor"
CONF_INITIAL_TARGET_TEMP = "initial_target_temp"
CONF_MIN_TEMP = "min_temp"
CONF_MAX_TEMP = "max_temp"
CONF_TEMP_STEP = "temp_step"
CONF_OFF_TEMP_ACTION = "off_temp_action"
CONF_KP = "kp"
CONF_KI = "ki"
CONF_MAX_I = "max_i"
CONF_KD = "kd"
CONF_KE = "ke"
CONF_PWM_DURATION = "pwm_duration"
CONF_SAMPLE_PERIOD = "sample_period"
CONF_SYNC_SLAVE_STATE = "sync_slave_state"
CONF_AVAILABLE_HVAC_MODES = "available_hvac_modes"
CONF_AVAILABLE_FAN_MODES = "available_fan_modes"

# PWM Mode Settings
CONF_MIN_ON_TIME = "min_on_time"
CONF_MIN_OFF_TIME = "min_off_time"
CONF_KEEP_ALIVE = "keep_alive"
CONF_OUTPUT_SAFETY = "output_safety"

DEFAULT_PWM_DURATION_SWITCH = 900
DEFAULT_MIN_ON_TIME = 180
DEFAULT_MIN_OFF_TIME = 180
DEFAULT_KEEP_ALIVE = 60
DEFAULT_OUTPUT_SAFETY = 0.0

# Controller Types (Cooler vs Heater vs Heat/Cool vs Dehumidifier vs Humidifier vs Humidity/Dehumidity)
THERMOSTAT_TYPE_COOLER = "cooler"
THERMOSTAT_TYPE_HEATER = "heater"
THERMOSTAT_TYPE_HEAT_COOL = "heat_cool"
THERMOSTAT_TYPE_DEHUMIDIFIER = "dehumidifier"
THERMOSTAT_TYPE_HUMIDIFIER = "humidifier"
THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY = "humidity_dehumidity"
THERMOSTAT_TYPES = [
    THERMOSTAT_TYPE_COOLER,
    THERMOSTAT_TYPE_HEATER,
    THERMOSTAT_TYPE_HEAT_COOL,
    THERMOSTAT_TYPE_DEHUMIDIFIER,
    THERMOSTAT_TYPE_HUMIDIFIER,
    THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY,
]
DEFAULT_THERMOSTAT_TYPE = THERMOSTAT_TYPE_COOLER

# OFF Temperature Actions
OFF_ACTION_SYNC_ONLY = "sync_only"
OFF_ACTION_TURN_ON = "turn_on"
DEFAULT_OFF_TEMP_ACTION = OFF_ACTION_SYNC_ONLY
DEFAULT_SYNC_SLAVE_STATE = True

# Mode strings
MODE_OFF = "off"
MODE_AUTO = "auto"
MODE_COOL = "cool"
MODE_HEAT = "heat"
MODE_FAN_ONLY = "fan_only"
MODE_DRY = "dry"
MODE_HUMIDITY = "humidity"
MODE_DEHUMIDITY = "dehumidity"
MODE_SILENT = "silent"

# All Available Modes
ALL_HVAC_MODES = [
    HVACMode.OFF.value,
    HVACMode.AUTO.value,
    HVACMode.COOL.value,
    HVACMode.HEAT.value,
    HVACMode.FAN_ONLY.value,
    HVACMode.DRY.value,
]

DEFAULT_AVAILABLE_HVAC_MODES = [
    HVACMode.OFF.value,
    HVACMode.AUTO.value,
    HVACMode.COOL.value,
    HVACMode.HEAT.value,
    HVACMode.FAN_ONLY.value,
    HVACMode.DRY.value,
]

ALL_HUMIDITY_MODES = [
    MODE_OFF,
    MODE_HUMIDITY,
    MODE_DEHUMIDITY,
    MODE_FAN_ONLY,
    MODE_SILENT,
    MODE_AUTO,
]

DEFAULT_AVAILABLE_HUMIDITY_MODES = [
    MODE_OFF,
    MODE_HUMIDITY,
    MODE_DEHUMIDITY,
    MODE_FAN_ONLY,
    MODE_SILENT,
    MODE_AUTO,
]

ALL_FAN_MODES = ["low", "medium", "high", "turbo", "silent", "auto"]
DEFAULT_AVAILABLE_FAN_MODES = ["low", "medium", "high", "turbo", "auto"]

# Supported HVAC Modes
SUPPORTED_HVAC_MODES = [
    HVACMode.OFF,
    HVACMode.COOL,
    HVACMode.HEAT,
    HVACMode.AUTO,
    HVACMode.DRY,
    HVACMode.FAN_ONLY,
]

# Config & Option Keys - Step 2: Section & Fan settings
CONF_SEC1_MAX = "sec1_max"
CONF_SEC1_APPLY_TEMP = "sec1_apply_temp"
CONF_SEC1_APPLY_DELTA = "sec1_apply_delta"
CONF_SEC1_DELTA = "sec1_delta"
CONF_SEC1_APPLY_FAN = "sec1_apply_fan"
CONF_SEC1_FAN = "sec1_fan"
CONF_SEC1_APPLY_HVAC_MODE = "sec1_apply_hvac_mode"
CONF_SEC1_HVAC_MODE = "sec1_hvac_mode"

CONF_SEC2_MAX = "sec2_max"
CONF_SEC2_APPLY_TEMP = "sec2_apply_temp"
CONF_SEC2_APPLY_DELTA = "sec2_apply_delta"
CONF_SEC2_DELTA = "sec2_delta"
CONF_SEC2_APPLY_FAN = "sec2_apply_fan"
CONF_SEC2_FAN = "sec2_fan"
CONF_SEC2_APPLY_HVAC_MODE = "sec2_apply_hvac_mode"
CONF_SEC2_HVAC_MODE = "sec2_hvac_mode"

CONF_SEC3_MAX = "sec3_max"
CONF_SEC3_APPLY_TEMP = "sec3_apply_temp"
CONF_SEC3_APPLY_DELTA = "sec3_apply_delta"
CONF_SEC3_DELTA = "sec3_delta"
CONF_SEC3_APPLY_FAN = "sec3_apply_fan"
CONF_SEC3_FAN = "sec3_fan"
CONF_SEC3_APPLY_HVAC_MODE = "sec3_apply_hvac_mode"
CONF_SEC3_HVAC_MODE = "sec3_hvac_mode"

CONF_SEC4_APPLY_TEMP = "sec4_apply_temp"
CONF_SEC4_APPLY_DELTA = "sec4_apply_delta"
CONF_SEC4_DELTA = "sec4_delta"
CONF_SEC4_APPLY_FAN = "sec4_apply_fan"
CONF_SEC4_FAN = "sec4_fan"
CONF_SEC4_APPLY_HVAC_MODE = "sec4_apply_hvac_mode"
CONF_SEC4_HVAC_MODE = "sec4_hvac_mode"

DEFAULT_SEC_HVAC_MODE = HVACMode.COOL.value
DEFAULT_SEC_APPLY_TEMP = True
DEFAULT_SEC_APPLY_DELTA = True
DEFAULT_SEC_APPLY_FAN = True
DEFAULT_SEC_APPLY_HVAC_MODE = True
DEFAULT_SEC_APPLY_ACTION = True
DEFAULT_SEC_ACTION = "on"
DEFAULT_SEC_APPLY_MODE = True
DEFAULT_SEC_MODE = MODE_AUTO

CONF_SEC1_APPLY_ACTION = "sec1_apply_action"
CONF_SEC1_ACTION = "sec1_action"
CONF_SEC1_APPLY_MODE = "sec1_apply_mode"
CONF_SEC1_MODE = "sec1_mode"

CONF_SEC2_APPLY_ACTION = "sec2_apply_action"
CONF_SEC2_ACTION = "sec2_action"
CONF_SEC2_APPLY_MODE = "sec2_apply_mode"
CONF_SEC2_MODE = "sec2_mode"

CONF_SEC3_APPLY_ACTION = "sec3_apply_action"
CONF_SEC3_ACTION = "sec3_action"
CONF_SEC3_APPLY_MODE = "sec3_apply_mode"
CONF_SEC3_MODE = "sec3_mode"

CONF_SEC4_APPLY_ACTION = "sec4_apply_action"
CONF_SEC4_ACTION = "sec4_action"
CONF_SEC4_APPLY_MODE = "sec4_apply_mode"
CONF_SEC4_MODE = "sec4_mode"

# Default values
DEFAULT_NAME = "Smart PID Air Conditioner"
DEFAULT_INITIAL_TARGET_TEMP = 24.0
DEFAULT_MIN_TEMP = 16.0
DEFAULT_MAX_TEMP = 30.0
DEFAULT_TEMP_STEP = "0.5"
DEFAULT_KP = 20.0
DEFAULT_KI = 0.05
DEFAULT_MAX_I = 20.0
DEFAULT_KD = 5.0
DEFAULT_KE = 0.6
DEFAULT_PWM_DURATION = 0
DEFAULT_SAMPLE_PERIOD = 60

# Humidity Defaults
DEFAULT_INITIAL_TARGET_HUMIDITY = 50.0
DEFAULT_MIN_HUMIDITY = 30.0
DEFAULT_MAX_HUMIDITY = 80.0
DEFAULT_HUMIDITY_STEP = "1.0"
DEFAULT_SLAVE_MIN_HUMIDITY = 10.0
DEFAULT_SLAVE_MAX_HUMIDITY = 100.0

DEFAULT_SEC1_MAX = 30.0
DEFAULT_SEC1_DELTA = -1.0
DEFAULT_SEC1_FAN = "low"

DEFAULT_SEC2_MAX = 60.0
DEFAULT_SEC2_DELTA = -2.0
DEFAULT_SEC2_FAN = "medium"

DEFAULT_SEC3_MAX = 90.0
DEFAULT_SEC3_DELTA = -3.0
DEFAULT_SEC3_FAN = "high"

DEFAULT_SEC4_DELTA = -4.0
DEFAULT_SEC4_FAN = "high"

# Hysteresis and Fail-safe constants
HYSTERESIS_BAND = 1.5
FAIL_SAFE_OUTPUT = 10.0
FAIL_SAFE_MULTIPLIER = 3
DEFAULT_SENSOR_STALE_TIMEOUT_SEC = 0

DEFAULT_SLAVE_MIN_TEMP = 18.0
DEFAULT_SLAVE_MAX_TEMP = 30.0

# Stage 1: PID Numerical Stability Constants
DEFAULT_TAU_D = 120.0
MIN_DERIVATIVE_EVENT_DT = 10.0

# Stage 2: Ventilation Guard Constants
CONF_VENT_MODE = "vent_mode"
CONF_VENT_SENSORS = "vent_sensors"
CONF_VENT_LOGIC = "vent_logic"
CONF_VENT_SWITCH = "vent_switch"
CONF_VENT_DEBOUNCE_SEC = "vent_debounce_sec"
CONF_VENT_COOLDOWN_MIN = "vent_cooldown_min"

VENT_MODE_DISABLED = "disabled"
VENT_MODE_SENSORS = "sensors"
VENT_MODE_SWITCH = "switch"
VENT_MODE_COMBINED = "combined"
VENT_MODES = [
    VENT_MODE_DISABLED,
    VENT_MODE_SENSORS,
    VENT_MODE_SWITCH,
    VENT_MODE_COMBINED,
]

VENT_LOGIC_ALL = "all"
VENT_LOGIC_ANY = "any"
VENT_LOGICS = [VENT_LOGIC_ALL, VENT_LOGIC_ANY]

DEFAULT_VENT_MODE = VENT_MODE_DISABLED
DEFAULT_VENT_LOGIC = VENT_LOGIC_ALL
DEFAULT_VENT_DEBOUNCE_SEC = 45
DEFAULT_VENT_COOLDOWN_MIN = 20
DEFAULT_VENT_UNAVAILABLE_GRACE_SEC = 300

# Stage 2: Section 0 (Standby / Early-Stop) Constants
CONF_SEC0_ACTION = "sec0_action"
CONF_SEC0_DELTA = "sec0_delta"
CONF_SEC0_THRESHOLD = "sec0_threshold"

SEC0_ACTION_SETBACK = "setback"
SEC0_ACTION_FAN_ONLY = "fan_only"
SEC0_ACTION_OFF = "off"
SEC0_ACTIONS = [
    SEC0_ACTION_SETBACK,
    SEC0_ACTION_FAN_ONLY,
    SEC0_ACTION_OFF,
]

DEFAULT_SEC0_ACTION = SEC0_ACTION_SETBACK
DEFAULT_SEC0_THRESHOLD = 5.0
DEFAULT_SEC0_DELTA_COOL = 2.0
DEFAULT_SEC0_DELTA_HEAT = -2.0
DEFAULT_SEC0_DELTA_DEHUMIDIFY = 5.0
DEFAULT_SEC0_DELTA_HUMIDIFY = -5.0
MIN_DWELL_SEC0 = 300
MIN_DWELL_ACTIVE = 240

# Stage 4: Adaptive Learning & Shadow Learn Constants
CONF_TUNING_MODE = "tuning_mode"
CONF_PREDICTION_MODE = "prediction_mode"
CONF_INERTIA_PROFILE = "inertia_profile"
CONF_AUX_TEMP_SENSOR = "aux_temp_sensor"

TUNING_MODE_MANUAL = "manual_pid"
TUNING_MODE_SHADOW = "shadow_learn"
TUNING_MODE_AUTO = "adaptive_auto"
TUNING_MODES = [
    TUNING_MODE_MANUAL,
    TUNING_MODE_SHADOW,
    TUNING_MODE_AUTO,
]
DEFAULT_TUNING_MODE = TUNING_MODE_SHADOW
DEFAULT_PREDICTION_MODE = "balanced"
DEFAULT_INERTIA_PROFILE = "fast_air"

SERVICE_RESET_LEARNING = "reset_learning"
SERVICE_BOOTSTRAP_INFLUXDB = "bootstrap_from_influxdb"

# InfluxDB v1 Historical Bootstrap Constants
DEFAULT_INFLUXDB_URL = "http://a0d7b954-influxdb:8086"
DEFAULT_INFLUXDB_DATABASE = "homeassistant"
DEFAULT_INFLUXDB_DAYS = 365
MAX_INFLUXDB_DAYS = 1095
DEFAULT_INFLUXDB_DEVICE_FIELD = "value"
INFLUXDB_CHUNK_DAYS = 30
INFLUXDB_MAX_SENSOR_GAP_MIN = 30

# Stage 5: Manual Override, Safety Watchdog, Cross-Coupling, Dual Deadband & Recorder
CONF_MANUAL_OVERRIDE_MIN = "manual_override_min"
CONF_MAX_RUN_MIN = "max_run_min"
CONF_SAFETY_REST_MIN = "safety_rest_min"
CONF_SENSOR_STALE_TIMEOUT_MIN = "sensor_stale_timeout_min"
CONF_COUPLED_DEHUMIDIFIER = "coupled_dehumidifier"
CONF_COUPLED_AC = "coupled_ac"
CONF_RECORDER_BOOTSTRAP = "recorder_bootstrap"

DEFAULT_MANUAL_OVERRIDE_MIN = 30
DEFAULT_MAX_RUN_MIN = 120
DEFAULT_SAFETY_REST_MIN = 15
DEFAULT_SENSOR_STALE_TIMEOUT_MIN = 0
DEFAULT_RECORDER_BOOTSTRAP = False

DUAL_MIN_DEADBAND_TEMP = 2.0
DUAL_MIN_DEADBAND_HUMIDITY = 5.0

# Stage 6: Custom Inertia Profile, Coasting Confirmation, Solar Guard & Switch Command Guard
CONF_CUSTOM_COAST_WINDOW_MIN = "custom_coast_window_min"
CONF_CUSTOM_TAU_EM_MIN = "custom_tau_em_min"
CONF_SOLAR_GUARD = "solar_guard"

DEFAULT_CUSTOM_COAST_WINDOW_MIN = 90
DEFAULT_CUSTOM_TAU_EM_MIN = 25
DEFAULT_SOLAR_GUARD = False
DEFAULT_COAST_WINDOW_FAST_AIR_MIN = 45.0
DEFAULT_COAST_WINDOW_HIGH_INERTIA_MIN = 180.0
DEFAULT_DEVICE_UNAVAILABLE_GRACE_SEC = 60
DEFAULT_SWITCH_CONFIRM_TIMEOUT = 1.5
DEFAULT_SWITCH_OFF_RETRY_DELAYS = (0.3, 0.7)

# Stage 7: High-Inertia Boiler Accuracy & Sunrise Saving
CONF_DYNAMIC_MIN_OFF_MULTIPLIER = "dynamic_min_off_multiplier"
DEFAULT_DYNAMIC_MIN_OFF_MULTIPLIER = 0.0

CONF_SUNRISE_SAVING_ENABLED = "sunrise_saving_enabled"
CONF_SUNRISE_START_OFFSET_MIN = "sunrise_saving_start_offset_min"
CONF_SUNRISE_END_OFFSET_MIN = "sunrise_saving_end_offset_min"

DEFAULT_SUNRISE_SAVING_ENABLED = False
DEFAULT_SUNRISE_START_OFFSET_MIN = 60
DEFAULT_SUNRISE_END_OFFSET_MIN = -60
MIN_SUNRISE_OFFSET_MIN = -180
MAX_SUNRISE_OFFSET_MIN = 180
STEP_SUNRISE_OFFSET_MIN = 5

# Stage 8: Measured Dead Time & Predictive ON
CONF_PREDICTIVE_ON_ENABLED = "predictive_on_enabled"
DEFAULT_PREDICTIVE_ON_ENABLED = False

# Stage 12: Ventilation Thermal Recovery Learning & Control
CONF_AUTO_APPLY_PID = "auto_apply_pid"
CONF_VENT_RECOVERY_CONTROL = "vent_recovery_control"
DEFAULT_VENT_RECOVERY_CONTROL = False
MIN_VENT_RECOVERY_EPISODES = 3

# Stage 11: Absolute Overheat Safety Latch
OVERHEAT_LATCH_TEMP_C = 35.0
OVERHEAT_RESET_TEMP_C = 34.0


def resolve_thermostat_type(entry: Any) -> str:
    """Resolve thermostat_type checking options (top & nested sections), then data, then default."""
    for source in (getattr(entry, "options", None), getattr(entry, "data", None)):
        if not isinstance(source, Mapping):
            continue
        val = source.get(CONF_THERMOSTAT_TYPE)
        if val is not None:
            return str(val)
        for sec in ("adaptive_learning", "ki_group", "ventilation", "section_0"):
            sec_dict = source.get(sec)
            if isinstance(sec_dict, Mapping) and sec_dict.get(CONF_THERMOSTAT_TYPE) is not None:
                return str(sec_dict[CONF_THERMOSTAT_TYPE])
    return DEFAULT_THERMOSTAT_TYPE


def is_heating_type(controller_type: str | None) -> bool:
    """Return True if controller type supports heating (heater or heat_cool)."""
    return controller_type in (
        THERMOSTAT_TYPE_HEATER,
        THERMOSTAT_TYPE_HEAT_COOL,
    )


def is_humidity_type(controller_type: str | None) -> bool:
    """Return True if controller type is humidity, dehumidity, or dual."""
    return controller_type in (
        THERMOSTAT_TYPE_DEHUMIDIFIER,
        THERMOSTAT_TYPE_HUMIDIFIER,
        THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY,
        "dehumidity",
        "humidity",
    )


def is_dual_controller(controller_type: str | None) -> bool:
    """Return True if controller type is dual (heat/cool or dehumidity/humidity)."""
    return controller_type in (
        THERMOSTAT_TYPE_HEAT_COOL,
        THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY,
    )


def duration_to_seconds(value: Any, default: int = 0) -> int:
    """Round durations up so whole seconds never shorten a protection interval."""
    if value is None or isinstance(value, bool):
        return default
    try:
        if isinstance(value, Mapping):
            total = 0.0
            for key, scale in (
                ("days", 86400), ("hours", 3600), ("minutes", 60),
                ("seconds", 1), ("milliseconds", 0.001),
            ):
                raw = value.get(key, 0)
                if isinstance(raw, bool):
                    return default
                part = float(raw or 0)
                if part < 0:
                    return default
                total += part * scale
        else:
            total = float(value.total_seconds() if hasattr(value, "total_seconds") else value)
        return math.ceil(total) if total >= 0 else default
    except (ValueError, TypeError, OverflowError):
        return default


def seconds_to_duration_dict(value: Any, default: int = 0) -> dict[str, int]:
    """Convert integer seconds or existing duration value into duration dict for DurationSelector."""
    total = duration_to_seconds(value, default)
    hours = total // 3600
    minutes = (total % 3600) // 60
    seconds = total % 60
    return {"hours": hours, "minutes": minutes, "seconds": seconds}

