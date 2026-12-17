"""Tests for VentilationThermalLearner, recovery control, InfluxDB bootstrap, and UI parity."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any

import pytest
from homeassistant.components.climate import HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.helpers import entity_registry as er
import homeassistant.util.dt as dt_util

from custom_components.smart_pid_airconditioner import (
    async_setup_entry,
    async_unload_entry,
)
from custom_components.smart_pid_airconditioner.climate import (
    SmartPIDThermostatEntity,
    async_setup_entry as async_setup_climate,
)
from custom_components.smart_pid_airconditioner.const import (
    CONF_CONTROL_MODE,
    CONF_INDOOR_SENSOR,
    CONF_INITIAL_TARGET_TEMP,
    CONF_KD,
    CONF_KE,
    CONF_KI,
    CONF_KP,
    CONF_MIN_OFF_TIME,
    CONF_MIN_ON_TIME,
    CONF_OUTDOOR_SENSOR,
    CONF_PWM_DURATION,
    CONF_SEC1_MAX,
    CONF_TARGET_CLIMATE,
    CONF_TARGET_DEVICE,
    CONF_THERMOSTAT_TYPE,
    CONF_TUNING_MODE,
    CONF_VENT_COOLDOWN_MIN,
    CONF_VENT_DEBOUNCE_SEC,
    CONF_VENT_MODE,
    CONF_VENT_RECOVERY_CONTROL,
    CONF_VENT_SENSORS,
    CONTROL_MODE_CLIMATE_DELTA,
    CONTROL_MODE_SWITCH_PWM,
    DOMAIN,
    SERVICE_BOOTSTRAP_INFLUXDB,
    THERMOSTAT_TYPE_HEAT_COOL,
    THERMOSTAT_TYPE_HEATER,
    THERMOSTAT_TYPE_HUMIDIFIER,
    TUNING_MODE_AUTO,
    TUNING_MODE_SHADOW,
    VENT_MODE_SENSORS,
)
from custom_components.smart_pid_airconditioner.runtime import SmartPIDRuntime
from custom_components.smart_pid_airconditioner.sensor import SmartPIDVentilationStateSensor
from custom_components.smart_pid_airconditioner.storage import LearningStateSnapshot, ModelStore
from custom_components.smart_pid_airconditioner.switch import (
    SmartPIDVentRecoverySwitch,
    async_setup_entry as async_setup_switch,
)
from custom_components.smart_pid_airconditioner.vent_learner import (
    VentLearnPhase,
    VentilationThermalLearner,
)
from custom_components.smart_pid_airconditioner.ventilation import VentState, VentStatus


def _run_passive_episode(
    vl: VentilationThermalLearner,
    *,
    t_pre: float = 23.0,
    t_out: float | None = 0.0,
    target: float | None = 23.0,
    vent_min: int = 10,
    t_close: float = 19.0,
    t_peak: float = 21.8,
    cooldown_min: int = 20,
    t0_ts: float = 1_700_000_000.0,
) -> bool:
    """Drive one complete Track A ventilation + passive rebound episode."""
    ts = t0_ts
    vl.step(
        vent_state=VentState.NORMAL,
        indoor_temp=t_pre,
        outdoor_temp=t_out,
        target_temp=target,
        is_heating_mode=True,
        is_heating_active=False,
        u_effort=0.0,
        cooldown_min=cooldown_min,
        now_ts=ts,
    )
    # 1-min debounce tick must preserve pre-ventilation baseline
    ts += 60.0
    vl.step(
        vent_state=VentState.OPEN_DEBOUNCE,
        indoor_temp=t_pre - 0.3,
        outdoor_temp=t_out,
        target_temp=target,
        is_heating_mode=True,
        is_heating_active=False,
        u_effort=0.0,
        cooldown_min=cooldown_min,
        now_ts=ts,
    )
    for m in range(vent_min):
        ts += 60.0
        temp = t_pre - (t_pre - t_close) * ((m + 1) / vent_min)
        vl.step(
            vent_state=VentState.VENTILATING,
            indoor_temp=temp,
            outdoor_temp=t_out,
            target_temp=target,
            is_heating_mode=True,
            is_heating_active=False,
            u_effort=0.0,
            cooldown_min=cooldown_min,
            now_ts=ts,
        )

    # Window closes -> rebound to t_peak then 2-step 0.1°C reversal
    rebound_steps = [
        t_close + (t_peak - t_close) * 0.4,
        t_close + (t_peak - t_close) * 0.8,
        t_peak,
        t_peak - 0.1,
        t_peak - 0.2,
    ]
    finished = False
    for temp in rebound_steps:
        ts += 60.0
        finished = vl.step(
            vent_state=VentState.POST_CLOSE_COOLDOWN,
            indoor_temp=temp,
            outdoor_temp=t_out,
            target_temp=target,
            is_heating_mode=True,
            is_heating_active=False,
            u_effort=0.0,
            cooldown_min=cooldown_min,
            now_ts=ts,
        )
    return finished


def test_track_a_passive_rebound_and_bucket_learning() -> None:
    """1) Track A learns rebound_ratio=0.70, short:delta_20 bucket, drop rate, and filters noise."""
    vl = VentilationThermalLearner()
    assert _run_passive_episode(vl) is True
    assert vl.phase == VentLearnPhase.IDLE
    assert vl.passive_rebound_count == 1
    assert vl.rebound_ratio == pytest.approx(0.70, abs=1e-4)
    assert vl.duration_buckets["short"]["count"] == 1
    assert vl.duration_buckets["short"]["ewma"] == pytest.approx(0.70, abs=1e-4)
    assert vl.joint_buckets["short:delta_20"]["count"] == 1
    assert vl.joint_buckets["short:delta_20"]["ewma"] == pytest.approx(0.70, abs=1e-4)
    assert vl.vent_drop_rate_per_delta == pytest.approx(4.0 / (10.0 * 23.0), abs=1e-5)

    # Feed 2 more episodes in short:delta_20 so joint bucket reaches 3 samples,
    # and different samples in medium bucket so bucket priority is testable.
    assert _run_passive_episode(vl, vent_min=8, t_peak=21.8, t0_ts=1_700_010_000.0) is True
    assert _run_passive_episode(vl, vent_min=9, t_peak=21.8, t0_ts=1_700_020_000.0) is True
    assert vl.joint_buckets["short:delta_20"]["count"] == 3
    pred_c, used_ratio = vl.predict_rebound(t_drop=4.0, vent_minutes=10.0, delta_io=23.0)
    assert used_ratio == pytest.approx(0.70, abs=1e-4)
    assert pred_c == pytest.approx(2.8, abs=1e-3)

    # Noise episode (< 2 min) is ignored cleanly without incrementing learned or rejected counts
    vl.step(
        vent_state=VentState.NORMAL,
        indoor_temp=23.0,
        outdoor_temp=0.0,
        target_temp=23.0,
        is_heating_mode=True,
        is_heating_active=False,
        u_effort=0.0,
    )
    vl.step(
        vent_state=VentState.VENTILATING,
        indoor_temp=22.0,
        outdoor_temp=0.0,
        target_temp=23.0,
        is_heating_mode=True,
        is_heating_active=False,
        u_effort=0.0,
    )
    assert vl.phase == VentLearnPhase.VENTILATING
    vl.step(
        vent_state=VentState.POST_CLOSE_COOLDOWN,
        indoor_temp=22.0,
        outdoor_temp=0.0,
        target_temp=23.0,
        is_heating_mode=True,
        is_heating_active=False,
        u_effort=0.0,
    )
    assert vl.phase == VentLearnPhase.IDLE
    assert vl.passive_rebound_count == 3


def test_track_b_active_heating_recovery_and_prediction() -> None:
    """2) Track B learns vent_heat_min_per_c after 20m heating + coast peak 23.1C and predicts next."""
    vl = VentilationThermalLearner()
    for i in range(3):
        assert _run_passive_episode(vl, t0_ts=1_700_000_000.0 + i * 5000.0) is True

    # Before Track B learned samples, RLS fallback vs physics fallback work properly
    rls_plan = vl.predict_recovery_heating(
        t_pre=23.0,
        t_close=19.0,
        t_out=0.0,
        target_temp=23.0,
        vent_minutes=10.0,
        rls_rate=0.08,
        rls_loss=0.001,
    )
    assert rls_plan["source"] == "rls_fallback"
    assert rls_plan["net_deficit_c"] == pytest.approx(1.2, abs=1e-3)
    assert rls_plan["recommended_heat_min"] == pytest.approx(1.2 / (0.08 - 0.023), abs=0.2)

    phys_plan = vl.predict_recovery_heating(
        t_pre=23.0,
        t_close=19.0,
        t_out=0.0,
        target_temp=23.0,
        vent_minutes=10.0,
    )
    assert phys_plan["source"] == "physics_fallback"
    assert phys_plan["recommended_heat_min"] == pytest.approx(24.0, abs=0.1)

    # Run 3 Track B episodes (20m boiler ON -> peak 23.1C; heat_contribution = 23.1 - 21.8 = 1.3C)
    expected_min_per_c = 20.0 / 1.3
    for ep in range(3):
        ts = 1_700_100_000.0 + ep * 10_000.0
        vl.step(
            vent_state=VentState.NORMAL,
            indoor_temp=23.0,
            outdoor_temp=0.0,
            target_temp=23.0,
            is_heating_mode=True,
            is_heating_active=False,
            u_effort=0.0,
            now_ts=ts,
        )
        for m in range(10):
            ts += 60.0
            vl.step(
                vent_state=VentState.VENTILATING,
                indoor_temp=23.0 - 0.4 * (m + 1),
                outdoor_temp=0.0,
                target_temp=23.0,
                is_heating_mode=True,
                is_heating_active=False,
                u_effort=0.0,
                now_ts=ts,
            )
        # 20 minutes active heating from 19.0 to 22.7
        for m in range(20):
            ts += 60.0
            vl.step(
                vent_state=VentState.POST_CLOSE_COOLDOWN,
                indoor_temp=19.0 + (22.7 - 19.0) * ((m + 1) / 20.0),
                outdoor_temp=0.0,
                target_temp=23.0,
                is_heating_mode=True,
                is_heating_active=True,
                u_effort=1.0,
                now_ts=ts,
            )
        # Coasting after stop up to 23.1C then 2-step reversal
        done = False
        for temp in (22.9, 23.1, 23.0, 22.9):
            ts += 60.0
            done = vl.step(
                vent_state=VentState.POST_CLOSE_COOLDOWN,
                indoor_temp=temp,
                outdoor_temp=0.0,
                target_temp=23.0,
                is_heating_mode=True,
                is_heating_active=False,
                u_effort=0.0,
                now_ts=ts,
            )
        assert done is True

    assert vl.active_recovery_count == 3
    assert vl.vent_heat_min_per_c == pytest.approx(expected_min_per_c, abs=1e-2)
    assert vl.delta_heat_buckets["delta_20"]["count"] == 3
    assert vl.recovery_mae == pytest.approx(0.1, abs=1e-3)
    assert vl.recovery_signed_error == pytest.approx(0.1, abs=1e-3)

    learned_plan = vl.predict_recovery_heating(
        t_pre=23.0,
        t_close=19.0,
        t_out=0.0,
        target_temp=23.0,
        vent_minutes=10.0,
    )
    assert learned_plan["source"] == "learned"
    assert learned_plan["recommended_heat_min"] == pytest.approx(
        round(1.2 * expected_min_per_c, 1), abs=0.2
    )


@pytest.mark.asyncio
async def test_vent_recovery_heating_cap_control_pwm_and_climate_delta(hass) -> None:
    """3) Adaptive auto + vent_recovery_control caps PWM and climate_delta when budget is met."""
    now = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    dt_util.set_utcnow(now)

    async def _on(call):
        hass.states.async_set(call.data["entity_id"], "on")

    async def _off(call):
        hass.states.async_set(call.data["entity_id"], "off")

    climate_modes: list[str] = []

    async def _set_hvac_mode(call):
        climate_modes.append(call.data["hvac_mode"])
        hass.states.async_set(call.data["entity_id"], call.data["hvac_mode"])

    hass.services.async_register("switch", "turn_on", _on)
    hass.services.async_register("switch", "turn_off", _off)
    hass.services.async_register("homeassistant", "turn_on", _on)
    hass.services.async_register("homeassistant", "turn_off", _off)
    hass.services.async_register("climate", "set_hvac_mode", _set_hvac_mode)
    hass.services.async_register("climate", "set_temperature", lambda call: None)
    hass.services.async_register("climate", "set_fan_mode", lambda call: None)

    # 1) PWM Heater entry
    hass.states.async_set("sensor.vr_in", "23.0")
    hass.states.async_set("sensor.vr_out", "0.0")
    hass.states.async_set("binary_sensor.vr_win", "off")
    hass.states.async_set("switch.vr_boiler", "off")

    pwm_entry = ConfigEntry(
        entry_id="vr_pwm_1",
        title="VR PWM Boiler",
        data={
            CONF_CONTROL_MODE: CONTROL_MODE_SWITCH_PWM,
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_HEATER,
            CONF_INDOOR_SENSOR: "sensor.vr_in",
            CONF_OUTDOOR_SENSOR: "sensor.vr_out",
            CONF_TARGET_DEVICE: "switch.vr_boiler",
            CONF_INITIAL_TARGET_TEMP: 23.0,
            CONF_KP: 40.0,
            CONF_KI: 0.0,
            CONF_KD: 0.0,
            CONF_KE: 0.0,
            CONF_PWM_DURATION: 600,
            CONF_MIN_ON_TIME: 60,
            CONF_MIN_OFF_TIME: 60,
            CONF_VENT_MODE: VENT_MODE_SENSORS,
            CONF_VENT_SENSORS: ["binary_sensor.vr_win"],
            CONF_VENT_DEBOUNCE_SEC: 0,
            CONF_VENT_COOLDOWN_MIN: 20,
            CONF_TUNING_MODE: TUNING_MODE_SHADOW,
            CONF_VENT_RECOVERY_CONTROL: False,
        },
        options=MappingProxyType({}),
        version=3,
    )
    assert await async_setup_entry(hass, pwm_entry) is True
    rt: SmartPIDRuntime = pwm_entry.runtime_data
    clim_ents: list[SmartPIDThermostatEntity] = []
    await async_setup_climate(hass, pwm_entry, lambda items, _=False: clim_ents.extend(items))
    clim = clim_ents[0]
    clim.hass = hass
    await clim.async_added_to_hass()
    await clim.async_set_hvac_mode(HVACMode.HEAT)

    # Verify SmartPIDVentRecoverySwitch + SmartPIDVentilationStateSensor setup
    switches: list = []
    await async_setup_switch(hass, pwm_entry, lambda items, _=False: switches.extend(items))
    vr_switches = [s for s in switches if isinstance(s, SmartPIDVentRecoverySwitch)]
    assert len(vr_switches) == 1
    vr_sw = vr_switches[0]
    assert vr_sw.is_on is False
    vent_sensor = SmartPIDVentilationStateSensor(pwm_entry, rt)

    try:
        # Seed 3 episodes so learned count >= 3
        for i in range(3):
            _run_passive_episode(rt.snapshot.vent_learner, t0_ts=now.timestamp() - 20_000 + i * 3000)

        # Enter VENTILATING (10m) then close window to OBSERVING_RECOVERY (t_pre=23, t_close=19)
        t = now
        rt.update_observation(
            indoor_val=23.0,
            outdoor_val=0.0,
            target_val=23.0,
            u_effort=0.0,
            is_active=False,
            is_heating=True,
            vent_status=VentStatus(VentState.NORMAL, False, False, 0, False),
        )
        await rt.async_step_learning(t)
        for m in range(10):
            t += timedelta(minutes=1)
            rt.update_observation(
                indoor_val=23.0 - 0.4 * (m + 1),
                outdoor_val=0.0,
                target_val=23.0,
                u_effort=0.0,
                is_active=False,
                is_heating=True,
                vent_status=VentStatus(VentState.VENTILATING, True, True, 0, False),
            )
            await rt.async_step_learning(t)

        # Close window -> OBSERVING_RECOVERY (expected_rebound_temp=21.8, net_deficit=1.2 -> 24.0 min)
        t += timedelta(minutes=1)
        dt_util.set_utcnow(t)
        hass.states.async_set("sensor.vr_in", "19.0")
        rt.update_observation(
            indoor_val=19.0,
            outdoor_val=0.0,
            target_val=23.0,
            u_effort=0.0,
            is_active=False,
            is_heating=True,
            vent_status=VentStatus(VentState.POST_CLOSE_COOLDOWN, False, True, 1200, False),
        )
        await rt.async_step_learning(t)
        plan = rt.get_vent_recovery_plan()
        assert plan is not None
        assert plan["recommended_heat_min"] == pytest.approx(24.0, abs=0.2)

        # Sensor attributes check
        s_attrs = vent_sensor.extra_state_attributes
        assert s_attrs["vent_learn_phase"] == "observing_recovery"
        assert s_attrs["vent_learned_episodes"] == 3
        assert s_attrs["vent_rebound_ratio"] == pytest.approx(0.70, abs=1e-3)
        assert s_attrs["last_vent_drop_c"] == pytest.approx(4.0, abs=1e-3)
        assert s_attrs["last_vent_delta_io_c"] == pytest.approx(23.0, abs=1e-3)
        assert s_attrs["last_expected_rebound_temp"] == pytest.approx(21.8, abs=1e-2)
        assert s_attrs["recommended_vent_heat_min"] == pytest.approx(24.0, abs=0.2)
        assert s_attrs["remaining_vent_heat_min"] == pytest.approx(24.0, abs=0.2)
        assert rt.get_diagnostics_data()["ventilation_learning"]["active_recovery_plan"] is not None

        # Gating: shadow_learn + switch OFF -> never caps even if budget exhausted
        assert rt.should_cap_vent_recovery_heating() is False
        await vr_sw.async_turn_on()
        assert isinstance(pwm_entry.options, MappingProxyType) or isinstance(pwm_entry.options, dict)
        assert rt.vent_recovery_control_enabled is True
        assert pwm_entry.options[CONF_VENT_RECOVERY_CONTROL] is True
        # Still shadow_learn -> does not cap
        assert rt.should_cap_vent_recovery_heating() is False

        # Switch to adaptive_auto while remaining_heat_min > 0 -> does NOT cap yet; boiler turns ON
        await rt.async_set_tuning_mode(TUNING_MODE_AUTO)
        assert rt.should_cap_vent_recovery_heating() is False
        await clim._async_calculate_and_control(force=True)
        assert clim._pwm_state is True

        # Exhaust recommended heating budget (24 minutes of u_effort=1.0)
        for m in range(24):
            t += timedelta(minutes=1)
            rt.update_observation(
                indoor_val=19.5 + 0.1 * m,
                outdoor_val=0.0,
                target_val=23.0,
                u_effort=1.0,
                is_active=True,
                is_heating=True,
                vent_status=VentStatus(VentState.POST_CLOSE_COOLDOWN, False, True, max(0, 1200 - m * 60), False),
            )
            await rt.async_step_learning(t)

        assert rt.should_cap_vent_recovery_heating() is True
        dt_util.set_utcnow(t + timedelta(minutes=2))
        await clim._async_calculate_and_control(force=True)
        assert clim._pwm_state is False

        # Case: net_deficit_c == 0 -> caps immediately without heating
        rt.snapshot.vent_learner.abort_to_idle(None)
        _run_passive_episode(
            rt.snapshot.vent_learner,
            t_pre=23.0,
            t_close=21.0,
            t_peak=22.4,
            t0_ts=t.timestamp() + 100,
        )
        # Re-enter with target 21.5 when expected_rebound_temp is ~22.4 -> net_deficit == 0
        t += timedelta(minutes=5)
        rt.update_observation(
            indoor_val=23.0,
            outdoor_val=0.0,
            target_val=21.5,
            u_effort=0.0,
            is_active=False,
            is_heating=True,
            vent_status=VentStatus(VentState.NORMAL, False, False, 0, False),
        )
        await rt.async_step_learning(t)
        for m in range(5):
            t += timedelta(minutes=1)
            rt.update_observation(
                indoor_val=23.0 - 0.4 * (m + 1),
                outdoor_val=0.0,
                target_val=21.5,
                u_effort=0.0,
                is_active=False,
                is_heating=True,
                vent_status=VentStatus(VentState.VENTILATING, True, True, 0, False),
            )
            await rt.async_step_learning(t)
        t += timedelta(minutes=1)
        rt.update_observation(
            indoor_val=21.0,
            outdoor_val=0.0,
            target_val=21.5,
            u_effort=0.0,
            is_active=False,
            is_heating=True,
            vent_status=VentStatus(VentState.POST_CLOSE_COOLDOWN, False, True, 1200, False),
        )
        await rt.async_step_learning(t)
        zero_plan = rt.get_vent_recovery_plan()
        assert zero_plan is not None and zero_plan["net_deficit_c"] == 0.0
        assert rt.should_cap_vent_recovery_heating() is True
    finally:
        await clim.async_will_remove_from_hass()
        await async_unload_entry(hass, pwm_entry)

    # 2) Climate-delta entry Section 0 cap respects MIN_DWELL_ACTIVE
    hass.states.async_set("sensor.vr_cd_in", "19.0")
    hass.states.async_set("climate.vr_slave", "heat", {"min_temp": 16, "max_temp": 30})
    cd_entry = ConfigEntry(
        entry_id="vr_cd_1",
        title="VR Climate Delta",
        data={
            CONF_CONTROL_MODE: CONTROL_MODE_CLIMATE_DELTA,
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_HEATER,
            CONF_INDOOR_SENSOR: "sensor.vr_cd_in",
            CONF_TARGET_CLIMATE: "climate.vr_slave",
            CONF_INITIAL_TARGET_TEMP: 23.0,
            CONF_KP: 20.0,
            CONF_KI: 0.0,
            CONF_KD: 0.0,
            CONF_KE: 0.0,
            CONF_SEC1_MAX: 30.0,
            CONF_TUNING_MODE: TUNING_MODE_AUTO,
            CONF_VENT_RECOVERY_CONTROL: True,
        },
        version=3,
    )
    assert await async_setup_entry(hass, cd_entry) is True
    cd_rt: SmartPIDRuntime = cd_entry.runtime_data
    cd_ents: list[SmartPIDThermostatEntity] = []
    await async_setup_climate(hass, cd_entry, lambda items, _=False: cd_ents.extend(items))
    cd_clim = cd_ents[0]
    cd_clim.hass = hass
    await cd_clim.async_added_to_hass()
    t_cd = dt_util.utcnow()
    await cd_clim.async_set_hvac_mode(HVACMode.HEAT)
    assert cd_clim._active_section > 0

    try:
        for i in range(3):
            _run_passive_episode(cd_rt.snapshot.vent_learner, t0_ts=t_cd.timestamp() + i * 3000)
        # Put vent_learner in OBSERVING_RECOVERY with zero remaining budget
        cd_rt.snapshot.vent_learner._t_pre = 23.0
        cd_rt.snapshot.vent_learner._t_close = 21.0
        cd_rt.snapshot.vent_learner._t_drop = 2.0
        cd_rt.snapshot.vent_learner._active_plan = {
            "recommended_heat_min": 5.0,
            "net_deficit_c": 0.5,
        }
        cd_rt.snapshot.vent_learner._heat_active_minutes = 5.0
        cd_rt.snapshot.vent_learner.phase = VentLearnPhase.OBSERVING_RECOVERY

        dt_util.set_utcnow(t_cd + timedelta(seconds=300))
        await cd_clim._async_calculate_and_control(force=True)
        assert cd_clim._active_section == 0
    finally:
        await cd_clim.async_will_remove_from_hass()
        await async_unload_entry(hass, cd_entry)


def test_vent_learning_contamination_guards_and_cooling_exclusion() -> None:
    """4) Re-ventilation, manual override, outage, solar surge, short pulse abort safely; cooling ignored."""
    vl = VentilationThermalLearner()

    def _enter_recovery() -> None:
        vl.step(
            vent_state=VentState.NORMAL,
            indoor_temp=23.0,
            outdoor_temp=0.0,
            target_temp=23.0,
            is_heating_mode=True,
            is_heating_active=False,
            u_effort=0.0,
            now_ts=1000.0,
        )
        for m in range(5):
            vl.step(
                vent_state=VentState.VENTILATING,
                indoor_temp=22.0 - 0.6 * m,
                outdoor_temp=0.0,
                target_temp=23.0,
                is_heating_mode=True,
                is_heating_active=False,
                u_effort=0.0,
                now_ts=1060.0 + m * 60.0,
            )
        vl.step(
            vent_state=VentState.POST_CLOSE_COOLDOWN,
            indoor_temp=19.6,
            outdoor_temp=0.0,
            target_temp=23.0,
            is_heating_mode=True,
            is_heating_active=False,
            u_effort=0.0,
            now_ts=1400.0,
        )
        assert vl.phase == VentLearnPhase.OBSERVING_RECOVERY

    # Re-ventilation
    _enter_recovery()
    vl.step(
        vent_state=VentState.VENTILATING,
        indoor_temp=20.0,
        outdoor_temp=0.0,
        target_temp=23.0,
        is_heating_mode=True,
        is_heating_active=False,
        u_effort=0.0,
    )
    assert vl.phase == VentLearnPhase.IDLE
    assert vl.rejected_counts["reventilation"] == 1

    # Manual override
    _enter_recovery()
    vl.step(
        vent_state=VentState.POST_CLOSE_COOLDOWN,
        indoor_temp=20.0,
        outdoor_temp=0.0,
        target_temp=23.0,
        is_heating_mode=True,
        is_heating_active=False,
        u_effort=0.0,
        manual_override=True,
    )
    assert vl.phase == VentLearnPhase.IDLE
    assert vl.rejected_counts["manual_override"] == 1

    # Device unavailable (>60s outage forwarded by runtime)
    _enter_recovery()
    vl.step(
        vent_state=VentState.POST_CLOSE_COOLDOWN,
        indoor_temp=20.0,
        outdoor_temp=0.0,
        target_temp=23.0,
        is_heating_mode=True,
        is_heating_active=False,
        u_effort=0.0,
        device_unavailable=True,
    )
    assert vl.phase == VentLearnPhase.IDLE
    assert vl.rejected_counts["device_unavailable"] == 1

    # Solar gain surge (> expected_rebound_temp + 0.5)
    _enter_recovery()
    exp_temp = float(vl.get_active_recovery_plan()["expected_rebound_temp"])
    vl.step(
        vent_state=VentState.POST_CLOSE_COOLDOWN,
        indoor_temp=exp_temp + 0.8,
        outdoor_temp=0.0,
        target_temp=23.0,
        is_heating_mode=True,
        is_heating_active=False,
        u_effort=0.0,
        solar_rising_active=True,
    )
    assert vl.phase == VentLearnPhase.IDLE
    assert vl.rejected_counts["solar_gain_contamination"] == 1

    # Short heating pulse (1.5m)
    _enter_recovery()
    vl.step(
        vent_state=VentState.POST_CLOSE_COOLDOWN,
        indoor_temp=20.0,
        outdoor_temp=0.0,
        target_temp=23.0,
        is_heating_mode=True,
        is_heating_active=True,
        u_effort=1.0,
    )
    vl.step(
        vent_state=VentState.POST_CLOSE_COOLDOWN,
        indoor_temp=20.1,
        outdoor_temp=0.0,
        target_temp=23.0,
        is_heating_mode=True,
        is_heating_active=True,
        u_effort=0.5,
    )
    for drop_t in (20.2, 20.1, 20.0):
        vl.step(
            vent_state=VentState.POST_CLOSE_COOLDOWN,
            indoor_temp=drop_t,
            outdoor_temp=0.0,
            target_temp=23.0,
            is_heating_mode=True,
            is_heating_active=False,
            u_effort=0.0,
        )
    assert vl.phase == VentLearnPhase.IDLE
    assert vl.rejected_counts["short_recovery_run"] == 1
    assert vl.total_learned_episodes == 0

    # Cooling mode (is_heating_mode=False) never starts ventilation learning
    vl.step(
        vent_state=VentState.VENTILATING,
        indoor_temp=24.0,
        outdoor_temp=32.0,
        target_temp=24.0,
        is_heating_mode=False,
        is_heating_active=False,
        u_effort=0.0,
    )
    assert vl.phase == VentLearnPhase.IDLE


class _VentInfluxMockSession:
    """Minimal InfluxQL v1 mock supporting MEAN(value), SHOW SERIES, SHOW FIELD KEYS, and raw events."""

    def __init__(self) -> None:
        self.series: dict[tuple[str, str, str], list[tuple[int, Any]]] = {}

    def add_point(self, meas: str, etag: str, field: str, ts_ms: int, val: Any) -> None:
        self.series.setdefault((meas, etag, field), []).append((ts_ms, val))

    def get(self, _url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None):
        q = str((params or {}).get("q", "")).strip()
        q_up = q.upper()
        matched_tags = set(re.findall(r'"entity_id"\s*=\s*\'([^\']+)\'', q))

        class _Resp:
            def __init__(self, payload: Any) -> None:
                self.status = 200
                self._payload = payload

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def json(self):
                return self._payload

            async def text(self):
                return ""

        if q_up.startswith("SHOW SERIES"):
            keys = [
                [f"{m},entity_id={et}"]
                for (m, et, _f) in dict.fromkeys(
                    (m, et, f) for (m, et, f) in self.series if not matched_tags or et in matched_tags
                )
            ]
            return _Resp({"results": [{"statement_id": 0, "series": [{"columns": ["key"], "values": keys}] if keys else []}]})

        if q_up.startswith("SHOW FIELD KEYS"):
            m_fk = re.search(r'FROM\s+"([^"]+)"', q)
            meas = m_fk.group(1) if m_fk else ""
            fields = list(dict.fromkeys(f for (m, _et, f) in self.series if m == meas))
            vals = [[f, "float"] for f in fields]
            return _Resp({"results": [{"statement_id": 0, "series": [{"name": meas, "columns": ["fieldKey", "fieldType"], "values": vals}] if vals else []}]})

        m_meas = re.search(r'FROM\s+"([^"]+)"', q)
        m_fld = re.search(r'SELECT\s+(?:MEAN\()?"([^"]+)"', q)
        if not m_meas or not m_fld:
            return _Resp({"results": [{"statement_id": 0}]})
        meas, fld = m_meas.group(1), m_fld.group(1)
        rows = sorted(
            pt
            for (m, et, f), pts in self.series.items()
            if m == meas and f == fld and (not matched_tags or et in matched_tags)
            for pt in pts
        )
        m_gte = re.search(r"time\s*>=\s*(\d+)ms", q)
        m_lte = re.search(r"time\s*<=\s*(\d+)ms", q)
        m_lt = re.search(r"time\s*<\s*(\d+)ms", q)
        gte = int(m_gte.group(1)) if m_gte else None
        lte = int(m_lte.group(1)) if m_lte else None
        lt = int(m_lt.group(1)) if m_lt else None
        filtered = [
            (ts, v)
            for ts, v in rows
            if (gte is None or ts >= gte) and (lte is None or ts <= lte) and (lt is None or ts < lt)
        ]
        if "ORDER BY time DESC" in q:
            filtered.reverse()
        if "GROUP BY time(1m)" in q:
            buckets: dict[int, list[float]] = {}
            for ts, v in filtered:
                buckets.setdefault((ts // 60_000) * 60_000, []).append(float(v))
            vals = [[b, sum(vs) / len(vs)] for b, vs in sorted(buckets.items())]
            col = "val" if "AS val" in q else "mean"
            return _Resp({"results": [{"statement_id": 0, "series": [{"name": meas, "columns": ["time", col], "values": vals}] if vals else []}]})
        m_lim = re.search(r"LIMIT\s+(\d+)", q)
        if m_lim:
            filtered = filtered[: int(m_lim.group(1))]
        col = "val" if "AS val" in q else fld
        vals = [[ts, v] for ts, v in filtered]
        return _Resp({"results": [{"statement_id": 0, "series": [{"name": meas, "columns": ["time", col], "values": vals}] if vals else []}]})


@pytest.mark.asyncio
async def test_influxdb_bootstrap_vent_learning_and_legacy_snapshot_and_translations(hass) -> None:
    """5) InfluxDB replays ventilation episodes; legacy snapshots restore; translations & switches sync."""
    # 1) Legacy snapshot without 'vent_learner' key restores cleanly
    legacy_payload = LearningStateSnapshot().to_dict()
    legacy_payload.pop("vent_learner", None)
    restored = LearningStateSnapshot.from_dict(legacy_payload)
    assert restored.vent_learner.phase == VentLearnPhase.IDLE
    assert restored.vent_learner.total_learned_episodes == 0

    store = ModelStore(hass, "legacy_vent_store")
    await store._store.async_save(legacy_payload)
    loaded = await store.async_load()
    assert loaded.vent_learner.phase == VentLearnPhase.IDLE
    assert loaded.vent_learner.total_learned_episodes == 0

    # 2) Humidity entry never registers SmartPIDVentRecoverySwitch or heat_cool in cooling
    hum_entry = ConfigEntry(
        entry_id="vr_hum_skip",
        title="Hum Skip",
        data={CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_HUMIDIFIER},
    )
    hum_entry.runtime_data = SmartPIDRuntime(hass, hum_entry)
    hum_switches: list = []
    await async_setup_switch(hass, hum_entry, lambda items, _=False: hum_switches.extend(items))
    assert not any(isinstance(s, SmartPIDVentRecoverySwitch) for s in hum_switches)

    hc_entry = ConfigEntry(
        entry_id="vr_hc_sw",
        title="HeatCool VR",
        data={CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_HEAT_COOL},
    )
    hc_entry.runtime_data = SmartPIDRuntime(hass, hc_entry)
    hc_switches: list = []
    await async_setup_switch(hass, hc_entry, lambda items, _=False: hc_switches.extend(items))
    assert any(isinstance(s, SmartPIDVentRecoverySwitch) for s in hc_switches)

    # 3) InfluxDB bootstrap replays Track A + Track B ventilation episodes
    now = datetime(2026, 12, 17, 6, 0, 0, tzinfo=timezone.utc)
    dt_util.set_utcnow(now)
    entry = ConfigEntry(
        entry_id="vent_influx_entry",
        title="Vent Influx Boiler",
        data={
            CONF_CONTROL_MODE: CONTROL_MODE_SWITCH_PWM,
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_HEATER,
            CONF_INDOOR_SENSOR: "sensor.in_t",
            CONF_OUTDOOR_SENSOR: "sensor.out_t",
            CONF_TARGET_DEVICE: "switch.boiler_inf",
            CONF_VENT_MODE: VENT_MODE_SENSORS,
            CONF_VENT_SENSORS: ["binary_sensor.win_inf"],
            CONF_VENT_DEBOUNCE_SEC: 0,
            CONF_VENT_COOLDOWN_MIN: 20,
        },
        version=3,
    )
    er.async_get(hass).async_register(
        "climate.vent_influx_entry",
        entry.entry_id,
        platform=Platform.CLIMATE,
        unique_id=f"{entry.entry_id}_clim",
    )
    assert await async_setup_entry(hass, entry) is True
    rt: SmartPIDRuntime = entry.runtime_data

    session = _VentInfluxMockSession()
    hass._mock_http_session = session

    # Seed Track A (10m vent 23->19C, rebound 21.8 -> 21.6) + Track B (10m vent, 20m heat -> 23.1 -> 22.9)
    t = now - timedelta(hours=3)
    session.add_point("state", "boiler_inf", "value", int((t - timedelta(minutes=5)).timestamp() * 1000), 0)
    session.add_point("state", "win_inf", "value", int((t - timedelta(minutes=5)).timestamp() * 1000), 0)
    for m in range(5):
        ts = int((t + timedelta(minutes=m)).timestamp() * 1000)
        session.add_point("°C", "in_t", "value", ts, 23.0)
        session.add_point("°C", "out_t", "value", ts, 0.0)
    t += timedelta(minutes=5)
    # Track A vent open 10 min
    session.add_point("state", "win_inf", "value", int(t.timestamp() * 1000), 1)
    for m in range(10):
        ts = int((t + timedelta(minutes=m)).timestamp() * 1000)
        session.add_point("°C", "in_t", "value", ts, 23.0 - 0.4 * (m + 1))
        session.add_point("°C", "out_t", "value", ts, 0.0)
    t += timedelta(minutes=10)
    session.add_point("state", "win_inf", "value", int(t.timestamp() * 1000), 0)
    for m, val in enumerate((20.2, 21.2, 21.8, 21.7, 21.6, 21.6)):
        ts = int((t + timedelta(minutes=m)).timestamp() * 1000)
        session.add_point("°C", "in_t", "value", ts, val)
        session.add_point("°C", "out_t", "value", ts, 0.0)

    t += timedelta(minutes=25)
    # Track B vent open 10 min -> boiler ON 20 min -> coast 23.1 -> 22.9
    for m in range(3):
        ts = int((t + timedelta(minutes=m)).timestamp() * 1000)
        session.add_point("°C", "in_t", "value", ts, 23.0)
        session.add_point("°C", "out_t", "value", ts, 0.0)
    t += timedelta(minutes=3)
    session.add_point("state", "win_inf", "value", int(t.timestamp() * 1000), 1)
    for m in range(10):
        ts = int((t + timedelta(minutes=m)).timestamp() * 1000)
        session.add_point("°C", "in_t", "value", ts, 23.0 - 0.4 * (m + 1))
        session.add_point("°C", "out_t", "value", ts, 0.0)
    t += timedelta(minutes=10)
    session.add_point("state", "win_inf", "value", int(t.timestamp() * 1000), 0)
    session.add_point("state", "boiler_inf", "value", int(t.timestamp() * 1000), 1)
    for m in range(20):
        ts = int((t + timedelta(minutes=m)).timestamp() * 1000)
        session.add_point("°C", "in_t", "value", ts, 19.0 + (22.7 - 19.0) * ((m + 1) / 20.0))
        session.add_point("°C", "out_t", "value", ts, 0.0)
    t += timedelta(minutes=20)
    session.add_point("state", "boiler_inf", "value", int(t.timestamp() * 1000), 0)
    for m, val in enumerate((22.9, 23.1, 23.0, 22.9)):
        ts = int((t + timedelta(minutes=m)).timestamp() * 1000)
        session.add_point("°C", "in_t", "value", ts, val)
        session.add_point("°C", "out_t", "value", ts, 0.0)

    try:
        res = await hass.services.async_call(
            DOMAIN,
            SERVICE_BOOTSTRAP_INFLUXDB,
            {
                "entity_id": "climate.vent_influx_entry",
                "days": 1,
                "min_indoor_temp": 16.0,
                "max_indoor_temp": 26.0,
                "reset_existing": True,
                "dry_run": False,
            },
            return_response=True,
        )
        assert res["applied"] is True
        assert res["vent_episodes_learned"] == 2
        assert res["vent_rebound_ratio"] == pytest.approx(0.70, abs=1e-3)
        fallback_ratio = round(0.70 * math.exp(-10.0 / 45.0), 4)
        expected_mpc = 20.0 / (23.1 - (19.0 + round(4.0 * fallback_ratio, 4)))
        assert res["vent_heat_min_per_c"] == pytest.approx(expected_mpc, abs=0.1)
        assert rt.snapshot.vent_learner.total_learned_episodes == 2

        await rt.async_reset_learning()
        assert rt.snapshot.vent_learner.total_learned_episodes == 0
    finally:
        await async_unload_entry(hass, entry)

    # 4) Translation parity across strings.json, ko.json, en.json
    base = Path(__file__).resolve().parent.parent / "custom_components" / "smart_pid_airconditioner"
    docs = {
        rel: json.loads((base / rel).read_text(encoding="utf-8"))
        for rel in ("strings.json", "translations/ko.json", "translations/en.json")
    }
    expected_attrs = {
        "vent_learn_phase",
        "vent_learned_episodes",
        "vent_rebound_ratio",
        "vent_heat_min_per_c",
        "last_vent_drop_c",
        "last_vent_delta_io_c",
        "last_expected_rebound_temp",
        "recommended_vent_heat_min",
        "remaining_vent_heat_min",
    }
    for rel, doc in docs.items():
        vent_ent = doc["entity"]["sensor"]["ventilation_state"]
        attrs = vent_ent["state_attributes"]
        assert expected_attrs.issubset(attrs.keys()), f"{rel} missing vent attributes"
        assert set(attrs["vent_learn_phase"]["state"].keys()) == {
            "idle",
            "ventilating",
            "observing_recovery",
        }
        sw_ent = doc["entity"]["switch"]["vent_recovery_control"]
        assert sw_ent["name"], f"{rel} missing vent_recovery_control name"
        assert set(sw_ent["state_attributes"].keys()) == {
            "rebound_ratio",
            "vent_heat_min_per_c",
            "learned_episodes",
        }


@pytest.mark.parametrize(("episodes", "confidence"), [(0, 0.0), (1, 33.3), (2, 66.7), (3, 100.0), (5, 100.0)])
def test_ventilation_learning_diagnostics(hass, episodes, confidence):
    from homeassistant.config_entries import ConfigEntry
    from custom_components.smart_pid_airconditioner.runtime import SmartPIDRuntime
    from custom_components.smart_pid_airconditioner.sensor import (
        SmartPIDVentilationConfidenceSensor,
        SmartPIDVentilationEpisodesSensor,
    )

    entry = ConfigEntry(entry_id="vent_diagnostics", title="Ventilation", data={})
    runtime = SmartPIDRuntime(hass, entry)
    runtime.snapshot.vent_learner.passive_rebound_count = episodes

    assert SmartPIDVentilationEpisodesSensor(entry, runtime).native_value == episodes
    assert SmartPIDVentilationConfidenceSensor(entry, runtime).native_value == confidence
