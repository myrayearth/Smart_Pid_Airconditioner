"""Deterministic 7-day history pre-analysis for optional AI tuning support."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone, tzinfo
from functools import partial
import math
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import homeassistant.util.dt as dt_util

from .config_utils import convert_temperature_to_celsius, parse_temperature_state
from .const import (
    CONF_AI_SUPPORT,
    CONF_MIN_OFF_TIME,
    CONF_MIN_ON_TIME,
    CONF_PWM_DURATION,
    CONTROL_MODE_SWITCH_PWM,
    DEFAULT_MIN_OFF_TIME,
    DEFAULT_MIN_ON_TIME,
    DEFAULT_PWM_DURATION_SWITCH,
    DOMAIN,
    THERMOSTAT_TYPE_HEAT_COOL,
    THERMOSTAT_TYPE_HEATER,
    TUNING_MODE_AUTO,
)
from .learner import ConfidenceStage

DAILY_RECENCY_WEIGHTS: tuple[float, ...] = (0.30, 0.22, 0.16, 0.12, 0.09, 0.06, 0.05)
DEFAULT_ANALYSIS_DAYS = 7
MIN_ANALYSIS_DAYS = 1
MAX_ANALYSIS_DAYS = 14

UNDERSHOOT_TOLERANCE_C = 0.2
OVERSHOOT_TOLERANCE_C = 0.1
MIN_VALID_DAY_MINUTES = 30.0
OUTDOOR_BUCKET_WIDTH_C = 5.0
TARGET_BUCKET_WIDTH_C = 0.5
NON_HEATING_RISE_MIN_DELTA_C = 0.4
NON_HEATING_RISE_MIN_RATE_C_PER_MIN = 0.03
MANUAL_OVERRIDE_MISMATCH_SEC = 10.0

AI_ANALYSIS_STATUS_OPTIONS: tuple[str, ...] = (
    "idle",
    "ready",
    "insufficient_data",
    "evaluation_in_progress",
    "recorder_unavailable",
)

_INVALID_STATES = frozenset({"unavailable", "unknown", "none", "null", ""})
_RELAY_ON_STATES = frozenset({"on", "true", "1", "heat", "heating", "cool", "cooling"})
_RELAY_OFF_STATES = frozenset({"off", "false", "0", "idle"})
_SUMMARY_RECORD_KEYS = (
    "recommendation_id",
    "status",
    "reason",
    "evaluation",
    "observed_from",
    "observed_to",
    "expires_at",
    "prediction_mode",
    "pid",
)


def _round_or_none(value: float | None, digits: int = 3) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(float(value), digits)


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _to_utc_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        dt = dt_util.parse_datetime(value.strip())
        if dt is None:
            return None
    else:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _summarize_ai_record(record: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(record, Mapping) or not record:
        return None
    summary = {key: record[key] for key in _SUMMARY_RECORD_KEYS if key in record}
    return summary or None


def _passes_runtime_pid_bound(val: float, cur: float, man: float) -> bool:
    return (
        math.isfinite(val)
        and val >= 0.0
        and abs(val - cur) <= abs(cur) * 0.10
        and abs(val - man) <= abs(man) * 0.50
    )


def compute_allowed_pid_bounds(
    current_pid: Mapping[str, Any],
    manual_pid: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Compute per-gain intersection bounds guaranteeing submit_ai_recommendation acceptance.

    Excludes ``ke`` and locks any coefficient whose current or manual baseline is zero.
    """
    bounds: dict[str, dict[str, Any]] = {}
    for key in ("kp", "ki", "kd"):
        cur_raw = _to_float(current_pid.get(key))
        man_raw = _to_float(manual_pid.get(key))
        cur = cur_raw if cur_raw is not None else 0.0
        man = man_raw if man_raw is not None else 0.0

        if cur <= 0.0 or man <= 0.0:
            bounds[key] = {
                "current": round(cur, 4),
                "manual": round(man, 4),
                "min": round(cur, 4),
                "max": round(cur, 4),
                "locked_zero": True,
            }
            continue

        raw_lo = max(0.0, cur * 0.90, man * 0.50)
        raw_hi = min(cur * 1.10, man * 1.50)
        if raw_lo > raw_hi:
            bounds[key] = {
                "current": round(cur, 4),
                "manual": round(man, 4),
                "min": round(cur, 4),
                "max": round(cur, 4),
                "locked_zero": False,
            }
            continue

        lo = math.ceil(raw_lo * 10000.0) / 10000.0
        hi = math.floor(raw_hi * 10000.0) / 10000.0
        if lo <= hi and not _passes_runtime_pid_bound(lo, cur, man):
            lo = round(lo + 0.0001, 4)
        if lo <= hi and not _passes_runtime_pid_bound(hi, cur, man):
            hi = round(hi - 0.0001, 4)
        if lo > hi:
            lo = hi = round(cur, 4)

        bounds[key] = {
            "current": round(cur, 4),
            "manual": round(man, 4),
            "min": round(lo, 4),
            "max": round(hi, 4),
            "locked_zero": False,
        }
    return bounds


def compute_ai_eligibility(runtime: Any) -> dict[str, Any]:
    """Summarize Smart PID gates and blocking reasons matching _process_ai_recommendation."""
    options = getattr(runtime.entry, "options", {}) or {}
    ai_support_enabled = bool(options.get(CONF_AI_SUPPORT, False))
    ai_rec_enabled = bool(options.get("ai_recommendations_enabled", False))
    ai_pid_enabled = bool(options.get("ai_pid_enabled", False))
    auto_apply_pid = bool(runtime.auto_apply_pid)
    tuning_mode = str(runtime.tuning_mode)

    stage, pct = runtime.get_confidence()
    safety = runtime.snapshot.safety
    rls_samples = runtime._active_rls().sample_count
    coast_cycles = runtime.snapshot.coasting.accepted_count
    safety_allowed, safety_reason = safety.can_auto_apply(rls_samples, coast_cycles)
    eval_in_progress = safety.active_snapshot is not None

    supported_active = not runtime.is_humidity and runtime.is_active_runtime()
    stage_ready = stage in (ConfidenceStage.TUNED, ConfidenceStage.OPTIMIZED)

    blocking_reasons: list[str] = []
    if not supported_active:
        blocking_reasons.append("unsupported_or_unloaded")
    if not ai_support_enabled:
        blocking_reasons.append("ai_support_disabled")
    if not ai_rec_enabled or tuning_mode != TUNING_MODE_AUTO:
        blocking_reasons.append("ai_or_auto_mode_disabled")
    if not ai_pid_enabled or not auto_apply_pid:
        blocking_reasons.append("pid_switches_disabled")
    if not stage_ready:
        blocking_reasons.append("insufficient_valid_cycles")
    if eval_in_progress:
        blocking_reasons.append("evaluation_in_progress")
    if not safety_allowed and safety_reason and safety_reason not in blocking_reasons:
        blocking_reasons.append(safety_reason)

    can_apply_mode = (
        supported_active
        and ai_support_enabled
        and ai_rec_enabled
        and tuning_mode == TUNING_MODE_AUTO
        and stage_ready
        and not eval_in_progress
        and bool(safety_allowed)
    )
    can_apply_pid = can_apply_mode and ai_pid_enabled and auto_apply_pid

    return {
        "ai_support_enabled": ai_support_enabled,
        "tuning_mode": tuning_mode,
        "auto_apply_pid": auto_apply_pid,
        "ai_recommendations_enabled": ai_rec_enabled,
        "ai_pid_enabled": ai_pid_enabled,
        "confidence_stage": stage.value,
        "confidence_percent": pct,
        "evaluation_in_progress": eval_in_progress,
        "safety_can_auto_apply": bool(safety_allowed),
        "safety_reason": safety_reason,
        "can_apply_mode": can_apply_mode,
        "can_apply_pid": can_apply_pid,
        "blocking_reasons": blocking_reasons,
        "last_ai_recommendation": _summarize_ai_record(runtime.last_ai_recommendation),
        "last_ai_applied": _summarize_ai_record(options.get("last_ai_applied")),
    }


