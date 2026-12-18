"""Tests for the external tuning recommendation service."""

from datetime import timedelta

import pytest

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers import entity_registry as er
import homeassistant.util.dt as dt_util

from custom_components.smart_pid_airconditioner import async_setup_entry, async_unload_entry
from custom_components.smart_pid_airconditioner.const import DOMAIN


@pytest.mark.asyncio
async def test_ai_pid_service_checks_gates_and_rolls_back(hass):
    entity = "climate.ai_heater"
    entry = ConfigEntry(
        entry_id="ai_heater", title="AI heater",
        data={"thermostat_type": "heater", "control_mode": "switch_pwm",
              "target_device": "switch.ai_heater", "indoor_sensor": "sensor.temp",
              "tuning_mode": "adaptive_auto", "auto_apply_pid": True,
              "kp": 40, "ki": 0.05, "kd": 100},
    )
    assert await async_setup_entry(hass, entry)
    er.async_get(hass).async_register(entity, entry.entry_id)
    runtime = entry.runtime_data
    runtime.snapshot.temp_rls.sample_count = 25
    runtime.snapshot.coasting.accepted_count = 10
    now = dt_util.utcnow()

    async def submit(index, **updates):
        payload = {
            "entity_id": entity,
            "recommendation_id": str(index),
            "observed_from": (now - timedelta(days=1)).isoformat(),
            "observed_to": (now - timedelta(minutes=10-index)).isoformat(),
            "expires_at": (now + timedelta(hours=1)).isoformat(),
            "evidence": "Controlled replay on comparable heating cycles.",
            "baseline_prediction_mode": "balanced",
            "baseline_pid": {"kp": 40, "ki": 0.05, "kd": 100},
            "pid": {"kp": 42, "ki": 0.05, "kd": 95},
            **updates,
        }
        return await hass.services.async_call(
            DOMAIN, "submit_ai_recommendation", payload, blocking=True, return_response=True
        )

    assert (await submit(1))["reason"] == "ai_support_disabled"
    assert not runtime.last_ai_recommendation
    await runtime.async_set_ai_option("ai_support_enabled", True)
    assert (await submit(1))["reason"] == "ai_or_auto_mode_disabled"
    assert (await submit(1))["reason"] == "duplicate_or_older"
    await runtime.async_set_ai_option("ai_recommendations_enabled", True)
    assert (await submit(2))["reason"] == "pid_switches_disabled"
    await runtime.async_set_ai_option("ai_pid_enabled", True)
    assert (await submit(3, expires_at=now.isoformat()))["reason"] == "invalid_or_expired_window"
    assert (await submit(3, pid={"kp": 99, "ki": 0.05, "kd": 95}))["reason"] == "pid_outside_bounds"
    assert (await submit(4, baseline_pid={"kp": 41, "ki": 0.05, "kd": 100}))["reason"] == "baseline_changed"
    assert (await submit(5))["status"] == "applied"
    assert runtime.get_effective_kd(100) == 95
    assert await async_unload_entry(hass, entry)
    assert await async_setup_entry(hass, entry)
    runtime = entry.runtime_data
    assert runtime.get_effective_kd(100) == 95
    assert runtime.snapshot.safety.active_snapshot is not None
    assert (await submit(5))["reason"] == "duplicate_or_older"
    assert (await submit(6, baseline_pid={"kp": 42, "ki": 0.05, "kd": 95}))["reason"] == "evaluation_in_progress"
    for _ in range(5):
        runtime.record_cycle_performance(1, 1)
    assert runtime.get_effective_kd(100) == 100
    assert entry.options["last_ai_applied"]["evaluation"] == "rolled_back"
    assert await async_unload_entry(hass, entry)


@pytest.mark.asyncio
async def test_ai_support_preserves_registry_choices_and_shows_prompt(hass):
    from custom_components.smart_pid_airconditioner.config_flow import (
        SmartPIDThermostatOptionsFlow,
    )

    entry = ConfigEntry(
        entry_id="ai_support_flow", title="AI support heater",
        data={"thermostat_type": "heater", "control_mode": "switch_pwm",
              "target_device": "switch.ai_support_heater", "indoor_sensor": "sensor.temp"},
    )
    registry = er.async_get(hass)
    thermostat = "climate.renamed_heater"
    switch = "switch.ai_support_recommendations"
    pid_switch = "switch.ai_support_pid"
    for entity_id, key in (
        (thermostat, "thermostat"),
        (switch, "ai_recommendations_enabled"),
        (pid_switch, "ai_pid_enabled"),
    ):
        registry.async_register(
            entity_id, entry.entry_id, platform=entity_id.split(".")[0],
            unique_id=f"{entry.entry_id}_{key}",
        )
    registry.async_update_entity(pid_switch, disabled_by=er.RegistryEntryDisabler.USER)

    assert await async_setup_entry(hass, entry)
    assert registry.async_get(switch).disabled_by == er.RegistryEntryDisabler.INTEGRATION
    assert await async_unload_entry(hass, entry)

    flow = SmartPIDThermostatOptionsFlow()
    flow.hass = hass
    flow._config_entry_internal = entry
    form = await flow._async_finish_options({"ai_support_enabled": True})
    assert form["step_id"] == "ai_prompt"
    prompt = next(iter(form["data_schema"].schema)).default()
    assert thermostat in prompt
    saved = await flow.async_step_ai_prompt({"prompt": "edits are not stored"})
    assert saved["data"] == {"ai_support_enabled": True}

    hass.config_entries.async_update_entry(entry, options=saved["data"])
    assert await async_setup_entry(hass, entry)
    assert registry.async_get(switch).disabled_by is None
    assert registry.async_get(pid_switch).disabled_by == er.RegistryEntryDisabler.USER
    assert await async_unload_entry(hass, entry)
