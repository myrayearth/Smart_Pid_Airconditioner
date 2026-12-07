"""Tests for configurable sensor stale timeout (disabled by default)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

import pytest

from custom_components.smart_pid_airconditioner import (
    async_setup_entry,
    async_unload_entry,
)
from custom_components.smart_pid_airconditioner.actuator import SwitchCommandGuard
from custom_components.smart_pid_airconditioner.climate import (
    SmartPIDThermostatEntity,
    async_setup_entry as async_setup_climate,
)
from custom_components.smart_pid_airconditioner.config_flow import _merge_options
from custom_components.smart_pid_airconditioner.config_utils import (
    parse_sensor_stale_timeout_min,
    resolve_sensor_stale_timeout_sec,
)
from custom_components.smart_pid_airconditioner.const import (
    CONF_CONTROL_MODE,
    CONF_INDOOR_SENSOR,
    CONF_INITIAL_TARGET_TEMP,
    CONF_OUTDOOR_SENSOR,
    CONF_OUTPUT_SAFETY,
    CONF_PWM_DURATION,
    CONF_SAMPLE_PERIOD,
    CONF_SENSOR_STALE_TIMEOUT_MIN,
    CONF_TARGET_DEVICE,
    CONF_THERMOSTAT_TYPE,
    CONTROL_MODE_SWITCH_PWM,
    DEFAULT_SENSOR_STALE_TIMEOUT_MIN,
    DEFAULT_SENSOR_STALE_TIMEOUT_SEC,
    THERMOSTAT_TYPE_DEHUMIDIFIER,
    THERMOSTAT_TYPE_HEATER,
)
from custom_components.smart_pid_airconditioner.flow_schemas import (
    build_adaptive_learning_section,
)
from custom_components.smart_pid_airconditioner.humidifier import (
    SmartPIDHumidifierEntity,
    async_setup_entry as async_setup_humidifier,
)
from custom_components.smart_pid_airconditioner.runtime import SmartPIDRuntime
from homeassistant.components.climate import HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform, STATE_OFF, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.helpers import entity_registry as er
import homeassistant.util.dt as dt_util


def _patch_fast_guard(monkeypatch) -> None:
    """Use short deterministic timeouts in SwitchCommandGuard for tests."""
    orig_init = SwitchCommandGuard.__init__

    def _fast_init(
        self,
        hass,
        *,
        confirm_timeout: float = 0.015,
        off_retry_delays: tuple[float, ...] = (0.005, 0.005),
    ) -> None:
        orig_init(
            self,
            hass,
            confirm_timeout=confirm_timeout,
            off_retry_delays=off_retry_delays,
        )

    monkeypatch.setattr(SwitchCommandGuard, "__init__", _fast_init)


def _register_switch_handlers(hass) -> None:
    """Register minimal switch/homeassistant turn_on & turn_off handlers."""

    async def _on(call) -> None:
        hass.states.async_set(call.data["entity_id"], "on")

    async def _off(call) -> None:
        hass.states.async_set(call.data["entity_id"], "off")

    for dom in ("switch", "homeassistant"):
        hass.services.handlers[(dom, "turn_on")] = _on
        hass.services.handlers[(dom, "turn_off")] = _off


async def _mount_climate(
    hass, entry_id: str, data: dict[str, Any]
) -> tuple[ConfigEntry, SmartPIDThermostatEntity]:
    """Set up config entry and attach climate entity."""
    entry = ConfigEntry(entry_id=entry_id, title=entry_id, data=data, version=3)
    if isinstance(hass.config_entries.entries, dict):
        hass.config_entries.entries[entry_id] = entry
    assert await async_setup_entry(hass, entry) is True
    ents: list[SmartPIDThermostatEntity] = []
    await async_setup_climate(hass, entry, lambda items, _=False: ents.extend(items))
    assert len(ents) == 1
    ent = ents[0]
    ent.hass = hass
    ent.entity_id = f"climate.{entry_id}"
    er.async_get(hass).async_register(
        ent.entity_id,
        entry_id,
        platform=Platform.CLIMATE,
        unique_id=f"{entry_id}_climate",
    )
    await ent.async_added_to_hass()
    return entry, ent


async def _mount_humidifier(
    hass, entry_id: str, data: dict[str, Any]
) -> tuple[ConfigEntry, SmartPIDHumidifierEntity]:
    """Set up config entry and attach humidifier entity."""
    entry = ConfigEntry(entry_id=entry_id, title=entry_id, data=data, version=3)
    if isinstance(hass.config_entries.entries, dict):
        hass.config_entries.entries[entry_id] = entry
    assert await async_setup_entry(hass, entry) is True
    ents: list[SmartPIDHumidifierEntity] = []
    await async_setup_humidifier(hass, entry, lambda items, _=False: ents.extend(items))
    assert len(ents) == 1
    ent = ents[0]
    ent.hass = hass
    ent.entity_id = f"humidifier.{entry_id}"
    er.async_get(hass).async_register(
        ent.entity_id,
        entry_id,
        platform=Platform.HUMIDIFIER,
        unique_id=f"{entry_id}_humidifier",
    )
    await ent.async_added_to_hass()
    return entry, ent


def test_parse_and_resolve_sensor_stale_timeout_helpers() -> None:
    """Verify helper defaults, invalid fallbacks, disabled=0, and 3x sample_period clamp."""
    assert DEFAULT_SENSOR_STALE_TIMEOUT_MIN == 0
    assert DEFAULT_SENSOR_STALE_TIMEOUT_SEC == 0

    assert parse_sensor_stale_timeout_min(None) == 0
    assert parse_sensor_stale_timeout_min(True) == 0
    assert parse_sensor_stale_timeout_min(False) == 0
    assert parse_sensor_stale_timeout_min("") == 0
    assert parse_sensor_stale_timeout_min("invalid") == 0
    assert parse_sensor_stale_timeout_min(-10) == 0
    assert parse_sensor_stale_timeout_min(float("nan")) == 0
    assert parse_sensor_stale_timeout_min(float("inf")) == 0
    assert parse_sensor_stale_timeout_min("30") == 30
    assert parse_sensor_stale_timeout_min(15.7) == 15

    assert resolve_sensor_stale_timeout_sec(0, 90) == 0.0
    assert resolve_sensor_stale_timeout_sec(-5, 90) == 0.0
    assert resolve_sensor_stale_timeout_sec(1, 60) == 180.0
    assert resolve_sensor_stale_timeout_sec(30, 90) == 1800.0


@pytest.mark.asyncio
async def test_default_disabled_timeout_allows_unchanged_sensors_for_hours(
    hass, virtual_clock, monkeypatch
) -> None:
    """With timeout omitted/0, ESPHome/Zigbee unchanged readings remain healthy for 3+ hours."""
    _patch_fast_guard(monkeypatch)
    _register_switch_handlers(hass)
    dt_util.set_utcnow(datetime(2026, 12, 7, 1, 0, 0, tzinfo=timezone.utc))

    hass.states.async_set("sensor.esphome_temp", "23.3")
    hass.states.async_set("sensor.esphome_out_temp", "8.4")
    hass.states.async_set("switch.esphome_heater", STATE_OFF)
    hass.states.async_set("sensor.esphome_hum", "55.0")
    hass.states.async_set("sensor.esphome_out_hum", "65.0")
    hass.states.async_set("switch.esphome_dehum", STATE_OFF)

    entry_c, ent_c = await _mount_climate(
        hass,
        "stale_off_clim",
        {
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_HEATER,
            CONF_CONTROL_MODE: CONTROL_MODE_SWITCH_PWM,
            CONF_INDOOR_SENSOR: "sensor.esphome_temp",
            CONF_OUTDOOR_SENSOR: "sensor.esphome_out_temp",
            CONF_TARGET_DEVICE: "switch.esphome_heater",
            CONF_INITIAL_TARGET_TEMP: 23.0,
            CONF_OUTPUT_SAFETY: 0.0,
            CONF_SAMPLE_PERIOD: 90,
            CONF_PWM_DURATION: 1200,
        },
    )
    entry_h, ent_h = await _mount_humidifier(
        hass,
        "stale_off_hum",
        {
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_DEHUMIDIFIER,
            CONF_CONTROL_MODE: CONTROL_MODE_SWITCH_PWM,
            CONF_INDOOR_SENSOR: "sensor.esphome_hum",
            CONF_OUTDOOR_SENSOR: "sensor.esphome_out_hum",
            CONF_TARGET_DEVICE: "switch.esphome_dehum",
            CONF_INITIAL_TARGET_TEMP: 50.0,
            CONF_OUTPUT_SAFETY: 0.0,
            CONF_SAMPLE_PERIOD: 90,
            CONF_PWM_DURATION: 1200,
        },
    )

    try:
        await ent_c.async_set_hvac_mode(HVACMode.HEAT)
        await ent_h.async_turn_on()
        assert ent_c._sensor_stale_timeout_sec == 0.0
        assert ent_h._sensor_stale_timeout_sec == 0.0

        # Advance 3 hours with zero sensor state_reported or state_changed events
        await virtual_clock.advance(10800.0)

        assert ent_c._fail_safe_active is False
        assert ent_c._sensor_fault_active is False
        assert ent_c._sensor_stale_count == 0
        assert ent_c.native_current_temperature == pytest.approx(23.3)
        assert ent_c._outdoor_temp == pytest.approx(8.4)

        assert ent_h._fail_safe_active is False
        assert ent_h._sensor_fault_active is False
        assert ent_h._sensor_stale_count == 0
        assert ent_h.current_humidity == pytest.approx(55.0)
        assert ent_h._outdoor_humidity == pytest.approx(65.0)
    finally:
        await ent_c.async_will_remove_from_hass()
        await ent_h.async_will_remove_from_hass()
        await async_unload_entry(hass, entry_c)
        await async_unload_entry(hass, entry_h)


@pytest.mark.asyncio
async def test_disabled_timeout_still_failsafe_on_unavailable_unknown_nan_and_recovers_on_constant_value(
    hass, virtual_clock, monkeypatch
) -> None:
    """When timeout is 0, missing/NaN sensors still fail-safe and constant values recover after 30s."""
    _patch_fast_guard(monkeypatch)
    _register_switch_handlers(hass)
    dt_util.set_utcnow(datetime(2026, 12, 7, 2, 0, 0, tzinfo=timezone.utc))

    hass.states.async_set("sensor.rec_temp", "22.5")
    hass.states.async_set("switch.rec_heat", STATE_OFF)
    hass.states.async_set("sensor.rec_hum", "55.0")
    hass.states.async_set("switch.rec_dehum", STATE_OFF)

    entry_c, ent_c = await _mount_climate(
        hass,
        "rec_clim",
        {
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_HEATER,
            CONF_CONTROL_MODE: CONTROL_MODE_SWITCH_PWM,
            CONF_INDOOR_SENSOR: "sensor.rec_temp",
            CONF_TARGET_DEVICE: "switch.rec_heat",
            CONF_INITIAL_TARGET_TEMP: 23.0,
            CONF_OUTPUT_SAFETY: 0.0,
            CONF_SAMPLE_PERIOD: 60,
            CONF_PWM_DURATION: 900,
            CONF_SENSOR_STALE_TIMEOUT_MIN: 0,
        },
    )
    entry_h, ent_h = await _mount_humidifier(
        hass,
        "rec_hum",
        {
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_DEHUMIDIFIER,
            CONF_CONTROL_MODE: CONTROL_MODE_SWITCH_PWM,
            CONF_INDOOR_SENSOR: "sensor.rec_hum",
            CONF_TARGET_DEVICE: "switch.rec_dehum",
            CONF_INITIAL_TARGET_TEMP: 50.0,
            CONF_OUTPUT_SAFETY: 0.0,
            CONF_SAMPLE_PERIOD: 60,
            CONF_PWM_DURATION: 900,
            CONF_SENSOR_STALE_TIMEOUT_MIN: 0,
        },
    )

    try:
        await ent_c.async_set_hvac_mode(HVACMode.HEAT)
        await ent_h.async_turn_on()

        # Unavailable / unknown / NaN immediately clear values and hit fail-safe after 3 ticks (or invalid value)
        for bad_state in (STATE_UNAVAILABLE, STATE_UNKNOWN, "nan"):
            hass.states.async_set("sensor.rec_temp", bad_state)
            hass.states.async_set("sensor.rec_hum", bad_state)
            await ent_c._async_calculate_and_control(force=True)
            await ent_h._async_calculate_and_control(force=True)
            assert ent_c._fail_safe_active is True
            assert ent_c._sensor_fault_active is True
            assert ent_c.native_current_temperature is None
            assert ent_h._fail_safe_active is True
            assert ent_h._sensor_fault_active is True
            assert ent_h.current_humidity is None

        # Return to a single constant value without subsequent updates:
        # < 30s must still hold recovery (anti-flap)
        hass.states.async_set("sensor.rec_temp", "22.5")
        hass.states.async_set("sensor.rec_hum", "55.0")
        await virtual_clock.flush()
        await virtual_clock.advance(15.0)
        assert ent_c._sensor_fault_active is True
        assert ent_c._fail_safe_active is True
        assert ent_h._sensor_fault_active is True
        assert ent_h._fail_safe_active is True

        # Flap back to unavailable -> resets recovery timer
        hass.states.async_set("sensor.rec_temp", STATE_UNAVAILABLE)
        hass.states.async_set("sensor.rec_hum", STATE_UNAVAILABLE)
        await virtual_clock.flush()
        assert ent_c._sensor_recovery_first_at is None
        assert ent_h._sensor_recovery_first_at is None

        # Reconnect with constant value and stay continuously valid >= 30s -> recovers cleanly
        hass.states.async_set("sensor.rec_temp", "22.5")
        hass.states.async_set("sensor.rec_hum", "55.0")
        await virtual_clock.flush()
        await virtual_clock.advance(20.0)
        await ent_c._async_calculate_and_control(force=True)
        await ent_h._async_calculate_and_control(force=True)
        assert ent_c._sensor_fault_active is True
        assert ent_c._fail_safe_active is True
        assert ent_h._sensor_fault_active is True
        assert ent_h._fail_safe_active is True

        await virtual_clock.advance(60.0)
        assert ent_c._sensor_fault_active is False
        assert ent_c._fail_safe_active is False
        assert ent_c.native_current_temperature == pytest.approx(22.5)
        assert ent_h._sensor_fault_active is False
        assert ent_h._fail_safe_active is False
        assert ent_h.current_humidity == pytest.approx(55.0)
    finally:
        await ent_c.async_will_remove_from_hass()
        await ent_h.async_will_remove_from_hass()
        await async_unload_entry(hass, entry_c)
        await async_unload_entry(hass, entry_h)


@pytest.mark.asyncio
async def test_positive_timeout_clamped_to_three_sample_periods(
    hass, virtual_clock, monkeypatch
) -> None:
    """Positive timeout clamps to >= 3 * sample_period and triggers fail-safe once expired."""
    _patch_fast_guard(monkeypatch)
    _register_switch_handlers(hass)
    dt_util.set_utcnow(datetime(2026, 12, 7, 3, 0, 0, tzinfo=timezone.utc))

    hass.states.async_set("sensor.pos_temp", "21.0")
    hass.states.async_set("switch.pos_heat", STATE_OFF)

    entry, ent = await _mount_climate(
        hass,
        "pos_stale_clim",
        {
            CONF_THERMOSTAT_TYPE: THERMOSTAT_TYPE_HEATER,
            CONF_CONTROL_MODE: CONTROL_MODE_SWITCH_PWM,
            CONF_INDOOR_SENSOR: "sensor.pos_temp",
            CONF_TARGET_DEVICE: "switch.pos_heat",
            CONF_INITIAL_TARGET_TEMP: 22.0,
            CONF_OUTPUT_SAFETY: 0.0,
            CONF_SAMPLE_PERIOD: 60,
            CONF_PWM_DURATION: 900,
            CONF_SENSOR_STALE_TIMEOUT_MIN: 1,
        },
    )

    try:
        await ent.async_set_hvac_mode(HVACMode.HEAT)
        assert ent._sensor_stale_timeout_sec == 180.0

        await virtual_clock.advance(120.0)
        assert ent._fail_safe_active is False
        assert ent._sensor_fault_active is False

        await virtual_clock.advance(130.0)
        assert ent._sensor_fault_active is True
        assert ent._fail_safe_active is True
        assert ent.native_current_temperature is None
    finally:
        await ent.async_will_remove_from_hass()
        await async_unload_entry(hass, entry)


def test_schema_options_merge_runtime_diagnostics_and_translations(hass) -> None:
    """Verify schema field, _merge_options persistence, runtime diagnostics, and translation parity."""
    # 1) Schema field exists with default 0
    sec_map = build_adaptive_learning_section(False, lambda k, d=None: d)
    sec_obj = sec_map["adaptive_learning"]
    inner = getattr(sec_obj, "schema", sec_obj)
    if not isinstance(inner, dict):
        inner = getattr(inner, "schema", inner)
    keys_by_name = {getattr(k, "schema", k): k for k in inner}
    assert CONF_SENSOR_STALE_TIMEOUT_MIN in keys_by_name
    assert keys_by_name[CONF_SENSOR_STALE_TIMEOUT_MIN].default() == 0

    # 2) _merge_options updates both top-level and adaptive_learning nested section
    merged = _merge_options(
        {"adaptive_learning": {CONF_SENSOR_STALE_TIMEOUT_MIN: 0}},
        {CONF_SENSOR_STALE_TIMEOUT_MIN: 45},
        {},
    )
    assert merged[CONF_SENSOR_STALE_TIMEOUT_MIN] == 45
    assert merged["adaptive_learning"][CONF_SENSOR_STALE_TIMEOUT_MIN] == 45

    # 3) Runtime diagnostics surface sensor_stale_timeout_min
    entry_default = ConfigEntry(
        entry_id="rt_stale_default",
        title="rt_stale_default",
        data={CONF_INDOOR_SENSOR: "sensor.t"},
        version=3,
    )
    rt_default = SmartPIDRuntime(hass, entry_default)
    assert rt_default.get_diagnostics_data()["runtime_config"]["sensor_stale_timeout_min"] == 0

    entry_custom = ConfigEntry(
        entry_id="rt_stale_custom",
        title="rt_stale_custom",
        data={CONF_INDOOR_SENSOR: "sensor.t"},
        options={CONF_SENSOR_STALE_TIMEOUT_MIN: 45},
        version=3,
    )
    rt_custom = SmartPIDRuntime(hass, entry_custom)
    assert rt_custom.get_diagnostics_data()["runtime_config"]["sensor_stale_timeout_min"] == 45

    # 4) Translation parity across strings.json, ko.json, en.json (config & options)
    base = (
        Path(__file__).resolve().parent.parent
        / "custom_components"
        / "smart_pid_airconditioner"
    )
    for rel in ("strings.json", "translations/ko.json", "translations/en.json"):
        doc = json.loads((base / rel).read_text(encoding="utf-8"))
        cfg_al = doc["config"]["step"]["device_sensor"]["sections"]["adaptive_learning"]
        opt_al = doc["options"]["step"]["init"]["sections"]["adaptive_learning"]
        for sec in (cfg_al, opt_al):
            assert isinstance(sec["data"].get(CONF_SENSOR_STALE_TIMEOUT_MIN), str)
            assert sec["data"][CONF_SENSOR_STALE_TIMEOUT_MIN].strip()
            assert isinstance(sec["data_description"].get(CONF_SENSOR_STALE_TIMEOUT_MIN), str)
            assert sec["data_description"][CONF_SENSOR_STALE_TIMEOUT_MIN].strip()