def _resolve_climate_entity_id(hass: HomeAssistant, entry_id: str) -> str | None:
    try:
        reg = er.async_get(hass)
        return reg.async_get_entity_id("climate", DOMAIN, f"{entry_id}_thermostat")
    except Exception:
        return None


def build_runtime_baseline(
    runtime: Any,
    climate_entity_id: str | None = None,
) -> dict[str, Any]:
    """Build current runtime configuration, PID bounds, eligibility, and diagnostics."""
    resolved_entity = climate_entity_id or _resolve_climate_entity_id(
        runtime.hass, runtime.entry.entry_id
    )
    defaults = runtime.get_bootstrap_defaults()

    kp, ki, _ = runtime.get_display_pid_params()
    kd = runtime.get_effective_kd(runtime.baseline.kd or 0.0)
    baseline_pid = {
        "kp": round(float(kp), 4),
        "ki": round(float(ki), 4),
        "kd": round(float(kd), 4),
    }
    manual_pid = {
        "kp": round(float(runtime.baseline.kp), 4),
        "ki": round(float(runtime.baseline.ki), 4),
        "kd": round(float(runtime.baseline.kd or 0.0), 4),
    }

    coasting = runtime.snapshot.coasting
    safety = runtime.snapshot.safety
    min_on_time = int(float(runtime._get_setting(CONF_MIN_ON_TIME, DEFAULT_MIN_ON_TIME)))
    min_off_time = int(float(runtime._get_setting(CONF_MIN_OFF_TIME, DEFAULT_MIN_OFF_TIME)))
    pwm_duration = int(float(runtime._get_setting(CONF_PWM_DURATION, DEFAULT_PWM_DURATION_SWITCH)))

    return {
        "entity_id": resolved_entity,
        "control_mode": defaults.get("control_mode"),
        "thermostat_type": defaults.get("thermostat_type"),
        "target_device": defaults.get("device_entity_id"),
        "indoor_sensor": defaults.get("indoor_sensor"),
        "outdoor_sensor": defaults.get("outdoor_sensor"),
        "vent_sensors": list(defaults.get("vent_sensors") or []),
        "baseline_pid": baseline_pid,
        "manual_pid": manual_pid,
        "recommended_pid": runtime.recommended.to_dict(),
        "allowed_pid_bounds": compute_allowed_pid_bounds(baseline_pid, manual_pid),
        "prediction_mode": runtime.prediction_mode,
        "eligibility": compute_ai_eligibility(runtime),
        "controller_diagnostics": {
            "response_delay_min": (
                round(coasting.response_delay_min, 2)
                if coasting.response_delay_min is not None
                else None
            ),
            "predicted_coast": round(float(runtime.get_predicted_coast()), 4),
            "coast_bias": round(float(coasting.coast_bias), 4),
            "mean_absolute_error": safety.mean_absolute_error,
            "last_signed_coast_error": safety.last_signed_coast_error,
            "ventilation_learning": {
                **runtime.snapshot.vent_learner.to_dict(),
                "active_recovery_plan": runtime.get_vent_recovery_plan(),
            },
            "sunrise_saving_enabled": bool(runtime.sunrise_saving_enabled),
            "solar_guard_enabled": bool(runtime.solar_guard_enabled),
            "predictive_on_enabled": bool(runtime.predictive_on_enabled),
            "vent_recovery_control_enabled": bool(runtime.vent_recovery_control_enabled),
            "min_on_time": min_on_time,
            "min_off_time": min_off_time,
            "pwm_duration": pwm_duration,
        },
    }


def _state_timestamp(state_obj: Any) -> datetime | None:
    for attr in ("last_updated", "last_changed", "last_reported"):
        ts = _to_utc_datetime(getattr(state_obj, attr, None))
        if ts is not None:
            return ts
    return None


def _parse_climate_record(
    state_obj: Any,
    *,
    default_unit: Any,
    thermostat_type: str,
) -> dict[str, Any]:
    raw_state = str(getattr(state_obj, "state", "") or "").strip().lower()
    raw_attrs = getattr(state_obj, "attributes", None)
    attrs: Mapping[str, Any] = raw_attrs if isinstance(raw_attrs, Mapping) else {}
    unit = attrs.get("temperature_unit") or attrs.get("unit_of_measurement") or default_unit

    def _conv(raw: Any) -> float | None:
        val = _to_float(raw)
        if val is None:
            return None
        c_val = convert_temperature_to_celsius(val, unit)
        return c_val if math.isfinite(c_val) else None

    indoor = _conv(attrs.get("indoor_temperature"))
    if indoor is None:
        indoor = _conv(attrs.get("current_temperature"))
    target = _conv(attrs.get("temperature"))
    outdoor = _conv(attrs.get("outdoor_temperature"))

    is_heating_attr = attrs.get("is_heating")
    if isinstance(is_heating_attr, bool):
        is_heating = is_heating_attr
    elif raw_state == "cool":
        is_heating = False
    elif raw_state == "heat":
        is_heating = True
    else:
        is_heating = thermostat_type in (THERMOSTAT_TYPE_HEATER, THERMOSTAT_TYPE_HEAT_COOL)

    switch_raw = attrs.get("switch_state")
    switch_on: bool | None
    if isinstance(switch_raw, bool):
        switch_on = switch_raw
    elif isinstance(switch_raw, str) and switch_raw.strip().lower() in _RELAY_ON_STATES:
        switch_on = True
    elif isinstance(switch_raw, str) and switch_raw.strip().lower() in _RELAY_OFF_STATES:
        switch_on = False
    else:
        switch_on = None

    return {
        "hvac_mode": raw_state,
        "active_hvac": raw_state not in ("off", *_INVALID_STATES),
        "is_heating": is_heating,
        "indoor_temp": indoor,
        "target_temp": target,
        "outdoor_temp": outdoor,
        "hvac_action": str(attrs.get("hvac_action") or "").strip().lower(),
        "switch_on": switch_on,
        "active_section": _to_float(attrs.get("active_section")),
        "pwm_duty_cycle": _to_float(attrs.get("pwm_duty_cycle")),
        "pwm_on_time": _to_float(attrs.get("pwm_on_time")),
        "pwm_duration": _to_float(attrs.get("pwm_duration")),
        "min_on_time": _to_float(attrs.get("min_on_time")),
        "min_off_time": _to_float(attrs.get("min_off_time")),
        "time_to_next_switch": _to_float(attrs.get("time_to_next_switch")),
        "fail_safe_active": bool(attrs.get("fail_safe_active", False)),
        "overheat_latched": bool(attrs.get("overheat_latched", False)),
        "ventilation_state": str(attrs.get("ventilation_state") or "normal").strip().lower(),
        "vent_cooldown_sec": float(_to_float(attrs.get("ventilation_cooldown_remaining_sec")) or 0.0),
        "learning_blocked": bool(attrs.get("learning_blocked", False)),
    }


