# Changelog

모든 주요 변경사항은 이 파일에 기록됩니다.
버전 규칙:
- **메이저 업데이트**: `0.1` 단위 증가, 마이너(패치) 버전은 `0`으로 초기화 (예: `0.1.2` -> `0.2.0`)
- **마이너 기능 업데이트 / 버그 픽스**: `0.0.1` 단위 증가 (예: `0.1.2` -> `0.1.3`)

---

## [0.7.6]

- AI 분석 전용 모듈(`ai_analysis.py`)을 분리해 HA Recorder 7일 이력의 결정론적 집계(최근성 가중치 재정규화, 지연반응/일사/환기/비난방 급상승/결측/보호/수동조작/PWM 제약 분리, 외기×목표 버킷 비교, D-1 단발성 판별, 설정 변경 경계 분리, 허용 PID 경계 및 적용 게이트 산출)를 파이썬으로 처리하도록 구현했습니다.
- `ai_support_enabled`가 활성화된 비습도 컨트롤러에서만 동작·노출되는 `smart_pid_airconditioner.get_ai_analysis` 액션, `ai_analysis_summary` 진단 센서 및 진단 데이터(`ai_analysis`)를 추가했습니다.
- `OptionsFlow` AI 프롬프트, `docs/t3-ai-tuning-prompt.md` 및 T3 일일 분석 스케줄 프롬프트를 `get_ai_analysis` 1회 조회 후 정성 판단·추천 중심으로 경량화했습니다.

## [0.7.5]

- 외부 AI의 SIMC 성향 또는 P·I·D 추천을 제출하는 HA 액션과 적용 스위치 두 개를 추가했습니다.
- 추천의 유효 기간, 중복, 기준 설정, 게인 범위를 검사하고, 적용 결과와 평가를 진단에 표시합니다.
- N100 T3 Code 스케줄 프롬프트와 HA 액션 예제를 추가했습니다.

## [0.7.4]

- 추천 PID 자동 적용 스위치를 추가했습니다. 자동제어에서 평가를 거친 P·I·D를 적용하며 기본값은 꺼짐입니다.
- 추천 게인과 실제 적용 게인, 환기 학습 건수와 표본 충족률을 진단에 표시합니다.
- 자동제어 모드의 이름과 선택지 문구를 정리했습니다.

## [0.7.3]

- 일출 절약 모드의 고정 시각을 Home 위치 기준 일출·일몰 오프셋으로 교체했습니다. 기본 구간은 일출 60분 후부터 일몰 60분 전까지입니다.
- 난방 기기의 오프셋을 숫자 엔티티로 설정하고, 통합 로드 시 이전 시각 엔티티를 정리합니다.

## [0.7.2] - 2026-12-17

### Added & Improved
- **MIT 라이선스 및 로컬 브랜드 아이콘 추가 (`LICENSE`, `brand/icon.png`, `brand/icon@2x.png`)**:
  - 저장소 루트에 MIT `LICENSE` 파일을 추가하고 GitHub 저장소 토픽을 설정했습니다.
  - Home Assistant 로컬 브랜드 규격(`256×256`, `512×512`)에 맞는 `brand/icon.png`, `brand/icon@2x.png` 아이콘을 추가했습니다.
- **매니페스트 카테고리 및 전체 HACS CI 검증 복원 (`manifest.json`, `.github/workflows/*.yml`)**:
  - `manifest.json`에 `"categories": ["climate"]`를 추가했습니다.
  - `validate.yml`·`release.yml`에서 임시 `skip_hacs` 예외를 제거해 브랜치 푸시와 릴리스 모두 HACS 전체 검증(`10/10`)·`hassfest`·`pytest`를 통과하도록 복원했습니다.

---

## [0.7.1] - 2026-12-17

### Fixed
- `strings.json`, `translations/ko.json`, `translations/en.json`의 `services.bootstrap_from_influxdb.fields.ventilation_sensor_map.description`에서 Hassfest 번역 플레이스홀더 검사를 실패시키던 중괄호(`{...}`) 예제를 일반 설명 문구로 교체했습니다.
- `manifest.json`에 `issue_tracker` 항목을 추가하고, 사용자 정의 저장소 릴리스 워크플로(`release.yml`)가 HACS 기본 스토어 등록 전용 체크(`brands`, `license`, `topics`)로 차단되지 않도록 `validate.yml` 호출 시 `skip_hacs: true`를 전달하면서 `hassfest`와 `pytest` 검증은 계속 필수로 유지했습니다.

---

## [0.7.0] - 2026-12-17

### Added & Improved
- **난방 전용 환기 열역학 학습 엔진 (`VentilationThermalLearner`) 추가 (`vent_learner.py`, `storage.py`, `runtime.py`)**:
  - 난방(`heater` / `heat_cool` 난방 방향) 컨트롤러에서 환기 전 온도·실외 온도·실내외 온도차(`ΔT`)·환기 중 온도 하락량·환기 후 자연 복귀 상승량(트랙 A) 및 난방 동반 복구 시간(트랙 B)을 1분 주기로 추적·학습합니다.
  - 환기 지속시간 버킷(`short` / `medium` / `long`) 및 실내외 온도차 5°C 밴드별 자연 복귀율과 순 열손실 1°C당 필요 난방 시간(`vent_heat_min_per_c`)을 EWMA로 학습하고, 환기 종료 시 예상 자연 복귀 온도 및 추천 필요 난방 시간(`recommended_heat_min`)을 산출합니다.
  - 구버전 `.storage` 스냅샷(`vent_learner` 키 누락)에 대한 하위 호환 복원과 재환기·수동 조작·통신 두절·일사 급등 오염 방어를 포함했습니다.
- **환기 복구 자동 제어 스위치 및 조기 과열 억제 (`switch.py`, `climate.py`, `const.py`)**:
  - 난방 컨트롤러에 `환기 복구 자동 제어`(`vent_recovery_control`, 기본값 `OFF`) 설정 스위치를 추가했습니다.
  - `adaptive_auto` 모드 + 스위치 `ON` + 유효 에피소드 3건 이상일 때 추천 난방 시간을 소진하거나 예상 자연 복귀만으로 목표에 도달 가능하면 PWM/Section 0 조기 종료로 환기 직후 과잉 난방을 억제합니다.
- **진단 속성 · InfluxDB 이력 학습 · 번역 동기화 (`sensor.py`, `influxdb_bootstrap.py`, `strings.json`, `translations/*.json`)**:
  - `SmartPIDVentilationStateSensor`에 `vent_learn_phase`, `vent_learned_episodes`, `vent_rebound_ratio`, `vent_heat_min_per_c`, `last_vent_drop_c`, `last_vent_delta_io_c`, `last_expected_rebound_temp`, `recommended_vent_heat_min`, `remaining_vent_heat_min` 속성과 `get_diagnostics_data()["ventilation_learning"]` 출력을 추가했습니다.
  - `bootstrap_from_influxdb` 서비스가 과거 환기 이력을 재생하여 `vent_episodes_learned`, `vent_rebound_ratio`, `vent_heat_min_per_c`를 사전 학습·반환하도록 연동하고 `strings.json`·`ko.json`·`en.json` 번역을 동기화했습니다.

