"""Diagnostic sensor platform for Smart PID Air Conditioner."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, PERCENTAGE, UnitOfTemperature
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util.dt import parse_datetime

from .ai_analysis import (
    AI_ANALYSIS_STATUS_OPTIONS,
    build_runtime_baseline,
    compact_sensor_attributes,
)
from .config_utils import SmartPIDRuntimeEntityMixin, build_device_info
from .const import (
    CONF_AI_SUPPORT,
    CONF_TARGET_DEVICE,
    MIN_VENT_RECOVERY_EPISODES,
    is_heating_type,
)
from .learner import CyclePhase
from .runtime import SmartPIDRuntime
from .ventilation import VentState


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up diagnostic sensors for Smart PID Air Conditioner."""
    runtime: SmartPIDRuntime = entry.runtime_data
    sensors = [
        SmartPIDConfidenceSensor(entry, runtime),
        SmartPIDCyclePhaseSensor(entry, runtime),
        SmartPIDPredictedCoastSensor(entry, runtime),
        SmartPIDRecommendedTuningSensor(entry, runtime),
        SmartPIDVentilationStateSensor(entry, runtime),
    ]
    if is_heating_type(runtime.thermostat_type):
        sensors.extend((
            SmartPIDVentilationEpisodesSensor(entry, runtime),
            SmartPIDVentilationConfidenceSensor(entry, runtime),
        ))
    if not runtime.is_humidity and entry.options.get(CONF_AI_SUPPORT, False):
        sensors.append(SmartPIDAIAnalysisSensor(entry, runtime))
    if (
        entry.options.get(CONF_AI_SUPPORT, False)
        and entry.options.get(CONF_TARGET_DEVICE, entry.data.get(CONF_TARGET_DEVICE))
        == "switch.heat_control"
    ):
        sensors.append(SmartPIDDailyReportSensor(entry))
    async_add_entities(sensors, True)


class SmartPIDDailyReportSensor(SensorEntity):
    """Show the latest retained living-room analysis on the thermostat device."""

    _attr_has_entity_name = True
    _attr_translation_key = "daily_analysis_report"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_should_poll = False
    _source_entity_id = "sensor.smart_pid_living_room_daily_report"

    def __init__(self, entry: ConfigEntry) -> None:
        self._attr_unique_id = f"{entry.entry_id}_daily_analysis_report"
        self._attr_device_info = build_device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, self._source_entity_id, self._async_report_changed
            )
        )

    @callback
    def _async_report_changed(self, event: Event) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> datetime | None:
        source = self.hass.states.get(self._source_entity_id)
        return parse_datetime(source.state) if source else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        source = self.hass.states.get(self._source_entity_id)
        if source is None:
            return {}
        return {
            key: source.attributes[key]
            for key in (
                "status", "recommended_mode", "kp", "ki", "kd",
                "notes", "observed_from", "observed_to",
            )
            if key in source.attributes
        }


class _BaseSmartPIDDiagnosticSensor(SmartPIDRuntimeEntityMixin, SensorEntity):
    """Base diagnostic sensor subscribed to SmartPIDRuntime."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime, key: str) -> None:
        self._init_runtime_entity(entry, runtime, key)


class SmartPIDAIAnalysisSensor(_BaseSmartPIDDiagnosticSensor):
    """Expose deterministic AI pre-analysis status and bounded metrics."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(AI_ANALYSIS_STATUS_OPTIONS)

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "ai_analysis_summary")

    @property
    def native_value(self) -> str:
        payload = self._runtime.last_ai_analysis
        if isinstance(payload, dict):
            status = str(payload.get("pre_status") or "idle")
            if status in AI_ANALYSIS_STATUS_OPTIONS:
                return status
        return "idle"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        payload = self._runtime.last_ai_analysis
        if isinstance(payload, dict):
            return compact_sensor_attributes(payload)
        return compact_sensor_attributes(None, baseline=build_runtime_baseline(self._runtime))


class SmartPIDConfidenceSensor(_BaseSmartPIDDiagnosticSensor):
    """Learning confidence (%) and stage diagnostic sensor."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "learning_confidence")

    @property
    def native_value(self) -> float:
        _, pct = self._runtime.get_confidence()
        return pct

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        stage, _ = self._runtime.get_confidence()
        safety = self._runtime.snapshot.safety
        return {
            "stage": stage.value,
            "rls_samples": self._runtime._active_rls().sample_count,
            "rejected_outliers": self._runtime._active_rls().rejected_outliers,
            "tuning_mode": self._runtime.tuning_mode,
            "mean_absolute_error": safety.mean_absolute_error,
            "comparison_count": safety.accuracy_count,
            "last_predicted_coast": safety.last_predicted_coast,
            "last_observed_coast": safety.last_observed_coast,
            "last_coast_error": safety.last_coast_error,
            "last_signed_coast_error": safety.last_signed_coast_error,
        }


class SmartPIDCyclePhaseSensor(_BaseSmartPIDDiagnosticSensor):
    """Cycle phase diagnostic sensor (idle/active/post_stop_coast/passive_drift)."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [phase.value for phase in CyclePhase]

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "cycle_phase")

    @property
    def native_value(self) -> str:
        return self._runtime.snapshot.coasting.phase.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self._runtime.snapshot.coasting
        tau_em, coast_win, _ = self._runtime._resolve_coasting_settings()
        return {
            "accepted_count": c.accepted_count,
            "rejected_counts": dict(c.rejected_counts),
            "last_quality_reason": c.last_quality_reason,
            "inertia_profile": c.inertia_profile,
            "tau_em_min": tau_em,
            "max_coast_window_min": coast_win,
            "response_delay_min": (
                round(c.response_delay_min, 2) if c.response_delay_min is not None else None
            ),
            "response_delay_samples": c.response_delay_samples,
        }


