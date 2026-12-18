"""Tests for deterministic AI pre-analysis module, sensor visibility, and get_ai_analysis service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
import homeassistant.util.dt as dt_util

from custom_components.smart_pid_airconditioner import (
    async_setup_entry,
    async_unload_entry,
)
from custom_components.smart_pid_airconditioner.ai_analysis import (
    AI_ANALYSIS_STATUS_OPTIONS,
    analyze_history_window,
    compact_sensor_attributes,
    compute_allowed_pid_bounds,
)
from custom_components.smart_pid_airconditioner.const import CONF_AI_SUPPORT, DOMAIN
from custom_components.smart_pid_airconditioner.sensor import (
    SmartPIDAIAnalysisSensor,
    async_setup_entry as async_setup_sensors,
)


def _mk_climate(
    ts: datetime,
    *,
    entity_id: str = "climate.living_heat",
    state: str = "heat",
    indoor: float | None = 22.0,
    target: float | None = 23.0,
    outdoor: float | None = 2.0,
    switch_state: str = "off",
    pwm_duty_cycle: float = 0.0,
    pwm_on_time: float | None = None,
    pwm_duration: float = 1500.0,
    min_on_time: float = 300.0,
    min_off_time: float = 60.0,
    ventilation_state: str = "normal",
    vent_cooldown: float = 0.0,
    learning_blocked: bool = False,
    fail_safe_active: bool = False,
    overheat_latched: bool = False,
    is_heating: bool = True,
    temperature_unit: str = "°C",
    hvac_action: str | None = None,
) -> State:
    attrs: dict[str, Any] = {
        "indoor_temperature": indoor,
        "current_temperature": indoor,
        "temperature": target,
        "outdoor_temperature": outdoor,
        "switch_state": switch_state,
        "pwm_duty_cycle": pwm_duty_cycle,
        "pwm_on_time": (
            pwm_on_time if pwm_on_time is not None else pwm_duration * (pwm_duty_cycle / 100.0)
        ),
        "pwm_duration": pwm_duration,
        "min_on_time": min_on_time,
        "min_off_time": min_off_time,
        "ventilation_state": ventilation_state,
        "ventilation_cooldown_remaining_sec": vent_cooldown,
        "learning_blocked": learning_blocked,
        "fail_safe_active": fail_safe_active,
        "overheat_latched": overheat_latched,
        "is_heating": is_heating,
        "temperature_unit": temperature_unit,
    }
    if hvac_action is not None:
        attrs["hvac_action"] = hvac_action
    return State(
        entity_id=entity_id,
        state=state,
        attributes=attrs,
        last_changed=ts,
        last_updated=ts,
        last_reported=ts,
    )


def _mk_state(entity_id: str, state: str, ts: datetime, attrs: dict[str, Any] | None = None) -> State:
    return State(
        entity_id=entity_id,
        state=state,
        attributes=attrs or {},
        last_changed=ts,
        last_updated=ts,
        last_reported=ts,
    )


def test_compute_allowed_pid_bounds_intersection_zero_lock_and_ke_excluded() -> None:
    bounds = compute_allowed_pid_bounds(
        {"kp": 45.0, "ki": 0.05, "kd": 0.0, "ke": 0.6},
        {"kp": 40.0, "ki": 0.08, "kd": 100.0, "ke": 0.6},
    )
    assert set(bounds.keys()) == {"kp", "ki", "kd"}
    assert "ke" not in bounds

    # kp: [max(40.5, 20.0), min(49.5, 60.0)] = [40.5, 49.5]
    assert bounds["kp"]["min"] == 40.5
    assert bounds["kp"]["max"] == 49.5
    assert bounds["kp"]["locked_zero"] is False

    # ki: [max(0.045, 0.04), min(0.055, 0.12)] = [0.045, 0.055]
    assert bounds["ki"]["min"] >= 0.045
    assert bounds["ki"]["max"] <= 0.055
    assert bounds["ki"]["locked_zero"] is False

    # kd == 0 -> locked
    assert bounds["kd"]["locked_zero"] is True
    assert bounds["kd"]["min"] == 0.0
    assert bounds["kd"]["max"] == 0.0

    # Small ki (0.01) edge where 0.009 fails IEEE float bound: min must be > 0.009
    edge_bounds = compute_allowed_pid_bounds(
        {"kp": 10.0, "ki": 0.01, "kd": 100.0},
        {"kp": 10.0, "ki": 0.01, "kd": 100.0},
    )
    assert edge_bounds["ki"]["min"] > 0.009
    assert edge_bounds["ki"]["min"] <= 0.01


@pytest.mark.asyncio
async def test_allowed_pid_bounds_always_accepted_by_submit_service(hass) -> None:
    entity = "climate.bounds_heater"
    entry = ConfigEntry(
        entry_id="bounds_heater",
        title="Bounds Heater",
        data={
            "thermostat_type": "heater",
            "control_mode": "switch_pwm",
            "target_device": "switch.bounds_heater",
            "indoor_sensor": "sensor.temp",
            "tuning_mode": "adaptive_auto",
            "auto_apply_pid": True,
            "kp": 40.0,
            "ki": 0.01,
            "kd": 100.0,
        },
        options={
            CONF_AI_SUPPORT: True,
            "ai_recommendations_enabled": True,
            "ai_pid_enabled": True,
        },
    )
    assert await async_setup_entry(hass, entry)
    er.async_get(hass).async_register(entity, entry.entry_id)
    runtime = entry.runtime_data
    runtime.snapshot.temp_rls.sample_count = 25
    runtime.snapshot.coasting.accepted_count = 10

    current_pid = {"kp": 40.0, "ki": 0.01, "kd": 100.0}
    bounds = compute_allowed_pid_bounds(current_pid, current_pid)
    now = dt_util.utcnow()

    for idx, edge in enumerate(("min", "max"), start=1):
        payload = {
            "entity_id": entity,
            "recommendation_id": f"bound-{edge}-{idx}",
            "observed_from": (now - timedelta(days=2)).isoformat(),
            "observed_to": (now - timedelta(minutes=10 - idx)).isoformat(),
            "expires_at": (now + timedelta(hours=2)).isoformat(),
            "evidence": "Testing boundary acceptance",
            "baseline_prediction_mode": "balanced",
            "baseline_pid": current_pid,
            "pid": {k: bounds[k][edge] for k in ("kp", "ki", "kd")},
        }
        res = await hass.services.async_call(
            DOMAIN, "submit_ai_recommendation", payload, blocking=True, return_response=True
        )
        assert res["status"] == "applied", res
        # Clear evaluation snapshot so second edge can also be tested
        runtime.snapshot.safety.active_snapshot = None
        runtime._applied_auto_params = None

    assert await async_unload_entry(hass, entry)


def test_analyze_history_disturbance_exclusions_and_coasting() -> None:
    tz = ZoneInfo("Asia/Seoul")
    now = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)  # 12:00 KST
    d1_start = now - timedelta(hours=12)

    clim: list[State] = []
    relay: list[State] = []
    sun: list[State] = []

    # 00:00-00:20: Relay ON, indoor 21.8 -> startup delay (response_delay=20m)
    clim.append(_mk_climate(d1_start, indoor=21.8, target=23.0, switch_state="on", pwm_duty_cycle=80.0))
    relay.append(_mk_state("switch.heat_control", "on", d1_start))
    sun.append(_mk_state("sun.sun", "below_horizon", d1_start))

    # 00:20-01:00: Still ON, indoor 22.4 -> sustained undershoot (40m)
    t = d1_start + timedelta(minutes=20)
    clim.append(_mk_climate(t, indoor=22.4, target=23.0, switch_state="on", pwm_duty_cycle=80.0))

    # 01:00-01:30: Relay OFF -> coasting peak overshoot to 23.4°C (+0.4°C within 60m window)
    t = d1_start + timedelta(minutes=60)
    clim.append(_mk_climate(t, indoor=23.4, target=23.0, switch_state="off", pwm_duty_cycle=0.0))
    relay.append(_mk_state("switch.heat_control", "off", t))

    # 01:30-01:50: Ventilation open (20m)
    t = d1_start + timedelta(minutes=90)
    clim.append(_mk_climate(t, indoor=22.1, target=23.0, ventilation_state="ventilating", learning_blocked=True))

    # 01:50-02:05: Sensor missing (15m)
    t = d1_start + timedelta(minutes=110)
    clim.append(_mk_climate(t, state="unavailable", indoor=None, target=23.0))

    # 02:05-02:20: Overheat protection latch (15m)
    t = d1_start + timedelta(minutes=125)
    clim.append(_mk_climate(t, indoor=23.0, target=23.0, overheat_latched=True))

    # 02:20-02:40: PWM min_on_time constraint mismatch (duty 10% -> 150s < 300s min_on, relay stays off, 20m)
    t = d1_start + timedelta(minutes=140)
    clim.append(_mk_climate(t, indoor=22.7, target=23.0, switch_state="off", pwm_duty_cycle=10.0))

    # 02:40-03:00: Suspected manual override (climate switch_state=off, actual relay=on for 20m)
    t = d1_start + timedelta(minutes=160)
    clim.append(_mk_climate(t, indoor=22.9, target=23.0, switch_state="off", pwm_duty_cycle=0.0))
    relay.append(_mk_state("switch.heat_control", "on", t))

    # 03:00-04:00: Daytime solar gain while relay OFF (22.9 -> 23.9°C, must NOT count as overshoot)
    t = d1_start + timedelta(minutes=180)
    relay.append(_mk_state("switch.heat_control", "off", t))
    sun.append(_mk_state("sun.sun", "above_horizon", t))
    clim.append(_mk_climate(t, indoor=22.9, target=23.0, switch_state="off", pwm_duty_cycle=0.0))
    clim.append(_mk_climate(t + timedelta(minutes=30), indoor=23.9, target=23.0, switch_state="off", pwm_duty_cycle=0.0))

    # 04:00-05:10: Cooled down below target & past 60m coast window, sun below horizon
    t = d1_start + timedelta(minutes=240)
    sun.append(_mk_state("sun.sun", "below_horizon", t))
    clim.append(_mk_climate(t, indoor=22.8, target=23.0, switch_state="off", pwm_duty_cycle=0.0))

    # 05:10-05:25: Nighttime non-heating rapid rise (cooking: 22.8 -> 23.6 in 15m, must NOT count as overshoot)
    t = d1_start + timedelta(minutes=310)
    clim.append(_mk_climate(t, indoor=22.8, target=23.0, switch_state="off", pwm_duty_cycle=0.0))
    clim.append(_mk_climate(t + timedelta(minutes=15), indoor=23.6, target=23.0, switch_state="off", pwm_duty_cycle=0.0))

    # Return to target until end
    t = d1_start + timedelta(minutes=340)
    clim.append(_mk_climate(t, indoor=23.0, target=23.0, switch_state="off", pwm_duty_cycle=0.0))

    res = analyze_history_window(
        climate_states=clim,
        relay_states=relay,
        sun_states=sun,
        now_utc=now,
        days=7,
        local_tz=tz,
        response_delay_min=20.0,
        max_coast_window_min=60.0,
        entity_id="climate.living_heat",
    )

    assert res["pre_status"] == "ready"
    d1 = res["daily"][0]
    assert d1["day_label"] == "D-1"
    assert d1["startup_delay_min"] == pytest.approx(20.0, abs=0.1)
    assert d1["undershoot_sustained_min"] == pytest.approx(40.0, abs=0.1)
    assert d1["undershoot_total_min"] == pytest.approx(60.0, abs=0.1)
    # Only the 30m coasting peak (+0.4°C) counts as clean overshoot; solar (23.9) and cooking (23.6) excluded!
    assert d1["overshoot_clean_min"] == pytest.approx(30.0, abs=0.1)
    assert d1["max_overshoot_clean_c"] == pytest.approx(0.4, abs=0.01)
    assert d1["coast_peak_overshoot_count"] == 1
    assert d1["max_coast_peak_overshoot_c"] == pytest.approx(0.4, abs=0.01)

    dist = res["disturbance_summary"]
    assert dist["ventilation_min"] == pytest.approx(20.0, abs=0.1)
    assert dist["sensor_missing_min"] >= 15.0
    assert dist["protection_min"] == pytest.approx(15.0, abs=0.1)
    assert dist["pwm_constraint_mismatch_min"] == pytest.approx(20.0, abs=0.1)
    assert dist["suspected_manual_override_min"] == pytest.approx(20.0, abs=0.1)
    assert dist["solar_gain_min"] >= 30.0
    assert dist["non_heating_rise_min"] >= 15.0

    # Only D-1 had heating data -> effective weight re-normalized to 1.0
    assert res["effective_weights"] == {"D-1": 1.0}
    assert len(res["excluded_days"]) == 6


def test_analyze_history_renormalization_setting_boundary_buckets_and_d1_anomaly() -> None:
    now = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)
    clim: list[State] = []

    # D-5 (before setting change at D-3 boundary): valid heating, should go to pre_change_summary
    d5 = now - timedelta(days=4, hours=12)
    clim.append(_mk_climate(d5, indoor=21.5, target=23.0, outdoor=-2.0, switch_state="on", pwm_duty_cycle=70.0))
    clim.append(_mk_climate(d5 + timedelta(minutes=90), indoor=23.0, target=23.0, outdoor=-2.0, switch_state="off", pwm_duty_cycle=0.0))

    # D-3 (after setting change): 120m clean balanced heating in outdoor -2°C, target 23°C
    d3 = now - timedelta(days=2, hours=12)
    clim.append(_mk_climate(d3, indoor=23.0, target=23.0, outdoor=-2.0, switch_state="on", pwm_duty_cycle=40.0))
    clim.append(_mk_climate(d3 + timedelta(minutes=120), indoor=23.0, target=23.0, outdoor=-2.0, switch_state="off", pwm_duty_cycle=0.0))

    # D-2: 120m clean balanced heating in outdoor 6°C, target 22.5°C
    d2 = now - timedelta(days=1, hours=12)
    clim.append(_mk_climate(d2, indoor=22.5, target=22.5, outdoor=6.0, switch_state="on", pwm_duty_cycle=30.0))
    clim.append(_mk_climate(d2 + timedelta(minutes=120), indoor=22.5, target=22.5, outdoor=6.0, switch_state="off", pwm_duty_cycle=0.0))

    # D-1: Isolated 90m sustained undershoot (not repeated in D-2 or D-3!)
    d1 = now - timedelta(hours=12)
    clim.append(_mk_climate(d1, indoor=22.0, target=23.0, outdoor=-2.0, switch_state="on", pwm_duty_cycle=90.0))
    clim.append(_mk_climate(d1 + timedelta(minutes=90), indoor=23.0, target=23.0, outdoor=-2.0, switch_state="off", pwm_duty_cycle=0.0))

    setting_change = now - timedelta(days=3)
    res = analyze_history_window(
        climate_states=clim,
        now_utc=now,
        days=7,
        setting_changed_at=setting_change,
        entity_id="climate.living_heat",
    )

    assert res["pre_status"] == "ready"
    assert res["pre_change_summary"] is not None
    assert res["pre_change_summary"]["valid_heating_min"] >= 90.0

    # D-1 (0.30), D-2 (0.22), D-3 (0.16) -> sum 0.68
    assert set(res["effective_weights"].keys()) == {"D-1", "D-2", "D-3"}
    assert sum(res["effective_weights"].values()) == pytest.approx(1.0, abs=0.002)
    assert res["d1_isolated_anomaly"]["flag"] is True

    # Buckets separate (-5~0°C, 23.0) and (5~10°C, 22.5)
    bucket_keys = {(b["outdoor_band"], b["target_c"]) for b in res["buckets"]}
    assert ("-5~0°C", 23.0) in bucket_keys
    assert ("5~10°C", 22.5) in bucket_keys


def test_analyze_history_mid_day_setting_change_isolates_pre_change_metrics() -> None:
    now = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)
    d1_start = now - timedelta(hours=24)
    change_at = d1_start + timedelta(hours=6)

    # Pre-change inside D-1: 200m sustained undershoot (21.5 vs 23.0)
    # Post-change inside D-1: 120m clean balanced heating (23.0 == 23.0)
    clim = [
        _mk_climate(d1_start, indoor=21.5, target=23.0, outdoor=0.0, switch_state="on", pwm_duty_cycle=80.0),
        _mk_climate(d1_start + timedelta(minutes=200), indoor=23.0, target=23.0, outdoor=0.0, switch_state="off", pwm_duty_cycle=0.0),
        _mk_climate(change_at, indoor=23.0, target=23.0, outdoor=0.0, switch_state="on", pwm_duty_cycle=40.0),
        _mk_climate(change_at + timedelta(minutes=120), indoor=23.0, target=23.0, outdoor=0.0, switch_state="off", pwm_duty_cycle=0.0),
    ]
    res = analyze_history_window(
        climate_states=clim,
        now_utc=now,
        days=2,
        setting_changed_at=change_at,
        entity_id="climate.living_heat",
    )
    assert res["pre_status"] == "ready"
    assert res["pre_change_summary"] is not None
    assert res["pre_change_summary"]["undershoot_sustained_min"] == pytest.approx(200.0, abs=0.1)
    d1 = res["daily"][0]
    assert d1["day_label"] == "D-1"
    assert d1["undershoot_sustained_min"] == pytest.approx(0.0, abs=0.01)
    assert d1["valid_heating_min"] >= 120.0
    assert res["effective_weights"] == {"D-1": 1.0}


def test_analyze_history_fahrenheit_and_cooling_direction() -> None:
    now = datetime(2026, 7, 18, 12, 0, tzinfo=timezone.utc)
    start = now - timedelta(hours=4)
    # Cooling in °F: indoor 78°F (25.56°C), target 74°F (23.33°C) -> cooling undershoot (~2.22°C)
    clim = [
        _mk_climate(
            start,
            state="cool",
            indoor=78.0,
            target=74.0,
            outdoor=90.0,
            switch_state="on",
            pwm_duty_cycle=100.0,
            is_heating=False,
            temperature_unit="°F",
        ),
        _mk_climate(
            start + timedelta(minutes=60),
            state="cool",
            indoor=74.0,
            target=74.0,
            outdoor=90.0,
            switch_state="off",
            pwm_duty_cycle=0.0,
            is_heating=False,
            temperature_unit="°F",
        ),
    ]
    res = analyze_history_window(
        climate_states=clim,
        now_utc=now,
        days=2,
        temperature_unit="°F",
        thermostat_type="cooler",
        entity_id="climate.living_ac",
    )
    assert res["pre_status"] == "ready"
    d1 = res["daily"][0]
    assert d1["undershoot_sustained_min"] == pytest.approx(60.0, abs=0.1)
    assert d1["avg_target_c"] == pytest.approx((74.0 - 32.0) * 5.0 / 9.0, abs=0.1)
    assert res["weighted_metrics"]["avg_outdoor_c"] == pytest.approx((90.0 - 32.0) * 5.0 / 9.0, abs=0.1)


@pytest.mark.asyncio
async def test_ai_analysis_visibility_gating_service_and_sensor(hass, monkeypatch) -> None:
    import homeassistant.components.recorder.history as rec_hist

    entity = "climate.living_ai"
    relay_id = "switch.living_ai"
    entry = ConfigEntry(
        entry_id="ai_vis_test",
        title="AI Vis Heater",
        data={
            "thermostat_type": "heater",
            "control_mode": "switch_pwm",
            "target_device": relay_id,
            "indoor_sensor": "sensor.living_temp",
            "outdoor_sensor": "sensor.outdoor_temp",
            "kp": 45.0,
            "ki": 0.05,
            "kd": 100.0,
        },
        options={CONF_AI_SUPPORT: False},
    )
    registry = er.async_get(hass)
    registry.async_register(entity, entry.entry_id, platform="climate", unique_id=f"{entry.entry_id}_thermostat")
    registry.async_register(
        "sensor.living_ai_analysis",
        entry.entry_id,
        platform="sensor",
        unique_id=f"{entry.entry_id}_ai_analysis_summary",
    )

    assert await async_setup_entry(hass, entry)
    runtime = entry.runtime_data

    # Disabled state checks: registry disabled, sensor omitted, diagnostics omits ai_analysis, service disabled
    assert registry.async_get("sensor.living_ai_analysis").disabled_by == er.RegistryEntryDisabler.INTEGRATION
    added_off: list[Any] = []
    await async_setup_sensors(hass, entry, lambda ents, _upd=False: added_off.extend(ents))
    assert not any(isinstance(s, SmartPIDAIAnalysisSensor) for s in added_off)
    assert "ai_analysis" not in runtime.get_diagnostics_data()

    disabled_res = await hass.services.async_call(
        DOMAIN, "get_ai_analysis", {"entity_id": entity}, blocking=True, return_response=True
    )
    assert disabled_res == {"status": "disabled", "reason": "ai_support_disabled"}
    assert await async_unload_entry(hass, entry)

    # Enable AI support
    hass.config_entries.async_update_entry(entry, options={CONF_AI_SUPPORT: True})
    assert await async_setup_entry(hass, entry)
    runtime = entry.runtime_data
    assert registry.async_get("sensor.living_ai_analysis").disabled_by is None

    added_on: list[Any] = []
    await async_setup_sensors(hass, entry, lambda ents, _upd=False: added_on.extend(ents))
    ai_sensors = [s for s in added_on if isinstance(s, SmartPIDAIAnalysisSensor)]
    assert len(ai_sensors) == 1
    ai_sensor = ai_sensors[0]
    assert ai_sensor._attr_device_class == SensorDeviceClass.ENUM
    assert set(ai_sensor._attr_options) == set(AI_ANALYSIS_STATUS_OPTIONS)
    assert ai_sensor.native_value == "idle"
    assert ai_sensor.extra_state_attributes["pre_status"] == "idle"
    assert "daily" not in ai_sensor.extra_state_attributes

    now = dt_util.utcnow()
    sample_start = now - timedelta(hours=3)
    fake_history = {
        entity: [
            _mk_climate(sample_start, entity_id=entity, indoor=22.0, target=23.0, outdoor=1.0, switch_state="on", pwm_duty_cycle=60.0),
            _mk_climate(sample_start + timedelta(minutes=90), entity_id=entity, indoor=23.0, target=23.0, outdoor=1.0, switch_state="off", pwm_duty_cycle=0.0),
        ],
        relay_id: [
            _mk_state(relay_id, "on", sample_start),
            _mk_state(relay_id, "off", sample_start + timedelta(minutes=90)),
        ],
        "sun.sun": [_mk_state("sun.sun", "below_horizon", sample_start)],
    }
    monkeypatch.setattr(rec_hist, "get_significant_states", lambda *args, **kwargs: fake_history)

    result = await hass.services.async_call(
        DOMAIN, "get_ai_analysis", {"entity_id": entity, "days": 7}, blocking=True, return_response=True
    )
    assert result["pre_status"] == "ready"
    assert result["weighted_metrics"]["valid_days_count"] == 1
    assert "daily" in result and "buckets" in result
    assert runtime.last_ai_analysis == result
    assert runtime.get_diagnostics_data()["ai_analysis"] == result
    assert ai_sensor.native_value == "ready"
    attrs = ai_sensor.extra_state_attributes
    assert attrs["pre_status"] == "ready"
    assert "daily" not in attrs and "buckets" not in attrs
    assert attrs["bucket_count"] >= 1

    # Recorder error returns recorder_unavailable cleanly
    def _boom(*args, **kwargs):
        raise RuntimeError("db offline")

    monkeypatch.setattr(rec_hist, "get_significant_states", _boom)
    err_res = await hass.services.async_call(
        DOMAIN, "get_ai_analysis", {"entity_id": entity, "days": 7}, blocking=True, return_response=True
    )
    assert err_res["pre_status"] == "recorder_unavailable"
    assert "db offline" in err_res["recorder_error"]
    assert ai_sensor.native_value == "recorder_unavailable"
    assert compact_sensor_attributes(err_res)["pre_status"] == "recorder_unavailable"

    assert await async_unload_entry(hass, entry)
