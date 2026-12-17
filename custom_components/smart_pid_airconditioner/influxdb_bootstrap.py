"""InfluxDB v1 historical self-learning bootstrap for Smart PID controllers."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import homeassistant.util.dt as dt_util

from .const import (
    DEFAULT_COAST_WINDOW_FAST_AIR_MIN,
    DEFAULT_INFLUXDB_DATABASE,
    DEFAULT_INFLUXDB_DAYS,
    DEFAULT_INFLUXDB_DEVICE_FIELD,
    DEFAULT_INFLUXDB_URL,
    DEFAULT_VENT_COOLDOWN_MIN,
    INFLUXDB_CHUNK_DAYS,
    INFLUXDB_MAX_SENSOR_GAP_MIN,
    MAX_INFLUXDB_DAYS,
    VENT_LOGIC_ANY,
    VENT_MODE_DISABLED,
    VENT_MODE_SENSORS,
    is_heating_type,
)
from .learner import CyclePhase, INERTIA_CUSTOM, INERTIA_HIGH_INERTIA
from .psychrometrics import rh_to_ah
from .runtime import SmartPIDRuntime
from .storage import LearningStateSnapshot
from .ventilation import VentState, VentStatus, VentilationGuard

_LOGGER = logging.getLogger(__name__)

_HTTP_TIMEOUT_SEC = 30.0
_TEMP_MEASUREMENT_CANDIDATES = ("°C", "°F", "state", "sensor")
_HUMIDITY_MEASUREMENT_CANDIDATES = ("%", "state", "sensor")
_DEVICE_MEASUREMENT_CANDIDATES = ("state", "switch", "input_boolean", "climate", "humidifier")
_VENT_MEASUREMENT_CANDIDATES = ("state", "binary_sensor", "switch", "input_boolean")

_DEFAULT_DEVICE_ACTIVE_STRINGS = frozenset(
    {"1", "on", "true", "heat", "heating", "cool", "cooling", "humidifying", "drying"}
)
_DEFAULT_DEVICE_INACTIVE_STRINGS = frozenset({"0", "off", "false", "idle"})
_DEFAULT_VENT_OPEN_STRINGS = frozenset({"1", "on", "open", "true"})
_DEFAULT_VENT_CLOSED_STRINGS = frozenset({"0", "off", "closed", "false"})
_EXCEPTIONAL_STRINGS = frozenset({"", "unknown", "unavailable", "none", "null"})
_HEATING_STRINGS = frozenset({"heat", "heating", "humidifying"})
_COOLING_STRINGS = frozenset({"cool", "cooling", "drying"})


def _escape_tag(val: str) -> str:
    return val.replace("\\", "\\\\").replace("'", "\\'")


def _escape_ident(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"')


def _entity_where_clause(entity_id: str) -> str:
    """Match domain-scoped short entity_id (HA InfluxDB default) and full domain.entity_id."""
    eid = entity_id.strip()
    if "." in eid:
        domain, short_id = eid.split(".", 1)
        return (
            f'(("entity_id" = \'{_escape_tag(short_id)}\' '
            f'AND ("domain" = \'{_escape_tag(domain)}\' OR "domain" = \'\')) '
            f'OR "entity_id" = \'{_escape_tag(eid)}\')'
        )
    return f'"entity_id" = \'{_escape_tag(eid)}\''


def _expand_measurement_candidates(
    entity_id: str, base_candidates: tuple[str, ...]
) -> tuple[str, ...]:
    """Expand measurement candidates with entity_id, short_id, and 'units'."""
    eid = entity_id.strip()
    short_id = eid.split(".", 1)[1] if "." in eid else ""
    extras: list[str] = [eid]
    if short_id:
        extras.append(short_id)
    extras.append("units")
    return tuple(dict.fromkeys((*base_candidates, *extras)))


def _split_unescaped(text: str, sep: str) -> list[str]:
    """Split text on unescaped separator characters."""
    parts: list[str] = []
    buf: list[str] = []
    escaped = False
    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == sep:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


def _parse_show_series_key(series_key: str) -> tuple[str, dict[str, str]]:
    """Parse InfluxDB SHOW SERIES key ('<meas>,<tag1>=<val1>,...') into (measurement, tags)."""
    parts = _split_unescaped(series_key, ",")
    measurement = parts[0] if parts else ""
    tags: dict[str, str] = {}
    for token in parts[1:]:
        kv = _split_unescaped(token, "=")
        if len(kv) >= 2:
            tags[kv[0]] = "=".join(kv[1:])
    return measurement, tags


def _parse_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (ValueError, TypeError):
        return None
    return num if math.isfinite(num) else None


def _parse_strict_bool(params: Mapping[str, Any], key: str, default: bool) -> bool:
    """Parse boolean service argument strictly, rejecting None or non-bool values."""
    if key not in params:
        return default
    val = params[key]
    if isinstance(val, bool):
        return val
    raise ServiceValidationError(
        f"'{key}' must be a boolean (true/false), got {val!r}."
    )


def _norm_key(val: Any) -> tuple[float | None, str | None]:
    """Normalize numeric and string values so 1 == 1.0 == '1' and 'on' == ' ON '."""
    if val is None:
        return None, None
    if isinstance(val, bool):
        return (1.0 if val else 0.0), ("true" if val else "false")
    if isinstance(val, (int, float)):
        fval = float(val)
        if not math.isfinite(fval):
            return None, None
        return fval, str(int(fval) if fval.is_integer() else fval)
    s = str(val).strip().lower()
    if not s:
        return None, None
    try:
        fval = float(s)
        if math.isfinite(fval):
            return fval, s
    except ValueError:
        pass
    return None, s


def _coerce_value_list(raw: Any) -> list[Any] | None:
    """Coerce optional user value list (list, tuple, set, or single scalar) into list or None."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, (list, tuple, set)):
        items = [v for v in raw if v is not None and v != ""]
        return items if items else None
    return [raw]