---

## [0.6.9] - 2026-12-15

- 스위치 PWM 모드 실시간 학습의 제어 입력(`u_effort`)을 실제 스위치 ON/OFF 기준(`1.0`/`0.0`)으로 통일해 InfluxDB 이력 학습과 일치시켰습니다.
- 5개 표본 기반 RLS 1분 온도·습도 변화율 계산에서 실제 경과 간격(`4분`)을 반영하도록 수정했습니다.
- 학습 초기화 및 이력 스냅샷 적용 시 저장 성공 후에만 메모리 상태와 적용 게인을 교체하도록 원자성과 락 직렬화를 보장했습니다.
- 설정 항목 로딩 중 `CancelledError` 취소가 발생해도 타이머·부트스트랩 태스크·기기 소유권을 완전히 회수하도록 보완했습니다.
- 스위치 PWM 진단 속성에 주기 내 실제 누적 가동 시간(`pwm_actual_on_time`)과 실제 가동 비율(`pwm_actual_duty_cycle`)을 추가해 요청 듀티(`pwm_duty_cycle`)와 구분했습니다.
- 내부 중복 온도 변환 별칭(`_convert_temperature_to_celsius`)을 제거하고, 릴리스 워크플로우가 태그 검증(`validate.yml`) 통과 후 안전한 태그 검증과 함께 실행되도록 보강했습니다.

---

## [0.6.8] - 2026-12-11

- 창문·문 센서 중 일부가 응답하지 않을 때 환기 조건을 확인할 수 없으면 기존 응답 유예 정책을 적용합니다.
- 실내 센서 값이 끊기면 수집 중인 RLS 학습 블록을 버리고, 유효한 값이 돌아오면 새 블록을 수집합니다.
- 종료 중 학습값 저장에 실패하면 로그를 남기고 기기 소유권을 해제합니다.
- 환기 조건, 환기 후 학습 대기, 센서 보고 제한 시간 안내를 정리했습니다.

---

## [0.6.7] - 2026-12-07

### Fixed & Improved
- **센서 무응답 타임아웃(`sensor_stale_timeout_min`) 옵션화 및 기본 비활성화 (`0`분)**:
  - `const.py`, `config_utils.py`, `flow_schemas.py`에 `sensor_stale_timeout_min` 설정(스마트 자가학습 및 안전 보호 섹션, 기본값 `0`=비활성, 양수 설정 시 `max(분×60, 3×sample_period)`)을 추가하고 한국어/영어 번역(`strings.json`, `translations/ko.json`, `translations/en.json`) 및 런타임 진단(`runtime.py`)을 연동했습니다.
  - `climate.py`·`humidifier.py`에서 `sensor_stale_timeout_min == 0`일 때 `last_reported` 경과 기반 Stale 만료 판정을 건너뛰어, ESPHome(`force_update: false`)·Zigbee 등 동일 온도·습도 값을 반복 전송하지 않는 센서가 장시간 유지되어도 `current_temperature: null` 및 `output_safety` 강제 전환(오탐 Fail-Safe)이 발생하지 않도록 수정했습니다.
  - 타임아웃 비활성(`0`) 상태에서도 `unavailable`·`unknown`·`NaN`·비숫자 결측 시에는 즉시 Fail-Safe가 정상 작동하며, 복구 시 온도 변화가 없는 단일 고정값 상태에서도 30초 연속 유효성 확인만으로 재가동할 수 있도록 `evaluate_sensor_recovery` 경로를 보완했습니다.
- **회귀 테스트 추가 (`tests/test_sensor_stale_timeout.py`, `tests/test_astra_review_fixes.py`)**:
  - 기본 비활성(`0`) 장시간 동일값 유지, `unavailable`/`unknown`/`NaN` 결측 및 고정값 복구, 양수 타임아웃 최소 `3×sample_period` 클램프, 옵션/진단/번역 동기화 테스트를 추가했습니다.

---

## [0.6.6] - 2026-11-28

### Fixed & Hardened (GPT 6.2 Sol 코드 리뷰 17건 전면 개선 & CI 테스트 통합)
- **Safety / Actuator (`S01`–`S08`)**:
  - `SwitchCommandGuard`에 비행 중 ON 추적(`_inflight_on_counts`, `has_inflight_on`) 및 선점된 느린 ON의 교정 OFF(`_async_corrective_off`)를 추가하고, `service_timeout` 및 `async_turn_off(..., deadline_timeout=...)`를 도입해 응답 없는 스위치 서비스의 무한 대기를 차단했습니다.
  - `climate.py`·`humidifier.py`의 종료·전체 릴레이 정지(`_async_safe_shutdown_pwm_on_remove`, `_async_turn_off_all_devices`)를 `asyncio.gather` 기반 병렬 유한 시간 정지로 개선했습니다.
  - `climate.py` 과열 래치(`35.0°C` 차단 / `34.0°C` 해제)를 `SmartPIDExtraStoredData.overheat_latched` 및 `hass.data[DOMAIN]["overheat_latched"]`에 영구 저장·복원하고, `async_set_hvac_mode(HEAT/AUTO)` 및 슬레이브 모드 전환(`_async_set_slave_hvac_mode`)에서도 난방을 차단하며(`heat_cool` 냉방은 허용), 엔트리 제거 시 정리하도록 보완했습니다.
  - 듀얼 컨트롤러의 장치별 직전 가동 시간(`_last_run_durations`)과 외부 ON/OFF 상태 전환 타임스탬프를 분리 추적하고, 지연된 자체 `state_changed` 이벤트가 이미 기록된 OFF 타임스탬프를 덮어쓰지 않도록 방어했습니다.
  - `humidifier.py`에 Section 0(`sec0_action`/`sec0_threshold`/`sec0_delta`) 동적 전환·적분 동결, `climate_delta` Fail-Safe 시 꺼진 슬레이브 가습기/제습기 기동 원천 차단, PWM `min_on_time` 지연/강제 정지 구분 및 지연 ON 예약을 반영했습니다.
  - `climate.py`·`humidifier.py` 안전 감시(Watchdog)가 PID 출력이 아닌 물리적 가동 상태(`_is_physically_running`)를 기준으로 연속 운전 시간을 측정하고, `manual_override` 및 Section 0 `setback`보다 우선하여 강제 정지하도록 수정했습니다.
