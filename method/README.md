# method/ — 방법의 내용과 계약

- `contracts/`: 기록의 JSON Schema(정본)와 교차 규칙([RULES.md](contracts/RULES.md)).
- `rules/`: 인용 일치 규칙, 식별자 금칙 목록. `mwb spec register`로 등록하는 명세다.
- 연산·절차·평가 기준·가설 양식은 아직 여기 없다. 연구 방법 결정(D-03·04·05·13)이 나면 추가한다. 시험용 가상 명세는 `fixtures/`에 있고 `test_spec: true`로 표시한다.

명세 하나는 JSON 파일 하나이고, 산문이 필요한 종류는 `prose`가 가리키는 같은 폴더의 Markdown과 쌍을 이룬다. 판본을 올릴 때는 새 파일을 만든다.
