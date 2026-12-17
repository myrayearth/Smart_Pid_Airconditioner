"""Pure-Python ventilation thermodynamics learner for heating recovery."""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
import math
import time
from typing import Any

from .ventilation import VentState

_PEAK_CONFIRM_EPSILON = 1e-5
_MAX_HISTORY = 30
_MIN_BUCKET_SAMPLES = 3
_DEFAULT_PHYSICS_MIN_PER_C = 20.0
_MAX_HEAT_MIN = 180.0


class VentLearnPhase(str, Enum):
    """State machine phases for post-ventilation thermal recovery learning."""

    IDLE = "idle"
    VENTILATING = "ventilating"
    OBSERVING_RECOVERY = "observing_recovery"


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _is_finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _duration_bucket(vent_minutes: float) -> str:
    if vent_minutes <= 10.0:
        return "short"
    if vent_minutes <= 25.0:
        return "medium"
    return "long"


def _delta_band(delta_io: float) -> str:
    band = int(math.floor(float(delta_io) / 5.0) * 5)
    return f"delta_{band}"


def _joint_key(dur_bucket: str, delta_band: str) -> str:
    return f"{dur_bucket}:{delta_band}"


def _ewma(
    current: float | None, count: int, sample: float, alpha: float = 0.25
) -> tuple[float, int]:
    if count <= 0 or current is None:
        return float(sample), 1
    return (1.0 - alpha) * float(current) + alpha * float(sample), count + 1


def _update_bucket(
    buckets: dict[str, dict[str, Any]],
    key: str,
    sample: float,
    alpha: float,
) -> None:
    entry = buckets.get(key)
    if isinstance(entry, dict) and _is_finite(entry.get("ewma")) and int(entry.get("count", 0)) > 0:
        prev_val = float(entry["ewma"])
        prev_cnt = int(entry["count"])
    else:
        prev_val = None
        prev_cnt = 0
    new_val, new_cnt = _ewma(prev_val, prev_cnt, sample, alpha=alpha)
    buckets[key] = {"ewma": round(new_val, 5), "count": new_cnt}


def _clean_bucket_dict(raw: Any) -> dict[str, dict[str, Any]]:
    cleaned: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, Mapping):
        return cleaned
    for key, val in raw.items():
        if not isinstance(key, str) or not isinstance(val, Mapping):
            continue
        ewma_val = val.get("ewma")
        cnt_val = val.get("count")
        if _is_finite(ewma_val) and isinstance(cnt_val, (int, float)) and int(cnt_val) > 0:
            cleaned[key] = {"ewma": float(ewma_val), "count": int(cnt_val)}
    return cleaned


