"""Stage 4 integration tests: SmartPIDRuntime, shadow_learn, diagnostic sensors, and reset_learning."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.components.climate import HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
import homeassistant.util.dt as dt_util

from custom_components.smart_pid_airconditioner import (
    async_setup_entry,
    async_unload_entry,
)
from custom_components.smart_pid_airconditioner.climate import SmartPIDThermostatEntity
from custom_components.smart_pid_airconditioner.const import (
    CONF_AUX_TEMP_SENSOR,
    CONF_CONTROL_MODE,
    CONF_INDOOR_SENSOR,
    CONF_INITIAL_TARGET_TEMP,
    CONF_KD,
    CONF_KE,
    CONF_KI,
    CONF_KP,
    CONF_MAX_I,
    CONF_OUTDOOR_SENSOR,
    CONF_SAMPLE_PERIOD,
    CONF_TARGET_CLIMATE,
    CONF_THERMOSTAT_TYPE,
    CONF_TUNING_MODE,
    CONF_VENT_DEBOUNCE_SEC,
    CONF_VENT_MODE,
    CONF_VENT_SENSORS,
    CONTROL_MODE_CLIMATE_DELTA,
    DOMAIN,
    SERVICE_RESET_LEARNING,
    THERMOSTAT_TYPE_COOLER,
    THERMOSTAT_TYPE_DEHUMIDIFIER,
    TUNING_MODE_MANUAL,
    TUNING_MODE_SHADOW,
    VENT_MODE_SENSORS,
)
from custom_components.smart_pid_airconditioner.runtime import SmartPIDRuntime
from custom_components.smart_pid_airconditioner.sensor import (
    SmartPIDConfidenceSensor,
    SmartPIDCyclePhaseSensor,
    SmartPIDPredictedCoastSensor,
    SmartPIDRecommendedTuningSensor,
    SmartPIDVentilationStateSensor,
)


@pytest.mark.asyncio
async def test_shadow_learn_matches_manual_pid_100_percent(hass) -> None:
    """Verify shadow_learn dispatches identical control commands to manual_pid while updating diagnostics."""
    hass.states.async_set("sensor.room_temp", "26.0")
    hass.states.async_set("sensor.out_temp", "31.0")
    hass.states.async_set(
        "climate.ac_slave_manual",
        "cool",
        {"hvac_modes": ["off", "cool"], "fan_modes": ["low", "medium", "high"], "min_temp": 18, "max_temp": 30},
    )
    hass.states.async_set(
        "climate.ac_slave_shadow",
        "cool",
        {"hvac_modes": ["off", "cool"], "fan_modes": ["low", "medium", "high"], "min_temp": 18, "max_temp": 30},
    )

    base_data = {
        CONF_CONTROL_MODE: CONTROL_MODE_CLIMATE_DELTA,
        CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_COOLER,
        CONF_INDOOR_SENSOR: "sensor.room_temp",
        CONF_OUTDOOR_SENSOR: "sensor.out_temp",
        CONF_INITIAL_TARGET_TEMP: 24.0,
        CONF_KP: 20.0,
        CONF_KI: 0.6,
        CONF_MAX_I: 20.0,
        CONF_KD: 5.0,
        CONF_KE: 0.5,
        CONF_SAMPLE_PERIOD: 60,
    }

    manual_entry = ConfigEntry(
        entry_id="manual_e",
        title="Manual",
        data={**base_data, CONF_TARGET_CLIMATE: "climate.ac_slave_manual", CONF_TUNING_MODE: TUNING_MODE_MANUAL},
        version=2,
    )
    shadow_entry = ConfigEntry(
        entry_id="shadow_e",
        title="Shadow",
        data={**base_data, CONF_TARGET_CLIMATE: "climate.ac_slave_shadow", CONF_TUNING_MODE: TUNING_MODE_SHADOW},
        version=2,
    )

    await async_setup_entry(hass, manual_entry)
    await async_setup_entry(hass, shadow_entry)

    e_man = SmartPIDThermostatEntity(hass, manual_entry)
    e_man.hass = hass
    e_shd = SmartPIDThermostatEntity(hass, shadow_entry)
    e_shd.hass = hass

    await e_man.async_added_to_hass()
    await e_shd.async_added_to_hass()
    await e_man.async_set_hvac_mode(HVACMode.COOL)
    await e_shd.async_set_hvac_mode(HVACMode.COOL)

    assert e_shd._pid_output == e_man._pid_output
    assert e_shd._dispatched_temperature == e_man._dispatched_temperature
    assert e_shd._active_section == e_man._active_section

    # Advance 5 minutes of learning ticks in shadow_learn
    rt: SmartPIDRuntime = shadow_entry.runtime_data
    for _ in range(5):
        await rt.async_step_learning()

    assert rt._active_rls().sample_count == 1
    assert len(rt.store._store.delay_save_calls) >= 1

    # Diagnostic sensors reflect runtime state & have EntityCategory.DIAGNOSTIC
    s_conf = SmartPIDConfidenceSensor(shadow_entry, rt)
    s_phase = SmartPIDCyclePhaseSensor(shadow_entry, rt)
    s_coast = SmartPIDPredictedCoastSensor(shadow_entry, rt)
    s_rec = SmartPIDRecommendedTuningSensor(shadow_entry, rt)
    s_vent = SmartPIDVentilationStateSensor(shadow_entry, rt)

    for s in (s_conf, s_phase, s_coast, s_rec, s_vent):
        assert s.entity_category == EntityCategory.DIAGNOSTIC
        assert (DOMAIN, "shadow_e") in s.device_info.identifiers

    assert s_conf.extra_state_attributes["rls_samples"] == 1
    assert s_rec.native_value > 0.0

    # Reset learning service
    await hass.services.async_call(
        DOMAIN, SERVICE_RESET_LEARNING, {"entry_id": "shadow_e"}, blocking=True
    )
    assert rt._active_rls().sample_count == 0

    await async_unload_entry(hass, manual_entry)
    await async_unload_entry(hass, shadow_entry)


@pytest.mark.asyncio
async def test_humidity_aux_temp_fallback_and_vent_block(hass) -> None:
    """Verify AH conversion with aux_temp_sensor, RH fallback when unavailable, and block contamination."""
    hass.states.async_set("sensor.room_hum", "60.0")
    hass.states.async_set("sensor.aux_temp", "24.0")
    hass.states.async_set("binary_sensor.win", "off")

    entry = ConfigEntry(
        entry_id="hum_rt",
        title="Hum RT",
        data={
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_DEHUMIDIFIER,
            CONF_INDOOR_SENSOR: "sensor.room_hum",
            CONF_AUX_TEMP_SENSOR: "sensor.aux_temp",
            CONF_TUNING_MODE: TUNING_MODE_SHADOW,
            CONF_VENT_MODE: VENT_MODE_SENSORS,
            CONF_VENT_SENSORS: ["binary_sensor.win"],
            CONF_VENT_DEBOUNCE_SEC: 0,
        },
        version=2,
    )
    await async_setup_entry(hass, entry)
    rt: SmartPIDRuntime = entry.runtime_data

    from custom_components.smart_pid_airconditioner.ventilation import VentStatus, VentState
    rt.update_observation(
        indoor_val=60.0,
        outdoor_val=None,
        target_val=50.0,
        u_effort=0.5,
        is_active=True,
        is_heating=False,
        vent_status=VentStatus(VentState.NORMAL, False, False, 0, False),
    )
    # Valid aux temp -> AH mode, no fallback_reason
    val_in, _, fb = rt._resolve_learning_values()
    assert fb is None
    assert 12.0 < val_in < 14.0

    # Unavailable aux temp -> RH% fallback
    hass.states.async_set("sensor.aux_temp", "unavailable")
    val_in_fb, _, fb2 = rt._resolve_learning_values()
    assert val_in_fb == 60.0
    assert fb2 == "aux_temp_unavailable_rh_fallback"

    # Ventilation block contaminates 5-min RLS block
    rt.update_observation(
        indoor_val=60.0,
        outdoor_val=None,
        target_val=50.0,
        u_effort=0.5,
        is_active=True,
        is_heating=False,
        vent_status=VentStatus(VentState.VENTILATING, True, True, 0, False),
    )
    for _ in range(5):
        await rt.async_step_learning()
    assert rt._active_rls().sample_count == 0

    await async_unload_entry(hass, entry)


@pytest.mark.asyncio
async def test_diagnostic_sensors_enum_and_translations(hass) -> None:
    """Verify diagnostic sensors use translation_key without hardcoded _attr_name and expose ENUM translations."""
    import json
    from pathlib import Path
    from homeassistant.components.sensor import SensorDeviceClass
    from custom_components.smart_pid_airconditioner.learner import ConfidenceStage, CyclePhase
    from custom_components.smart_pid_airconditioner.ventilation import VentState

    entry = ConfigEntry(
        entry_id="diag_tr",
        title="Diag Tr",
        data={
            CONF_CONTROL_MODE: CONTROL_MODE_CLIMATE_DELTA,
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_COOLER,
            CONF_INDOOR_SENSOR: "sensor.room_temp",
            CONF_TARGET_CLIMATE: "climate.ac_slave",
        },
        version=2,
    )
    await async_setup_entry(hass, entry)
    rt: SmartPIDRuntime = entry.runtime_data

    sensors = [
        SmartPIDConfidenceSensor(entry, rt),
        SmartPIDCyclePhaseSensor(entry, rt),
        SmartPIDPredictedCoastSensor(entry, rt),
        SmartPIDRecommendedTuningSensor(entry, rt),
        SmartPIDVentilationStateSensor(entry, rt),
    ]
    for s in sensors:
        assert getattr(s, "_attr_name", None) is None
        assert getattr(s, "_attr_translation_key", None)

    s_phase = sensors[1]
    s_vent = sensors[4]
    assert s_phase._attr_device_class == SensorDeviceClass.ENUM
    assert set(s_phase._attr_options) == {p.value for p in CyclePhase}
    assert s_vent._attr_device_class == SensorDeviceClass.ENUM
    assert set(s_vent._attr_options) == {v.value for v in VentState}

    base = Path(__file__).resolve().parent.parent / "custom_components" / "smart_pid_airconditioner"
    for fname in ("strings.json", "translations/ko.json", "translations/en.json"):
        doc = json.loads((base / fname).read_text(encoding="utf-8"))
        ent_sens = doc["entity"]["sensor"]
        for s in sensors:
            assert ent_sens[s._attr_translation_key]["name"], f"{fname} missing sensor name {s._attr_translation_key}"
        for p in CyclePhase:
            assert p.value in ent_sens["cycle_phase"]["state"]
        for v in VentState:
            assert v.value in ent_sens["ventilation_state"]["state"]
        for st in ConfidenceStage:
            assert st.value in ent_sens["learning_confidence"]["state_attributes"]["stage"]["state"]

    await async_unload_entry(hass, entry)


@pytest.mark.asyncio
@pytest.mark.parametrize("tick_during_gap", [False, True])
async def test_rls_restarts_with_five_valid_observations_after_sensor_gap(
    hass, monkeypatch, tick_during_gap
) -> None:
    from custom_components.smart_pid_airconditioner.ventilation import VentState, VentStatus

    entry = ConfigEntry(entry_id="rls_gap", title="RLS gap", data={})
    runtime = SmartPIDRuntime(hass, entry)
    updates = []
    monkeypatch.setattr(runtime.snapshot.temp_rls, "update", lambda *args: updates.append(args))
    start = dt_util.utcnow()

    def observe(value):
        runtime.update_observation(
            indoor_val=value,
            outdoor_val=10.0,
            target_val=23.0,
            u_effort=0.0,
            is_active=False,
            is_heating=True,
            vent_status=VentStatus(VentState.NORMAL, False, False, 0, False),
        )

    observe(23.0)
    for minute in range(4):
        await runtime.async_step_learning(start + timedelta(minutes=minute))

    observe(None)
    if tick_during_gap:
        await runtime.async_step_learning(start + timedelta(minutes=4))
    observe(22.0)

    for minute in range(5, 9):
        await runtime.async_step_learning(start + timedelta(minutes=minute))
        assert updates == []

    await runtime.async_step_learning(start + timedelta(minutes=9))
    assert updates == [([0.0, -12.0, 0.0], 0.0)]


@pytest.mark.asyncio
async def test_rls_block_slope_uses_elapsed_intervals_not_sample_count(
    hass, monkeypatch
) -> None:
    """5 one-minute samples spanning 4 intervals (+0.10 C/min) report dy_per_min=0.10."""
    from custom_components.smart_pid_airconditioner.ventilation import VentState, VentStatus

    entry = ConfigEntry(entry_id="rls_slope_4m", title="RLS slope 4m", data={})
    runtime = SmartPIDRuntime(hass, entry)
    updates = []
    monkeypatch.setattr(runtime.snapshot.temp_rls, "update", lambda *args: updates.append(args))
    start = dt_util.utcnow()

    for minute in range(5):
        runtime.update_observation(
            indoor_val=20.0 + 0.1 * minute,
            outdoor_val=10.0,
            target_val=23.0,
            u_effort=1.0,
            is_active=True,
            is_heating=True,
            vent_status=VentStatus(VentState.NORMAL, False, False, 0, False),
        )
        await runtime.async_step_learning(start + timedelta(minutes=minute))

    assert len(updates) == 1
    features, dy_per_min = updates[0]
    assert features == pytest.approx([1.0, -10.2, 0.0], abs=1e-6)
    assert dy_per_min == pytest.approx(0.10, abs=1e-6)


@pytest.mark.asyncio
async def test_atomic_save_failure_preserves_runtime_snapshot_and_state(
    hass, monkeypatch
) -> None:
    """Save errors during reset or bootstrap apply keep previous snapshot/gains/dirty intact."""
    from custom_components.smart_pid_airconditioner.learner import TuningParameters
    from custom_components.smart_pid_airconditioner.storage import LearningStateSnapshot

    entry = ConfigEntry(
        entry_id="atomic_save_fail",
        title="Atomic Save Fail",
        data={
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_COOLER,
            CONF_CONTROL_MODE: CONTROL_MODE_CLIMATE_DELTA,
            CONF_INDOOR_SENSOR: "sensor.room_temp",
            CONF_TARGET_CLIMATE: "climate.ac_slave",
        },
        version=2,
    )
    hass.states.async_set("sensor.room_temp", "25.0")
    hass.states.async_set("climate.ac_slave", "cool")
    assert await async_setup_entry(hass, entry) is True
    rt: SmartPIDRuntime = entry.runtime_data

    try:
        for i in range(4):
            rt.snapshot.temp_rls.update([1.0, -5.0, 0.0], 0.05 + i * 0.005)
        applied = TuningParameters(kp=33.0, ki=0.04, ke=0.5, ti_min=20.0)
        rt.snapshot.safety.applied_params = applied
        rt._applied_auto_params = applied
        rt.recommended = rt._recompute_recommended()
        rt._dirty = True
        rt._snapshot_generation = 7
        rt._reset_generation = 2
        rt._apply_generation = 3

        before_dict = rt.snapshot.to_dict()
        before_rec = rt.recommended
        before_applied = rt._applied_auto_params
        before_gens = (
            rt._snapshot_generation,
            rt._reset_generation,
            rt._apply_generation,
        )

        async def fail_save(_snapshot):
            raise OSError("disk full")

        monkeypatch.setattr(rt.store, "async_save", fail_save)

        with pytest.raises(OSError, match="disk full"):
            await rt.async_reset_learning()

        assert rt.snapshot.to_dict() == before_dict
        assert rt.recommended == before_rec
        assert rt._applied_auto_params == before_applied
        assert rt._dirty is True
        assert (
            rt._snapshot_generation,
            rt._reset_generation,
            rt._apply_generation,
        ) == before_gens

        candidate = LearningStateSnapshot()
        candidate.temp_rls.update([1.0, -4.0, 0.0], 0.12)
        with pytest.raises(OSError, match="disk full"):
            await rt.async_apply_bootstrapped_snapshot(candidate)

        assert rt.snapshot.to_dict() == before_dict
        assert rt.recommended == before_rec
        assert rt._applied_auto_params == before_applied
        assert rt._dirty is True
        assert (
            rt._snapshot_generation,
            rt._reset_generation,
            rt._apply_generation,
        ) == before_gens
    finally:
        await async_unload_entry(hass, entry)


@pytest.mark.parametrize("unit", ["c", "ah", "missing_aux", "reverse"])
async def test_recorder_uses_runtime_units_and_order(hass, monkeypatch, unit):
    from homeassistant.core import State
    from custom_components.smart_pid_airconditioner.psychrometrics import rh_to_ah

    t = dt_util.utcnow() - timedelta(hours=1)
    hum = unit in ("ah", "missing_aux")
    data = {
        CONF_INDOOR_SENSOR: "sensor.room",
        CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_DEHUMIDIFIER if hum else THERMOSTAT_TYPE_COOLER,
    }
    if hum:
        data[CONF_AUX_TEMP_SENSOR] = "sensor.aux"
    rt = SmartPIDRuntime(hass, ConfigEntry(entry_id="rec_units", data=data))
    attrs = {} if hum else {"unit_of_measurement": "°F"}
    history = {"sensor.room": [
        State("sensor.room", "50" if hum else "68", attrs, last_changed=t),
        State("sensor.room", "50.5" if hum else ("68.1" if unit == "reverse" else "68.9"), attrs,
              last_changed=t + timedelta(minutes=5 if unit != "reverse" else -5)),
    ]}
    if unit == "ah":
        history["sensor.aux"] = [State("sensor.aux", "20", last_changed=t)]

    def read_history(hass, start, end, ids):
        return {key: history.get(key, []) for key in ids}

    monkeypatch.setattr("homeassistant.components.recorder.history.get_significant_states", read_history)
    samples = []
    monkeypatch.setattr(type(rt._active_rls()), "update", lambda self, x, y: samples.append(y))
    await rt._async_recorder_bootstrap()
    if unit in ("missing_aux", "reverse"):
        assert samples == []
    else:
        expected = (rh_to_ah(20, 50.5) - rh_to_ah(20, 50)) / 5 if hum else 0.1
        assert samples == pytest.approx([expected])