- **Learning / Units / Bootstrap (`M01`–`M05`)**:
  - `config_utils.py`와 `climate.py`, `runtime.py`에 화씨(`°F`)·켈빈(`K`) 온도 변환 헬퍼(`convert_temperature_to_celsius`, `convert_temperature_from_celsius`, `parse_temperature_state`)를 통합해 상태 복원, 슬레이브 상하한, `climate.set_temperature` 송출을 정확히 변환합니다.
  - `ModelStore.async_load(..., expected_learning_unit=...)`, `runtime.py`, `influxdb_bootstrap.py` 간 습도 학습 단위(`ah` vs `rh`)를 강제 일치시키고, `ah` 모드에서 `aux_temp_sensor`/온도 시계열 결측 시 학습·부트스트랩을 안전하게 건너뛰거나 오류로 차단하며, 조기 정지 예측(`get_early_stop_prediction_in_control_units`)을 제어 단위(`%RH`)로 환산합니다.
  - 가습/제습 PID 적분을 `per_minute_integral=True`로 통일하고, ConfigEntry `v2 → v3` 마이그레이션 시 습도 엔트리 `ki`를 `60 / sample_period`로 환산하며(`__init__.py`), 레거시 `ExtraStoredData` 적분값(`integral_format != "per_minute"`)을 1회만 자동 변환합니다.
  - `TuningSafetyManager.applied_params` 영속화·롤백 복원 및 `async_set_prediction_mode()`의 동일 게인 불필요 롤백 창 방지(`_same_pid_gains`)를 추가했습니다.
  - `influxdb_bootstrap.py`의 분 단위 리플레이(`_replay_chunk_sync`)를 `hass.async_add_executor_job`으로 오프로드하고, `runtime.async_unload()` 시 진행 중인 부트스트랩 태스크 취소 및 세대 토큰(`_snapshot_generation`/`_reset_generation`/`_apply_generation`) 검증을 적용했습니다.
- **Config Flow / Lifecycle / Services (`C01`–`C04`)**:
  - 듀얼 PWM 동일 엔티티 중복 지정을 `ConfigFlow`, `OptionsFlow`, `async_setup_entry`(`validate_entry_target_devices`) 전 경로에서 차단하고(`duplicate_dual_target_device`), `async_setup_entry` 실패 시 단일 롤백 블록으로 `runtime_data`와 `hass.data`를 완전 복구합니다.
  - `OptionsFlow`에서 비워진 선택 엔티티(`outdoor_sensor`, `vent_switch`, `vent_sensors`, `aux_temp_sensor`, `coupled_ac`, `coupled_dehumidifier`)의 중첩 섹션(`ventilation`, `adaptive_learning`) 동기화 및 미사용 PWM `available_hvac_modes`/`available_fan_modes` 정리를 적용했습니다.
  - `bootstrap_from_influxdb` 서비스 스키마(`_strict_bool`, `_single_entity_id`)의 엄격한 불리언 및 단일 엔티티 검증과 CI `pytest` 워크플로우(`.github/workflows/validate.yml`)를 추가했습니다.

---

## [0.6.5] - 2026-11-26

### Fixed & Hardened (GPT 6.2 Astra 코드 리뷰 14건 + 테스트 하네스 검증 개선)
- **이중 릴레이 상호배제(Interlock) 강제 (Critical)**: `THERMOSTAT_TYPE_HEAT_COOL` 및 `THERMOSTAT_TYPE_HUMIDITY_DEHUMIDITY`에서 반대편 릴레이의 명시적 OFF 확인에 실패하거나(`on` 유지)·`unavailable`·엔티티 누락(`None`) 상태일 때 신규 릴레이 ON과 keep-alive 재전송을 원천 차단하도록 개선했습니다. (`SwitchCommandGuard.is_confirmed_off` / `is_off_pending`, `_async_ensure_inactive_off`)
- **비유한 센서값(`NaN`/`Inf`/`-Inf`) 차단**: `parse_temperature_state`, `parse_humidity_state`, `runtime.py`, `pid_core.compute_pid_step`, `climate.py`·`humidifier.py` 과열 래치/복구 판정 전 경로에 `math.isfinite()` 검사를 적용해 `NaN` 입력이 `100%` 난방 PWM 출력으로 변환되는 결함을 수정했습니다.
- **`EVENT_HOMEASSISTANT_STOP` 안전 정지**: `async_will_remove_from_hass()`에 더해 HA 종료 이벤트(`EVENT_HOMEASSISTANT_STOP`) 수신 시 즉시 신규 ON을 차단하고 PWM 타이머를 취소한 뒤 공용 멱등 안전 정지 루틴(`_async_shutdown_pwm`)을 실행하도록 보완했습니다.
- **센서 보고 만료(`last_reported`) 및 2회 독립 보고 복구**: `DEFAULT_SENSOR_STALE_TIMEOUT_SEC`(1800초) 기준으로 실제 `last_reported` 보고 시각 만료를 감시해 센서 값이 숫자 그대로 멈춰 있어도 Fail-Safe로 전환하며, 동일 값 라이브 하트비트는 유지하고 고장 복구에는 최소 30초 이상 떨어진 서로 다른 2회의 유효 보고를 요구합니다.
- **Fail-Safe 중 예측 기동(`predictive_on_boost`) 차단**: 센서 고장 및 2회 보고 복구 대기 중에는 `predictive_on_triggered`와 `early_stop_triggered`를 비활성화해 설정된 `output_safety`(0%)를 유지하도록 수정했습니다.
- **제습/가습 기본 최소 휴지 시간(180초) 및 PWM 상태 동기화 보완**: `dynamic_min_off_multiplier == 0.0`인 기본 설정에서도 제습·가습 PWM의 `min_off_time`(180초)을 상시 적용하고, 수동 OFF·모드 전환·전체 주기 시 장치별 OFF 시각을 기록하도록 통합했습니다. 또한 `humidifier.py`가 `switch_pwm` 모드에서 릴레이 OFF 펄스 이벤트를 `_async_sync_mode_from_slave()`로 처리해 컨트롤러를 정지시키던 결함과 `climate.py`가 이미 `off` 상태인 스위치에 대해 시작 시 허위 `min_off` 타임스탬프를 찍던 경로를 수정했습니다.
- **온도 단위(`°F`/`K`) 섭씨(`°C`) 정규화**: `68°F` 등 화씨·켈빈 센서 및 `weather` 엔티티의 `temperature_unit`을 섭씨로 정규화해 실온에서 `35°C` 과열 래치가 오작동하거나 냉방/난방 오차가 왜곡되는 문제를 해결했습니다.
- **지연 ON 창(Window) 바인딩 및 취소**: `min_off_time` 잔여 시간으로 예약된 지연 ON을 `cycle_id`, 대상 장치, ON 마감 시각(`on_deadline`)에 바인딩해 잔여 `min_off`가 예정 ON 구간을 넘기면 예약을 건너뛰고 OFF 경로에서 즉시 취소하도록 수정했습니다.
- **짧은 PWM 주기 검증 및 물리적 `min_on`/`min_off` 보존**: 설정 단계(`process_pwm_sections_input`)에서 `min_on + min_off >= pwm_duration` 조합을 차단(`min_times_exceed_pwm_duration`)하고, 런타임에서도 `min_on` 임의 단축(`5%`)을 제거해 물리적 최소 가동·휴지 시간을 보존했습니다.
- **`reset_learning` 대상 검증 엄격화**: 존재하지 않거나 비어 있거나 엔트리와 일치하지 않는 `entry_id`·`entity_id` 지정 시 `ServiceValidationError`를 발생시켜 0개만 초기화하며, 두 필드를 모두 생략한 경우에만 전체 컨트롤러 초기화를 허용합니다.
- **keep-alive `SwitchCommandGuard` 경로 통합**: `climate.py`·`humidifier.py`의 `_async_keep_alive_handler`가 `blocking=False` 직통 호출 대신 `SwitchCommandGuard`, `_async_clear_unverified_off_before_on`, `_async_ensure_inactive_off`를 거치도록 통일했습니다.
- **리로드 미확인 OFF 상태 보존(`reload_unverified_off`)**: 언로드/종료 중 OFF 확인에 실패하거나 예외가 발생한 스위치는 `reload_off`에 가짜 휴지 시각을 기록하지 않고 `reload_unverified_off`에 보존해 재로드 후 실제 OFF가 확인될 때까지 ON을 차단하고 확인 시점부터 `min_off`를 시작하도록 수정했습니다.
- **InfluxDB 부트스트랩 0분 데이터 보존**: 범위 필터링 결과 `in_range_minutes == 0`이면 기존 학습 스냅샷 및 영구 `ModelStore`를 덮어쓰지 않고 `applied: false`를 반환하도록 수정했습니다.
- **손상된 RLS 공분산 행렬 `P` 로드 검증**: `HuberRLS.from_dict()` 및 `LearningStateSnapshot.from_dict()`에서 행·열 크기(`n_features × n_features`)와 `math.isfinite()`를 검증하고 손상 시 경고 로그와 함께 안전 초기화해 이후 첫 `update()` 실패(`IndexError`)를 방지합니다.