def _parse_relay_record(state_obj: Any) -> str:
    raw = str(getattr(state_obj, "state", "") or "").strip().lower()
    if raw in _RELAY_ON_STATES:
        return "on"
    if raw in _RELAY_OFF_STATES:
        return "off"
    return "unavailable"


def _parse_sun_record(state_obj: Any) -> str | None:
    raw = str(getattr(state_obj, "state", "") or "").strip().lower()
    if raw in _INVALID_STATES:
        return None
    return raw


def _build_timeline(
    states: list[Any] | None,
    parser: Any,
) -> list[tuple[datetime, Any]]:
    records: list[tuple[datetime, Any]] = []
    for st in states or ():
        ts = _state_timestamp(st)
        if ts is None:
            continue
        records.append((ts, parser(st)))
    records.sort(key=lambda item: item[0])
    return records


def _new_day_bucket(day_label: str, slot_start_local: datetime, base_weight: float) -> dict[str, Any]:
    return {
        "day_label": day_label,
        "date": slot_start_local.date().isoformat(),
        "base_weight": base_weight,
        "effective_weight": 0.0,
        "valid_for_weight": False,
        "pre_change": False,
        "total_observed_min": 0.0,
        "valid_heating_min": 0.0,
        "post_change_valid_min": 0.0,
        "undershoot_total_min": 0.0,
        "undershoot_sustained_min": 0.0,
        "startup_delay_min": 0.0,
        "max_undershoot_c": 0.0,
        "overshoot_clean_min": 0.0,
        "max_overshoot_clean_c": 0.0,
        "coast_peak_overshoot_count": 0,
        "max_coast_peak_overshoot_c": 0.0,
        "relay_on_count": 0,
        "relay_on_min": 0.0,
        "min_on_pulse_sec": None,
        "solar_gain_min": 0.0,
        "ventilation_min": 0.0,
        "non_heating_rise_min": 0.0,
        "sensor_missing_min": 0.0,
        "protection_min": 0.0,
        "pwm_constraint_mismatch_min": 0.0,
        "suspected_manual_override_min": 0.0,
        "off_or_idle_mode_min": 0.0,
        "_err_sum": 0.0,
        "_abs_err_sum": 0.0,
        "_out_sum": 0.0,
        "_out_min": 0.0,
        "_tgt_sum": 0.0,
    }


def _outdoor_bucket_label(outdoor_c: float | None) -> str:
    if outdoor_c is None or not math.isfinite(outdoor_c):
        return "unknown"
    lo = int(math.floor(outdoor_c / OUTDOOR_BUCKET_WIDTH_C) * OUTDOOR_BUCKET_WIDTH_C)
    hi = lo + int(OUTDOOR_BUCKET_WIDTH_C)
    return f"{lo}~{hi}°C"


def _is_pwm_constraint_mismatch(clim: Mapping[str, Any], relay_on: bool) -> bool:
    duty = clim.get("pwm_duty_cycle")
    if duty is None:
        return False
    pwm_dur = float(clim.get("pwm_duration") or DEFAULT_PWM_DURATION_SWITCH)
    min_on = float(clim.get("min_on_time") or 0.0)
    min_off = float(clim.get("min_off_time") or 0.0)
    calc_on = clim.get("pwm_on_time")
    if calc_on is None and pwm_dur > 0:
        calc_on = pwm_dur * (max(0.0, min(100.0, duty)) / 100.0)

    if duty > 0.0 and not relay_on and calc_on is not None and min_on > 0.0 and calc_on < min_on:
        return True
    if duty <= 0.0 and relay_on:
        return True
    if duty >= 100.0 and not relay_on:
        return True
    if (
        duty < 100.0
        and relay_on
        and calc_on is not None
        and pwm_dur > 0.0
        and min_off > 0.0
        and 0.0 < (pwm_dur - calc_on) < min_off
    ):
        return True
    return False


def _finalize_day_record(raw: dict[str, Any]) -> dict[str, Any]:
    valid_min = raw["valid_heating_min"]
    return {
        "day_label": raw["day_label"],
        "date": raw["date"],
        "base_weight": round(raw["base_weight"], 4),
        "effective_weight": round(raw["effective_weight"], 4),
        "valid_for_weight": raw["valid_for_weight"],
        "pre_change": raw["pre_change"],
        "total_observed_min": round(raw["total_observed_min"], 2),
        "valid_heating_min": round(valid_min, 2),
        "undershoot_total_min": round(raw["undershoot_total_min"], 2),
        "undershoot_sustained_min": round(raw["undershoot_sustained_min"], 2),
        "startup_delay_min": round(raw["startup_delay_min"], 2),
        "max_undershoot_c": round(raw["max_undershoot_c"], 3),
        "overshoot_clean_min": round(raw["overshoot_clean_min"], 2),
        "max_overshoot_clean_c": round(raw["max_overshoot_clean_c"], 3),
        "coast_peak_overshoot_count": raw["coast_peak_overshoot_count"],
        "max_coast_peak_overshoot_c": round(raw["max_coast_peak_overshoot_c"], 3),
        "mean_error_c": _round_or_none(raw["_err_sum"] / valid_min) if valid_min > 0 else None,
        "mae_c": _round_or_none(raw["_abs_err_sum"] / valid_min) if valid_min > 0 else None,
        "relay_on_count": raw["relay_on_count"],
        "relay_on_min": round(raw["relay_on_min"], 2),
        "min_on_pulse_sec": _round_or_none(raw["min_on_pulse_sec"], 1),
        "avg_outdoor_c": (
            _round_or_none(raw["_out_sum"] / raw["_out_min"], 2) if raw["_out_min"] > 0 else None
        ),
        "avg_target_c": _round_or_none(raw["_tgt_sum"] / valid_min, 2) if valid_min > 0 else None,
        "solar_gain_min": round(raw["solar_gain_min"], 2),
        "ventilation_min": round(raw["ventilation_min"], 2),
        "non_heating_rise_min": round(raw["non_heating_rise_min"], 2),
        "sensor_missing_min": round(raw["sensor_missing_min"], 2),
        "protection_min": round(raw["protection_min"], 2),
        "pwm_constraint_mismatch_min": round(raw["pwm_constraint_mismatch_min"], 2),
        "suspected_manual_override_min": round(raw["suspected_manual_override_min"], 2),
        "off_or_idle_mode_min": round(raw["off_or_idle_mode_min"], 2),
    }


