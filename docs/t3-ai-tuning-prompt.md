# Smart PID 일일 분석 스케줄

N100의 T3 Code에서 아래 프롬프트를 반복 실행합니다. 시작 시각은 매일 09:00 한국 시간으로 제안합니다. HA 연결은 기존 도구를 사용하고, 추천 제출 액션은 Smart PID 변경본이 HA에 로드된 뒤 사용할 수 있습니다.

## 스케줄 프롬프트

```text
거실 난방 엔티티 climate.smart_pid_pwm_heater_switch_heat_control의 최근 7일을 분석한다. 시간은 Asia/Seoul로 보고한다. 대상 릴레이는 switch.heat_control이다. 실내·외 센서와 환기 입력은 해당 통합의 현재 설정에서 확인한다.

1. HA 이력과 Smart PID 진단에서 목표·실내·외기 온도, 요청 PID 출력, 실제 릴레이 가동, 환기 및 보호 상태, 적용 P/I/D, 추천 P/I/D, 현재 SIMC 성향을 읽는다. 로그는 센서 결측·보호·롤백 원인을 확인할 때 사용한다. 조회 범위나 속성이 부족하면 근거를 추정하지 않는다.
2. 외기와 목표 온도가 비슷한 난방 구간을 비교한다. 목표 미달 시간, 최대 목표 초과, 가동 횟수, 총 가동 시간을 집계한다. 환기·센서 결측·수동 조작이 섞인 구간을 따로 표시한다. PWM 최소 가동·휴지 때문에 출력과 릴레이 상태가 다르면 원인을 구분한다.
3. 한 번에 한 가지 변경만 제안한다. 관측 근거로 방향을 설명할 수 있으면 P/I/D 후보 한 세트를 만든다. 값은 각각 현재 적용값의 ±10%, 최초 수동 설정값의 ±50% 안에 둔다. 현재값 또는 수동 기준값이 0인 계수는 그대로 둔다. Ke는 제출하지 않는다. 숫자 변경을 뒷받침할 근거가 없으면 SIMC 성향 변경 하나를 검토한다. 신뢰할 근거가 없거나 평가가 진행 중이면 변경 없음으로 보고하고 액션을 호출하지 않는다.
4. 제출 직전에 적용 P/I/D와 SIMC 성향을 다시 읽는다. 분석 중 설정이 달라졌으면 제출을 생략한다. Smart PID 액션 smart_pid_airconditioner.submit_ai_recommendation을 한 번만 호출한다. 관측 기간과 만료 시각은 시간대가 포함된 ISO 8601로 보내고, 만료는 관측 종료 후 24시간 이내로 정한다. 같은 관측 구간은 같은 ID를 사용한다. evidence에는 구간, 표본 수, 관측 근거, 변경 이유를 2,000자 이내로 적는다.
5. HA가 반환한 applied/held/rejected와 reason을 함께 보고한다. 응답을 못 받으면 같은 날 다른 후보로 재시도하지 않는다. 다른 HA 설정, 스위치, 릴레이를 변경하지 않는다.
```

## 액션 데이터 예시

아래 시각과 게인은 형식 예시입니다. 실행 시 관측 기간, 현재값, 후보와 근거를 실제 조회값으로 바꿉니다.

```yaml
action: smart_pid_airconditioner.submit_ai_recommendation
data:
  entity_id: climate.smart_pid_pwm_heater_switch_heat_control
  recommendation_id: "living-room-2026-12-17T09:00:00+09:00"
  observed_from: "2026-12-10T09:00:00+09:00"
  observed_to: "2026-12-17T09:00:00+09:00"
  expires_at: "2026-12-17T12:00:00+09:00"
  evidence: "실제 이력에서 확인한 구간, 지표, 변경 이유"
  baseline_prediction_mode: balanced
  baseline_pid: {kp: 45, ki: 0.05, kd: 100}
  pid: {kp: 42, ki: 0.05, kd: 100}
```

성향만 제안할 경우 `pid`를 빼고 `prediction_mode: eco`를 보냅니다. `eco`, `balanced`, `comfort` 중 하나를 사용합니다.

처음에는 **AI 추천 반영**을 끈 상태에서 실행하면 `held`와 근거가 스위치 속성에 표시됩니다. 숫자 적용에는 자동제어 모드, **AI 추천 반영**, **AI 추천 PID 적용**, **추천 PID 자동 적용**이 모두 필요합니다. 스위치를 켠 뒤에는 새로운 관측 구간의 추천을 제출합니다. 전송에 사용하는 HA 계정은 관리자 권한이 필요합니다.