class _StateMatcher:
    """Normalizing matcher for device active/inactive and ventilation open/closed states."""

    def __init__(
        self,
        *,
        kind: str,
        active_values: list[Any] | None = None,
        inactive_values: list[Any] | None = None,
    ) -> None:
        self.kind = kind
        self._raw_active = list(active_values) if active_values is not None else None
        self._raw_inactive = list(inactive_values) if inactive_values is not None else None
        self._norm_active = (
            [_norm_key(v) for v in self._raw_active] if self._raw_active is not None else None
        )
        self._norm_inactive = (
            [_norm_key(v) for v in self._raw_inactive] if self._raw_inactive is not None else None
        )

    @staticmethod
    def _matches_list(target: tuple[float | None, str | None], candidates: list[tuple[float | None, str | None]]) -> bool:
        t_num, t_str = target
        if t_num is None and t_str is None:
            return False
        for c_num, c_str in candidates:
            if t_num is not None and c_num is not None and math.isclose(t_num, c_num, rel_tol=0.0, abs_tol=1e-9):
                return True
            if t_str is not None and c_str is not None and t_str == c_str:
                return True
        return False

    def _default_match(self, raw_val: Any, norm: tuple[float | None, str | None]) -> bool | None:
        t_num, t_str = norm
        if t_num is None and t_str is None:
            return None
        if t_str in _EXCEPTIONAL_STRINGS:
            return None

        if self.kind == "ventilation":
            if isinstance(raw_val, bool):
                return raw_val
            if t_str in _DEFAULT_VENT_OPEN_STRINGS:
                return True
            if t_str in _DEFAULT_VENT_CLOSED_STRINGS:
                return False
            if t_num is not None:
                return t_num >= 0.5
            return None

        # Device default fallback
        if isinstance(raw_val, bool):
            return raw_val
        if t_str in _DEFAULT_DEVICE_ACTIVE_STRINGS:
            return True
        if t_str in _DEFAULT_DEVICE_INACTIVE_STRINGS:
            return False
        if t_num is not None:
            return t_num >= 0.5
        return None

    def match(self, raw_val: Any) -> bool | None:
        """Return True (active/open), False (inactive/closed), or None (unknown -> keep LOCF)."""
        norm = _norm_key(raw_val)
        if norm == (None, None):
            return None

        if self._norm_active is not None and self._matches_list(norm, self._norm_active):
            return True
        if self._norm_inactive is not None and self._matches_list(norm, self._norm_inactive):
            return False

        # If both lists were explicitly specified, any unmapped value keeps LOCF
        if self._norm_active is not None and self._norm_inactive is not None:
            return None

        # If only one side was specified, fall back for the opposite side while preserving LOCF for unknown
        default_res = self._default_match(raw_val, norm)
        if self._norm_active is not None and default_res is False:
            return False
        if self._norm_inactive is not None and default_res is True:
            return True
        if self._norm_active is None and self._norm_inactive is None:
            return default_res
        return None

    def applied_active_summary(self) -> list[Any]:
        if self._raw_active is not None:
            return list(self._raw_active)
        if self.kind == "ventilation":
            return [1, "on", "open", "true"]
        return [1, "on", "true", "heat", "heating", "cool", "cooling", "humidifying", "drying"]

    def applied_inactive_summary(self) -> list[Any]:
        if self._raw_inactive is not None:
            return list(self._raw_inactive)
        if self.kind == "ventilation":
            return [0, "off", "closed", "false"]
        return [0, "off", "false", "idle"]


class _UniqueValueCollector:
    """Collect distinct raw values observed in InfluxDB for dry-run state inspection."""

    def __init__(self) -> None:
        self._seen: dict[tuple[str, Any], Any] = {}

    def add(self, val: Any) -> None:
        if val is None:
            return
        if isinstance(val, bool):
            self._seen[("bool", val)] = val
        elif isinstance(val, (int, float)):
            fval = float(val)
            if not math.isfinite(fval):
                return
            canonical: int | float = int(fval) if fval.is_integer() else round(fval, 6)
            self._seen[("num", canonical)] = canonical
        else:
            s = str(val).strip()
            self._seen[("str", s)] = s

    def values(self) -> list[Any]:
        return [
            v
            for _, v in sorted(
                self._seen.items(),
                key=lambda item: (item[0][0], str(item[0][1])),
            )
        ]


def _resolve_vent_matcher(
    entity_id: str,
    sensor_map: dict[str, Any] | None,
    common_open: list[Any] | None,
    common_closed: list[Any] | None,
) -> _StateMatcher:
    """Build ventilation matcher with priority: sensor_map[entity_id] -> common -> default."""
    per_sensor: Any = None
    if isinstance(sensor_map, dict):
        if entity_id in sensor_map:
            per_sensor = sensor_map[entity_id]
        elif "." in entity_id:
            short_id = entity_id.split(".", 1)[1]
            if short_id in sensor_map:
                per_sensor = sensor_map[short_id]

    if isinstance(per_sensor, dict):
        open_vals = _coerce_value_list(
            per_sensor.get("open", per_sensor.get("active"))
        )
        closed_vals = _coerce_value_list(
            per_sensor.get("closed", per_sensor.get("inactive"))
        )
        return _StateMatcher(
            kind="ventilation",
            active_values=open_vals if open_vals is not None else common_open,
            inactive_values=closed_vals if closed_vals is not None else common_closed,
        )

    return _StateMatcher(
        kind="ventilation",
        active_values=common_open,
        inactive_values=common_closed,
    )


class _ReplayState:
    __slots__ = ("state",)

    def __init__(self, state: str) -> None:
        self.state = state


class _ReplayStates:
    def __init__(self) -> None:
        self._states: dict[str, _ReplayState] = {}

    def set_state(self, entity_id: str, state: str) -> None:
        self._states[entity_id] = _ReplayState(state)

    def get(self, entity_id: str) -> _ReplayState | None:
        return self._states.get(entity_id)


class _ReplayHass:
    """Lightweight Home Assistant proxy passed to VentilationGuard without touching live state."""

    def __init__(self) -> None:
        self.states = _ReplayStates()


@dataclass
class _SeriesSpec:
    entity_id: str
    measurement: str
    field: str
    is_fahrenheit: bool = False
    is_numeric_field: bool = True


@dataclass
class _ReplayLoopState:
    """Mutable state carried across 30-day replay chunks in executor."""

    is_humidity: bool
    target_unit: str
    min_temp: float | None
    max_temp: float | None
    min_hum: float | None
    max_hum: float | None
    rls: Any
    coasting: Any
    safety: Any
    vent_guard: VentilationGuard
    replay_hass: _ReplayHass
    device_matcher: _StateMatcher
    vent_matchers: dict[str, _StateMatcher]
    vent_specs_keys: tuple[str, ...]
    cur_vent_states: dict[str, str]
    last_temp_val: float | None = None
    last_temp_min: int | None = None
    last_hum_val: float | None = None
    last_hum_min: int | None = None
    last_outdoor_val: float | None = None
    last_outdoor_min: int | None = None
    cur_dev_active: bool = False
    cur_dev_heating: bool = False
    has_dev_seed: bool = False
    block_minutes: int = 0
    block_start_val: float | None = None
    block_end_val: float | None = None
    block_u_sum: float = 0.0
    block_out_diff_sum: float = 0.0
    block_contaminated: bool = False
    total_minutes_scanned: int = 0
    in_range_minutes: int = 0
    skipped_out_of_range_minutes: int = 0
    rls_updates: int = 0
    global_min: int = 0
    vent_learner: Any = None
    is_heating_controller: bool = False
    vent_cooldown_min: int = DEFAULT_VENT_COOLDOWN_MIN
    max_coast_window_min: float = DEFAULT_COAST_WINDOW_FAST_AIR_MIN

    def reset_rls_block(self) -> None:
        self.block_minutes = 0
        self.block_start_val = None
        self.block_end_val = None
        self.block_u_sum = 0.0
        self.block_out_diff_sum = 0.0
        self.block_contaminated = False


