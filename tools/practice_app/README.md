# 연습 앱

가상 자료로 실험 하나를 처음부터 보고서까지 화면에서 해 보는 도구다. `start.cmd`를 두 번 누르면 브라우저에 열린다.

- **`mwb` 본체가 아니다.** 본체에는 웹 화면을 두지 않는다(08 §4.4). 이 앱은 사용자가 요청한 시험용 도구이고, 정해진 `mwb` 명령을 대신 쳐 줄 뿐이다. 실제 자료나 실제 실험에는 쓰지 않는다.
- 이 PC에서만 열린다(`127.0.0.1`). 다른 웹 페이지가 명령을 보내지 못하게 실행할 때마다 새 토큰을 쓴다.
- 자료 후보 검토와 항목별 승인 화면은 본체의 기록 기능(`candidate_rejected`, `prereg_item_approval`)을 그대로 쓴다. 후보는 `fixtures/practice/candidates.json`의 지어낸 것이다.
- 연습 기록: `%USERPROFILE%\wb_practice\<시각>\`. 새로 시작해도 앞의 기록은 남는다.
- 의견: `feedback/practice.jsonl`에 한 줄씩. 답은 `feedback/responses.json`에 `{"FB-001": {"status": "반영함", "note": "…"}}`로 쓰면 화면에 나온다.
- `steps.py`와 `index.html`은 고치면 바로 반영된다. `server.py`를 고쳤으면 다시 켠다.