### Added / Changed (테스트)
- `tests/conftest.py`에 `VirtualBus`, `VirtualClockHarness`(`virtual_clock` 픽스처), `EVENT_HOMEASSISTANT_STOP`, `State.last_reported`, `hass.config.units.temperature_unit`을 추가하고 `tests/test_astra_review_fixes.py`에 14대 결함 및 타이머 하네스 회귀 테스트 20건을 추가했습니다. (`tests/test_ventilation.py` 스위치 응답 핸들러 보완 포함)

## [0.6.4] - 2026-11-25

### 수정 및 안전성 강화 (Fixed & Improved)
- **PWM 제어기 제거/언로드 시 물리 스위치 안전 종료 보장 (`climate.py`, `humidifier.py`)**:
  - `async_will_remove_from_hass()`에서 구독/타이머 해제 직후 활성 또는 상태 미확정 PWM 스위치(냉/난방·가습/제습 겸용 포함)에 `SwitchCommandGuard.async_turn_off(confirm=True)` 안전 종료를 수행하고, 실패 시 예외 전파 없이 `_LOGGER.error` 기록
  - 안전 종료 시각 및 가동 시간을 반영해 `hass.data[DOMAIN]["reload_off"][device_id]`의 `(off_at, deadline)`을 정확히 갱신
- **스위치 상태 미확인(`None`/`unknown`/`unavailable`/빈 상태) Fail-Safe 처리 (`actuator.py`)**:
  - `_is_confirmed_state()` / `_is_confirmed_off()`를 도입해 명확한 목표 상태일 때만 확인 성공(`True`)으로 판정하도록 수정 (`None`/불명 상태를 성공 처리하던 버그 제거)
  - 제한적 재시도 후에도 OFF가 미확인되면 `failure_counts[entity_id]` 및 `last_error[entity_id]`(`"unverified_off"` / `"off_unconfirmed"`)를 기록하고 `_LOGGER.warning` 출력
- **플랫폼 언로드 실패 시 런타임 및 소유권 보존 (`__init__.py`)**:
  - `async_unload_entry()`에서 `async_unload_platforms()`가 `False`를 반환할 때 `_LOGGER.warning`을 기록하고 런타임(`SmartPIDRuntime`), `hass.data[DOMAIN]`, 기기 소유권(`owners`)을 해지하지 않은 채 `False` 반환
- **플랫폼 셋업 실패 시 시작된 런타임 완전 롤백 (`__init__.py`, `runtime.py`)**:
  - `async_setup_entry()` 예외 경로에서 `await runtime.async_unload()`(1분 틱 해제, `_bootstrap_task` 취소 및 `CancelledError` 정리, dirty 스냅샷 저장), `hass.data[DOMAIN]`/`entry.runtime_data` 정리, `owners` 소유권 해제를 일괄 수행 후 예외 재전파
- **회귀 테스트 추가 (`tests/test_review_safety_lifecycle.py`)**:
  - PWM 단일/이중/가습기 안전 종료·실패 로깅, 스위치 미확인 상태 Fail-Safe 재시도, 언로드 실패 보존, 셋업 실패 롤백·태스크 정리 등 8개 테스트 케이스 추가

---

## [0.6.3] - 2026-11-24

### 수정 (Fixed)
- **Home Assistant Core 2026.x `state_reported` `event_filter` 필수 요구 오류 수정 (`config_utils.py`, `climate.py`, `humidifier.py`)**:
  - HA 2024.5+/2026.x 환경에서 필터 없는 `hass.bus.async_listen("state_reported", ...)` 호출 시 `HomeAssistantError: Event filter is required for event state_reported`가 발생해 주 `climate`/`humidifier` 엔티티 등록이 실패하고 `unavailable` 상태로 남던 치명적 문제 해결
  - `config_utils.py`에 공식 `homeassistant.helpers.event.async_track_state_report_event` 우선 사용 및 `event_filter` 포함 `async_listen` 폴백을 제공하는 `async_subscribe_state_reported()` 헬퍼 신설
  - `climate.py`, `humidifier.py`의 `_async_state_reported()` / `_async_entity_changed()` 진입부에 `self.hass is None` 방어 가드 추가
  - `tests/conftest.py`에 `async_track_state_report_event` 스텁을 추가하고 `tests/test_stage11_resilience_and_overheat.py`의 `FakeBus`가 `event_filter` 미전달 시 HA Core와 동일하게 예외를 발생시키며 타 엔티티 이벤트를 필터링하도록 검증 강화

---

## [0.6.2] - 2026-11-24

### 수정 (Fixed)
- **Home Assistant Core `ConfigEntry.data`/`options` `MappingProxyType` 미인식 치명적 버그 수정**:
  - `config_utils.py`(`get_entry_setting`, `SmartPIDExtraStoredData`), `const.py`(`resolve_thermostat_type`, `duration_to_seconds`), `__init__.py`, `runtime.py`, `diagnostics.py`, `climate.py`, `humidifier.py`, `actuator.py`, `flow_schemas.py` 전반의 `isinstance(..., dict)` 검사를 `collections.abc.Mapping`으로 전환
  - 실제 HA 환경에서 OptionsFlow 진입 시 기존 설정이 빈칸/기본값으로 보이던 문제 및 난방(`heater`) 엔트리의 `thermostat_type`이 `"cooler"`로 오인되어 `일출 절약 모드 / 시작 / 종료` 엔티티가 `unavailable`되던 문제 해결
  - `flow_schemas.py`에서 빈 선택적 `EntitySelector` 필드의 `default`/`suggested_value` 생략 및 숫자형 `temp_step`(`0.5` → `"0.5"`) 문자열 정규화 보강
  - `tests/conftest.py`의 Mock `ConfigEntry`를 `MappingProxyType`으로 현실화하고 `tests/test_mapping_proxy_options.py` 회귀 테스트 추가

