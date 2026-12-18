# 요구 대조표 (08 §5 ↔ 시험)

- **수행일:** 2026-12-17. 인수 조건 3("모든 요구에 대응 시험이 있고 통과")을 확인하려고 FR-01~83을 코드, 시험과 하나씩 대조했다.
- **한 사람의 검토가 아니다.** 코드를 쓴 AI 세션이 대조했다.
- 시험 파일은 줄여 적었다: **02**=`test_at02_at03_at04`, **05**=`test_at05_at06`, **07**=`test_at07_at08_at09`, **10**=`test_at10_end_to_end`, **R**=`test_review_regressions`, **Q**=`test_requirements`(이번에 더함). 같은 날의 재검토에서 나온 회귀 시험은 `test_rereview_regressions`에 있다([기록](../review/CODE_REVIEW.md#재검토-2026-12-17)).

## 대조에서 나온 것

| 요구 | 문제 | 처리 |
| --- | --- | --- |
| FR-58 | **평가자가 지지·반대 근거, 적용 조건, 미확인 정보, 추가 검증을 빈칸으로 내도 수락됐다.** "없음"과 "보지 않음"이 구분되지 않는다 | 고침. 빈칸은 거부하고 "없음"을 적게 한다 |
| UT-11 | 판정 기록에 필요한 익명 ID와 평가자 간 불일치를 볼 방법이 없었다 | 고침. 평가 기록이 다 모이면 `derived/`에 정리와 빈 양식을 쓴다(F-19) |
| 인수 조건 4 | 사용 안내가 사전등록의 예로 시험용 파이썬 코드를 가리켰다 | 고침. [연습 안내](../PRACTICE.md)와 `fixtures/practice/`. 안내의 명령은 시험이 그대로 실행한다 |
| FR-08, 12, 15, 16, 28, 33, 48, 55, 57, 62, 65, 73, 78, 79, 82 | 동작은 맞지만 시험이 없거나 일부뿐이었다 | **Q**에 시험을 더했다 |

## 표

| FR | 시험 | FR | 시험 |
| --- | --- | --- | --- |
| 01 | 10 `vault_refuses_bad_locations`, 07 `vault_md_lists…` | 43 | 05 `warnings_and_changes_outside`, Q `fr78` |
| 02 | 10 `events_are_utc…`, 02의 거부 시험 전부 | 44 | 02 `e16` |
| 03 | 10 `command_list…`(수정·삭제 명령 없음) | 45 | 07 `e15_e18` |
| 04~06 | 07 `e28`, `e29`, `e30`, `killed_while…` | 46 | 05 `warnings_and_changes_outside` |
| 07 | 07 `e31`, `racing_writers…`, R `m6` | 47 | 07 `changed_packet_input…`, `e38`, R `m5_trivial…` |
| 08 | 07 `e25`~`e27`, `e32`, Q `fr08` | 48 | 07 `e17`, `e15_e18`, Q `fr48` |
| 09 | 02 `prereg_needs_approval…`, `e21_e23_e24` | 49 | 10 `profile_is_required…`, R `m5_model_switch…`, `m5_tool_version…` |
| 10 | 05 `e08_e09`(BOM까지 보존) | 50 | 10 `session_log…`, R `c2_session_logs` |
| 11 | 05 `rejection_message…`, 07 `console…` | 51 | 05 `path_comes_from_stage…` |
| 12 | Q `fr12_fr82`(기록할 수 있음). **강제는 못 한다** | 52 | 02 `e20`, 07 `min_valid_runs…` |
| 13, 14 | 07 `e33` | 53 | 05 `eval_packet_has_no_provenance`, R `m1` |
| 15, 16 | Q `fr15_fr16`, 05 `bom_snapshot…` | 54 | 05 `altered_card…`, `altered_submission…` |
| 17 | 07 `e34` | 55 | 05 `card_order…`, Q `fr55` |
| 18 | 02 `at02_changed_evidence…` | 56 | 05 `leak_scan…`, `random_ids…`, R `h4` |
| 19 | 10 `full_flow…` | 57 | 02 `e21_e23_e24`, Q `fr57` |
| 20~22 | 02 `e35`, 07 `spec_must_be_inside…` | 58 | 05 `e22`, Q `fr58_fr62` |
| 23 | 10 `fr23` | 59~61 | 05 `e22` |
| 24 | 02 `e06`, R `m2` | 62 | 05 `e22`, Q `fr58_fr62` |
| 25 | 07 `e36` | 63 | 05 `other_roles…`, 10 `full_flow…` |
| 26 | 07 `e37`, `development_case…` | 64 | 05 `e22`(partition), 10 `adjusted_rand…` |
| 27 | 02 `e03` | 65 | Q `fr65`, R `l2` |
| 28 | Q `fr28`, 02 `prereg_contradictions` | 66 | 05 `other_roles…` |
| 29 | 02 `at02_every_frozen…`, `e02` | 67, 68 | 02 `e21_e23_e24`, `e24`, R `m9` |
| 30 | 02 `prereg_revision…` | 69~72 | 10 `full_flow…`, R `two_cases_three_arms…`(손 계산) |
| 31 | 02 `confirmatory_needs…` | 73 | Q `fr73_fr79` |
| 32 | 02 `prereg_needs_approval…` | 74 | 10 `operator_judged…`, `full_flow…` |
| 33 | 10 `plan_is_deterministic…`, Q `fr33`, 02 `runs_follow…` | 75, 76 | 10 `full_flow…` |
| 34~36 | 02 `e04`, `e05`, `e07` | 77 | 10 `full_flow…` |
| 37~39 | 02 `packets_same_evidence…`, `report_lists…` | 78 | Q `fr78`, 10 `full_flow…` |
| 40 | 02 `e19` | 79 | Q `fr73_fr79` |
| 41 | 07 `e38`, `submission_that_is_a_link…` | 80 | 10 `full_flow…` |
| 42 | 05 `e08_e09`, `e11_e12_e13`, R `random_agent_garbage…` | 81 | 10 `confirmatory…`, R `l4` |
| | | 82, 83 | Q `fr12_fr82`, 07 `e39`, `source_deletion…`, R `h1` |

**2026-12-18에 더한 것.** 자료를 찾은 주체와 거절한 후보(FR-14), 사전등록 초안의 주체와 항목별 승인(FR-32), 보고서 3.5·3.6절(FR-69, FR-71)의 시험은 `test_proposals`에 있다.

**남은 한계.** FR-12(되돌린 뒤 기록)는 Workbench가 알 수 없어 강제하지 못한다. 시험이 있다는 것은 그 동작을 한 번 이상 확인했다는 뜻이지 결함이 없다는 뜻이 아니다.