class VentilationThermalLearner:
    """Learns ventilation heat drop, natural rebound ratio, and active recovery heating rate."""

    def __init__(
        self,
        *,
        ewma_alpha: float = 0.25,
        peak_confirm_delta: float = 0.1,
    ) -> None:
        self.ewma_alpha: float = _clamp(ewma_alpha, 0.05, 0.9)
        self.peak_confirm_delta: float = max(0.05, float(peak_confirm_delta))

        # Track A (passive natural rebound & cooling rate)
        self.rebound_ratio: float | None = None
        self.passive_rebound_count: int = 0
        self.duration_buckets: dict[str, dict[str, Any]] = {}
        self.joint_buckets: dict[str, dict[str, Any]] = {}
        self.vent_drop_rate_per_delta: float | None = None
        self.vent_drop_rate_count: int = 0

        # Track B (active heating recovery rate & prediction error)
        self.vent_heat_min_per_c: float | None = None
        self.active_recovery_count: int = 0
        self.delta_heat_buckets: dict[str, dict[str, Any]] = {}
        self.recovery_mae: float | None = None
        self.recovery_signed_error: float | None = None
        self.recovery_error_count: int = 0

        self.rejected_counts: dict[str, int] = {}
        self.history: list[dict[str, Any]] = []
        self.last_episode_summary: dict[str, Any] | None = None

        # Transient state
        self.phase: VentLearnPhase = VentLearnPhase.IDLE
        self._last_normal_temp: float | None = None
        self._last_normal_outdoor: float | None = None
        self._last_normal_target: float | None = None
        self._clear_episode_state()

    @property
    def total_learned_episodes(self) -> int:
        """Total number of accepted Track A + Track B episodes."""
        return self.passive_rebound_count + self.active_recovery_count

    def _clear_episode_state(self) -> None:
        self._t_pre: float | None = None
        self._t_out: float | None = None
        self._delta_io: float | None = None
        self._target_at_vent: float | None = None
        self._vent_minutes: float = 0.0
        self._t_min_vent: float | None = None
        self._t_close: float | None = None
        self._t_drop: float = 0.0
        self._active_plan: dict[str, Any] | None = None
        self._obs_minutes: float = 0.0
        self._saw_cooldown: bool = False
        self._heat_active_minutes: float = 0.0
        self._heat_was_active: bool = False
        self._post_heat_minutes: float = 0.0
        self._t_peak_recovery: float | None = None
        self._stagnation_minutes: float = 0.0
        self._reversal_step: int = 0
        self._reversal_anchor: float | None = None

    def abort_to_idle(self, reason: str | None = None) -> None:
        """Abort any active ventilation/recovery episode and return to IDLE."""
        if reason:
            self.rejected_counts[reason] = self.rejected_counts.get(reason, 0) + 1
        self._clear_episode_state()
        self.phase = VentLearnPhase.IDLE

    def get_active_recovery_plan(self) -> dict[str, Any] | None:
        """Return active recovery plan with elapsed and remaining heating minutes."""
        if self.phase != VentLearnPhase.OBSERVING_RECOVERY or self._active_plan is None:
            return None
        plan = dict(self._active_plan)
        rec_min = float(plan.get("recommended_heat_min", 0.0))
        elapsed = round(self._heat_active_minutes, 2)
        remaining = round(max(0.0, rec_min - self._heat_active_minutes), 1)
        plan["elapsed_heat_min"] = elapsed
        plan["remaining_heat_min"] = remaining
        return plan

    def predict_rebound(
        self,
        t_drop: float,
        vent_minutes: float,
        delta_io: float | None = None,
    ) -> tuple[float, float]:
        """Predict natural post-ventilation rebound (°C) and return (expected_rebound_c, ratio)."""
        drop = max(0.0, float(t_drop))
        dur = _duration_bucket(max(0.0, float(vent_minutes)))
        ratio: float | None = None

        if delta_io is not None and math.isfinite(delta_io):
            j_entry = self.joint_buckets.get(_joint_key(dur, _delta_band(float(delta_io))))
            if isinstance(j_entry, Mapping) and int(j_entry.get("count", 0)) >= _MIN_BUCKET_SAMPLES:
                ratio = float(j_entry["ewma"])

        if ratio is None:
            d_entry = self.duration_buckets.get(dur)
            if isinstance(d_entry, Mapping) and int(d_entry.get("count", 0)) >= _MIN_BUCKET_SAMPLES:
                ratio = float(d_entry["ewma"])

        if (
            ratio is None
            and self.passive_rebound_count >= _MIN_BUCKET_SAMPLES
            and self.rebound_ratio is not None
        ):
            ratio = float(self.rebound_ratio)

        if ratio is None:
            ratio = _clamp(0.70 * math.exp(-max(0.0, float(vent_minutes)) / 45.0), 0.15, 0.75)

        ratio = _clamp(ratio, 0.0, 0.95)
        return round(drop * ratio, 4), round(ratio, 4)

    def predict_recovery_heating(
        self,
        t_pre: float,
        t_close: float,
        t_out: float | None,
        target_temp: float | None,
        vent_minutes: float,
        *,
        rls_rate: float | None = None,
        rls_loss: float | None = None,
        coast_pred: float = 0.0,
    ) -> dict[str, Any]:
        """Compute expected natural rebound, net deficit, and recommended heating duration (min)."""
        _ = coast_pred
        t_pre_f = float(t_pre)
        t_close_f = float(t_close)
        t_out_f = float(t_out) if _is_finite(t_out) else None
        delta_io = (t_pre_f - t_out_f) if t_out_f is not None else None
        t_drop = max(0.0, t_pre_f - t_close_f)
        t_ref = (
            min(t_pre_f, float(target_temp))
            if _is_finite(target_temp)
            else t_pre_f
        )

        expected_rebound_c, ratio = self.predict_rebound(t_drop, vent_minutes, delta_io)
        expected_rebound_temp = t_close_f + expected_rebound_c
        net_deficit_c = max(0.0, t_ref - expected_rebound_temp)

        source = "physics_fallback"
        min_per_c = _DEFAULT_PHYSICS_MIN_PER_C
        if (
            self.active_recovery_count >= _MIN_BUCKET_SAMPLES
            and self.vent_heat_min_per_c is not None
        ):
            chosen: float | None = None
            if delta_io is not None:
                band_entry = self.delta_heat_buckets.get(_delta_band(delta_io))
                if (
                    isinstance(band_entry, Mapping)
                    and int(band_entry.get("count", 0)) >= _MIN_BUCKET_SAMPLES
                ):
                    chosen = float(band_entry["ewma"])
            min_per_c = _clamp(
                chosen if chosen is not None else self.vent_heat_min_per_c,
                2.0,
                _MAX_HEAT_MIN,
            )
            source = "learned"
        elif _is_finite(rls_rate) and float(rls_rate) > 0.0:
            loss_val = float(rls_loss) if _is_finite(rls_loss) and float(rls_loss) > 0.0 else 0.0
            eff_delta = max(0.0, delta_io if delta_io is not None else 10.0)
            net_rate = max(0.005, float(rls_rate) - loss_val * eff_delta)
            min_per_c = _clamp(1.0 / net_rate, 2.0, _MAX_HEAT_MIN)
            source = "rls_fallback"

        recommended_heat_min = round(_clamp(net_deficit_c * min_per_c, 0.0, _MAX_HEAT_MIN), 1)
        return {
            "t_pre": round(t_pre_f, 3),
            "t_close": round(t_close_f, 3),
            "t_out": round(t_out_f, 3) if t_out_f is not None else None,
            "delta_io": round(delta_io, 3) if delta_io is not None else None,
            "vent_minutes": round(float(vent_minutes), 1),
            "t_drop": round(t_drop, 3),
            "rebound_ratio": round(ratio, 4),
            "expected_rebound_c": round(expected_rebound_c, 3),
            "expected_rebound_temp": round(expected_rebound_temp, 3),
            "target_ref": round(t_ref, 3),
            "net_deficit_c": round(net_deficit_c, 3),
            "min_per_c": round(min_per_c, 3),
            "recommended_heat_min": recommended_heat_min,
            "source": source,
        }

    def step(
        self,
        *,
        vent_state: VentState | str,
        indoor_temp: float | None,
        outdoor_temp: float | None,
        target_temp: float | None,
        is_heating_mode: bool,
        is_heating_active: bool,
        u_effort: float,
        dt_min: float = 1.0,
        cooldown_min: int = 20,
        max_coast_window_min: float = 45.0,
        manual_override: bool = False,
        device_unavailable: bool = False,
        solar_rising_active: bool = False,
        rls_rate: float | None = None,
        rls_loss: float | None = None,
        coast_pred: float = 0.0,
        now_ts: float | None = None,
    ) -> bool:
        """Advance ventilation thermodynamics learner by dt_min; return True when an episode finishes."""
        ts = time.time() if now_ts is None else float(now_ts)
        dt = max(0.01, float(dt_min))
        vstate = vent_state.value if isinstance(vent_state, VentState) else str(vent_state)
        temp_ok = _is_finite(indoor_temp)
        out_val = float(outdoor_temp) if _is_finite(outdoor_temp) else None
        tgt_val = float(target_temp) if _is_finite(target_temp) else None
        effort = _clamp(u_effort, 0.0, 1.0)

        if self.phase == VentLearnPhase.IDLE:
            if vstate == VentState.NORMAL.value and temp_ok:
                self._last_normal_temp = float(indoor_temp)
                self._last_normal_outdoor = out_val
                self._last_normal_target = tgt_val
                return False

            if (
                vstate == VentState.VENTILATING.value
                and is_heating_mode
                and not manual_override
                and not device_unavailable
                and temp_ok
            ):
                cur_temp = float(indoor_temp)
                self._t_pre = (
                    self._last_normal_temp
                    if self._last_normal_temp is not None
                    else cur_temp
                )
                self._t_out = (
                    self._last_normal_outdoor
                    if self._last_normal_outdoor is not None
                    else out_val
                )
                self._delta_io = (
                    (self._t_pre - self._t_out) if self._t_out is not None else None
                )
                self._target_at_vent = (
                    self._last_normal_target
                    if self._last_normal_target is not None
                    else tgt_val
                )
                self._vent_minutes = dt
                self._t_min_vent = cur_temp
                self.phase = VentLearnPhase.VENTILATING
            return False

        if self.phase == VentLearnPhase.VENTILATING:
            if not is_heating_mode:
                self.abort_to_idle(None)
                return False
            if manual_override:
                self.abort_to_idle("manual_override")
                return False
            if device_unavailable or not temp_ok:
                self.abort_to_idle("device_unavailable")
                return False

            cur_temp = float(indoor_temp)
            if vstate == VentState.VENTILATING.value:
                self._vent_minutes += dt
                self._t_min_vent = (
                    cur_temp if self._t_min_vent is None else min(self._t_min_vent, cur_temp)
                )
                if self._target_at_vent is None and tgt_val is not None:
                    self._target_at_vent = tgt_val
                return False

            # Window closed -> transition to OBSERVING_RECOVERY (or discard noise)
            assert self._t_pre is not None
            t_close = (
                min(cur_temp, self._t_min_vent)
                if self._t_min_vent is not None
                else cur_temp
            )
            t_drop = max(0.0, self._t_pre - t_close)
            if self._vent_minutes < 2.0 or t_drop < 0.2:
                self.abort_to_idle(None)
                if vstate == VentState.NORMAL.value:
                    self._last_normal_temp = cur_temp
                    self._last_normal_outdoor = out_val
                    self._last_normal_target = tgt_val
                return False

            eff_target = tgt_val if tgt_val is not None else self._target_at_vent
            plan = self.predict_recovery_heating(
                t_pre=self._t_pre,
                t_close=t_close,
                t_out=self._t_out,
                target_temp=eff_target,
                vent_minutes=self._vent_minutes,
                rls_rate=rls_rate,
                rls_loss=rls_loss,
                coast_pred=coast_pred,
            )
            self._t_close = t_close
            self._t_drop = t_drop
            self._active_plan = dict(plan)
            self.last_episode_summary = dict(plan)
            self.phase = VentLearnPhase.OBSERVING_RECOVERY
            self._obs_minutes = dt
            self._saw_cooldown = vstate == VentState.POST_CLOSE_COOLDOWN.value
            if is_heating_active and effort > 0.0:
                self._heat_active_minutes = effort * dt
                self._heat_was_active = True
            else:
                self._heat_active_minutes = 0.0
                self._heat_was_active = False
            self._post_heat_minutes = 0.0
            self._t_peak_recovery = cur_temp
            self._stagnation_minutes = 0.0
            self._reversal_step = 0
            self._reversal_anchor = None
            return False

        # VentLearnPhase.OBSERVING_RECOVERY
        if vstate == VentState.VENTILATING.value:
            self.abort_to_idle("reventilation")
            return False
        if manual_override:
            self.abort_to_idle("manual_override")
            return False
        if device_unavailable or not temp_ok:
            self.abort_to_idle("device_unavailable")
            return False
        if not is_heating_mode:
            self.abort_to_idle(None)
            return False

        cur_temp = float(indoor_temp)
        assert self._t_pre is not None and self._t_close is not None

        if solar_rising_active and self._active_plan is not None:
            expected_reb_temp = float(
                self._active_plan.get("expected_rebound_temp", self._t_close)
            )
            if self._heat_was_active or is_heating_active:
                expected_bound = max(
                    self._t_pre,
                    self._target_at_vent if self._target_at_vent is not None else self._t_pre,
                    expected_reb_temp,
                )
            else:
                expected_bound = expected_reb_temp
            if cur_temp > expected_bound + 0.5:
                self.abort_to_idle("solar_gain_contamination")
                return False

        self._obs_minutes += dt
        if vstate == VentState.POST_CLOSE_COOLDOWN.value:
            self._saw_cooldown = True

        max_obs_window = max(float(cooldown_min), 30.0)
        coast_ext = max(5.0, float(max_coast_window_min))

        if is_heating_active and effort > 0.0:
            self._heat_active_minutes += effort * dt
            self._heat_was_active = True
            self._post_heat_minutes = 0.0
            if self._t_peak_recovery is None or cur_temp > self._t_peak_recovery:
                self._t_peak_recovery = cur_temp
            self._stagnation_minutes = 0.0
            self._reversal_step = 0
            self._reversal_anchor = None
            return False

        # Heating is OFF during this tick
        if self._heat_was_active:
            self._post_heat_minutes += dt

        peak_confirmed = False
        if self._t_peak_recovery is None or cur_temp > self._t_peak_recovery:
            grew = (
                self._t_peak_recovery is not None
                and (cur_temp - self._t_peak_recovery) > 1e-4
            )
            self._t_peak_recovery = cur_temp
            self._reversal_step = 0
            self._reversal_anchor = None
            self._stagnation_minutes = 0.0 if grew else (self._stagnation_minutes + dt)
        else:
            self._stagnation_minutes += dt
            drop_from_peak = self._t_peak_recovery - cur_temp
            if self._reversal_step == 0:
                if drop_from_peak + _PEAK_CONFIRM_EPSILON >= self.peak_confirm_delta:
                    self._reversal_step = 1
                    self._reversal_anchor = cur_temp
            elif self._reversal_anchor is not None:
                step_drop = self._reversal_anchor - cur_temp
                if step_drop + _PEAK_CONFIRM_EPSILON >= self.peak_confirm_delta:
                    peak_confirmed = True
                elif drop_from_peak < self.peak_confirm_delta * 0.5:
                    self._reversal_step = 0
                    self._reversal_anchor = None

        cooldown_finished = self._saw_cooldown and vstate == VentState.NORMAL.value

        # Track A: Pure passive natural rebound
        if self._heat_active_minutes < 1.0:
            done_a = (
                (peak_confirmed and self._obs_minutes >= 2.0)
                or self._stagnation_minutes >= 15.0
                or (cooldown_finished and self._obs_minutes >= 2.0)
                or self._obs_minutes >= max_obs_window
            )
            if not done_a:
                return False
            self._finalize_track_a(ts=ts)
            if vstate == VentState.NORMAL.value:
                self._last_normal_temp = cur_temp
                self._last_normal_outdoor = out_val
                self._last_normal_target = tgt_val
            return True

        # Intermediate short heating pulse (1.0 <= heat_active_minutes < 2.0)
        if self._heat_active_minutes < 2.0:
            done_short = (
                (peak_confirmed and self._post_heat_minutes >= 2.0)
                or self._stagnation_minutes >= 15.0
                or self._post_heat_minutes >= coast_ext
                or self._obs_minutes >= max_obs_window + coast_ext
            )
            if done_short:
                self.abort_to_idle("short_recovery_run")
            return False

        # Track B: Active heating recovery
        done_b = (
            (peak_confirmed and self._post_heat_minutes >= 2.0)
            or self._post_heat_minutes >= coast_ext
            or self._obs_minutes >= max_obs_window + coast_ext
        )
        if not done_b:
            return False

        self._finalize_track_b(ts=ts)
        if vstate == VentState.NORMAL.value:
            self._last_normal_temp = cur_temp
            self._last_normal_outdoor = out_val
            self._last_normal_target = tgt_val
        return True

    def _finalize_track_a(self, *, ts: float) -> None:
        assert self._t_close is not None
        peak = self._t_peak_recovery if self._t_peak_recovery is not None else self._t_close
        obs_rebound = max(0.0, peak - self._t_close)
        obs_ratio = _clamp(obs_rebound / max(1e-6, self._t_drop), 0.0, 0.95)

        self.rebound_ratio, self.passive_rebound_count = _ewma(
            self.rebound_ratio, self.passive_rebound_count, obs_ratio, alpha=self.ewma_alpha
        )
        dur = _duration_bucket(self._vent_minutes)
        _update_bucket(self.duration_buckets, dur, obs_ratio, self.ewma_alpha)

        if self._delta_io is not None:
            band = _delta_band(self._delta_io)
            _update_bucket(
                self.joint_buckets, _joint_key(dur, band), obs_ratio, self.ewma_alpha
            )
            drop_rate = self._t_drop / (
                max(1.0, self._vent_minutes) * max(1.0, self._delta_io)
            )
            self.vent_drop_rate_per_delta, self.vent_drop_rate_count = _ewma(
                self.vent_drop_rate_per_delta,
                self.vent_drop_rate_count,
                drop_rate,
                alpha=self.ewma_alpha,
            )

        summary = dict(self._active_plan or {})
        summary.update(
            {
                "track": "A",
                "ts": ts,
                "t_peak_recovery": round(peak, 3),
                "obs_rebound_c": round(obs_rebound, 3),
                "obs_rebound_ratio": round(obs_ratio, 4),
                "heat_active_minutes": round(self._heat_active_minutes, 2),
            }
        )
        self.last_episode_summary = summary
        self.history.append(summary)
        if len(self.history) > _MAX_HISTORY:
            self.history = self.history[-_MAX_HISTORY:]

        self._clear_episode_state()
        self.phase = VentLearnPhase.IDLE

    def _finalize_track_b(self, *, ts: float) -> None:
        assert self._t_close is not None
        peak = self._t_peak_recovery if self._t_peak_recovery is not None else self._t_close
        est_rebound, _ = self.predict_rebound(self._t_drop, self._vent_minutes, self._delta_io)
        est_rebound_temp = self._t_close + est_rebound
        heat_contribution = max(0.1, peak - est_rebound_temp)
        sample_min_per_c = _clamp(
            self._heat_active_minutes / heat_contribution, 2.0, _MAX_HEAT_MIN
        )

        self.vent_heat_min_per_c, self.active_recovery_count = _ewma(
            self.vent_heat_min_per_c,
            self.active_recovery_count,
            sample_min_per_c,
            alpha=self.ewma_alpha,
        )
        if self._delta_io is not None:
            _update_bucket(
                self.delta_heat_buckets,
                _delta_band(self._delta_io),
                sample_min_per_c,
                self.ewma_alpha,
            )

        target_ref = float(
            (self._active_plan or {}).get(
                "target_ref", self._t_pre if self._t_pre is not None else peak
            )
        )
        signed_err = peak - target_ref
        abs_err = abs(signed_err)
        n = self.recovery_error_count
        self.recovery_mae = (
            abs_err
            if (n <= 0 or self.recovery_mae is None)
            else ((self.recovery_mae * n + abs_err) / (n + 1))
        )
        self.recovery_signed_error = (
            signed_err
            if (n <= 0 or self.recovery_signed_error is None)
            else ((self.recovery_signed_error * n + signed_err) / (n + 1))
        )
        self.recovery_error_count = n + 1

        summary = dict(self._active_plan or {})
        summary.update(
            {
                "track": "B",
                "ts": ts,
                "t_peak_recovery": round(peak, 3),
                "est_rebound_temp": round(est_rebound_temp, 3),
                "heat_contribution_c": round(heat_contribution, 3),
                "heat_active_minutes": round(self._heat_active_minutes, 2),
                "sample_min_per_c": round(sample_min_per_c, 3),
                "recovery_error": round(signed_err, 3),
            }
        )
        self.last_episode_summary = summary
        self.history.append(summary)
        if len(self.history) > _MAX_HISTORY:
            self.history = self.history[-_MAX_HISTORY:]

        self._clear_episode_state()
        self.phase = VentLearnPhase.IDLE

    def to_dict(self) -> dict[str, Any]:
        """Serialize persisted ventilation learning state."""
        return {
            "ewma_alpha": self.ewma_alpha,
            "peak_confirm_delta": self.peak_confirm_delta,
            "rebound_ratio": round(self.rebound_ratio, 5) if self.rebound_ratio is not None else None,
            "passive_rebound_count": self.passive_rebound_count,
            "duration_buckets": {k: dict(v) for k, v in self.duration_buckets.items()},
            "joint_buckets": {k: dict(v) for k, v in self.joint_buckets.items()},
            "vent_drop_rate_per_delta": (
                round(self.vent_drop_rate_per_delta, 6)
                if self.vent_drop_rate_per_delta is not None
                else None
            ),
            "vent_drop_rate_count": self.vent_drop_rate_count,
            "vent_heat_min_per_c": (
                round(self.vent_heat_min_per_c, 4)
                if self.vent_heat_min_per_c is not None
                else None
            ),
            "active_recovery_count": self.active_recovery_count,
            "delta_heat_buckets": {k: dict(v) for k, v in self.delta_heat_buckets.items()},
            "recovery_mae": round(self.recovery_mae, 4) if self.recovery_mae is not None else None,
            "recovery_signed_error": (
                round(self.recovery_signed_error, 4)
                if self.recovery_signed_error is not None
                else None
            ),
            "recovery_error_count": self.recovery_error_count,
            "rejected_counts": dict(self.rejected_counts),
            "history": [dict(h) for h in self.history[-_MAX_HISTORY:]],
            "last_episode_summary": (
                dict(self.last_episode_summary)
                if isinstance(self.last_episode_summary, Mapping)
                else None
            ),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> VentilationThermalLearner:
        """Deserialize persisted ventilation learning state with backwards compatibility."""
        if not isinstance(data, Mapping):
            return cls()
        alpha_raw = data.get("ewma_alpha", 0.25)
        peak_raw = data.get("peak_confirm_delta", 0.1)
        obj = cls(
            ewma_alpha=float(alpha_raw) if _is_finite(alpha_raw) else 0.25,
            peak_confirm_delta=float(peak_raw) if _is_finite(peak_raw) else 0.1,
        )
        rr = data.get("rebound_ratio")
        obj.rebound_ratio = _clamp(float(rr), 0.0, 0.95) if _is_finite(rr) else None
        obj.passive_rebound_count = max(0, int(data.get("passive_rebound_count", 0) or 0))
        obj.duration_buckets = _clean_bucket_dict(data.get("duration_buckets"))
        obj.joint_buckets = _clean_bucket_dict(data.get("joint_buckets"))

        dr = data.get("vent_drop_rate_per_delta")
        obj.vent_drop_rate_per_delta = float(dr) if _is_finite(dr) and float(dr) >= 0.0 else None
        obj.vent_drop_rate_count = max(0, int(data.get("vent_drop_rate_count", 0) or 0))

        hm = data.get("vent_heat_min_per_c")
        obj.vent_heat_min_per_c = (
            _clamp(float(hm), 2.0, _MAX_HEAT_MIN) if _is_finite(hm) else None
        )
        obj.active_recovery_count = max(0, int(data.get("active_recovery_count", 0) or 0))
        obj.delta_heat_buckets = _clean_bucket_dict(data.get("delta_heat_buckets"))

        mae = data.get("recovery_mae")
        obj.recovery_mae = float(mae) if _is_finite(mae) and float(mae) >= 0.0 else None
        se = data.get("recovery_signed_error")
        obj.recovery_signed_error = float(se) if _is_finite(se) else None
        obj.recovery_error_count = max(0, int(data.get("recovery_error_count", 0) or 0))

        rej_raw = data.get("rejected_counts")
        if isinstance(rej_raw, Mapping):
            obj.rejected_counts = {
                str(k): int(v)
                for k, v in rej_raw.items()
                if isinstance(k, str) and isinstance(v, (int, float)) and int(v) >= 0
            }
        hist_raw = data.get("history")
        if isinstance(hist_raw, list):
            obj.history = [dict(h) for h in hist_raw[-_MAX_HISTORY:] if isinstance(h, Mapping)]
        last_raw = data.get("last_episode_summary")
        if isinstance(last_raw, Mapping):
            obj.last_episode_summary = dict(last_raw)
        return obj