---

## [0.6.1] - 2026-11-24

### 수정 및 개선 (Fixed & Improved)
- **InfluxDB v1 과거 이력 부트스트랩 자동 탐색 고도화 (`influxdb_bootstrap.py`, `tests/test_influxdb_bootstrap.py`)**:
  - 기본 measurement 후보에 엔티티 ID 자체(`entity_id`, 예: `switch.heat`), 도메인 제거 짧은 ID(`short_id`, 예: `heat`), `"units"`를 자동 포함해 HA 기본 InfluxDB 스키마(`unit_of_measurement` 미지정 스위치 등) 및 `default_measurement: units` 환경 완벽 지원
  - 정적 후보 미탐지 시 `InfluxDBv1Client.async_query_raw()` 기반 `SHOW SERIES WHERE ...` 및 `SHOW FIELD KEYS FROM ...` 동적 탐색 폴백 추가
  - `_entity_where_clause()`에 `domain` 태그 일치 또는 빈 값(`"domain" = 'switch' OR "domain" = ''`) 조건을 추가해 동명 엔티티(`sensor.heat` vs `switch.heat`) 간 도메인 충돌 방지 및 커스텀 스키마 호환성 유지
  - 탐색 실패 시 시도한 measurement/field 후보, `SHOW SERIES` 발견 목록 로그 경고 및 `device_measurement`/`device_field` 오버라이드 안내 개선

---

## [0.6.0] - 2026-11-24

### 추가 (Added)
- **Stage 11 통신 복원력 및 안전 래치 (`__init__.py`, `const.py`, `runtime.py`, `climate.py`, `humidifier.py`, `strings.json`, `translations/*.json`, `tests/test_stage11_resilience_and_overheat.py`)**:
  - `state_reported` 이벤트 방어적 구독으로 동일 값 주기 보고 시 `_last_indoor_update`/`_last_outdoor_update` 갱신 및 `_sensor_stale_count` 초기화(정상 센서 `stale` Fail-Safe 오탐 방지)
  - 기기 `unavailable` 60초 유예 중 1분 틱 관측 버퍼링(최대 10건) 및 동일 상태 복귀 시 순차 재생, 상태 변경·유예 만료 시 버퍼 폐기 및 `device_unavailable` 오염 처리
  - 난방 컨트롤러 절대 과열 안전 래치(`OVERHEAT_LATCH_TEMP_C = 35.0°C` 강제 OFF + 영구 알림, `OVERHEAT_RESET_TEMP_C = 34.0°C` 이하 복귀 시 해제, `overheat_latched` 속성 노출)
  - `hass.data[DOMAIN]["reload_off"]` 기반 리로드 시 PWM 최소 OFF 보호 시간 인계
- **Stage 8~10 실측 지연·이중 메모리·편향/미달 방어 (`learner.py`, `runtime.py`, `climate.py`, `sensor.py`, `switch.py`, `storage.py`, `tests/test_stage8_dead_time_and_predictive_on.py`, `tests/test_stage9_dual_layer_memory.py`, `tests/test_stage10_bias_and_shortfall.py`)**:
  - 실측 반응 지연(Dead Time θ) 학습 및 외기 밴드 기반 선행 가동(Predictive ON)
  - 단기·장기 이중 계층 코스팅 메모리(Dual-Layer Memory) 및 휴면 감쇠
  - 부호 있는 코스팅 예측 편향 보정(`coast_bias`) 및 조기 종료 연속 미달 방어(`shortfall_margin_scale`)

### 개선 (Changed / Refactored)
- **공용 모듈 분리 (`config_utils.py`, `pid_core.py`, `flow_schemas.py`, `tests/test_shared_modules.py`)**: 중복 로직을 공용 유틸리티·PID 코어·Config/Options 스키마 빌더로 추출해 유지보수성 강화

---

## [0.5.1] - 2026-11-24

### 수정 (Fixed)
- **`services.yaml` YAML 파싱 오류 수정 (`services.yaml`, `tests/test_services_yaml.py`)**:
  - `device_active_values`, `device_inactive_values`, `ventilation_open_values`, `ventilation_closed_values`, `ventilation_sensor_map`의 `description` 값에 포함된 특수문자(`:`, `{}`, `[]`, `"`)를 작은따옴표(`'...'`)로 감싸 Home Assistant 액션 UI 입력 필드가 정상 로드되도록 수정
  - `yaml.safe_load` 기반 `services.yaml` 구문 및 필수 필드(`reset_learning`, `bootstrap_from_influxdb`) 회귀 테스트 추가

---

## [0.5.0] - 2026-11-24

### 추가 (Added)
- **고관성 보일러 코스팅 예측 정밀도 고도화 (`learner.py`, `runtime.py`, `sensor.py`, `diagnostics.py`, `influxdb_bootstrap.py`)**:
  - 2단계 코스팅 정점 확정 비교에 부동소수점 허용 오차(`PEAK_CONFIRM_EPSILON = 1e-5`) 적용
  - 정지 시점 기울기 `<= 0.002°C/min`인 지연 난방 사이클도 `emitter_charge` 기반 실측 잔열 상승폭(`k_afterglow`)으로 안정 학습
  - 코스팅 신뢰도(`coast_confidence = min(n / 8.0, 1.0) / (1.0 + std / 0.5)`) 도입: `< 0.25`일 때 조기 종료를 자동 기권하고 `fallback_reason = "high_coast_variance"` 노출
  - **외기 5°C 밴드 코스팅 보정**: 코스팅 완료 이력에 `outdoor_at_stop` 기록, 5°C 밴드 내 표본 3건 이상 시 `(밴드 평균 - 전체 평균)`을 `[-0.3, +0.3]°C` 클램핑 가산; 진단 센서(`predicted_coast`) 속성 및 `Diagnostics`에 `outdoor_coast_correction`과 `outdoor_band_status`(`learned`/`untrained`/`missing`) 노출
- **가동시간 비례 동적 최소 정지시간 (`const.py`, `config_flow.py`, `climate.py`, `humidifier.py`)**:
  - PWM 설정에 `dynamic_min_off_multiplier` (`0.0 ~ 3.0`, step `0.5`, 기본 `0.0`) 추가 및 `max(min_off_time, last_run_duration_sec * multiplier)` 적용
  - `SmartPIDExtraStoredData`에 `last_run_duration_sec` 추가(하위 호환 기본값 `0.0`)로 HA 재시작 후에도 동적 최소 OFF 보호 유지