def _detect_d1_isolated_anomaly(
    days_by_label: Mapping[str, dict[str, Any]],
) -> dict[str, Any]:
    d1 = days_by_label.get("D-1")
    others = [
        rec
        for label, rec in days_by_label.items()
        if label != "D-1" and rec["valid_for_weight"]
    ]
    if not d1 or not d1["valid_for_weight"] or not others:
        return {"flag": False, "reason": "insufficient_comparison_days"}

    d1_under = d1["undershoot_sustained_min"]
    other_avg_under = sum(d["undershoot_sustained_min"] for d in others) / len(others)
    under_isolated = d1_under >= 60.0 and (
        other_avg_under < 15.0 or other_avg_under < d1_under * 0.20
    )

    d1_over = d1["max_overshoot_clean_c"]
    other_max_over = max(d["max_overshoot_clean_c"] for d in others)
    over_isolated = d1_over > 0.5 and (
        other_max_over <= 0.2 or other_max_over < d1_over * 0.20
    )

    if under_isolated and over_isolated:
        return {"flag": True, "reason": "d1_undershoot_and_overshoot_not_repeated_in_d2_d7"}
    if under_isolated:
        return {"flag": True, "reason": "d1_undershoot_not_repeated_in_d2_d7"}
    if over_isolated:
        return {"flag": True, "reason": "d1_overshoot_not_repeated_in_d2_d7"}
    return {"flag": False, "reason": "consistent_or_normal"}


