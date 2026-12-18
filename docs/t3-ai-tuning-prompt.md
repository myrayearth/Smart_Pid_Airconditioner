# Smart PID 일일 분석 스케줄

N100의 T3 Code에서 아래 프롬프트를 반복 실행합니다. 통합 옵션에서 **AI 지원 기능(`ai_support_enabled`)** 을 켜면 진단 센서(`ai_analysis_summary`)·진단 데이터·`smart_pid_airconditioner.get_ai_analysis` 액션이 활성화됩니다.

`get_ai_analysis`는 HA Recorder 최근 7일 이력을 파이썬으로 사전 집계해 최근성 가중 지표, 외란 분리(일사·환기·비난방 급상승·결측·수동 조작·PWM 최소 가동/휴지 보호), 유사 외기·목표 버킷, 설정 변경 경계, D-1 단발성 판별, 허용 PID 범위(`allowed_pid_bounds`)와 적용 게이트(`eligibility`)를 한 번에 반환합니다. AI 모델은 이 요약값을 해석해 정성 판단과 보수적 추천만 수행합니다.

## 스케줄 프롬프트

```text
[실행 모드]
이 작업은 코드 작성·파일 수정 요청이 아니다. 로컬 저장소 파일을 읽거나 수정·생성하지 말고, Home Assistant MCP 도구 호출과 분석 보고만 수행한다.

[1단계: 컴포넌트 Python 사전 집계 1회 조회]
`ha-builtin`의 `homeassistant__call_action`으로 `action: "smart_pid_airconditioner.get_ai_analysis"` (`data: {"entity_id": "climate.smart_pid_pwm_heater_switch_heat_control", "days": 7}`)를 1회 호출한다.
- 최근 7일 원본 Recorder 이력을 MCP로 직접 전수 조회하지 않는다.
- 반환값의 `pre_status`, `weighted_metrics`, `daily`, `disturbance_summary`, `buckets`, `pre_change_summary`, `d1_isolated_anomaly`, `allowed_pid_bounds`, `eligibility`, `controller_diagnostics`를 읽는다.
- 액션이 미로드·비활성화(`ai_support_disabled`) 또는 `recorder_unavailable`이면 그 사유만 기록하고 추천 제출 없이 4단계 보고로 이동한다.

[2단계: AI 정성 판단 & 보수적 추천]
- Python이 산출한 가중 지표·유사 외기/목표 버킷·외란 제외·컨트롤러 진단(`response_delay_min`, `predicted_coast`, `coast_bias`, `ventilation_learning`)을 바탕으로 [유지 양호 / 난방 부족 / 난방 과다 / 자료 부족 / 평가 중] 중 하나를 판정한다.
- 근거가 충분하고 `d1_isolated_anomaly.flag`가 `false`이며 `eligibility.evaluation_in_progress`가 `false`일 때만 변경 후보 1가지를 검토한다.
  - PID 후보: `allowed_pid_bounds` 내(`kp`, `ki`, `kd` 각각의 `[min, max]`, `locked_zero=true` 계수는 `current` 유지, `ke` 제외) 한 세트만 선택한다.
  - SIMC 성향 후보: 숫자 변경 근거가 약할 때만 `eco` / `balanced` / `comfort` 중 하나를 검토한다.

[3단계: 추천 제출]
- 실제 변경 후보가 있을 때만 제출 직전 현재 적용 PID·SIMC 성향을 재확인한다(분석 중 바뀌었으면 생략).
- `ha-builtin`의 `homeassistant__call_action`으로 `action: "smart_pid_airconditioner.submit_ai_recommendation"`을 1회만 호출한다.
  - `data`: `entity_id`, `recommendation_id` (`recommendation_id_hint` 사용), `observed_from`, `observed_to`, `expires_at` (`expires_at_hint` 사용), `evidence`(600자 이내 핵심 근거), `baseline_prediction_mode`, `baseline_pid`, 그리고 `pid` 또는 `prediction_mode` 중 하나.
  - 반환 `status`와 `reason`을 기록하며 무응답이어도 같은 날 재제출하지 않는다.

[4단계: 간결 보고]
1. HA 영구 알림 (`ha-builtin` `homeassistant__call_action` → `persistent_notification.create`):
   - `data`: `title: "Smart PID 거실 난방 일일 분석"`, `notification_id: "smart_pid_living_room_daily_report"`, `message` (8~10줄 이내: 판정·가중 지표·외란 제외 요약·조치 및 실제 응답).
2. MQTT 센서 갱신 (`ha-builtin` `homeassistant__call_action` → `mqtt.publish`):
   - `data`: `topic: "smart_pid/living_room/daily_report"`, `retain: true`, `qos: 1`, `payload`: JSON 직렬화 문자열(`reported_at`, `status`, `recommended_mode`, `kp`, `ki`, `kd`, `notes`, `observed_from`, `observed_to`).

[도구 호출 주의]
HA의 서비스와 액션은 동일하며 `home-assistant`(HA-MCP)의 `ha_call_service`는 비활성화되어 있으므로 찾지 말고 반드시 `ha-builtin`의 `homeassistant__call_action`만 사용한다. 실제 툴 호출 없이 가상 결과(`attempted` 등)를 쓰지 않으며, 알림·MQTT 실패 시 실제 오류를 보고한다. 다른 HA 설정·스위치·릴레이는 변경하지 않는다.
```

## 액션 데이터 예시

```yaml
action: smart_pid_airconditioner.get_ai_analysis
data:
  entity_id: climate.smart_pid_pwm_heater_switch_heat_control
  days: 7
```

```yaml
action: smart_pid_airconditioner.submit_ai_recommendation
data:
  entity_id: climate.smart_pid_pwm_heater_switch_heat_control
  recommendation_id: "smart-pid-pwm-heater-switch-heat-control-2026-12-18T12:00:00+09:00"
  observed_from: "2026-12-11T12:00:00+09:00"
  observed_to: "2026-12-18T12:00:00+09:00"
  expires_at: "2026-12-19T00:00:00+09:00"
  evidence: "가중 지속 미달 42분, -5~0°C 외기/23°C 목표 버킷에서 반복 미달 확인"
  baseline_prediction_mode: balanced
  baseline_pid: {kp: 45, ki: 0.05, kd: 100}
  pid: {kp: 48, ki: 0.05, kd: 100}
```

성향만 제안할 경우 `pid`를 빼고 `prediction_mode: comfort`를 보냅니다. `eco`, `balanced`, `comfort` 중 하나를 사용합니다.

처음에는 **AI 추천 반영**을 끈 상태에서 실행하면 `held`와 근거가 스위치 속성에 표시됩니다. 숫자 적용에는 자동제어 모드, **AI 추천 반영**, **AI 추천 PID 적용**, **추천 PID 자동 적용**이 모두 필요합니다. 스위치를 켠 뒤에는 새로운 관측 구간의 추천을 제출합니다. 전송에 사용하는 HA 계정은 관리자 권한이 필요합니다.