- **일출 절약 모드 (`switch.py`, `time.py`, `runtime.py`, `climate.py`, `const.py`)**:
  - 난방(`heater`, `heat_cool`) 컨트롤러 전용 `EntityCategory.CONFIG` 스위치(`일출 절약 모드`, 기본 OFF) 및 시작/종료 시각(`time`) 엔티티 추가
  - 활성화 시 자정 넘김을 지원하는 예약 시간대 또는 `sun.sun == above_horizon` 조건에서 난방 상한 여유를 제거해 목표온도 자체를 상한으로 제어
- **HACS · Hassfest 자동 검증 워크플로우 (`.github/workflows/validate.yml`)** 및 회귀 테스트(`tests/test_stage1_safety_and_ci.py`, `tests/test_stage7_boiler_accuracy.py`) 추가

### 수정 및 보안·안전성 강화 (Fixed & Hardened)
- **`SwitchCommandGuard` 비대칭 OFF 선점 보호 (`actuator.py`)**: 진행 중인 `OFF` 확인/재시도가 완료되기 전에는 새 `async_turn_on()` 요청을 즉시 거부(`False`)해 OFF 취소 방지
- **학습 리셋 버튼 가동 중 보호 (`runtime.py`, `button.py`)**: 기기 가동 중 또는 명령 대기 중에는 `can_reset_learning = False`로 버튼 비활성화 및 강제 호출 시 `ServiceValidationError` 발생
- **센서 장애 복구 2회 확인 및 기기 중복 소유 차단 (`climate.py`, `humidifier.py`, `config_flow.py`, `__init__.py`)**:
  - 실내 센서가 `unavailable`/`unknown` 장애에서 복구될 때 최소 `30초` 간격을 둔 유효 보고 2회 연속 수신 후 정상 복귀
  - 동일 제어 기기의 다중 엔트리 중복 등록을 ConfigFlow/OptionsFlow(`duplicate_target_device`) 및 런타임(`ConfigEntryError`)에서 차단
- **HA 공식 규격 및 하위 호환성 보강 (`manifest.json`, `__init__.py`, `climate.py`)**:
  - `manifest.json`에 `"after_dependencies": ["recorder"]` 선언, `__init__.py`에 `CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)` 및 `async_remove_entry` (`ModelStore.async_remove()`) 추가, 구버전 HA Core용 `ClimateEntity` 조건부 폴백 적용
- **`solar_guard` 정교화 (`learner.py`)**: 학습된 예상 정점이 존재할 때는 `expected_peak + 0.5°C` 초과 급등만 `solar_gain_contamination`으로 기각

---

## [0.4.2] - 2026-11-24

### 추가 (Added)
- **InfluxDB 기록 상태 사전 확인(`discovered_states`) (`influxdb_bootstrap.py`)**:
  - `bootstrap_from_influxdb` 반환 결과에 제어 기기 및 각 환기 센서의 탐지된 `measurement`, `field`, 조회 기간 내 고유 기록 값(`unique_values`), 적용된 동작/미동작 매핑(`applied_active_values`, `applied_inactive_values`) 포함 (`dry_run=true`로 사전 확인 가능)
- **기기·환기(인버트 포함) 커스텀 매핑 및 값 정규화 매처 (`influxdb_bootstrap.py`, `__init__.py`, `services.yaml`, `translations/*.json`)**:
  - 숫자(`1 == 1.0 == "1"`)·문자열(대소문자 및 공백 무시) 일관 비교 매처 도입
  - `device_active_values`, `device_inactive_values`, `ventilation_open_values`, `ventilation_closed_values`, `ventilation_sensor_map`(엔티티별 인버트 센서 오버라이드) 파라미터 추가 및 `device_field` 미지정 시 `"value"`/`"state"` 자동 탐색
  - 매핑에 없는 예외 값(`"unknown"`, `"unavailable"` 등)은 오판정하지 않고 직전 정상 상태(LOCF) 유지
- **회귀 테스트 보강 (`tests/test_influxdb_bootstrap.py`)**:
  - 문자열 `"on"`/`"off"` 및 숫자 `1`/`0` 스위치 + `"unknown"` LOCF, 일반+인버트 문열림 센서 혼합 매핑, `dry_run` `discovered_states` 반환 검증 추가

---

## [0.4.1] - 2026-11-24

### 수정 (Fixed)
- **`bootstrap_from_influxdb` 실행 시 `DurationSelector` dict `TypeError` 수정 (`runtime.py`)**:
  - OptionsFlow에서 `ventilation.vent_debounce_sec`가 `{"hours": 0, "minutes": 0, "seconds": 45}` 딕셔너리 형태로 저장된 엔트리에서 `int()` 변환 시 발생하던 `TypeError`를 `duration_to_seconds()` 변환 및 방어적 타입 파싱으로 해결
- **InfluxDB 문자열 수치 필드 및 서비스 UI 공란/리스트 입력 방어 (`influxdb_bootstrap.py`, `__init__.py`)**:
  - 수치형 센서가 문자열 필드(`"state"`)에 저장된 경우에도 `MEAN()` 쿼리 오류 없이 1분 평균 fallback 집계를 지원하도록 보강
  - 서비스 스키마에서 `entity_id` 리스트 전달 및 선택 숫자 필드의 공란(`""`)/실수(`float`) 입력 허용
- **회귀 테스트 추가 (`tests/test_influxdb_bootstrap.py`)**

---

## [0.4.0] - 2026-11-23

### 추가 (Added)
- **InfluxDB v1 장기 과거 이력 자가학습 초기화 서비스 (`influxdb_bootstrap.py`, `__init__.py`, `services.yaml`)**:
  - 신규 서비스 `smart_pid_airconditioner.bootstrap_from_influxdb` (`SupportsResponse.OPTIONAL`) 등록
  - 외부 PyPI 패키지 없이 HA 내장 `async_get_clientsession`과 Python 표준 라이브러리만으로 InfluxDB v1 HTTP `GET /query` (`epoch=ms`, `BasicAuth` 비밀번호 비노출) 통신 구현
  - 최대 **3년(1,095일)** 데이터를 **30일 단위 청크**로 순차 조회하고 각 청크 시작 전 `ORDER BY time DESC LIMIT 1` LOCF 시드 적용
  - HA InfluxDB 태그 관례(도메인 제거 짧은 ID·전체 ID) 및 유형별 measurement(`°C`/`°F`→°C 자동 환산/`state`/`sensor`, `%`/`state`, `state`/`switch`/`input_boolean` 등) 자동 탐색, 숫자형 `1`/`0` 및 문자열 가동 상태 지원
  - **계절·구간 분리 필터링(Regime Segmentation)**: `min_indoor_temp` / `max_indoor_temp`, `min_indoor_humidity` / `max_indoor_humidity` 범위 이탈 또는 30분 초과 결측 시 진행 중 `DynamicCoastingLearner` 사이클(`abort_cycle_to_idle`)과 5분 RLS 누적 블록을 즉시 단절하고, 이미 수렴된 모델 파라미터·공분산 행렬·코스팅 계수는 보존해 다년간 동일 계절 데이터 누적 학습 지원
  - 습도 제어 시 `rh_to_ah()` 절대습도 변환 재생, `VentilationGuard` 기반 환기 및 닫힘 후 20분 쿨다운 차단, `dry_run` 미리보기 모드 지원