class SmartPIDPredictedCoastSensor(_BaseSmartPIDDiagnosticSensor):
    """Predicted coasting excursion diagnostic sensor."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "predicted_coast")
        if runtime.is_humidity:
            self._attr_native_unit_of_measurement = "g/m³" if runtime.aux_temp_sensor else PERCENTAGE
        else:
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    @property
    def native_value(self) -> float:
        return round(self._runtime.get_predicted_coast(), 3)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        corr, status = self._runtime.get_outdoor_coast_status()
        coasting = self._runtime.snapshot.coasting
        return {
            "outdoor_coast_correction": corr,
            "outdoor_band_status": status,
            "coast_confidence": coasting.get_coast_confidence(),
            "coast_memory_source": coasting.last_memory_source,
            "coast_current_weight": round(coasting.last_memory_current_weight, 4),
            "coast_bias": round(coasting.coast_bias, 4),
            "shortfall_margin_scale": round(coasting.shortfall_margin_scale, 4),
            "consecutive_shortfalls": coasting.consecutive_shortfalls,
        }


class SmartPIDRecommendedTuningSensor(_BaseSmartPIDDiagnosticSensor):
    """Recommended Kp (state) and Ki/Ke/learned model attributes."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "recommended_tuning")

    @property
    def native_value(self) -> float:
        return round(self._runtime.recommended.kp, 3)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        rec = self._runtime.recommended
        baseline = self._runtime.baseline
        kp, ki, ke = self._runtime.get_display_pid_params()
        return {
            "recommended_kp": rec.kp,
            "recommended_ki": rec.ki,
            "recommended_ke": rec.ke,
            "recommended_kd": rec.kd,
            "applied_kp": kp,
            "applied_ki": ki,
            "applied_ke": ke,
            "applied_kd": self._runtime.get_effective_kd(baseline.kd or 0.0),
            "kd_recommendation_status": "validated_on_model" if rec.kd is not None else "manual_fallback",
            "learned_rate": rec.learned_rate,
            "learned_loss": rec.learned_loss,
            "learned_dead_time_min": rec.dead_time_min,
            "fallback_reason": self._runtime.fallback_reason,
        }


class SmartPIDVentilationStateSensor(_BaseSmartPIDDiagnosticSensor):
    """Ventilation state diagnostic sensor."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [state.value for state in VentState]

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "ventilation_state")

    @property
    def native_value(self) -> str:
        return self._runtime._obs_vent_status.state.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self._runtime._obs_vent_status
        vl = self._runtime.snapshot.vent_learner
        plan = self._runtime.get_vent_recovery_plan()
        summary = plan if plan is not None else vl.last_episode_summary
        return {
            "cooldown_remaining_seconds": st.cooldown_remaining_sec,
            "should_pause_control": st.should_pause_control,
            "should_block_learning": st.should_block_learning,
            "degraded": st.degraded,
            "vent_learn_phase": vl.phase.value,
            "vent_learned_episodes": vl.total_learned_episodes,
            "vent_rebound_ratio": (
                round(vl.rebound_ratio, 4) if vl.rebound_ratio is not None else None
            ),
            "vent_heat_min_per_c": (
                round(vl.vent_heat_min_per_c, 2)
                if vl.vent_heat_min_per_c is not None
                else None
            ),
            "last_vent_drop_c": summary.get("t_drop") if isinstance(summary, dict) else None,
            "last_vent_delta_io_c": summary.get("delta_io") if isinstance(summary, dict) else None,
            "last_expected_rebound_temp": (
                summary.get("expected_rebound_temp") if isinstance(summary, dict) else None
            ),
            "recommended_vent_heat_min": (
                summary.get("recommended_heat_min") if isinstance(summary, dict) else None
            ),
            "remaining_vent_heat_min": (
                plan.get("remaining_heat_min") if isinstance(plan, dict) else None
            ),
        }


class SmartPIDVentilationEpisodesSensor(_BaseSmartPIDDiagnosticSensor):
    """Number of accepted ventilation learning episodes."""

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "ventilation_learning_episodes")

    @property
    def native_value(self) -> int:
        return self._runtime.snapshot.vent_learner.total_learned_episodes


class SmartPIDVentilationConfidenceSensor(_BaseSmartPIDDiagnosticSensor):
    """Progress toward the minimum ventilation sample count for recovery control."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry: ConfigEntry, runtime: SmartPIDRuntime) -> None:
        super().__init__(entry, runtime, "ventilation_learning_confidence")

    @property
    def native_value(self) -> float:
        episodes = self._runtime.snapshot.vent_learner.total_learned_episodes
        return round(min(1.0, episodes / MIN_VENT_RECOVERY_EPISODES) * 100, 1)
