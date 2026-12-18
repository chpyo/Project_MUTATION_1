# mwb 사용 안내

`mwb`는 비교 실험의 조건을 고정하고, 에이전트에게 줄 작업 폴더(패킷)를 만들고, 돌아온 결과를 검사하고, 맹검 평가를 모아 집계한다. 모델을 호출하지 않고 네트워크를 쓰지 않는다.

**지금 쓸 수 있는 범위:** 가상 자료. 실제 기업 자료, 실제 에이전트 세션, 실제 비교 실험은 각각 [선행 조건](DECISIONS_REQUIRED.md)이 남아 있다.

## 설치

프로젝트 폴더에서 한 번만 한다. 시스템 전역에는 아무것도 설치하지 않는다.

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -e ".[test]"
```

이후 `.venv\Scripts\mwb`로 실행한다. 아래에서는 `mwb`로 줄여 쓴다.

Vault 폴더는 `--vault <폴더>`로 주거나 환경 변수로 정한다.

```powershell
$env:MWB_VAULT = "C:\원하는\위치\vault"
```

막히면 `mwb status`를 친다. 지금 상태와 다음에 칠 명령을 알려 준다.

처음이라면 연습을 먼저 한다. 가상 자료로 처음부터 보고서까지 가 본다. `tools\practice_app\start.cmd`를 두 번 누르면 브라우저에서 단계마다 눌러 가며 할 수 있고, 명령을 직접 치려면 [연습 안내](PRACTICE.md)를 본다.

## 흐름

### 1. Vault

```powershell
mwb init --project C:\Users\chpyo\Project_MUTATION --packet-root C:\원하는\위치\packets
```

Vault와 패킷 폴더는 프로젝트 밖에 있어야 하고, 패킷 폴더의 상위 어디에도 `AGENTS.md`·`CLAUDE.md`·`.git`이 없어야 한다. 세션이 경로를 보므로 경로에 `MUTATION`, `mwb`, `B2` 같은 말도 쓸 수 없다.

### 2. 사례와 자료

```powershell
mwb case add --name "가상 기업" --usage evaluation --stage V0 --test-data
```

```powershell
mwb source add --meta meta.json --original 원본파일 --snapshot 본문.txt
```

```powershell
mwb decide --kind candidate_rejected --target CASE-0001 --rule off_topic --text "후보의 출처" --rationale "..." --by "이름"
```

```powershell
mwb bundle freeze --case CASE-0001 --sources SRC-0001,SRC-0002
```

- `--usage`는 `development`(명세를 다듬는 데 쓰는 사례)나 `evaluation`(평가용)이다. 평가용 사례는 결과를 본 뒤 등록한 명세로 다시 평가할 수 없다.
- `meta.json`의 항목은 [source_meta.schema.json](../method/contracts/source_meta.schema.json)에 있고, 채워진 예는 [cap-1.meta.json](../fixtures/practice/cap-1.meta.json)이다. `--snapshot`은 원본에서 뽑은 UTF-8 텍스트이고 인용 검사의 기준이 된다.
- **같은 내용의 웹 본문이 있으면 PDF 대신 그것으로 스냅샷을 만든다.** PDF는 낱말이 줄 끝에서 잘리고, 추출 도구에 따라 표가 깨진다. PDF를 썼으면 추출 도구를 메타에 적는다. 사전등록의 `quote_rule`은 자료의 종류와 상관없이 `quote-match@0.3.0`으로 한다.
- 메타의 `found_by`에는 자료를 찾은 주체(`operator`나 `ai_session`)를 적는다. **AI가 찾아 온 자료는 출처를 직접 열어 본 뒤** `origin_checked`를 `opened`로 적어야 등록된다. AI의 요약이 아니라 원문을 스냅샷으로 쓴다.
- AI가 찾은 후보 가운데 쓰지 않기로 한 것도 남긴다. 이유(`--rule`)는 `not_found`, `not_public`, `off_topic`, `duplicate`, `other` 가운데 하나다. 대상 기업에 맞는지로 고르지 않는다.
- 묶음에는 `public` 등급만 들어간다.

### 3. 명세

```powershell
mwb spec register fixtures\method\OP-04.json
```

등록한 판본마다 검토와 승인을 기록해야 사전등록에 쓸 수 있다.

```powershell
mwb decide --kind spec_review --target OP-04@0.1.0 --reviewer ai_session --same-session yes --text "검토함" --rationale "..." --by "이름"
```

```powershell
mwb decide --kind spec_approval --target OP-04@0.1.0 --text "승인" --rationale "..." --by "이름"
```

### 4. 사전등록

```powershell
mwb exp prereg prereg.json
```

항목은 [prereg.schema.json](../method/contracts/prereg.schema.json)에 있다. 빠진 항목은 모두 알려 주고, 기본값으로 채우지 않는다. 채워진 예는 [fixtures/practice/prereg.json](../fixtures/practice/prereg.json)이다.

`draft`에는 초안을 누가 썼는지, 누가 따로 검토했는지(`reviews`) 적는다. AI가 쓴 초안은 다른 회사의 AI나 사람이 초안 작성자의 설명을 보지 않고 따로 검토하게 하는 것을 권한다([해 본 기록](review/CONDITIONS_REVIEW.md)). AI 세션이 썼으면 적격 기준(`eligibility`), 무효 규칙(`invalidation_rules`), 집계 방식(`analysis`)마다 이유가 있어야 하고, 이 항목들을 하나씩 승인한 뒤에 전체를 승인할 수 있다.

```powershell
mwb decide --kind prereg_item_approval --target "EXP-0001/v1#eligibility" --text "승인" --rationale "..." --by "이름"
```

```powershell
mwb decide --kind prereg_approval --target EXP-0001/v1 --text "승인" --rationale "..." --by "이름"
```

### 5. 고정점 — 사전등록, 봉인, 판정 뒤마다

```powershell
mwb anchor
```

출력된 해시 한 줄을 **이 PC 밖**에 남긴다(종이, 휴대전화 사진 등). 그다음 남겼다고 선언한다.

```powershell
mwb anchor --declared <해시> --medium "공책 3쪽"
```

이것이 없으면 원장 끝부분이 지워져도 알 수 없다. 실제로 남겼는지는 프로그램이 확인하지 못한다.

### 6. 실행 — 남은 실행이 없을 때까지 반복

```powershell
mwb run issue EXP-0001
```

알려 준 폴더에서 새 세션을 열고, 함께 알려 준 운영자용 안내(`START.md`, Vault 안)대로 한다. 세션이 `out\submission.json`을 쓰면:

```powershell
mwb run submit --profile profile.json --session-log 세션기록.jsonl
```

- `profile.json`은 실제로 쓴 모델·도구·사용량의 보고다([예](../fixtures/practice/profile.json), [형식](../method/contracts/profile.schema.json)). 값마다 `observed` / `self-reported` / `unknown`을 붙인다. `--session-log`는 선택이다.
- 거부되면 이유가 나온다. 한도 안에서 같은 폴더의 파일을 고쳐 다시 낸다.
- 세션이 죽었거나 포기하면 아래를 친다. 같은 단계를 한도 안에서 다시 발급할 수 있다.

```powershell
mwb run close --reason session_error --note "설명" --session-log 세션기록.jsonl
```

공급자의 안전장치가 세션을 멈췄으면 사유를 `provider_safeguard`로 적는다. 도중에 모델이 바뀌었으면 `profile.json`의 `model`에 실제로 쓴 모델을 모두 적는다. 도구, 판본, 모델, 추론 강도, 허용한 도구, 네트워크, 시작 방식은 사전등록과 글자 그대로 대조하고 다르면 보고서에 표시한다. 확인하지 못한 값은 `unknown`으로 적는다. 자동 업데이트로 판본이 달라지기 쉬우니 세션을 열기 전에 `--version`을 확인한다.

### 7. 봉인과 평가

```powershell
mwb exp seal EXP-0001
```

(보정용 카드를 사전등록했으면 `--control-cards 파일`을 붙인다.) 고정점을 남긴 뒤 역할마다:

```powershell
mwb eval issue EXP-0001 --role assessor --slot A1
```

```powershell
mwb eval submit EXP-0001 --role assessor --slot A1 --profile profile.json
```

`--profile`은 실제로 평가한 모델과 도구의 보고다. `operator_review`에는 붙이지 않는다. 버린 평가 세션과 기록을 내지 않은 평가자는 보고서에 나온다.

역할은 `assessor`, `adversarial`, `cluster`, `operator_review`(slot 없음)다. 평가자는 폴더의 `template.json`을 채워 `out\record.json`에 쓴다. 빈칸은 거부된다. 해당하는 것이 없으면 "없음"이라고 적는다.

필요한 기록이 다 모이면 Vault의 `derived\EXP-0001\`에 두 파일이 생긴다. `adjudication.md`는 평가자끼리 다르게 본 곳과 반대 의견의 정리이고, `adjudication.json`은 빈 판정 양식이다. 카드마다 `operator_eligible`에 `true`나 `false`, `basis`에 이유를 적고 낸다.

```powershell
mwb eval submit EXP-0001 --role adjudication --file "$env:MWB_VAULT\derived\EXP-0001\adjudication.json"
```

### 8. 해제와 보고

고정점을 남긴 뒤:

```powershell
mwb decide --kind unblind_approval --target EXP-0001 --text "승인" --rationale "..." --by "이름"
```

```powershell
mwb exp unblind EXP-0001
```

```powershell
mwb exp report EXP-0001
```

보고서는 Vault의 `derived\EXP-0001\report.md`다. 1절(읽기 전에)을 건너뛰지 않는다.

## 점검과 백업

```powershell
mwb verify --anchor <가장 최근에 남긴 해시>
```

백업은 Vault 폴더를 통째로 다른 디스크에 복사하고, 복사본에 위 명령을 실행해 확인한다. 되돌린 뒤에는 `mwb decide --kind vault_restored`로 기록한다.

자료의 삭제를 요구받으면 `mwb decide --kind source_deletion --target SRC-0003 …`으로 기록하고 `evidence\SRC-0003`을 지운다. 패킷 사본은 `runs\` 안에 남아 있고 `mwb verify`가 그 목록을 알려 준다. 제출물 속 인용문과 백업은 따로 확인한다.

## 문제가 생기면

| 메시지 | 할 일 |
| --- | --- |
| 다른 쓰기 명령이 진행 중이다 | 그 명령이 끝나기를 기다린다 |
| 죽은 프로세스의 잠금이 남아 있다 | 돌고 있는 mwb가 없음을 확인하고 같은 명령에 `--break-stale-lock`을 `mwb` 바로 뒤에 붙인다 |
| 원장이 손상되었다 | 쓰지 말고 백업에서 되돌린다. 쓰다 만 마지막 줄은 저절로 정리되므로 이 메시지가 나오지 않는다 |
| 패킷은 Vault에 보관했지만 폴더를 지우지 못했다 | 그 폴더에서 연 세션을 닫고 다음 명령을 실행한다 |
| 사전등록한 입력이 바뀌었다 | 명세 파일을 되돌리거나, 바꾸려면 새 판본으로 새 실험을 등록한다 |

## 시험

```powershell
.venv\Scripts\python -m pytest -q
```

전체에 17분쯤 걸린다. 가상 자료만 쓰고 임시 폴더에서 돈다.
