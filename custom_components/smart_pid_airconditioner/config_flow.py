"""Config flow and Options flow for Smart PID Air Conditioner integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
)

from .config_utils import get_entry_setting
from .const import (
    CONF_AI_SUPPORT,
    CONF_AUX_TEMP_SENSOR,
    CONF_AVAILABLE_FAN_MODES,
    CONF_AVAILABLE_HVAC_MODES,
    CONF_CONTROL_MODE,
    CONF_COUPLED_AC,
    CONF_COUPLED_DEHUMIDIFIER,
    CONF_THERMOSTAT_TYPE,
    CONF_VENT_SENSORS,
    CONF_VENT_SWITCH,
    CONTROL_MODES,
    CONTROL_MODE_SWITCH_PWM,
    DEFAULT_AVAILABLE_FAN_MODES,
    DEFAULT_AVAILABLE_HVAC_MODES,
    DEFAULT_CONTROL_MODE,
    DEFAULT_THERMOSTAT_TYPE,
    DOMAIN,
    THERMOSTAT_TYPES,
    is_humidity_type,
)
from .flow_schemas import (
    ACTION_OPTIONS,
    FALLBACK_FAN_MODES,
    FAN_MODE_LABELS,
    MODE_LABELS,
    KiGridSelector,
    build_adaptive_learning_section as _build_adaptive_learning_section,
    build_climate_sections_schema,
    build_device_sensor_schema,
    build_entry_title,
    build_pwm_sections_schema,
    build_sec0_dict as _build_sec0_dict,
    build_sections_schema as _build_sections_schema,
    build_ventilation_section as _build_ventilation_section,
    default_sec0_delta as _default_sec0_delta,
    find_duplicate_target_device as _find_duplicate_target_device,
    flatten_sections_input as _flatten_sections_input,
    format_fan_options,
    format_mode_options,
    get_fan_modes,
    get_humidifier_modes,
    get_hvac_modes,
    process_pwm_sections_input,
    validate_and_prepare_climate_sections,
    validate_device_sensor_input,
)

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "ACTION_OPTIONS",
    "FALLBACK_FAN_MODES",
    "FAN_MODE_LABELS",
    "MODE_LABELS",
    "KiGridSelector",
    "SmartPIDThermostatConfigFlow",
    "SmartPIDThermostatOptionsFlow",
    "format_fan_options",
    "format_mode_options",
    "get_fan_modes",
    "get_humidifier_modes",
    "get_hvac_modes",
    "_build_adaptive_learning_section",
    "_build_sec0_dict",
    "_build_sections_schema",
    "_build_ventilation_section",
    "_default_sec0_delta",
    "_find_duplicate_target_device",
    "_flatten_sections_input",
]


def _merge_options(
    existing_options: Mapping[str, Any],
    step1_payload: Mapping[str, Any],
    step2_payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Merge OptionsFlow step payloads while keeping nested sections synchronized."""
    new_options: dict[str, Any] = {
        **existing_options,
        **step1_payload,
        **step2_payload,
    }
    for sec_name in ("ventilation", "adaptive_learning", "ki_group"):
        existing_sec = new_options.get(sec_name)
        if isinstance(existing_sec, Mapping):
            updated_sec = dict(existing_sec)
            for key in list(updated_sec):
                if key in step1_payload:
                    updated_sec[key] = step1_payload[key]
            opt_keys = (
                (CONF_VENT_SWITCH, CONF_VENT_SENSORS)
                if sec_name == "ventilation"
                else (
                    (CONF_AUX_TEMP_SENSOR, CONF_COUPLED_AC, CONF_COUPLED_DEHUMIDIFIER)
                    if sec_name == "adaptive_learning"
                    else ()
                )
            )
            for opt_key in opt_keys:
                if opt_key in step1_payload:
                    updated_sec[opt_key] = step1_payload[opt_key]
            new_options[sec_name] = updated_sec
    if new_options.get(CONF_CONTROL_MODE) == CONTROL_MODE_SWITCH_PWM:
        new_options.pop(CONF_AVAILABLE_HVAC_MODES, None)
        new_options.pop(CONF_AVAILABLE_FAN_MODES, None)
    return new_options


class SmartPIDThermostatConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Smart PID Thermostat."""

    VERSION = 3

    def __init__(self) -> None:
        """Initialize config flow."""
        self._data: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle step 1: Select control mode and thermostat type."""
        errors: dict[str, str] = {}

        if user_input is not None:
            self._data = dict(user_input)
            try:
                return await self.async_step_device_sensor()
            except Exception as ex:
                _LOGGER.exception("Error progressing to step_device_sensor: %s", ex)
                errors["base"] = f"Error: {ex}"

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_CONTROL_MODE, default=DEFAULT_CONTROL_MODE
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=CONTROL_MODES,
                        translation_key="control_mode",
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_THERMOSTAT_TYPE, default=DEFAULT_THERMOSTAT_TYPE
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=THERMOSTAT_TYPES,
                        translation_key="thermostat_type",
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_device_sensor(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle step 2: Target device, sensors, and basic PID parameters."""
        errors: dict[str, str] = {}
        control_mode = self._data.get(CONF_CONTROL_MODE, DEFAULT_CONTROL_MODE)
        thermostat_type = self._data.get(CONF_THERMOSTAT_TYPE, DEFAULT_THERMOSTAT_TYPE)

        if user_input is not None:
            errors, payload = validate_device_sensor_input(
                self.hass, user_input, control_mode, thermostat_type
            )
            if not errors:
                self._data.update(payload)
                if control_mode == CONTROL_MODE_SWITCH_PWM:
                    return await self.async_step_sections_pwm()
                return await self.async_step_sections_climate()

        schema = build_device_sensor_schema(
            control_mode=control_mode,
            thermostat_type=thermostat_type,
            get_val=lambda k, d=None: self._data.get(k, d),
            is_options=False,
        )
        if errors and user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)

        return self.async_show_form(
            step_id="device_sensor", data_schema=schema, errors=errors
        )

    async def async_step_sections(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Alias for async_step_sections_climate."""
        return await self.async_step_sections_climate(user_input)

    async def async_step_sections_pwm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle step 2 for switch PWM mode."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, processed = process_pwm_sections_input(user_input)
            if not errors:
                full_data = {**self._data, **processed}
                return self.async_create_entry(
                    title=build_entry_title(full_data, is_pwm=True),
                    data=full_data,
                )

        schema = build_pwm_sections_schema(lambda k, d=None: d)
        if errors and user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(
            step_id="sections_pwm", data_schema=schema, errors=errors
        )

    async def async_step_sections_climate(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle step 2: Section mapping, HVAC mode, and fan mode settings."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, prepared = validate_and_prepare_climate_sections(
                user_input, lambda k, d=None: d
            )
            if not errors:
                full_data = {**self._data, **prepared}
                return self.async_create_entry(
                    title=build_entry_title(full_data, is_pwm=False),
                    data=full_data,
                )

        selected_hvac_modes = (
            self._data.get(CONF_AVAILABLE_HVAC_MODES) or DEFAULT_AVAILABLE_HVAC_MODES
        )
        selected_fan_modes = (
            self._data.get(CONF_AVAILABLE_FAN_MODES) or DEFAULT_AVAILABLE_FAN_MODES
        )
        thermostat_type = self._data.get(CONF_THERMOSTAT_TYPE, DEFAULT_THERMOSTAT_TYPE)

        schema = build_climate_sections_schema(
            thermostat_type=thermostat_type,
            selected_hvac_modes=list(selected_hvac_modes),
            selected_fan_modes=list(selected_fan_modes),
            get_val=lambda k, d=None: self._data.get(k, d),
        )
        if errors and user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(
            step_id="sections_climate", data_schema=schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> SmartPIDThermostatOptionsFlow:
        """Return the options flow."""
        return SmartPIDThermostatOptionsFlow()


class SmartPIDThermostatOptionsFlow(config_entries.OptionsFlowWithReload):
    """Handle options flow for Smart PID Thermostat."""

    def __init__(self) -> None:
        """Initialize options flow."""
        self._options_data: dict[str, Any] = {}
        self._pending_options: dict[str, Any] = {}

    def _get_val(self, key: str, default: Any = None) -> Any:
        """Get configuration value from options or data, searching top-level and nested sections."""
        return get_entry_setting(self.config_entry, key, default)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle options step 1: Base parameters."""
        errors: dict[str, str] = {}
        curr_control_mode = self._get_val(CONF_CONTROL_MODE, DEFAULT_CONTROL_MODE)
        curr_thermostat_type = self._get_val(CONF_THERMOSTAT_TYPE, DEFAULT_THERMOSTAT_TYPE)

        active_control_mode = (
            user_input.get(CONF_CONTROL_MODE, curr_control_mode)
            if user_input is not None
            else curr_control_mode
        )
        active_thermostat_type = (
            user_input.get(CONF_THERMOSTAT_TYPE, curr_thermostat_type)
            if user_input is not None
            else curr_thermostat_type
        )

        if user_input is not None:
            errors, payload = validate_device_sensor_input(
                self.hass,
                user_input,
                active_control_mode,
                active_thermostat_type,
                exclude_entry_id=self.config_entry.entry_id,
            )
            if not errors:
                self._options_data = payload
                self._options_data[CONF_AI_SUPPORT] = (
                    not is_humidity_type(active_thermostat_type)
                    and user_input.get(CONF_AI_SUPPORT, self._get_val(CONF_AI_SUPPORT, False))
                )
                if active_control_mode == CONTROL_MODE_SWITCH_PWM:
                    return await self.async_step_sections_pwm()
                return await self.async_step_sections_climate()

        schema = build_device_sensor_schema(
            control_mode=active_control_mode,
            thermostat_type=active_thermostat_type,
            get_val=self._get_val,
            is_options=True,
        )
        if not is_humidity_type(active_thermostat_type):
            schema = schema.extend({
                vol.Optional(
                    CONF_AI_SUPPORT, default=self._get_val(CONF_AI_SUPPORT, False)
                ): BooleanSelector(),
            })
        if errors and user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)

        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)

    async def async_step_sections(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Alias for async_step_sections_climate."""
        return await self.async_step_sections_climate(user_input)

    async def async_step_sections_pwm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle options step 2 for switch PWM mode."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, processed = process_pwm_sections_input(user_input)
            if not errors:
                new_options = _merge_options(
                    self.config_entry.options,
                    self._options_data,
                    processed,
                )
                return await self._async_finish_options(new_options)

        schema = build_pwm_sections_schema(self._get_val)
        if errors and user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(
            step_id="sections_pwm", data_schema=schema, errors=errors
        )

    async def async_step_sections_climate(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle options step 2: Section mapping, HVAC mode, and fan settings."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, prepared = validate_and_prepare_climate_sections(
                user_input, self._get_val
            )
            if not errors:
                new_options = _merge_options(
                    self.config_entry.options,
                    self._options_data,
                    prepared,
                )
                return await self._async_finish_options(new_options)

        selected_hvac_modes = (
            self._options_data.get(
                CONF_AVAILABLE_HVAC_MODES,
                self._get_val(CONF_AVAILABLE_HVAC_MODES, DEFAULT_AVAILABLE_HVAC_MODES),
            )
            or DEFAULT_AVAILABLE_HVAC_MODES
        )
        selected_fan_modes = (
            self._options_data.get(
                CONF_AVAILABLE_FAN_MODES,
                self._get_val(CONF_AVAILABLE_FAN_MODES, DEFAULT_AVAILABLE_FAN_MODES),
            )
            or DEFAULT_AVAILABLE_FAN_MODES
        )
        thermostat_type = self._options_data.get(
            CONF_THERMOSTAT_TYPE,
            self._get_val(CONF_THERMOSTAT_TYPE, DEFAULT_THERMOSTAT_TYPE),
        )

        schema = build_climate_sections_schema(
            thermostat_type=thermostat_type,
            selected_hvac_modes=list(selected_hvac_modes),
            selected_fan_modes=list(selected_fan_modes),
            get_val=self._get_val,
        )
        if errors and user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(
            step_id="sections_climate", data_schema=schema, errors=errors
        )

    async def _async_finish_options(
        self, options: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        if not options.get(CONF_AI_SUPPORT, False):
            return self.async_create_entry(title="", data=options)
        self._pending_options = options
        return await self.async_step_ai_prompt()

    async def async_step_ai_prompt(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Show a copyable prompt without saving edits to the prompt itself."""
        if user_input is not None:
            return self.async_create_entry(title="", data=self._pending_options)

        entity_id = er.async_get(self.hass).async_get_entity_id(
            "climate", DOMAIN, f"{self.config_entry.entry_id}_thermostat"
        )
        target = entity_id or "climate.<Smart PID entity ID>"
        prompt = (
            f"Home Assistant에서 {target}의 최근 7일을 분석하세요. "
            "통합 설정에서 제어 대상과 실내·외 센서, 환기 입력을 확인하세요. "
            "목표·실내·외기 온도, PID 출력, 실제 가동, 환기·보호 상태와 "
            "현재 PID 및 SIMC 성향을 조회하세요. 비슷한 외기·목표 온도 구간에서 "
            "목표 미달 시간, 최대 초과 온도, 가동 횟수와 총 가동 시간을 집계하세요. "
            "환기, 수동 조작, 결측 및 최소 가동·휴지 시간의 영향을 구분하세요. "
            "관측 기간, 표본 수, 근거와 특이사항을 한국어로 보고하세요. "
            "근거가 충분하면 PID 또는 SIMC 성향 중 하나만 제안하세요. "
            "PID는 현재값 ±10%, 최초 수동값 ±50% 안에서 제안하고 두 기준 중 "
            "하나라도 0이면 해당 계수를 유지하세요. Ke는 제외하세요. "
            "근거가 부족하거나 평가 중이면 변경 없음으로 보고하세요. "
            "추천이나 보고서를 작성하되 HA 설정과 기기 상태는 변경하지 마세요."
        )
        return self.async_show_form(
            step_id="ai_prompt",
            data_schema=vol.Schema({
                vol.Optional("prompt", default=prompt): TextSelector(
                    TextSelectorConfig(multiline=True)
                )
            }),
        )