- **코어 런타임·학습기 확장 (`const.py`, `learner.py`, `runtime.py`)**:
  - `DynamicCoastingLearner.abort_cycle_to_idle()`, `SmartPIDRuntime.get_bootstrap_defaults()`, `SmartPIDRuntime.async_apply_bootstrapped_snapshot()` 추가 및 `entity_registry` 기반 정확한 `entity_id`→`runtime` 매핑 적용
- **서비스 UI 메타데이터·번역 및 회귀 테스트 추가 (`strings.json`, `translations/*.json`, `tests/conftest.py`, `tests/test_influxdb_bootstrap.py`)**:
  - `services.yaml` 22개 입력 필드 및 한/영 번역 동기화, Mock InfluxQL 기반 2년 계절 필터·사이클 단절·95일 4청크·습도/환기·`dry_run`·인증/오류 처리 테스트 7종 추가

---

## [0.3.0] - 2026-11-22

### 추가 (Added)
- **사용자 지정 열 관성 프로파일(`custom`) 및 시간 직접 설정 (`const.py`, `learner.py`, `storage.py`, `runtime.py`, `config_flow.py`)**:
  - `fast_air`(관찰 45분 / τ 10분)·`high_inertia`(관찰 180분 / τ 35분) 외에 **`사용자 지정(custom)`** 프로파일 추가
  - UI에서 **사용자 지정 코스팅 관찰 최대 창(`custom_coast_window_min`, 15~720분, 기본 90분)** 및 **열 시상수 τ(`custom_tau_em_min`, 5~180분, 기본 25분)**를 직접 지정·저장 가능
- **UI 설정 엔티티 3종 및 HA 진단 정보 다운로드 (`button.py`, `select.py`, `diagnostics.py`)**:
  - `SmartPIDResetLearningButton` (`EntityCategory.CONFIG`): 기기 화면 버튼으로 자가학습 모델·코스팅 이력·오차 통계 즉시 초기화
  - `SmartPIDTuningModeSelect` & `SmartPIDPredictionModeSelect` (`EntityCategory.CONFIG`): 전체 통합구성요소 리로드 없이 `튜닝 모드`·`예측 제어 성향(SIMC)` 실시간 전환
  - `async_get_config_entry_diagnostics`: 기기 화면에서 구조화된 학습 스냅샷 및 예측 오차 JSON 다운로드 지원
- **주간 일사량 가드(`solar_guard`) (`const.py`, `config_flow.py`, `learner.py`, `runtime.py`)**:
  - 난방 제어 시 `sun.sun`이 지평선 위에 있을 때 햇빛 유입으로 발생하는 급격한 온도 상승을 기기 잔열 코스팅으로 오학습하지 않도록 보호 (`solar_gain_contamination` 기각)
- **스위치 명령 가드(`SwitchCommandGuard`) (`actuator.py`, `climate.py`, `humidifier.py`)**:
  - `OFF` 명령의 `ON` 선점 취소(generation 기반), `OFF` 상태 확인 대기(`1.5초`) 및 제한적 재시도(`0.3초`·`0.7초`), `ON` 실패 시 안전 `OFF` 복구 적용

### 개선 (Changed)
- **2단계 연속 반전 코스팅 정점 확정 및 이상치 격리 (`learner.py`)**:
  - `peak_confirm_delta` 기반 2회 연속 반전 확인으로 센서 노이즈로 인한 조기 정점 판정 방지
  - 중앙값 대비 극단적 코스팅 이상치는 1회만 발생 시 `inconsistent_coast_outlier`로 격리 보류하고 2회 이상 유사 패턴 관측 시에만 반영
- **실측 코스팅 MAE 집계 및 5사이클 자동 롤백 실시간 연결 (`learner.py`, `runtime.py`, `sensor.py`)**:
  - 코스팅 사이클 완료 시 실측 예측 오차(MAE)와 오버슈트를 `TuningSafetyManager`에 실시간 공급해 5사이클 >30% 성능 저하 자동 롤백이 실제 운전 중 작동하도록 개선
  - `학습 신뢰도` 센서 속성에 `mean_absolute_error`, `comparison_count`, `last_predicted_coast`, `last_observed_coast`, `last_coast_error` 추가 및 `사이클 단계` 센서 속성에 `tau_em_min`, `max_coast_window_min` 노출
- **대상 기기 `unavailable`/`unknown` 60초 유예 가드 (`runtime.py`, `climate.py`, `humidifier.py`)**:
  - 일시적(`60초` 미만) 통신 단절 중에는 기존 `_pwm_state` 및 학습 흐름을 유지하고 `60초` 초과 지속 시에만 `device_unavailable` 오염으로 차단
- **한국어/영어 번역 동기화 및 Stage 6 회귀 테스트 추가 (`strings.json`, `translations/*.json`, `tests/test_stage6_adaptive_enhancements.py`)**

---

## [0.2.5] - 2026-11-21

### 수정 (Fixed)
- **제어기 엔티티(`climate.*` / `humidifier.*`) 기기(Device) 통합 연결 (`climate.py`, `humidifier.py`)**:
  - `SmartPIDThermostatEntity`와 `SmartPIDHumidifierEntity`에 진단 센서(`sensor.py`)와 동일한 `DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})`를 부여하고 `_attr_name = None`으로 설정해, 통합구성요소 기기 화면 내에 제어기 엔티티와 5종 진단 센서가 함께 표시되도록 수정
- **`async_setup_entry` 내 `thermostat_type` 조회 우선순위 수정 (`const.py`, `climate.py`, `humidifier.py`)**:
  - `resolve_thermostat_type(entry)` 헬퍼를 추가해 `entry.options` 최상위·중첩 섹션 → `entry.data` 최상위·중첩 섹션 → `DEFAULT_THERMOSTAT_TYPE` 순으로 조회하도록 개선
- **엔티티 등록 회귀 테스트 추가 (`tests/test_stage1_pid_and_restore.py`)**:
  - `climate_delta` / `switch_pwm` 셋업, `DeviceInfo` 기기 연결, `options` 우선순위 및 주요 속성 조회 예외 없음 검증 추가

---

## [0.2.4] - 2026-11-21

### 개선 및 수정 (Changed & Fixed)
- **ConfigFlow / OptionsFlow 드롭다운 한글화 (`config_flow.py`)**:
  - `vent_mode`(`ventilation_mode`), `vent_logic`(`ventilation_logic`), `tuning_mode`(`tuning_mode`), `prediction_mode`(`prediction_mode`), `inertia_profile`(`inertia_profile`), `sec0_action`(`sec0_action`) `SelectSelectorConfig`에 `translation_key` 적용
  - 구간 설정 단계(`async_step_sections_climate`)에 **구간 0 (`section_0`)** 대기/조기 종료 동작 및 셋백 보정값 UI 연결