def _replay_chunk_sync(
    state: _ReplayLoopState,
    chunk_start: datetime,
    chunk_minutes: int,
    temp_map: dict[int, float],
    hum_map: dict[int, float],
    outdoor_map: dict[int, float],
    dev_events: list[tuple[int, Any]],
    vent_events: dict[str, list[tuple[int, Any]]],
) -> None:
    """Execute 1-minute historical chunk replay synchronously (safe for executor thread)."""
    dev_ptr = 0
    dev_len = len(dev_events)
    vent_ptrs: dict[str, int] = {veid: 0 for veid in state.vent_specs_keys}

    for m in range(chunk_minutes):
        cur_dt = chunk_start + timedelta(minutes=m)

        # Advance device state transitions up to current minute m (keep LOCF on unmapped/unknown)
        while dev_ptr < dev_len and dev_events[dev_ptr][0] <= m:
            raw_dev = dev_events[dev_ptr][1]
            matched_dev = state.device_matcher.match(raw_dev)
            if matched_dev is not None:
                state.cur_dev_active = matched_dev
            if isinstance(raw_dev, str):
                s_low = raw_dev.strip().lower()
                if s_low in _HEATING_STRINGS:
                    state.cur_dev_heating = True
                elif s_low in _COOLING_STRINGS:
                    state.cur_dev_heating = False
            dev_ptr += 1

        # Advance ventilation states up to current minute m (keep LOCF on unmapped/unknown)
        if state.vent_specs_keys:
            for veid in state.vent_specs_keys:
                ev_list = vent_events[veid]
                ptr = vent_ptrs[veid]
                ev_len = len(ev_list)
                while ptr < ev_len and ev_list[ptr][0] <= m:
                    matched_v = state.vent_matchers[veid].match(ev_list[ptr][1])
                    if matched_v is not None:
                        state.cur_vent_states[veid] = "on" if matched_v else "off"
                    ptr += 1
                vent_ptrs[veid] = ptr
                state.replay_hass.states.set_state(veid, state.cur_vent_states[veid])
            vent_status = state.vent_guard.evaluate(state.replay_hass, now=cur_dt)
        else:
            vent_status = VentStatus(VentState.NORMAL, False, False, 0, False)

        # Update LOCF for numeric sensors
        if m in temp_map:
            state.last_temp_val = temp_map[m]
            state.last_temp_min = state.global_min
        if m in hum_map:
            state.last_hum_val = hum_map[m]
            state.last_hum_min = state.global_min
        if m in outdoor_map:
            state.last_outdoor_val = outdoor_map[m]
            state.last_outdoor_min = state.global_min

        temp_fresh = (
            state.last_temp_val is not None
            and state.last_temp_min is not None
            and (state.global_min - state.last_temp_min) <= INFLUXDB_MAX_SENSOR_GAP_MIN
        )
        hum_fresh = (
            state.last_hum_val is not None
            and state.last_hum_min is not None
            and (state.global_min - state.last_hum_min) <= INFLUXDB_MAX_SENSOR_GAP_MIN
        )
        outdoor_fresh = (
            state.last_outdoor_val is not None
            and state.last_outdoor_min is not None
            and (state.global_min - state.last_outdoor_min) <= INFLUXDB_MAX_SENSOR_GAP_MIN
        )

        temp_now = state.last_temp_val if temp_fresh else None
        hum_now = state.last_hum_val if hum_fresh else None
        out_now = state.last_outdoor_val if outdoor_fresh else None

        # Evaluate regime segmentation bounds & sensor freshness (> 30 min gap -> out_of_range)
        in_range = True
        if state.is_humidity:
            if hum_now is None:
                in_range = False
            elif state.min_hum is not None and hum_now < state.min_hum:
                in_range = False
            elif state.max_hum is not None and hum_now > state.max_hum:
                in_range = False

            if in_range and state.target_unit == "ah" and temp_now is None:
                in_range = False

            if in_range and (state.min_temp is not None or state.max_temp is not None):
                if temp_now is None:
                    in_range = False
                elif state.min_temp is not None and temp_now < state.min_temp:
                    in_range = False
                elif state.max_temp is not None and temp_now > state.max_temp:
                    in_range = False
        else:
            if temp_now is None:
                in_range = False
            elif state.min_temp is not None and temp_now < state.min_temp:
                in_range = False
            elif state.max_temp is not None and temp_now > state.max_temp:
                in_range = False

            if in_range and (state.min_hum is not None or state.max_hum is not None):
                if hum_now is None:
                    in_range = False
                elif state.min_hum is not None and hum_now < state.min_hum:
                    in_range = False
                elif state.max_hum is not None and hum_now > state.max_hum:
                    in_range = False

        state.total_minutes_scanned += 1

        if not in_range:
            state.skipped_out_of_range_minutes += 1
            if (
                state.coasting.phase != CyclePhase.IDLE
                or state.block_minutes > 0
                or state.coasting.emitter_charge != 0.0
            ):
                state.coasting.abort_cycle_to_idle()
            if state.vent_learner is not None:
                state.vent_learner.abort_to_idle()
            state.reset_rls_block()
            state.global_min += 1
            continue

        # Resolve value in target learning domain (RH -> AH strictly when target_unit == 'ah')
        if state.is_humidity:
            assert hum_now is not None
            if state.target_unit == "ah":
                assert temp_now is not None
                val_in = rh_to_ah(temp_now, hum_now)
                val_out = rh_to_ah(temp_now, out_now) if out_now is not None else None
            else:
                val_in = hum_now
                val_out = out_now
        else:
            assert temp_now is not None
            val_in = temp_now
            val_out = out_now

        state.in_range_minutes += 1
        blocked = vent_status.should_block_learning
        block_reason = (
            "ventilation_degraded" if vent_status.degraded else "ventilation_contamination"
        )
        u_effort = 1.0 if state.cur_dev_active else 0.0

        # 1-minute DynamicCoastingLearner step
        state.coasting.step_cycle(
            is_active=state.cur_dev_active,
            u_effort=u_effort,
            value=val_in,
            is_heating=state.cur_dev_heating,
            dt_min=1.0,
            blocked_for_learning=blocked,
            block_reason=block_reason,
            target_val=None,
            solar_rising_active=False,
            outdoor_temp=None if state.is_humidity else out_now,
            now_ts=cur_dt.timestamp(),
        )
        completed = state.coasting.consume_completed_cycle()
        if completed is not None:
            state.safety.record_prediction_comparison(
                predicted_coast=completed["predicted_coast"],
                observed_coast=completed["observed_coast"],
            )

        # 5-minute HuberRLS block accumulation
        if blocked:
            state.block_contaminated = True
        if state.block_start_val is None:
            state.block_start_val = val_in
        state.block_end_val = val_in
        signed_u = u_effort if state.cur_dev_heating else -u_effort
        state.block_u_sum += signed_u
        state.block_out_diff_sum += (val_in - val_out) if val_out is not None else 0.0
        state.block_minutes += 1

        if state.block_minutes >= 5:
            if (
                not state.block_contaminated
                and state.block_start_val is not None
                and state.block_end_val is not None
            ):
                elapsed_min = float(max(1, state.block_minutes - 1))
                dy_per_min = (state.block_end_val - state.block_start_val) / elapsed_min
                u_avg = state.block_u_sum / float(state.block_minutes)
                diff_avg = state.block_out_diff_sum / float(state.block_minutes)
                if state.is_humidity:
                    ok = state.rls.update(
                        [abs(u_avg), -diff_avg],
                        dy_per_min if state.cur_dev_heating else -dy_per_min,
                    )
                else:
                    ok = state.rls.update([u_avg, -diff_avg, 0.0], dy_per_min)
                if ok:
                    state.rls_updates += 1
            state.reset_rls_block()

        if (
            state.vent_learner is not None
            and state.is_heating_controller
            and not state.is_humidity
        ):
            rls_rate = float(state.rls.theta[0]) if getattr(state.rls, "sample_count", 0) > 0 else None
            rls_loss = float(state.rls.theta[1]) if getattr(state.rls, "sample_count", 0) > 0 else None
            state.vent_learner.step(
                vent_state=vent_status.state,
                indoor_temp=val_in,
                outdoor_temp=val_out,
                target_temp=None,
                is_heating_mode=bool(state.cur_dev_heating),
                is_heating_active=bool(state.cur_dev_active and state.cur_dev_heating),
                u_effort=u_effort if (state.cur_dev_active and state.cur_dev_heating) else 0.0,
                dt_min=1.0,
                cooldown_min=state.vent_cooldown_min,
                max_coast_window_min=state.max_coast_window_min,
                rls_rate=rls_rate,
                rls_loss=rls_loss,
                now_ts=cur_dt.timestamp(),
            )

        state.global_min += 1


