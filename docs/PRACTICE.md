# 연습: 처음부터 보고서까지

> 명령을 치지 않고 화면에서 하려면 `tools\practice_app\start.cmd`를 연다. 하는 일은 같고, 의견을 바로 남길 수 있다.

가상 자료로 실험 하나를 끝까지 해 본다. 에이전트와 평가자의 일은 **연습용 대역**이 대신한다. 형식만 맞는 가짜 글을 쓰는 작은 프로그램이고, 모델이나 네트워크를 쓰지 않는다. 나온 숫자에는 아무 뜻이 없다.

명령은 **PowerShell 창 하나**에서 위에서부터 차례로 실행한다. 창을 닫았으면 0번을 다시 하고 멈춘 곳부터 잇는다. 어디까지 했는지 모르겠으면 `mwb status`를 친다.

막히거나 설명이 모자란 곳이 있으면 몇 번에서 그랬는지 적어 둔다. 그 기록이 MVP 인수 조건의 하나다([08 §9.5](../08_MVP_PRD.md)).

## 0. 준비

설치는 [사용 안내](USAGE.md#설치)에 있다. 프로젝트 폴더로 가서 연습용 위치를 정한다.

```powershell
cd C:\Users\chpyo\Project_MUTATION
```

```powershell
$practice = "C:\Users\chpyo\wb_practice"
```

```powershell
$env:MWB_VAULT = "$practice\vault"
```

```powershell
Set-Alias mwb "$pwd\.venv\Scripts\mwb.exe"
```

```powershell
function Invoke-StandIn { & "$pwd\.venv\Scripts\python.exe" fixtures\practice\stand_in.py (Get-ChildItem "$practice\packets" -Directory).FullName }
```

## 1. Vault, 사례, 자료

Vault는 기록이 쌓이는 폴더이고, packets는 에이전트에게 줄 폴더가 하나씩 놓이는 곳이다.

```powershell
mwb init --project . --packet-root "$practice\packets"
```

```powershell
mwb case add --name "가상 기업" --usage development --stage V0 --test-data
```

```powershell
foreach ($n in "cap-1","cap-2","cap-3","need-1","need-2","need-3") { mwb source add --meta "fixtures\practice\$n.meta.json" --original "fixtures\sources\$n.txt" --snapshot "fixtures\sources\$n.txt" }
```

필요 자료 3건은 AI가 찾아 온 것으로 되어 있다(`need-1.meta.json`의 `found_by`). AI가 찾은 후보 가운데 쓰지 않기로 한 것은 이유와 함께 남긴다. 이유는 `not_found`(없는 자료), `not_public`, `off_topic`, `duplicate`, `other` 가운데 하나다.

```powershell
mwb decide --kind candidate_rejected --target CASE-0001 --rule not_found --text "가상 보고서(출처가 열리지 않음)" --rationale "AI가 지어낸 것으로 보인다" --by "연습"
```

```powershell
mwb bundle freeze --case CASE-0001 --sources "SRC-0001,SRC-0002,SRC-0003,SRC-0004,SRC-0005,SRC-0006"
```

## 2. 명세 등록과 승인

시험용 명세와 규칙 19개를 등록하고 검토와 승인을 기록한다. 1~2분 걸린다.

```powershell
foreach ($f in @("method\rules\quote-match-0.3.0.json","method\rules\identifiers.json") + (Get-ChildItem fixtures\method\*.json).FullName) { $ref = @(mwb spec register $f)[0]; mwb decide --kind spec_review --target $ref --reviewer ai_session --same-session yes --text "연습" --rationale "연습" --by "연습"; mwb decide --kind spec_approval --target $ref --text "승인" --rationale "연습" --by "연습" }
```

## 3. 사전등록과 고정점

실험 조건을 먼저 고정한다. 무엇을 정하는지 [prereg.json](../fixtures/practice/prereg.json)을 열어 본다. 이 초안은 두 AI가 따로 검토한 뒤 고친 것이다([검토 기록](review/CONDITIONS_REVIEW.md)).

```powershell
mwb exp prereg fixtures\practice\prereg.json
```

이 초안은 AI가 쓴 것으로 되어 있다. 그런 초안은 결과를 좌우하는 세 항목(무엇을 적격으로 셀지, 어떤 실행을 무효로 할지, 어떻게 집계할지)을 하나씩 승인해야 전체를 승인할 수 있다. 파일의 `draft.rationale`에 항목마다 AI가 적은 이유가 있다.

```powershell
foreach ($k in "eligibility","invalidation_rules","analysis") { mwb decide --kind prereg_item_approval --target "EXP-0001/v1#$k" --text "승인" --rationale "읽고 동의함" --by "연습" }
```

```powershell
mwb decide --kind prereg_approval --target EXP-0001/v1 --text "승인" --rationale "연습" --by "연습"
```

고정점은 지금까지의 기록을 대표하는 해시 한 줄이다.

```powershell
mwb anchor
```

실제 실험에서는 가운데 줄의 해시를 이 PC 밖(종이, 사진)에 남기고 선언한다. 연습에서는 남기지 않고 선언만 한다.

```powershell
mwb anchor --declared @(mwb anchor)[1] --medium "연습이라 남기지 않음"
```

## 4. 실행

세 명령이 한 바퀴다. 패킷을 발급하고, 대역이 `out\submission.json`을 쓰고, 제출한다. **첫 바퀴는 하나씩** 하면서 `packets` 안에 생긴 폴더의 `BRIEF.md`와 `CONTRACT.md`를 열어 본다.

```powershell
mwb run issue EXP-0001
```

```powershell
Invoke-StandIn
```

```powershell
mwb run submit --profile fixtures\practice\profile.json
```

두 방법을 두 번씩 돌리므로 과업은 모두 10개다. 남은 아홉 바퀴는 한 번에 돌린다.

```powershell
foreach ($i in 1..9) { mwb run issue EXP-0001; Invoke-StandIn; mwb run submit --profile fixtures\practice\profile.json }
```

```powershell
mwb status
```

다음 할 일이 `exp seal`이면 실행이 끝난 것이다.

## 5. 봉인과 평가

봉인하면 가설마다 출처를 지운 평가 카드가 만들어진다.

사전등록에서 평가의 품질을 보려고 카드 2장을 심기로 했으므로 그 카드를 함께 준다.

```powershell
mwb exp seal EXP-0001 --control-cards fixtures\practice\controls.json
```

```powershell
mwb anchor --declared @(mwb anchor)[1] --medium "연습이라 남기지 않음"
```

평가자 하나를 해 본다. 제출하기 전에 `packets` 안의 `cards.json`에서 어느 카드가 어느 방법에서 나왔는지 알아볼 수 있는지 살펴본다. 알 수 없어야 한다.

```powershell
mwb eval issue EXP-0001 --role assessor --slot A1
```

```powershell
Invoke-StandIn
```

```powershell
mwb eval submit EXP-0001 --role assessor --slot A1 --profile fixtures\practice\profile.json
```

`--profile`은 누가 평가했는지의 보고다.

나머지 평가자, 적대적 검토자, 군집 판정자 둘:

```powershell
foreach ($x in @("assessor","A2"),@("adversarial","R1"),@("cluster","J1"),@("cluster","J2")) { mwb eval issue EXP-0001 --role $x[0] --slot $x[1]; Invoke-StandIn; mwb eval submit EXP-0001 --role $x[0] --slot $x[1] --profile fixtures\practice\profile.json }
```

운영자의 근거 검토:

```powershell
mwb eval issue EXP-0001 --role operator_review
```

```powershell
Invoke-StandIn
```

```powershell
mwb eval submit EXP-0001 --role operator_review
```

## 6. 판정

마지막 출력에 나온 두 파일을 연다. `adjudication.md`는 평가자끼리 다르게 본 곳의 정리이고, `adjudication.json`은 채울 양식이다.

```powershell
notepad "$env:MWB_VAULT\derived\EXP-0001\adjudication.md"
```

```powershell
notepad "$env:MWB_VAULT\derived\EXP-0001\adjudication.json"
```

카드마다 `"operator_eligible": null`을 `true`나 `false`로 바꾸고 `"basis"`의 따옴표 안에 이유를 적은 뒤 저장한다.

```powershell
mwb eval submit EXP-0001 --role adjudication --file "$env:MWB_VAULT\derived\EXP-0001\adjudication.json"
```

거부되면 어느 칸이 문제인지 나온다. 고쳐서 다시 낸다.

```powershell
mwb anchor --declared @(mwb anchor)[1] --medium "연습이라 남기지 않음"
```

## 7. 해제와 보고

```powershell
mwb decide --kind unblind_approval --target EXP-0001 --text "승인" --rationale "연습" --by "연습"
```

```powershell
mwb exp unblind EXP-0001
```

```powershell
mwb exp report EXP-0001
```

```powershell
notepad "$env:MWB_VAULT\derived\EXP-0001\report.md"
```

첫머리에 "시험용 — 연구 기록 아님"이 있어야 한다. 3.3절에는 같은 방법을 두 번 돌린 차이(기준선)가, 3.5절에는 한쪽에만 있는 관계의 내역이, 7.5절에는 심은 카드의 결과가 나온다.

## 8. 점검

```powershell
mwb verify --anchor @(mwb anchor)[1]
```

`[실패]`가 없으면 끝이다. 연습 폴더 `wb_practice`는 지워도 된다.

## 더 해 보기: 손으로 쓴 제출 하나

인수 시험 AT-01에는 사람이 직접 쓴 제출이 하나 필요하다. 새 연습 폴더로 0~3번을 다시 하고, 4번의 첫 바퀴에서 `Invoke-StandIn` 대신 패킷의 `BRIEF.md`와 `CONTRACT.md`만 보고 `out\submission.json`을 직접 쓴다. 거부되면 나온 이유를 보고 고친다. 재제출은 한 번까지다. 사전등록의 무효 규칙 때문에, 직접 쓰려면 `prereg.json`의 사본에서 기준 방법(`arms`의 첫째)의 `profile.agent`를 "사람"으로 바꿔 등록하고, 제출할 때의 프로파일에도 `agent`를 "사람"으로 적는다. 화면에서 하는 연습 앱에서는 조건을 검토할 때 고르면 된다.