- **진단 센서 상태값·이름 한글화 (`sensor.py`)**:
  - `_BaseSmartPIDDiagnosticSensor`의 하드코딩된 `_attr_name` 제거로 `entity.sensor.<key>.name` 번역 적용
  - `SmartPIDCyclePhaseSensor` 및 `SmartPIDVentilationStateSensor`에 `SensorDeviceClass.ENUM` 및 `_attr_options` 지정
- **번역 리소스 일괄 동기화 (`strings.json`, `translations/ko.json`, `translations/en.json`)**:
  - 최상위 `selector` 블록(6종 드롭다운), `section_0`, `data_description`, 진단 센서 상태값·속성 번역 추가 및 `strings.json` 내 영문 잔재 한국어 통일
- **문서 및 회귀 테스트 보강 (`README.md`, `tests/`)**:
  - `README.md`에 전체 동작 구조, 자가학습 원리(4단계 코스팅·Huber-RLS·SIMC), 학습 이후 동작 변화, 5단계 실전 사용 가이드 및 진단 센서 해석표 정리
  - 셀렉터 `translation_key`·번역 누락 및 진단 센서 `ENUM` 매핑 회귀 테스트 추가

---

## [0.2.3] - 2026-11-21

### 수정 (Fixed)
- Home Assistant 2027.11 호환성을 위해 `SmartPIDThermostatEntity` (`climate.py`)의 deprecated 온도 속성 마이그레이션:
  - `_attr_temperature_unit` → `_attr_native_temperature_unit`
  - `current_temperature` → `native_current_temperature`
  - `target_temperature` → `native_target_temperature`
- `SmartPIDThermostatEntity` `native_*` 속성 사용 여부 검증 회귀 테스트 추가

---

## [0.2.2] - 2026-11-20

### 수정 (Fixed)
- `config_flow.py` 내 환기/자가학습 섹션(`CONF_VENT_MODE` 등) 상수 임포트 누락으로 초기 설정 화면 진입 시 발생하던 `NameError` 수정
- ConfigFlow / OptionsFlow 폼 렌더링 회귀 테스트 추가

---

## [0.2.1] - 2026-11-20

### 수정 (Fixed)
- HACS 업데이트 시 `hacs.json` 누락으로 실패하던 문제를 해결하기 위해 저장소 루트에 `hacs.json` 추가

---

## [0.2.0] - 2026-11-20

### 추가 (Added)
- **4상태 환기 감지기 (`ventilation.py`)**: `disabled` / `sensors`(`all`/`any`) / `switch` / `combined` 모드, 45초 디바운스, 20분 쿨다운, 5분 센서 불능 유예(`degraded` 학습 차단) 지원
- **Section 0 대기/조기 종료**: `climate_delta` 저출력·환기 시 `setback` / `fan_only` / `off` 동작, 최소 유지시간(`300s`/`240s`) 및 적분 동결 적용
- **순수 Python 자가학습 엔진 (`psychrometrics.py`, `learner.py`, `storage.py`)**:
  - Bolton(1980) 습공기 변환(`rh_to_ah`, `ah_to_rh`, `dew_point`)
  - Huber-RLS 온라인 모델러(망각 인자 `0.992`, `hard_reject=0.12`, `huber_delta=0.04`)
  - `fast_air` / `high_inertia` 동적 코스팅 학습기 및 Skogestad SIMC 자동 튜너
  - 5사이클 사후 검증(30% 초과 성능 악화 시 스냅샷 자동 롤백 및 HA 영구 알림)
  - `ModelStore` 10분 디바운싱(`async_delay_save`) 영구 저장
- **런타임 분리 & 진단 센서 & 서비스 (`runtime.py`, `sensor.py`, `services.yaml`)**:
  - `entry.runtime_data` 기반 `SmartPIDRuntime`, `shadow_learn` 관찰 모드, `EntityCategory.DIAGNOSTIC` 센서 5종, `smart_pid_airconditioner.reset_learning` 서비스
- **안전/교차 연동/부트스트랩**: 외부 Context 수동 조작 30분 유예, 연속 가동 120분 워치독/15분 강제 휴지, 제습기 발열 `u_aux_heat`·에어컨 냉방 인터록 교차 연동, 듀얼 모드 최소 데드밴드(`2.0°C` / `5.0% RH`), 선택적 Recorder 이력 부트스트랩
- **단위·통합 테스트 (`tests/`)**: `pytest` 기반 회귀·물리 시뮬레이션·통합 테스트 스위트 구축 및 `translations/en.json` 추가

### 개선 (Changed)
- **PID 수치 안정화**: D항 1차 LPF($\tau_d = 120\text{s}$) 적용 및 `<10s` 센서 이벤트 D항 스파이크 차단, I항 분 단위 정규화(`dt / 60.0`) 및 v1→v2 ConfigEntry 마이그레이션 추가
- **HA 2025.12–2026 표준화**: `OptionsFlowWithReload` 전환(중복 `add_update_listener` 제거) 및 `ExtraStoredData` 기반 보호 타이머·섹션·적분 영속 복원

### 수정 (Fixed)
- `climate.py` `async_set_temperature()` 내 `ATTR_HUMIDITY` 미임포트 `NameError` 버그 수정
- 습도 유형 엔티티에서 `_indoor_temp`/`_outdoor_temp`에 습도 값을 덮어쓰지 않도록 온도/습도 변수 분리

---

## [0.1.2] - 2026-10-19

### 추가 (Added)
- Ki 적분 제한 범위(`max_i`) 설정 파라미터 추가
- 양방향 적분 클램핑(`[-max_i, +max_i]`) 및 포화 시 적분 누적 중단(Anti-windup) 로직 개선

---

## [0.0.2] - 2026-10-18

### 개선 (Changed)
- 가습기/제습기 명령 디스패치 순서 최적화
- Derivative Kick(설정값 변경 시 급격한 미분 충격) 방지를 위해 측정값 기반 미분(Derivative on Measurement) 적용
- 섹션 전환 및 다중 명령 시 통신 안정성을 위한 딜레이 및 디스패치 보호 가드 추가

---

## [0.0.1] - 2026-10-18

### 초기 릴리즈 (Initial Release)
- Home Assistant용 Smart PID Air Conditioner 커스텀 컴포넌트 첫 배포
- Climate(에어컨/히터) 및 Humidifier(가습기/제습기) 지원
- 스마트 PID + 건물 외기 피드포워드($K_e$) 결합 제어
- 4단계 섹션 분할(Section Mapping) 및 $\pm 1.5\%$ 히스테리시스 밴드 제어
- Inverter Climate Delta 제어 및 Switch PWM 시간비례 제어 모드 지원
- Home Assistant Config Flow 및 Options Flow UI 지원