class InfluxDBv1Client:
    """Minimal async InfluxDB v1 HTTP /query client using HA aiohttp session."""

    def __init__(
        self,
        hass: HomeAssistant,
        url: str,
        database: str,
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        self._session = async_get_clientsession(hass)
        self._query_url = f"{url.rstrip('/')}/query"
        self._database = database
        self._headers: dict[str, str] = {}
        if username or password:
            raw = f"{username or ''}:{password or ''}".encode("utf-8")
            encoded = base64.b64encode(raw).decode("ascii")
            self._headers["Authorization"] = f"Basic {encoded}"

    async def async_query_raw(self, query: str) -> list[dict[str, Any]]:
        """Execute InfluxQL query with epoch=ms and return raw series dictionaries."""
        params = {
            "db": self._database,
            "q": query,
            "epoch": "ms",
        }
        try:
            async with asyncio.timeout(_HTTP_TIMEOUT_SEC):
                async with self._session.get(
                    self._query_url,
                    params=params,
                    headers=self._headers or None,
                ) as resp:
                    if resp.status in (401, 403):
                        raise HomeAssistantError(
                            f"InfluxDB authentication failed (HTTP {resp.status})."
                        )
                    if resp.status >= 400:
                        text = await resp.text()
                        raise HomeAssistantError(
                            f"InfluxDB query failed (HTTP {resp.status}): {text[:200]}"
                        )
                    payload = await resp.json()
        except HomeAssistantError:
            raise
        except TimeoutError as err:
            raise HomeAssistantError("Timed out connecting to InfluxDB v1 endpoint.") from err
        except Exception as err:
            raise HomeAssistantError(
                f"Failed to connect to InfluxDB v1 endpoint: {type(err).__name__}"
            ) from err

        if not isinstance(payload, dict):
            raise HomeAssistantError("Unexpected non-object JSON response from InfluxDB.")
        if payload.get("error"):
            raise HomeAssistantError(f"InfluxDB returned error: {payload['error']}")

        results = payload.get("results") or []
        series_list: list[dict[str, Any]] = []
        for res in results:
            if not isinstance(res, dict):
                continue
            if res.get("error"):
                raise HomeAssistantError(f"InfluxDB query error: {res['error']}")
            for series in res.get("series") or []:
                if isinstance(series, dict):
                    series_list.append(series)
        return series_list

    async def async_query(self, query: str) -> list[tuple[int, Any]]:
        """Execute InfluxQL query with epoch=ms and return list of (ts_ms, value)."""
        series_list = await self.async_query_raw(query)
        rows: list[tuple[int, Any]] = []
        for series in series_list:
            cols = series.get("columns") or []
            values = series.get("values") or []
            if len(cols) < 2:
                continue
            time_idx = cols.index("time") if "time" in cols else 0
            val_idx = next((i for i, c in enumerate(cols) if c != "time"), 1)
            for row in values:
                if len(row) > max(time_idx, val_idx) and row[time_idx] is not None:
                    try:
                        rows.append((int(row[time_idx]), row[val_idx]))
                    except (ValueError, TypeError):
                        continue
        return rows

    async def async_discover_measurements(self, entity_id: str) -> list[str]:
        """Discover measurements containing entity_id via SHOW SERIES."""
        eid = entity_id.strip()
        expected_domain = eid.split(".", 1)[0] if "." in eid else None
        where = _entity_where_clause(eid)
        try:
            series_list = await self.async_query_raw(f"SHOW SERIES WHERE {where}")
        except Exception as err:
            _LOGGER.debug("SHOW SERIES discovery failed for '%s': %s", eid, err)
            return []

        exact_domain_meas: list[str] = []
        fallback_meas: list[str] = []
        for series in series_list:
            cols = series.get("columns") or []
            key_idx = cols.index("key") if "key" in cols else 0
            for row in series.get("values") or []:
                if not isinstance(row, (list, tuple)) or len(row) <= key_idx:
                    continue
                meas, tags = _parse_show_series_key(str(row[key_idx]))
                if not meas:
                    continue
                dom = tags.get("domain")
                tag_eid = tags.get("entity_id")
                if expected_domain is not None and dom == expected_domain:
                    exact_domain_meas.append(meas)
                elif not dom or tag_eid == eid:
                    fallback_meas.append(meas)

        return list(dict.fromkeys([*exact_domain_meas, *fallback_meas]))

    async def async_discover_fields(self, measurement: str) -> list[str]:
        """Discover available field keys for a measurement via SHOW FIELD KEYS."""
        try:
            series_list = await self.async_query_raw(
                f'SHOW FIELD KEYS FROM "{_escape_ident(measurement)}"'
            )
        except Exception as err:
            _LOGGER.debug("SHOW FIELD KEYS failed for '%s': %s", measurement, err)
            return []

        discovered: list[str] = []
        for series in series_list:
            cols = series.get("columns") or []
            key_idx = cols.index("fieldKey") if "fieldKey" in cols else 0
            for row in series.get("values") or []:
                if not isinstance(row, (list, tuple)) or len(row) <= key_idx:
                    continue
                fld = str(row[key_idx]).strip()
                if fld:
                    discovered.append(fld)

        priority = ("value", "state", "state_str")
        ordered = [f for f in priority if f in discovered] + [
            f for f in discovered if f not in priority
        ]
        return list(dict.fromkeys(ordered))


async def _resolve_series_spec(
    client: InfluxDBv1Client,
    entity_id: str,
    explicit_measurement: str | None,
    meas_candidates: tuple[str, ...],
    field_candidates: tuple[str, ...],
    start_ms: int,
    end_ms: int,
    *,
    is_temperature: bool = False,
    diagnostics: dict[str, Any] | None = None,
) -> _SeriesSpec | None:
    """Resolve measurement and field containing data in [start_ms, end_ms]."""
    where = _entity_where_clause(entity_id)
    measurements = (
        (explicit_measurement,)
        if explicit_measurement
        else _expand_measurement_candidates(entity_id, meas_candidates)
    )

    tried_measurements: list[str] = []
    tried_fields: list[str] = list(dict.fromkeys(field_candidates))
    tried_pairs: set[tuple[str, str]] = set()

    async def _try_pair(meas: str, fld: str) -> _SeriesSpec | None:
        if (meas, fld) in tried_pairs:
            return None
        tried_pairs.add((meas, fld))
        if meas not in tried_measurements:
            tried_measurements.append(meas)
        if fld not in tried_fields:
            tried_fields.append(fld)
        q = (
            f'SELECT "{_escape_ident(fld)}" FROM "{_escape_ident(meas)}" '
            f"WHERE {where} AND time >= {start_ms}ms AND time <= {end_ms}ms LIMIT 1"
        )
        rows = await client.async_query(q)
        if rows:
            sample_val = rows[0][1]
            is_num = isinstance(sample_val, (int, float)) and not isinstance(sample_val, bool)
            return _SeriesSpec(
                entity_id=entity_id,
                measurement=meas,
                field=fld,
                is_fahrenheit=(is_temperature and meas == "°F"),
                is_numeric_field=is_num,
            )
        return None

    # Pass 1: Static / expanded measurement candidates
    for meas in measurements:
        for fld in field_candidates:
            spec = await _try_pair(meas, fld)
            if spec is not None:
                return spec

    # Pass 2: Dynamic measurement discovery via SHOW SERIES
    discovered_measurements: list[str] = []
    if explicit_measurement is None:
        discovered_measurements = await client.async_discover_measurements(entity_id)
        for meas in discovered_measurements:
            for fld in field_candidates:
                spec = await _try_pair(meas, fld)
                if spec is not None:
                    return spec

    # Pass 3: Dynamic field discovery via SHOW FIELD KEYS
    field_discovery_targets = (
        (explicit_measurement,)
        if explicit_measurement
        else tuple(discovered_measurements)
    )
    for meas in field_discovery_targets:
        discovered_fields = await client.async_discover_fields(meas)
        for fld in discovered_fields:
            spec = await _try_pair(meas, fld)
            if spec is not None:
                return spec

    if diagnostics is not None:
        diagnostics["tried_measurements"] = tried_measurements
        diagnostics["tried_fields"] = tried_fields
        diagnostics["discovered_measurements"] = discovered_measurements

    _LOGGER.warning(
        "Failed to resolve InfluxDB series for '%s' in [%d..%d]: "
        "tried measurements=%s, fields=%s, SHOW SERIES discovered=%s",
        entity_id,
        start_ms,
        end_ms,
        tried_measurements,
        tried_fields,
        discovered_measurements,
    )
    return None


async def _fetch_numeric_chunk(
    client: InfluxDBv1Client,
    spec: _SeriesSpec,
    c_start_ms: int,
    c_end_ms: int,
) -> dict[int, float]:
    """Query 1-minute aggregated numeric series within [c_start_ms, c_end_ms)."""
    where = _entity_where_clause(spec.entity_id)
    if spec.is_numeric_field:
        q = (
            f'SELECT MEAN("{_escape_ident(spec.field)}") AS val '
            f'FROM "{_escape_ident(spec.measurement)}" '
            f"WHERE {where} AND time >= {c_start_ms}ms AND time < {c_end_ms}ms "
            f"GROUP BY time(1m) fill(none)"
        )
        rows = await client.async_query(q)
        out: dict[int, float] = {}
        for ts_ms, raw_val in rows:
            num = _parse_float(raw_val)
            if num is None:
                continue
            if spec.is_fahrenheit:
                num = (num - 32.0) * 5.0 / 9.0
            m_idx = (ts_ms - c_start_ms) // 60_000
            if m_idx >= 0:
                out[m_idx] = num
        return out

    # Fallback when numeric sensor values were stored as strings (e.g. 'state' field)
    raw_events = await _fetch_raw_chunk(client, spec, c_start_ms, c_end_ms)
    buckets: dict[int, list[float]] = {}
    for m_idx, raw_val in raw_events:
        num = _parse_float(raw_val)
        if num is None:
            continue
        if spec.is_fahrenheit:
            num = (num - 32.0) * 5.0 / 9.0
        buckets.setdefault(m_idx, []).append(num)
    return {m_idx: sum(vals) / len(vals) for m_idx, vals in buckets.items()}


async def _fetch_pre_chunk_state(
    client: InfluxDBv1Client,
    spec: _SeriesSpec,
    c_start_ms: int,
) -> Any | None:
    """Query the single most recent state immediately before chunk start for LOCF seeding."""
    where = _entity_where_clause(spec.entity_id)
    q = (
        f'SELECT "{_escape_ident(spec.field)}" AS val '
        f'FROM "{_escape_ident(spec.measurement)}" '
        f"WHERE {where} AND time < {c_start_ms}ms "
        f"ORDER BY time DESC LIMIT 1"
    )
    rows = await client.async_query(q)
    if rows:
        return rows[0][1]
    return None


async def _fetch_raw_chunk(
    client: InfluxDBv1Client,
    spec: _SeriesSpec,
    c_start_ms: int,
    c_end_ms: int,
) -> list[tuple[int, Any]]:
    """Query raw transition rows within [c_start_ms, c_end_ms) ordered chronologically."""
    where = _entity_where_clause(spec.entity_id)
    q = (
        f'SELECT "{_escape_ident(spec.field)}" AS val '
        f'FROM "{_escape_ident(spec.measurement)}" '
        f"WHERE {where} AND time >= {c_start_ms}ms AND time < {c_end_ms}ms "
        f"ORDER BY time ASC"
    )
    rows = await client.async_query(q)
    events: list[tuple[int, Any]] = []
    for ts_ms, raw_val in rows:
        m_idx = max(0, (ts_ms - c_start_ms) // 60_000)
        events.append((m_idx, raw_val))
    return events


async def async_bootstrap_from_influxdb(
    hass: HomeAssistant,
    runtime: SmartPIDRuntime,
    params: dict[str, Any],
) -> dict[str, Any]:
    """Bootstrap SmartPIDRuntime learning models from historical InfluxDB v1 data."""
    url = str(params.get("url") or DEFAULT_INFLUXDB_URL).strip()
    database = str(params.get("database") or DEFAULT_INFLUXDB_DATABASE).strip()
    username = params.get("username")
    password = params.get("password")
    raw_days = params.get("days")
    days = int(float(raw_days)) if raw_days not in (None, "") else DEFAULT_INFLUXDB_DAYS
    if days < 1 or days > MAX_INFLUXDB_DAYS:
        raise ServiceValidationError(
            f"days must be between 1 and {MAX_INFLUXDB_DAYS} (got {days})."
        )

    min_temp = _parse_float(params.get("min_indoor_temp"))
    max_temp = _parse_float(params.get("max_indoor_temp"))
    if min_temp is not None and max_temp is not None and min_temp > max_temp:
        raise ServiceValidationError(
            f"min_indoor_temp ({min_temp}) cannot exceed max_indoor_temp ({max_temp})."
        )

    min_hum = _parse_float(params.get("min_indoor_humidity"))
    max_hum = _parse_float(params.get("max_indoor_humidity"))
    if min_hum is not None and max_hum is not None and min_hum > max_hum:
        raise ServiceValidationError(
            f"min_indoor_humidity ({min_hum}) cannot exceed max_indoor_humidity ({max_hum})."
        )

    raw_device_field = str(params.get("device_field") or "").strip()
    device_active_values = _coerce_value_list(params.get("device_active_values"))
    device_inactive_values = _coerce_value_list(params.get("device_inactive_values"))
    vent_open_values = _coerce_value_list(params.get("ventilation_open_values"))
    vent_closed_values = _coerce_value_list(params.get("ventilation_closed_values"))
    raw_vent_map = params.get("ventilation_sensor_map")
    vent_sensor_map = raw_vent_map if isinstance(raw_vent_map, dict) else None
    reset_existing = _parse_strict_bool(params, "reset_existing", True)
    dry_run = _parse_strict_bool(params, "dry_run", True)

    if not runtime.is_active_runtime():
        raise HomeAssistantError("Runtime is unloaded or no longer active.")

    start_snap_gen = runtime._snapshot_generation
    start_reset_gen = runtime._reset_generation
    start_apply_gen = runtime._apply_generation
    cur_task = asyncio.current_task()
    runtime.register_bootstrap_task(cur_task)
    try:
        return await _async_bootstrap_from_influxdb_inner(
            hass=hass,
            runtime=runtime,
            params=params,
            url=url,
            database=database,
            username=username,
            password=password,
            days=days,
            min_temp=min_temp,
            max_temp=max_temp,
            min_hum=min_hum,
            max_hum=max_hum,
            raw_device_field=raw_device_field,
            device_active_values=device_active_values,
            device_inactive_values=device_inactive_values,
            vent_open_values=vent_open_values,
            vent_closed_values=vent_closed_values,
            vent_sensor_map=vent_sensor_map,
            reset_existing=reset_existing,
            dry_run=dry_run,
            start_snap_gen=start_snap_gen,
            start_reset_gen=start_reset_gen,
            start_apply_gen=start_apply_gen,
        )
    finally:
        runtime.unregister_bootstrap_task(cur_task)


async def _async_bootstrap_from_influxdb_inner(
    *,
    hass: HomeAssistant,
    runtime: SmartPIDRuntime,
    params: dict[str, Any],
    url: str,
    database: str,
    username: Any,
    password: Any,
    days: int,
    min_temp: float | None,
    max_temp: float | None,
    min_hum: float | None,
    max_hum: float | None,
    raw_device_field: str,
    device_active_values: list[Any] | None,
    device_inactive_values: list[Any] | None,
    vent_open_values: list[Any] | None,
    vent_closed_values: list[Any] | None,
    vent_sensor_map: dict[str, Any] | None,
    reset_existing: bool,
    dry_run: bool,
    start_snap_gen: int,
    start_reset_gen: int,
    start_apply_gen: int,
) -> dict[str, Any]:
    """Execute InfluxDB preflight, chunked queries, executor replay, and guarded apply."""
    defaults = runtime.get_bootstrap_defaults()
    is_humidity = bool(defaults["is_humidity"])
    is_heating_default = bool(defaults["is_heating_default"])
    target_unit = str(
        getattr(
            runtime,
            "learning_unit",
            ("ah" if (is_humidity and defaults.get("aux_temp_sensor")) else ("rh" if is_humidity else "c")),
        )
    )

    if is_humidity:
        indoor_hum_eid = str(params.get("indoor_humidity_entity_id") or defaults["indoor_sensor"] or "").strip() or None
        indoor_temp_eid = str(params.get("indoor_temp_entity_id") or defaults["aux_temp_sensor"] or "").strip() or None
        if not indoor_hum_eid:
            raise ServiceValidationError("No indoor humidity sensor configured or specified.")
        if (min_temp is not None or max_temp is not None) and not indoor_temp_eid:
            raise ServiceValidationError(
                "indoor_temp_entity_id (or aux_temp_sensor) is required when indoor temperature bounds are specified."
            )
    else:
        indoor_temp_eid = str(params.get("indoor_temp_entity_id") or defaults["indoor_sensor"] or "").strip() or None
        indoor_hum_eid = str(params.get("indoor_humidity_entity_id") or "").strip() or None
        if not indoor_temp_eid:
            raise ServiceValidationError("No indoor temperature sensor configured or specified.")
        if (min_hum is not None or max_hum is not None) and not indoor_hum_eid:
            raise ServiceValidationError(
                "indoor_humidity_entity_id is required when indoor humidity bounds are specified for a temperature controller."
            )

    device_eid = str(params.get("device_entity_id") or defaults["device_entity_id"] or "").strip() or None
    if not device_eid:
        raise ServiceValidationError("No target device entity configured or specified.")

    # Infer default direction when user overrides a specific cool/heat/humidity/dehumidity device
    if device_eid in (defaults.get("device_cool_entity_id"), defaults.get("device_dehumidity_entity_id")):
        is_heating_default = False
    elif device_eid in (defaults.get("device_heat_entity_id"), defaults.get("device_humidity_entity_id")):
        is_heating_default = True

    outdoor_eid = str(params.get("outdoor_entity_id") or defaults["outdoor_sensor"] or "").strip() or None

    vent_override = params.get("ventilation_entity_ids")
    if isinstance(vent_override, str):
        vent_override = [vent_override] if vent_override.strip() else []
    if vent_override:
        vent_eids = [str(v).strip() for v in vent_override if v and str(v).strip()]
        vent_mode = VENT_MODE_SENSORS
        vent_sensors = vent_eids
        vent_switch = None
    else:
        vent_mode = str(defaults["vent_mode"])
        vent_sensors = list(defaults["vent_sensors"])
        vent_switch = defaults["vent_switch"]
        vent_eids = list(dict.fromkeys([*(vent_sensors or []), *([vent_switch] if vent_switch else [])]))
        if vent_mode == VENT_MODE_DISABLED:
            vent_eids = []

    indoor_meas_ovr = (params.get("indoor_measurement") or "").strip() or None
    outdoor_meas_ovr = (params.get("outdoor_measurement") or "").strip() or None
    device_meas_ovr = (params.get("device_measurement") or "").strip() or None
    vent_meas_ovr = (params.get("ventilation_measurement") or "").strip() or None

    end_dt = dt_util.utcnow().replace(second=0, microsecond=0)
    start_dt = end_dt - timedelta(days=days)
    start_ms = int(start_dt.timestamp() * 1000)
    end_ms = int(end_dt.timestamp() * 1000)

    client = InfluxDBv1Client(
        hass,
        url=url,
        database=database,
        username=username,
        password=password,
    )

    warnings: list[str] = []

    # 1. Pre-flight measurement & field resolution
    temp_spec: _SeriesSpec | None = None
    hum_spec: _SeriesSpec | None = None

    if is_humidity:
        hum_diag: dict[str, Any] = {}
        hum_spec = await _resolve_series_spec(
            client,
            indoor_hum_eid,  # type: ignore[arg-type]
            indoor_meas_ovr,
            _HUMIDITY_MEASUREMENT_CANDIDATES,
            ("value", "state"),
            start_ms,
            end_ms,
            diagnostics=hum_diag,
        )
        if hum_spec is None:
            discovered = hum_diag.get("discovered_measurements") or []
            hint = f" (SHOW SERIES found: {discovered}; try 'indoor_measurement')" if discovered else " (try setting 'indoor_measurement')"
            raise HomeAssistantError(
                f"No historical humidity data found in InfluxDB for '{indoor_hum_eid}' over the last {days} days{hint}."
            )
        if indoor_temp_eid:
            temp_spec = await _resolve_series_spec(
                client,
                indoor_temp_eid,
                None,
                _TEMP_MEASUREMENT_CANDIDATES,
                ("value",),
                start_ms,
                end_ms,
                is_temperature=True,
            )
            if temp_spec is None:
                if target_unit == "ah":
                    raise HomeAssistantError(
                        f"Auxiliary/indoor temperature sensor '{indoor_temp_eid}' had no InfluxDB data; cannot compute absolute humidity (g/m³) for learning_unit='ah'."
                    )
                msg = f"Auxiliary/indoor temperature sensor '{indoor_temp_eid}' had no InfluxDB data; humidity replay will use RH% fallback."
                warnings.append(msg)
                if min_temp is not None or max_temp is not None:
                    raise HomeAssistantError(
                        f"Indoor temperature sensor '{indoor_temp_eid}' had no data for requested temperature filter."
                    )
            elif temp_spec.is_fahrenheit:
                warnings.append(f"Converted '{indoor_temp_eid}' values from °F to °C.")
        elif target_unit == "ah":
            raise HomeAssistantError(
                "No auxiliary indoor temperature sensor configured or specified; cannot compute absolute humidity (g/m³) for learning_unit='ah'."
            )
    else:
        temp_diag: dict[str, Any] = {}
        temp_spec = await _resolve_series_spec(
            client,
            indoor_temp_eid,  # type: ignore[arg-type]
            indoor_meas_ovr,
            _TEMP_MEASUREMENT_CANDIDATES,
            ("value", "state"),
            start_ms,
            end_ms,
            is_temperature=True,
            diagnostics=temp_diag,
        )
        if temp_spec is None:
            discovered = temp_diag.get("discovered_measurements") or []
            hint = f" (SHOW SERIES found: {discovered}; try 'indoor_measurement')" if discovered else " (try setting 'indoor_measurement')"
            raise HomeAssistantError(
                f"No historical temperature data found in InfluxDB for '{indoor_temp_eid}' over the last {days} days{hint}."
            )
        if temp_spec.is_fahrenheit:
            warnings.append(f"Converted '{indoor_temp_eid}' values from °F to °C.")
        if indoor_hum_eid:
            hum_spec = await _resolve_series_spec(
                client,
                indoor_hum_eid,
                None,
                _HUMIDITY_MEASUREMENT_CANDIDATES,
                ("value", "state"),
                start_ms,
                end_ms,
            )
            if hum_spec is None:
                raise HomeAssistantError(
                    f"Indoor humidity sensor '{indoor_hum_eid}' had no data in InfluxDB for humidity filtering."
                )

    if raw_device_field:
        device_fields = tuple(dict.fromkeys((raw_device_field, "value", "state")))
    else:
        device_fields = ("value", "state")
    dev_diag: dict[str, Any] = {}
    device_spec = await _resolve_series_spec(
        client,
        device_eid,
        device_meas_ovr,
        _DEVICE_MEASUREMENT_CANDIDATES,
        device_fields,
        start_ms,
        end_ms,
        diagnostics=dev_diag,
    )
    if device_spec is None:
        discovered = dev_diag.get("discovered_measurements") or []
        hint = (
            f" (SHOW SERIES found: {discovered}; try specifying 'device_measurement' or 'device_field')"
            if discovered
            else " (try specifying 'device_measurement' and/or 'device_field')"
        )
        raise HomeAssistantError(
            f"No historical device activity data found in InfluxDB for '{device_eid}' over the last {days} days{hint}."
        )

    outdoor_spec: _SeriesSpec | None = None
    if outdoor_eid:
        outdoor_cands = _HUMIDITY_MEASUREMENT_CANDIDATES if is_humidity else _TEMP_MEASUREMENT_CANDIDATES
        outdoor_spec = await _resolve_series_spec(
            client,
            outdoor_eid,
            outdoor_meas_ovr,
            outdoor_cands,
            ("value", "state"),
            start_ms,
            end_ms,
            is_temperature=not is_humidity,
        )
        if outdoor_spec is None:
            warnings.append(f"Outdoor sensor '{outdoor_eid}' had no InfluxDB data; proceeding with outdoor=None.")
        elif outdoor_spec.is_fahrenheit:
            warnings.append(f"Converted '{outdoor_eid}' values from °F to °C.")

    vent_specs: dict[str, _SeriesSpec] = {}
    for veid in vent_eids:
        vspec = await _resolve_series_spec(
            client,
            veid,
            vent_meas_ovr,
            _VENT_MEASUREMENT_CANDIDATES,
            ("value", "state"),
            start_ms,
            end_ms,
        )
        if vspec is not None:
            vent_specs[veid] = vspec
        else:
            warnings.append(f"Ventilation entity '{veid}' had no InfluxDB data.")

    # 2. Prepare isolated working snapshot (never mutates live runtime until dry_run=False)
    tau_em, coast_win, peak_delta = runtime._resolve_coasting_settings()
    if reset_existing:
        snapshot = LearningStateSnapshot(
            inertia_profile=runtime.inertia_profile,
            tau_em_min=tau_em,
            max_coast_window_min=coast_win,
            peak_confirm_delta=peak_delta,
            learning_unit=target_unit,
        )
    else:
        snapshot = LearningStateSnapshot.from_dict(runtime.snapshot.to_dict())
        if snapshot.learning_unit is not None and snapshot.learning_unit != target_unit:
            raise HomeAssistantError(
                f"Existing snapshot learning_unit {snapshot.learning_unit!r} does not match runtime unit {target_unit!r}."
            )
        snapshot.learning_unit = target_unit
        snapshot.coasting.apply_profile_settings(
            runtime.inertia_profile,
            tau_em_min=tau_em,
            max_coast_window_min=coast_win,
            peak_confirm_delta=peak_delta,
        )

    rls = snapshot.hum_rls if is_humidity else snapshot.temp_rls
    coasting = snapshot.coasting
    safety = snapshot.safety
    vent_learner = snapshot.vent_learner
    is_heating_ctrl = is_heating_type(runtime.thermostat_type) and not is_humidity

    init_accepted = coasting.accepted_count
    init_rejected = dict(coasting.rejected_counts)
    init_rls_rejected = rls.rejected_outliers
    init_vent_episodes = vent_learner.total_learned_episodes

    vent_guard = VentilationGuard(
        mode=vent_mode if vent_specs else VENT_MODE_DISABLED,
        sensors=[s for s in vent_sensors if s in vent_specs],
        logic=VENT_LOGIC_ANY if vent_override else str(defaults["vent_logic"]),
        switch_entity=vent_switch if (vent_switch and vent_switch in vent_specs) else None,
        debounce_sec=int(defaults["vent_debounce_sec"]),
        cooldown_min=max(20, int(defaults["vent_cooldown_min"])) if vent_override else int(defaults["vent_cooldown_min"]),
    )
    replay_hass = _ReplayHass()

    device_matcher = _StateMatcher(
        kind="device",
        active_values=device_active_values,
        inactive_values=device_inactive_values,
    )
    vent_matchers: dict[str, _StateMatcher] = {
        veid: _resolve_vent_matcher(veid, vent_sensor_map, vent_open_values, vent_closed_values)
        for veid in vent_specs
    }
    dev_unique = _UniqueValueCollector()
    vent_uniques: dict[str, _UniqueValueCollector] = {
        veid: _UniqueValueCollector() for veid in vent_specs
    }

    has_vent_seed: dict[str, bool] = {veid: False for veid in vent_specs}
    replay_state = _ReplayLoopState(
        is_humidity=is_humidity,
        target_unit=target_unit,
        min_temp=min_temp,
        max_temp=max_temp,
        min_hum=min_hum,
        max_hum=max_hum,
        rls=rls,
        coasting=coasting,
        safety=safety,
        vent_guard=vent_guard,
        replay_hass=replay_hass,
        device_matcher=device_matcher,
        vent_matchers=vent_matchers,
        vent_specs_keys=tuple(vent_specs.keys()),
        cur_vent_states={veid: "off" for veid in vent_specs},
        cur_dev_heating=is_heating_default,
        vent_learner=vent_learner if (is_heating_ctrl and bool(vent_specs)) else None,
        is_heating_controller=is_heating_ctrl,
        vent_cooldown_min=vent_guard.cooldown_min,
        max_coast_window_min=coast_win,
    )

    # 3. Sequential 30-day chunked querying & 1-minute executor replay
    chunk_start = start_dt
    while chunk_start < end_dt:
        if not runtime.is_active_runtime():
            raise HomeAssistantError("Runtime is unloaded or no longer active.")
        chunk_end = min(end_dt, chunk_start + timedelta(days=INFLUXDB_CHUNK_DAYS))
        c_start_ms = int(chunk_start.timestamp() * 1000)
        c_end_ms = int(chunk_end.timestamp() * 1000)
        chunk_minutes = int((chunk_end - chunk_start).total_seconds() // 60)
        if chunk_minutes <= 0:
            break

        # Pre-chunk LOCF seed queries for device & ventilation entities
        seed_dev = await _fetch_pre_chunk_state(client, device_spec, c_start_ms)
        if seed_dev is not None:
            dev_unique.add(seed_dev)
            matched_dev = device_matcher.match(seed_dev)
            if matched_dev is not None:
                replay_state.cur_dev_active = matched_dev
                replay_state.has_dev_seed = True
            if isinstance(seed_dev, str):
                s_low = seed_dev.strip().lower()
                if s_low in _HEATING_STRINGS:
                    replay_state.cur_dev_heating = True
                elif s_low in _COOLING_STRINGS:
                    replay_state.cur_dev_heating = False
        elif not replay_state.has_dev_seed:
            replay_state.cur_dev_active = False

        for veid, vspec in vent_specs.items():
            seed_v = await _fetch_pre_chunk_state(client, vspec, c_start_ms)
            if seed_v is not None:
                vent_uniques[veid].add(seed_v)
                matched_v = vent_matchers[veid].match(seed_v)
                if matched_v is not None:
                    replay_state.cur_vent_states[veid] = "on" if matched_v else "off"
                    has_vent_seed[veid] = True
            elif not has_vent_seed[veid]:
                replay_state.cur_vent_states[veid] = "off"

        # Query aggregated 1-minute sensor series and raw transition events
        temp_map = await _fetch_numeric_chunk(client, temp_spec, c_start_ms, c_end_ms) if temp_spec else {}
        hum_map = await _fetch_numeric_chunk(client, hum_spec, c_start_ms, c_end_ms) if hum_spec else {}
        outdoor_map = await _fetch_numeric_chunk(client, outdoor_spec, c_start_ms, c_end_ms) if outdoor_spec else {}
        dev_events = await _fetch_raw_chunk(client, device_spec, c_start_ms, c_end_ms)
        vent_events: dict[str, list[tuple[int, Any]]] = {
            veid: await _fetch_raw_chunk(client, vspec, c_start_ms, c_end_ms)
            for veid, vspec in vent_specs.items()
        }

        for _, raw_dev in dev_events:
            dev_unique.add(raw_dev)
        for veid, ev_list in vent_events.items():
            for _, raw_v in ev_list:
                vent_uniques[veid].add(raw_v)

        if hasattr(hass, "async_add_executor_job"):
            await hass.async_add_executor_job(
                _replay_chunk_sync,
                replay_state,
                chunk_start,
                chunk_minutes,
                temp_map,
                hum_map,
                outdoor_map,
                dev_events,
                vent_events,
            )
        else:
            _replay_chunk_sync(
                replay_state,
                chunk_start,
                chunk_minutes,
                temp_map,
                hum_map,
                outdoor_map,
                dev_events,
                vent_events,
            )
            await asyncio.sleep(0)

        if not runtime.is_active_runtime():
            raise HomeAssistantError("Runtime is unloaded or no longer active.")

        chunk_start = chunk_end

    total_minutes_scanned = replay_state.total_minutes_scanned
    in_range_minutes = replay_state.in_range_minutes
    skipped_out_of_range_minutes = replay_state.skipped_out_of_range_minutes
    rls_updates = replay_state.rls_updates

    if in_range_minutes == 0:
        warnings.append(
            "Zero minutes fell within the specified indoor temperature/humidity bounds; model parameters remain unchanged."
        )
        existing_snap = runtime.snapshot
        existing_rls = existing_snap.hum_rls if is_humidity else existing_snap.temp_rls
        existing_coasting = existing_snap.coasting
        existing_safety = existing_snap.safety
        recommended = runtime.tuner.compute(
            existing_rls,
            prediction_mode=runtime.prediction_mode,
            dead_time_min=existing_coasting.get_effective_dead_time(now_ts=end_dt.timestamp()),
            baseline=runtime.baseline,
        )
        stage, _ = existing_safety.get_confidence_stage(
            rls_samples=existing_rls.sample_count,
            valid_cycles=existing_coasting.accepted_count,
        )
        applied = False
        rls_updates = 0
        rls_rejected_delta = 0
        accepted_cycles_delta = 0
        rejected_delta: dict[str, int] = {}
        coast_factor = (
            round(existing_coasting.k_afterglow, 4)
            if existing_coasting.inertia_profile in (INERTIA_HIGH_INERTIA, INERTIA_CUSTOM)
            else round(existing_coasting.tau_coast, 4)
        )
        vent_episodes_learned = 0
        vent_rebound_ratio = existing_snap.vent_learner.rebound_ratio
        vent_heat_min_per_c = existing_snap.vent_learner.vent_heat_min_per_c
    else:
        recommended = runtime.tuner.compute(
            rls,
            prediction_mode=runtime.prediction_mode,
            dead_time_min=coasting.get_effective_dead_time(now_ts=end_dt.timestamp()),
            baseline=runtime.baseline,
        )
        stage, _ = safety.get_confidence_stage(
            rls_samples=rls.sample_count,
            valid_cycles=coasting.accepted_count,
        )

        applied = False
        if not dry_run:
            await runtime.async_apply_bootstrapped_snapshot(
                snapshot,
                expected_snapshot_generation=None if reset_existing else start_snap_gen,
                expected_reset_generation=start_reset_gen,
                expected_apply_generation=start_apply_gen,
            )
            applied = True

        rls_rejected_delta = max(0, rls.rejected_outliers - init_rls_rejected)
        accepted_cycles_delta = max(0, coasting.accepted_count - init_accepted)
        rejected_delta = {}
        for k, v in coasting.rejected_counts.items():
            diff = v - init_rejected.get(k, 0)
            if diff > 0:
                rejected_delta[k] = diff

        coast_factor = (
            round(coasting.k_afterglow, 4)
            if coasting.inertia_profile in (INERTIA_HIGH_INERTIA, INERTIA_CUSTOM)
            else round(coasting.tau_coast, 4)
        )
        vent_episodes_learned = max(
            0, vent_learner.total_learned_episodes - init_vent_episodes
        )
        vent_rebound_ratio = vent_learner.rebound_ratio
        vent_heat_min_per_c = vent_learner.vent_heat_min_per_c

    discovered_states: dict[str, Any] = {
        "device": {
            "entity_id": device_eid,
            "measurement": device_spec.measurement,
            "field": device_spec.field,
            "unique_values": dev_unique.values(),
            "applied_active_values": device_matcher.applied_active_summary(),
            "applied_inactive_values": device_matcher.applied_inactive_summary(),
        },
        "ventilation": {
            veid: {
                "measurement": vspec.measurement,
                "field": vspec.field,
                "unique_values": vent_uniques[veid].values(),
                "applied_active_values": vent_matchers[veid].applied_active_summary(),
                "applied_inactive_values": vent_matchers[veid].applied_inactive_summary(),
            }
            for veid, vspec in vent_specs.items()
        },
    }

    return {
        "applied": applied,
        "dry_run": dry_run,
        "period_days": days,
        "total_minutes_scanned": total_minutes_scanned,
        "in_range_minutes": in_range_minutes,
        "skipped_out_of_range_minutes": skipped_out_of_range_minutes,
        "discovered_states": discovered_states,
        "rls_updates": rls_updates,
        "rls_rejected_outliers": rls_rejected_delta,
        "accepted_cycles": accepted_cycles_delta,
        "rejected_cycles": rejected_delta,
        "learned_coast_factor": coast_factor,
        "recommended_kp": round(recommended.kp, 4),
        "recommended_ki": round(recommended.ki, 4),
        "recommended_ke": round(recommended.ke, 4),
        "confidence_tier": stage.value,
        "vent_episodes_learned": vent_episodes_learned,
        "vent_rebound_ratio": (
            round(vent_rebound_ratio, 4) if vent_rebound_ratio is not None else None
        ),
        "vent_heat_min_per_c": (
            round(vent_heat_min_per_c, 3) if vent_heat_min_per_c is not None else None
        ),
        "warnings": warnings,
    }
