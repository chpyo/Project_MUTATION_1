# Architecture Decision Records — Project_MUTATION

2026-12-16 사용자가 ADR 12건을 승인했다. ADR-0009의 2부(연산 조합, 기준군)는 연구 방법 결정이라 따로 두었고 2026-12-21에 승인했다(D-04). 같은 날 ADR-0016을 조건부로 승인했다(D-21).

상태 값: 제안(Proposed) → 승인(Accepted) / 기각(Rejected) → 대체(Superseded by ADR-xxxx). 승인된 ADR은 고치지 않고 새 ADR로 대체한다. 제안 상태의 ADR은 [적대적 리뷰](../review/ADVERSARIAL_REVIEW.md)를 반영해 2026-12-16에 개정했다(0010 제외).

| 번호 | 제목 | 핵심 결정(제안) | 상태 |
| --- | --- | --- | --- |
| [0001](ADR-0001-workbench-form.md) | Workbench의 형태 | 로컬 Python CLI 한 개 + 구조화 파일. 모델을 호출하지 않는다. 명령 19개 | 승인 |
| [0002](ADR-0002-agent-integration.md) | 에이전트 연동 | 패킷 기반 파일 인계가 기본. 세션 기록 첨부는 보강. 헤드리스 호출은 별도 승인 대상 | 승인 |
| [0003](ADR-0003-storage-layout.md) | 저장 배치 | 방법·코드 저장소(Git)와 Vault(Git 없음) 분리. 회수한 패킷은 Vault에. 백업은 고정점 대조 검증 포함 | 승인 |
| [0004](ADR-0004-ledger-and-records.md) | 기록 모델 | 추가 전용 원장, 불변 기록, 상태는 유도, 원자적 쓰기와 복구, 수동 고정점. 상태 기계는 코드에 고정 | 승인 |
| [0005](ADR-0005-formats-ids-schema-versioning.md) | 형식·해시·식별자·스키마 판본 | Markdown과 JSON만. 파일 해시는 원 바이트. 인용 일치 규칙의 정의. 식별자 6종 | 승인 |
| [0006](ADR-0006-arm-isolation.md) | 비교군 격리 | 프로젝트·Vault 밖 패킷, 한 번에 하나, 상위 경로 검사, M1만 단계별 발급, 산출물 접수 제한 | 승인 |
| [0007](ADR-0007-blinded-evaluation.md) | 맹검 평가 | 결과 변수는 맹검 기록에 규칙을 적용해 산정, 운영자 판단은 분리 보고. 구조적 익명화, 역할 분리, 증거 수준 표시, 식별 가능성 측정 | 승인 |
| [0008](ADR-0008-evidence-contract.md) | 근거 계약 | 주장 유형 5종, 축자 인용 검사(L1), 뒷받침 여부는 L2, 스냅샷 충실도는 표본 대조 | 승인 |
| [0009](ADR-0009-method-as-data-and-minimal-operators.md) | Method as Data, 최소 연산 조합, 기준군 | 방법의 내용은 판본 있는 파일. M1 제안 OP-02 → (OP-04 ∥ OP-05) → RO-02. 기준군은 자기 주도형 | 승인 (2부는 2026-12-21) |
| [0010](ADR-0010-local-model-role.md) | 로컬 모델의 역할 | MVP 범위에서 제외. 추출 보조는 선택 후보 | 승인 |
| [0011](ADR-0011-security-and-data-boundary.md) | 보안·자료 등급·외부 전송 | MVP는 공개·가상 자료만. 방법 명세·가설의 전송에 사전 승인. 비밀값 불필요 설계 | 승인 |
| [0012](ADR-0012-deferred-technologies.md) | 지금 도입하지 않는 것 | 지식 그래프, DB, 벡터 검색, 오케스트레이션, Vault Git, YAML 등과 재검토 조건 | 승인 |
| [0013](ADR-0013-quote-match-for-pdf.md) | PDF 자료의 인용 일치 | 웹 본문 우선. 숫자 사이가 아닌 공백은 무시하는 `quote-match@0.2.0`. ADR-0005의 인용 일치 규칙 2·5번을 대체 | 승인 |
| [0014](ADR-0014-quote-number-edges.md) | 인용과 숫자의 경계 | 숫자의 가운데에서 자른 인용을 거부하는 `quote-match@0.3.0`. 0013의 2번을 대체 | 승인 |
| [0015](ADR-0015-research-assessor.md) | 웹에서 조사하는 평가자 | 카드만 보는 평가와 나란히, 출처를 남기며 조사하는 맹검 평가 역할을 더한다. 가설이 검색어로 밖에 나간다 | **제안** |
| [0016](ADR-0016-track-research-sessions.md) | 갈래별 조사 세션 | 역량·필요·변화·유사 사례를 서로 모르는 세션이 따로 조사하고, 원문만 등록하며, 운영자가 승인한다. 회사를 아는 것은 역량 갈래뿐 | 승인(조건부, 2026-12-21) |

각 ADR은 상태, 맥락, 선택지, 결정, 근거, 예상 결과 및 위험, 재검토 조건을 담는다. 기술 검증 근거는 [../verification/TECH_VERIFICATION.md](../verification/TECH_VERIFICATION.md)를 본다. 기술 검증은 개정 전의 초안을 대상으로 했다.