def analyze_history_window(
    *,
    climate_states: list[Any],
    relay_states: list[Any] | None = None,
    sun_states: list[Any] | None = None,
    outdoor_states: list[Any] | None = None,
    now_utc: datetime,
    days: int = DEFAULT_ANALYSIS_DAYS,
    local_tz: tzinfo | None = None,
    local_tz_name: str | None = None,
    temperature_unit: Any = "°C",
    control_mode: str = CONTROL_MODE_SWITCH_PWM,
    thermostat_type: str = THERMOSTAT_TYPE_HEATER,
    response_delay_min: float | None = None,
    max_coast_window_min: float = 60.0,
    setting_changed_at: datetime | str | None = None,
    evaluation_in_progress: bool = False,
    entity_id: str | None = None,
    baseline_snapshot: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically analyze HA history into weighted metrics, disturbances, and buckets."""
    tz = local_tz
    if tz is None and local_tz_name:
        try:
            tz = ZoneInfo(local_tz_name)
        except Exception:
            tz = None
    if tz is None:
        tz = timezone.utc

    days_clamped = max(MIN_ANALYSIS_DAYS, min(MAX_ANALYSIS_DAYS, int(days)))
    end_utc = _to_utc_datetime(now_utc) or datetime.now(timezone.utc)
    start_utc = end_utc - timedelta(days=days_clamped)
    change_utc = _to_utc_datetime(setting_changed_at)
    change_in_window = (
        change_utc if change_utc is not None and start_utc < change_utc < end_utc else None
    )

    clim_tl = _build_timeline(
        climate_states,
        partial(_parse_climate_record, default_unit=temperature_unit, thermostat_type=thermostat_type),
    )
    relay_tl = _build_timeline(relay_states, _parse_relay_record)
    sun_tl = _build_timeline(sun_states, _parse_sun_record)
    out_tl = _build_timeline(
        outdoor_states,
        partial(parse_temperature_state, default_unit=temperature_unit),
    )

    # Create day buckets (D-1 = most recent 24h)
    day_slots: list[tuple[str, datetime, datetime, dict[str, Any]]] = []
    for k in range(1, days_clamped + 1):
        slot_end = end_utc - timedelta(days=k - 1)
        slot_start = end_utc - timedelta(days=k)
        label = f"D-{k}"
        base_w = DAILY_RECENCY_WEIGHTS[k - 1] if k <= len(DAILY_RECENCY_WEIGHTS) else 0.0
        bucket = _new_day_bucket(label, slot_start.astimezone(tz), base_w)
        day_slots.append((label, slot_start, slot_end, bucket))

    # Build sorted cut points across streams, day boundaries, and setting-change boundary
    cut_points: set[datetime] = {start_utc, end_utc}
    for _, slot_start, slot_end, _ in day_slots:
        cut_points.add(slot_start)
        cut_points.add(slot_end)
    if change_in_window is not None:
        cut_points.add(change_in_window)
    for tl in (clim_tl, relay_tl, sun_tl, out_tl):
        for ts, _ in tl:
            if start_utc <= ts <= end_utc:
                cut_points.add(ts)
    ordered_cuts = sorted(cut_points)

    # Advance stream pointers to initialize state at start_utc
    clim_idx = 0
    relay_idx = 0
    sun_idx = 0
    out_idx = 0
    cur_clim: dict[str, Any] | None = None
    cur_relay: str | None = None
    cur_sun: str | None = None
    cur_out: float | None = None

    while clim_idx < len(clim_tl) and clim_tl[clim_idx][0] <= start_utc:
        cur_clim = clim_tl[clim_idx][1]
        clim_idx += 1
    while relay_idx < len(relay_tl) and relay_tl[relay_idx][0] <= start_utc:
        cur_relay = relay_tl[relay_idx][1]
        relay_idx += 1
    while sun_idx < len(sun_tl) and sun_tl[sun_idx][0] <= start_utc:
        cur_sun = sun_tl[sun_idx][1]
        sun_idx += 1
    while out_idx < len(out_tl) and out_tl[out_idx][0] <= start_utc:
        if out_tl[out_idx][1] is not None:
            cur_out = out_tl[out_idx][1]
        out_idx += 1

    has_relay_stream = len(relay_tl) > 0
    effective_delay_min = max(0.0, float(response_delay_min or 0.0))
    coast_window_min = max(0.0, float(max_coast_window_min or 0.0))

    def _effective_relay_state(clim: Mapping[str, Any] | None) -> tuple[bool, bool]:
        """Return (relay_on, relay_known)."""
        if has_relay_stream and cur_relay in ("on", "off"):
            return cur_relay == "on", True
        if clim is None:
            return False, False
        if control_mode == CONTROL_MODE_SWITCH_PWM and clim.get("switch_on") is not None:
            return bool(clim["switch_on"]), True
        hvac_act = clim.get("hvac_action", "")
        if hvac_act in ("heating", "cooling"):
            return True, True
        if hvac_act in ("idle", "off"):
            return False, True
        sec = clim.get("active_section")
        if sec is not None:
            return sec > 0, True
        return False, False

    def _day_for_ts(ts: datetime) -> dict[str, Any]:
        for _, s_start, s_end, bucket in day_slots:
            if s_start <= ts < s_end:
                return bucket
        return day_slots[0][3]

    prev_relay_on, prev_relay_known = _effective_relay_state(cur_clim)
    relay_on_started_at: datetime | None = start_utc if (prev_relay_known and prev_relay_on) else None
    relay_on_started_in_window = False
    last_relay_off_at: datetime | None = None

    # Coasting peak overshoot tracking after relay OFF
    coast_deadline: datetime | None = None
    coast_contaminated = False
    coast_peak_over: float = 0.0
    coast_day_bucket: dict[str, Any] | None = None

    # Episode trackers for solar gain and non-heating rise while relay OFF
    solar_episode_rise = 0.0
    off_min_temp_after_coast: float | None = None
    non_heating_rise_latched = False
    prev_indoor_temp: float | None = cur_clim.get("indoor_temp") if cur_clim else None

    # Pre-change vs post-change aggregate (when setting_changed_at splits the window)
    was_pre_change = False
    pre_change_stats: dict[str, float] = {
        "valid_heating_min": 0.0,
        "undershoot_sustained_min": 0.0,
        "overshoot_clean_min": 0.0,
        "max_overshoot_clean_c": 0.0,
        "relay_on_min": 0.0,
        "relay_on_count": 0.0,
    }
    bucket_acc: dict[tuple[str, float], dict[str, Any]] = {}

    def _close_coast_window() -> None:
        nonlocal coast_deadline, coast_contaminated, coast_peak_over, coast_day_bucket
        if (
            coast_deadline is not None
            and not coast_contaminated
            and coast_peak_over > OVERSHOOT_TOLERANCE_C
            and coast_day_bucket is not None
        ):
            coast_day_bucket["coast_peak_overshoot_count"] += 1
            coast_day_bucket["max_coast_peak_overshoot_c"] = max(
                coast_day_bucket["max_coast_peak_overshoot_c"],
                coast_peak_over,
            )
        coast_deadline = None
        coast_contaminated = False
        coast_peak_over = 0.0
        coast_day_bucket = None

    for idx in range(len(ordered_cuts) - 1):
        t_a = ordered_cuts[idx]
        t_b = ordered_cuts[idx + 1]
        seg_min = (t_b - t_a).total_seconds() / 60.0
        if seg_min <= 0.0:
            continue

        # Advance streams up to and including t_a
        while clim_idx < len(clim_tl) and clim_tl[clim_idx][0] <= t_a:
            cur_clim = clim_tl[clim_idx][1]
            clim_idx += 1
        while relay_idx < len(relay_tl) and relay_tl[relay_idx][0] <= t_a:
            cur_relay = relay_tl[relay_idx][1]
            relay_idx += 1
        while sun_idx < len(sun_tl) and sun_tl[sun_idx][0] <= t_a:
            cur_sun = sun_tl[sun_idx][1]
            sun_idx += 1
        while out_idx < len(out_tl) and out_tl[out_idx][0] <= t_a:
            if out_tl[out_idx][1] is not None:
                cur_out = out_tl[out_idx][1]
            out_idx += 1

        day_bucket = _day_for_ts(t_a)
        day_bucket["total_observed_min"] += seg_min
        is_pre_change = change_in_window is not None and t_a < change_in_window
        if was_pre_change and not is_pre_change:
            _close_coast_window()
        was_pre_change = is_pre_change

        relay_on, relay_known = _effective_relay_state(cur_clim)
        if idx > 0 and relay_known:
            if not prev_relay_on and relay_on:
                _close_coast_window()
                if is_pre_change:
                    pre_change_stats["relay_on_count"] += 1.0
                else:
                    day_bucket["relay_on_count"] += 1
                relay_on_started_at = t_a
                relay_on_started_in_window = True
                solar_episode_rise = 0.0
                off_min_temp_after_coast = None
                non_heating_rise_latched = False
            elif prev_relay_on and not relay_on:
                if (
                    not is_pre_change
                    and relay_on_started_at is not None
                    and relay_on_started_in_window
                    and (change_in_window is None or relay_on_started_at >= change_in_window)
                ):
                    pulse_sec = (t_a - relay_on_started_at).total_seconds()
                    if pulse_sec > 0.0:
                        existing_min = day_bucket["min_on_pulse_sec"]
                        day_bucket["min_on_pulse_sec"] = (
                            pulse_sec if existing_min is None else min(existing_min, pulse_sec)
                        )
                relay_on_started_at = None
                relay_on_started_in_window = False
                last_relay_off_at = t_a
                if not is_pre_change and coast_window_min > 0.0 and cur_clim and cur_clim["active_hvac"]:
                    coast_deadline = t_a + timedelta(minutes=coast_window_min)
                    coast_contaminated = False
                    coast_peak_over = 0.0
                    coast_day_bucket = day_bucket
                solar_episode_rise = 0.0
                off_min_temp_after_coast = None
                non_heating_rise_latched = False
        prev_relay_on, prev_relay_known = relay_on, relay_known

        if relay_on:
            if is_pre_change:
                pre_change_stats["relay_on_min"] += seg_min
            else:
                day_bucket["relay_on_min"] += seg_min

        if coast_deadline is not None and t_a >= coast_deadline:
            _close_coast_window()

        # Determine indoor temp at t_a and t_b (if climate updates at t_b)
        indoor_now = cur_clim["indoor_temp"] if cur_clim else None
        if indoor_now is None:
            indoor_now = prev_indoor_temp
        next_indoor = indoor_now
        j = clim_idx
        while j < len(clim_tl) and clim_tl[j][0] == t_b:
            cand_next = clim_tl[j][1].get("indoor_temp")
            if cand_next is not None:
                next_indoor = cand_next
            j += 1
        seg_dt = (
            (next_indoor - indoor_now)
            if (indoor_now is not None and next_indoor is not None)
            else 0.0
        )
        if cur_clim and cur_clim["indoor_temp"] is not None:
            prev_indoor_temp = cur_clim["indoor_temp"]

        # Classification priority 1: missing / unavailable sensor or target
        if (
            cur_clim is None
            or cur_clim["hvac_mode"] in _INVALID_STATES
            or cur_clim["indoor_temp"] is None
            or cur_clim["target_temp"] is None
        ):
            if not is_pre_change:
                day_bucket["sensor_missing_min"] += seg_min
            coast_contaminated = True
            continue

        # Classification priority 2: off/idle HVAC mode
        if not cur_clim["active_hvac"]:
            if not is_pre_change:
                day_bucket["off_or_idle_mode_min"] += seg_min
            _close_coast_window()
            continue

        # Classification priority 3: overheat latch or fail-safe protection
        if cur_clim["overheat_latched"] or cur_clim["fail_safe_active"]:
            if not is_pre_change:
                day_bucket["protection_min"] += seg_min
            coast_contaminated = True
            continue

        # Classification priority 4: ventilation or cooldown blocking
        if (
            cur_clim["ventilation_state"] != "normal"
            or cur_clim["learning_blocked"]
            or cur_clim["vent_cooldown_sec"] > 0.0
        ):
            if not is_pre_change:
                day_bucket["ventilation_min"] += seg_min
            _close_coast_window()
            continue

        # Classification priority 5: suspected manual override (>10s mismatch between climate & relay)
        if (
            has_relay_stream
            and control_mode == CONTROL_MODE_SWITCH_PWM
            and cur_relay in ("on", "off")
            and cur_clim["switch_on"] is not None
            and (cur_relay == "on") != cur_clim["switch_on"]
            and (t_b - t_a).total_seconds() > MANUAL_OVERRIDE_MISMATCH_SEC
        ):
            if not is_pre_change:
                day_bucket["suspected_manual_override_min"] += seg_min
            coast_contaminated = True
            continue

        # Classification priority 6: PWM min_on / min_off protection mismatch
        if control_mode == CONTROL_MODE_SWITCH_PWM and _is_pwm_constraint_mismatch(cur_clim, relay_on):
            if not is_pre_change:
                day_bucket["pwm_constraint_mismatch_min"] += seg_min
            coast_contaminated = True
            continue

        indoor_c = float(cur_clim["indoor_temp"])
        target_c = float(cur_clim["target_temp"])
        outdoor_c = cur_clim["outdoor_temp"] if cur_clim["outdoor_temp"] is not None else cur_out
        is_heating = bool(cur_clim["is_heating"])
        signed_err = (target_c - indoor_c) if is_heating else (indoor_c - target_c)
        overshoot_c = -signed_err

        # Classification priority 7: daytime solar gain while relay OFF (heating only)
        if is_heating and not relay_on and cur_sun == "above_horizon":
            if seg_dt > 0.0:
                solar_episode_rise += seg_dt
                if not is_pre_change:
                    day_bucket["solar_gain_min"] += seg_min
                coast_contaminated = True
                continue
            if solar_episode_rise >= 0.1 and overshoot_c > 0.0:
                if not is_pre_change:
                    day_bucket["solar_gain_min"] += seg_min
                coast_contaminated = True
                continue
            if overshoot_c <= 0.0:
                solar_episode_rise = 0.0
        elif relay_on or cur_sun != "above_horizon":
            solar_episode_rise = 0.0

        # Classification priority 8: non-heating rapid rise after coast window (heating only)
        off_elapsed_min = (
            (t_a - last_relay_off_at).total_seconds() / 60.0
            if last_relay_off_at is not None
            else math.inf
        )
        duty = cur_clim.get("pwm_duty_cycle")
        low_or_off = (not relay_on) and (duty is None or duty < 10.0)
        if is_heating and low_or_off and off_elapsed_min >= coast_window_min:
            if off_min_temp_after_coast is None or indoor_c < off_min_temp_after_coast:
                off_min_temp_after_coast = indoor_c
            cum_rise = max(indoor_c, next_indoor if next_indoor is not None else indoor_c) - off_min_temp_after_coast
            rate = (seg_dt / seg_min) if seg_min > 0.0 else 0.0
            if (
                cum_rise >= NON_HEATING_RISE_MIN_DELTA_C
                or rate >= NON_HEATING_RISE_MIN_RATE_C_PER_MIN
            ):
                non_heating_rise_latched = True
            if non_heating_rise_latched and (seg_dt > 0.0 or overshoot_c > 0.0):
                if not is_pre_change:
                    day_bucket["non_heating_rise_min"] += seg_min
                coast_contaminated = True
                continue
            if overshoot_c <= 0.0 and seg_dt <= 0.0:
                non_heating_rise_latched = False
        else:
            off_min_temp_after_coast = None
            non_heating_rise_latched = False

        # Clean active control segment
        if is_pre_change:
            pre_change_stats["valid_heating_min"] += seg_min
            if signed_err > UNDERSHOOT_TOLERANCE_C:
                if relay_on and relay_on_started_at is not None and effective_delay_min > 0.0:
                    delay_end = relay_on_started_at + timedelta(minutes=effective_delay_min)
                    if t_b <= delay_end:
                        startup_part = seg_min
                    elif t_a < delay_end:
                        startup_part = (delay_end - t_a).total_seconds() / 60.0
                    else:
                        startup_part = 0.0
                    sustained_part = max(0.0, seg_min - startup_part)
                else:
                    sustained_part = seg_min
                pre_change_stats["undershoot_sustained_min"] += sustained_part
            if overshoot_c > OVERSHOOT_TOLERANCE_C:
                pre_change_stats["overshoot_clean_min"] += seg_min
                pre_change_stats["max_overshoot_clean_c"] = max(
                    pre_change_stats["max_overshoot_clean_c"], overshoot_c
                )
            continue

        day_bucket["valid_heating_min"] += seg_min
        day_bucket["_err_sum"] += signed_err * seg_min
        day_bucket["_abs_err_sum"] += abs(signed_err) * seg_min
        day_bucket["_tgt_sum"] += target_c * seg_min
        if outdoor_c is not None and math.isfinite(outdoor_c):
            day_bucket["_out_sum"] += outdoor_c * seg_min
            day_bucket["_out_min"] += seg_min

        # Undershoot split between startup delay and sustained shortfall
        sustained_under_seg = 0.0
        if signed_err > UNDERSHOOT_TOLERANCE_C:
            day_bucket["undershoot_total_min"] += seg_min
            day_bucket["max_undershoot_c"] = max(day_bucket["max_undershoot_c"], signed_err)
            if relay_on and relay_on_started_at is not None and effective_delay_min > 0.0:
                delay_end = relay_on_started_at + timedelta(minutes=effective_delay_min)
                if t_b <= delay_end:
                    startup_part = seg_min
                elif t_a < delay_end:
                    startup_part = (delay_end - t_a).total_seconds() / 60.0
                else:
                    startup_part = 0.0
                sustained_part = max(0.0, seg_min - startup_part)
            else:
                startup_part = 0.0
                sustained_part = seg_min

            day_bucket["startup_delay_min"] += startup_part
            day_bucket["undershoot_sustained_min"] += sustained_part
            sustained_under_seg = sustained_part

        # Clean overshoot & coast peak tracking
        clean_over_seg = 0.0
        if overshoot_c > OVERSHOOT_TOLERANCE_C:
            day_bucket["overshoot_clean_min"] += seg_min
            day_bucket["max_overshoot_clean_c"] = max(
                day_bucket["max_overshoot_clean_c"], overshoot_c
            )
            clean_over_seg = seg_min
            if coast_deadline is not None and not coast_contaminated and not relay_on:
                coast_peak_over = max(coast_peak_over, overshoot_c)

        # Accumulate outdoor × target bucket (post-change primary window only)
        out_label = _outdoor_bucket_label(outdoor_c)
        tgt_rounded = round(round(target_c / TARGET_BUCKET_WIDTH_C) * TARGET_BUCKET_WIDTH_C, 1)
        b_key = (out_label, tgt_rounded)
        b_entry = bucket_acc.get(b_key)
        if b_entry is None:
            b_entry = {
                "outdoor_band": out_label,
                "target_c": tgt_rounded,
                "valid_min": 0.0,
                "undershoot_sustained_min": 0.0,
                "overshoot_clean_min": 0.0,
                "max_overshoot_c": 0.0,
                "max_undershoot_c": 0.0,
                "err_sum": 0.0,
                "days_present": set(),
            }
            bucket_acc[b_key] = b_entry
        b_entry["valid_min"] += seg_min
        b_entry["undershoot_sustained_min"] += sustained_under_seg
        b_entry["overshoot_clean_min"] += clean_over_seg
        if overshoot_c > OVERSHOOT_TOLERANCE_C:
            b_entry["max_overshoot_c"] = max(b_entry["max_overshoot_c"], overshoot_c)
        if signed_err > UNDERSHOOT_TOLERANCE_C:
            b_entry["max_undershoot_c"] = max(b_entry["max_undershoot_c"], signed_err)
        b_entry["err_sum"] += signed_err * seg_min
        b_entry["days_present"].add(day_bucket["day_label"])

    _close_coast_window()

    # Mark pre-change days and compute re-normalized recency weights
    excluded_days: list[dict[str, str]] = []
    valid_weight_days: list[dict[str, Any]] = []
    for _, slot_start, slot_end, raw in day_slots:
        if change_in_window is not None:
            if slot_end <= change_in_window or (
                slot_start < change_in_window < slot_end
                and raw["valid_heating_min"] < MIN_VALID_DAY_MINUTES
            ):
                raw["pre_change"] = True
                excluded_days.append({"day_label": raw["day_label"], "reason": "pre_change"})
                continue

        if raw["base_weight"] <= 0.0:
            excluded_days.append(
                {"day_label": raw["day_label"], "reason": "outside_7d_recency_weights"}
            )
            continue

        if raw["valid_heating_min"] < MIN_VALID_DAY_MINUTES:
            excluded_days.append({"day_label": raw["day_label"], "reason": "no_heating_data"})
            continue

        raw["valid_for_weight"] = True
        valid_weight_days.append(raw)

    total_base = sum(d["base_weight"] for d in valid_weight_days)
    effective_weights: dict[str, float] = {}
    if total_base > 0.0:
        for d in valid_weight_days:
            w = d["base_weight"] / total_base
            d["effective_weight"] = w
            effective_weights[d["day_label"]] = round(w, 4)

    daily_records = [_finalize_day_record(raw) for _, _, _, raw in day_slots]
    days_by_label = {rec["day_label"]: rec for rec in daily_records}

    # Aggregate weighted metrics
    valid_days_count = len(valid_weight_days)
    valid_heating_min_total = sum(d["valid_heating_min"] for d in valid_weight_days)
    total_relay_on_count = sum(d["relay_on_count"] for d in valid_weight_days)
    total_relay_on_min = sum(d["relay_on_min"] for d in valid_weight_days)

    def _wavg(field_key: str) -> float | None:
        if valid_days_count == 0 or total_base <= 0.0:
            return None
        return round(
            sum(days_by_label[d["day_label"]][field_key] * d["effective_weight"] for d in valid_weight_days),
            3,
        )

    def _wavg_opt(field_key: str) -> float | None:
        pairs = [
            (days_by_label[d["day_label"]][field_key], d["effective_weight"])
            for d in valid_weight_days
            if days_by_label[d["day_label"]][field_key] is not None
        ]
        w_sum = sum(w for _, w in pairs)
        if w_sum <= 0.0:
            return None
        return round(sum(float(v) * w for v, w in pairs) / w_sum, 3)

    weighted_metrics = {
        "valid_days_count": valid_days_count,
        "valid_heating_min_total": round(valid_heating_min_total, 2),
        "weighted_valid_heating_min_per_day": _wavg("valid_heating_min"),
        "weighted_undershoot_total_min": _wavg("undershoot_total_min"),
        "weighted_undershoot_sustained_min": _wavg("undershoot_sustained_min"),
        "weighted_overshoot_clean_min": _wavg("overshoot_clean_min"),
        "max_overshoot_clean_c": (
            round(max(d["max_overshoot_clean_c"] for d in valid_weight_days), 3)
            if valid_days_count > 0
            else None
        ),
        "max_undershoot_c": (
            round(max(d["max_undershoot_c"] for d in valid_weight_days), 3)
            if valid_days_count > 0
            else None
        ),
        "total_coast_peak_overshoot_count": sum(
            d["coast_peak_overshoot_count"] for d in valid_weight_days
        ),
        "max_coast_peak_overshoot_c": (
            round(max(d["max_coast_peak_overshoot_c"] for d in valid_weight_days), 3)
            if valid_days_count > 0
            else None
        ),
        "weighted_mean_error_c": _wavg_opt("mean_error_c"),
        "weighted_mae_c": _wavg_opt("mae_c"),
        "total_relay_on_count": total_relay_on_count,
        "weighted_relay_on_count_per_day": _wavg("relay_on_count"),
        "total_relay_on_min": round(total_relay_on_min, 2),
        "weighted_relay_on_min_per_day": _wavg("relay_on_min"),
        "avg_outdoor_c": _wavg_opt("avg_outdoor_c"),
        "avg_target_c": _wavg_opt("avg_target_c"),
    }

    disturbance_summary = {
        key: round(sum(raw[key] for _, _, _, raw in day_slots), 2)
        for key in (
            "solar_gain_min",
            "ventilation_min",
            "non_heating_rise_min",
            "startup_delay_min",
            "sensor_missing_min",
            "protection_min",
            "pwm_constraint_mismatch_min",
            "suspected_manual_override_min",
            "off_or_idle_mode_min",
        )
    }

    all_buckets_sorted = sorted(
        bucket_acc.values(),
        key=lambda item: item["valid_min"],
        reverse=True,
    )
    buckets = [
        {
            "outdoor_band": b["outdoor_band"],
            "target_c": b["target_c"],
            "valid_min": round(b["valid_min"], 2),
            "undershoot_sustained_min": round(b["undershoot_sustained_min"], 2),
            "overshoot_clean_min": round(b["overshoot_clean_min"], 2),
            "max_overshoot_c": round(b["max_overshoot_c"], 3),
            "max_undershoot_c": round(b["max_undershoot_c"], 3),
            "mean_error_c": _round_or_none(b["err_sum"] / b["valid_min"]) if b["valid_min"] > 0 else None,
            "days_present": sorted(b["days_present"]),
        }
        for b in all_buckets_sorted[:8]
    ]

    d1_isolated = _detect_d1_isolated_anomaly(days_by_label)
    if evaluation_in_progress:
        pre_status = "evaluation_in_progress"
    elif valid_days_count == 0 or valid_heating_min_total < MIN_VALID_DAY_MINUTES:
        pre_status = "insufficient_data"
    else:
        pre_status = "ready"

    observed_from_iso = start_utc.astimezone(tz).isoformat()
    observed_to_iso = end_utc.astimezone(tz).isoformat()
    slug_raw = (entity_id or "smart_pid").split(".", 1)[-1].replace("_", "-")
    max_slug_len = max(1, 100 - len(observed_to_iso) - 1)
    rec_id_hint = f"{slug_raw[:max_slug_len]}-{observed_to_iso}"

    pre_change_summary = (
        {
            "setting_changed_at": change_in_window.astimezone(tz).isoformat(),
            "valid_heating_min": round(pre_change_stats["valid_heating_min"], 2),
            "undershoot_sustained_min": round(pre_change_stats["undershoot_sustained_min"], 2),
            "overshoot_clean_min": round(pre_change_stats["overshoot_clean_min"], 2),
            "max_overshoot_clean_c": round(pre_change_stats["max_overshoot_clean_c"], 3),
            "relay_on_min": round(pre_change_stats["relay_on_min"], 2),
            "relay_on_count": int(pre_change_stats["relay_on_count"]),
        }
        if change_in_window is not None
        else None
    )

    result: dict[str, Any] = {
        "pre_status": pre_status,
        "entity_id": entity_id,
        "observed_from": observed_from_iso,
        "observed_to": observed_to_iso,
        "expires_at_hint": (end_utc.astimezone(tz) + timedelta(hours=12)).isoformat(),
        "recommendation_id_hint": rec_id_hint,
        "days": days_clamped,
        "setting_changed_at": change_in_window.astimezone(tz).isoformat() if change_in_window else None,
        "pre_change_summary": pre_change_summary,
        "effective_weights": effective_weights,
        "excluded_days": excluded_days,
        "weighted_metrics": weighted_metrics,
        "disturbance_summary": disturbance_summary,
        "buckets": buckets,
        "bucket_count": len(all_buckets_sorted),
        "daily": daily_records,
        "d1_isolated_anomaly": d1_isolated,
    }
    if baseline_snapshot:
        for key, value in baseline_snapshot.items():
            if key not in result:
                result[key] = value
    return result


def compact_sensor_attributes(
    payload: Mapping[str, Any] | None,
    *,
    baseline: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build bounded attributes for SmartPIDAIAnalysisSensor without Recorder bloat."""
    source = payload if payload is not None else baseline
    if source is None:
        return {"pre_status": "idle"}

    elig = source.get("eligibility")
    compact_elig = (
        {
            "can_apply_mode": elig.get("can_apply_mode"),
            "can_apply_pid": elig.get("can_apply_pid"),
            "evaluation_in_progress": elig.get("evaluation_in_progress"),
            "confidence_stage": elig.get("confidence_stage"),
            "blocking_reasons": elig.get("blocking_reasons"),
        }
        if isinstance(elig, Mapping)
        else None
    )

    if payload is None:
        return {
            "pre_status": "idle",
            "entity_id": source.get("entity_id"),
            "baseline_pid": source.get("baseline_pid"),
            "manual_pid": source.get("manual_pid"),
            "prediction_mode": source.get("prediction_mode"),
            "allowed_pid_bounds": source.get("allowed_pid_bounds"),
            "eligibility": compact_elig,
        }

    attrs: dict[str, Any] = {
        "pre_status": payload.get("pre_status", "idle"),
        "entity_id": payload.get("entity_id"),
        "observed_from": payload.get("observed_from"),
        "observed_to": payload.get("observed_to"),
        "days": payload.get("days"),
        "bucket_count": payload.get("bucket_count", 0),
        "effective_weights": payload.get("effective_weights"),
        "weighted_metrics": payload.get("weighted_metrics"),
        "disturbance_summary": payload.get("disturbance_summary"),
        "d1_isolated_anomaly": payload.get("d1_isolated_anomaly"),
        "setting_changed_at": payload.get("setting_changed_at"),
        "baseline_pid": payload.get("baseline_pid"),
        "manual_pid": payload.get("manual_pid"),
        "prediction_mode": payload.get("prediction_mode"),
        "allowed_pid_bounds": payload.get("allowed_pid_bounds"),
        "eligibility": compact_elig,
    }
    if "recorder_error" in payload:
        attrs["recorder_error"] = payload["recorder_error"]
    return attrs


def _resolve_local_tz_info(hass: HomeAssistant) -> tuple[tzinfo | None, str | None]:
    tz_fn = getattr(dt_util, "get_default_time_zone", None)
    if callable(tz_fn):
        tz = tz_fn()
        if tz is not None:
            return tz, None
    tz_name = getattr(getattr(hass, "config", None), "time_zone", None)
    if isinstance(tz_name, str) and tz_name.strip():
        get_tz = getattr(dt_util, "get_time_zone", None)
        if callable(get_tz):
            tz = get_tz(tz_name)
            if tz is not None:
                return tz, tz_name
        return None, tz_name
    sample = dt_util.as_local(dt_util.utcnow())
    return sample.tzinfo or timezone.utc, None


async def async_run_ai_analysis(
    hass: HomeAssistant,
    runtime: Any,
    *,
    entity_id: str | None = None,
    days: int = DEFAULT_ANALYSIS_DAYS,
) -> dict[str, Any]:
    """Query HA Recorder asynchronously, compute deterministic metrics, and update runtime."""
    if runtime.is_humidity or not runtime.is_active_runtime():
        return {"status": "disabled", "reason": "unsupported_or_unloaded"}

    options = getattr(runtime.entry, "options", {}) or {}
    if not options.get(CONF_AI_SUPPORT, False):
        return {"status": "disabled", "reason": "ai_support_disabled"}

    resolved_entity = entity_id or _resolve_climate_entity_id(hass, runtime.entry.entry_id)
    baseline = build_runtime_baseline(runtime, climate_entity_id=resolved_entity)
    days_clamped = max(MIN_ANALYSIS_DAYS, min(MAX_ANALYSIS_DAYS, int(days)))

    now_utc = dt_util.utcnow()
    end_utc = _to_utc_datetime(now_utc) or datetime.now(timezone.utc)
    start_utc = end_utc - timedelta(days=days_clamped)
    local_tz, local_tz_name = _resolve_local_tz_info(hass)

    setting_changed_at = options.get("last_tuning_change_at")
    if not setting_changed_at:
        last_applied = options.get("last_ai_applied")
        if isinstance(last_applied, Mapping):
            setting_changed_at = last_applied.get("observed_to")

    entity_ids: list[str] = []
    if resolved_entity:
        entity_ids.append(resolved_entity)
    target_device = baseline.get("target_device")
    if isinstance(target_device, str) and target_device and target_device not in entity_ids:
        entity_ids.append(target_device)
    outdoor_sensor = baseline.get("outdoor_sensor")
    if isinstance(outdoor_sensor, str) and outdoor_sensor and outdoor_sensor not in entity_ids:
        entity_ids.append(outdoor_sensor)
    if "sun.sun" not in entity_ids:
        entity_ids.append("sun.sun")

    try:
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.history import get_significant_states

        rec = get_instance(hass)
        history = await rec.async_add_executor_job(
            partial(
                get_significant_states,
                hass,
                start_utc,
                end_utc,
                entity_ids,
                include_start_time_state=True,
                significant_changes_only=False,
                minimal_response=False,
                no_attributes=False,
            )
        )
    except Exception as err:
        tz_fallback = local_tz or timezone.utc
        observed_from_iso = start_utc.astimezone(tz_fallback).isoformat()
        observed_to_iso = end_utc.astimezone(tz_fallback).isoformat()
        failure_payload: dict[str, Any] = {
            **baseline,
            "pre_status": "recorder_unavailable",
            "recorder_error": str(err),
            "observed_from": observed_from_iso,
            "observed_to": observed_to_iso,
            "days": days_clamped,
            "bucket_count": 0,
            "effective_weights": {},
            "excluded_days": [],
            "weighted_metrics": {},
            "disturbance_summary": {},
            "buckets": [],
            "daily": [],
            "d1_isolated_anomaly": {"flag": False, "reason": "recorder_unavailable"},
        }
        runtime.set_ai_analysis(failure_payload)
        return failure_payload

    history_map: Mapping[str, list[Any]] = history if isinstance(history, Mapping) else {}
    climate_states = list(history_map.get(resolved_entity, [])) if resolved_entity else []
    relay_states = (
        list(history_map.get(target_device, []))
        if isinstance(target_device, str) and target_device
        else []
    )
    sun_states = list(history_map.get("sun.sun", []))
    outdoor_states = (
        list(history_map.get(outdoor_sensor, []))
        if isinstance(outdoor_sensor, str) and outdoor_sensor
        else []
    )

    temp_unit = getattr(
        getattr(getattr(hass, "config", None), "units", None),
        "temperature_unit",
        "°C",
    )
    coasting = runtime.snapshot.coasting
    _, coast_win_min, _ = runtime._resolve_coasting_settings()

    result = await hass.async_add_executor_job(
        partial(
            analyze_history_window,
            climate_states=climate_states,
            relay_states=relay_states,
            sun_states=sun_states,
            outdoor_states=outdoor_states,
            now_utc=end_utc,
            days=days_clamped,
            local_tz=local_tz,
            local_tz_name=local_tz_name,
            temperature_unit=temp_unit,
            control_mode=str(baseline.get("control_mode") or CONTROL_MODE_SWITCH_PWM),
            thermostat_type=str(baseline.get("thermostat_type") or THERMOSTAT_TYPE_HEATER),
            response_delay_min=coasting.response_delay_min,
            max_coast_window_min=coast_win_min,
            setting_changed_at=setting_changed_at,
            evaluation_in_progress=bool(baseline["eligibility"]["evaluation_in_progress"]),
            entity_id=resolved_entity,
            baseline_snapshot=baseline,
        )
    )
    runtime.set_ai_analysis(result)
    return result
