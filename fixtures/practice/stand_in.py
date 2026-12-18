"""연습용 대역. 열린 패킷의 out/에 형식만 맞는 가짜 결과를 써 준다. 시험 코드도 이것을 쓴다.

    python fixtures/practice/stand_in.py <패킷 폴더>

생각하지 않는다. 내용은 늘 같고 모두 지어낸 것이다. 실제 자료나 실제 실험에 쓰지 않는다.
"""
import json
import sys
from pathlib import Path

QUOTES = {"cap": "UV 평판 출력기 6대", "need": "작업 안내물의 갱신이 공정 변경보다 평균 3주 늦다"}
# 두 번째 주장이 인용할 자료. 앞에서부터 묶음에 있는 것을 쓴다(연습에서 운영자가 일부 후보를 거절할 수 있다)
SECOND = [("need-1", QUOTES["need"], "안내물 갱신이 평균 3주 늦다."), ("need-2", "다국어 안내물을 외주로 제작하며", "사업장이 다국어 안내물을 외주로 만든다."),
          ("need-3", "구역 표시가 훼손된 채 한 달 이상", "창고의 구역 표시가 훼손된 채 방치된다."), ("need-8", "원재료 원산지를 먼저 확인한다", "구매자가 표시된 정보를 확인한다."),
          ("cap-2", "내구성 소재 12종을 취급하고", "회사는 내구성 소재를 여러 종 다룬다.")]


def load(path):
    return json.loads(Path(path).read_bytes())


def sources(folder):
    """{'cap-1': 'SRC-0001', ...}. 가상 문서의 제목 끝에 이름이 있다."""
    return {i["title"].split()[-1]: i["source_id"] for i in load(Path(folder) / "in/evidence/index.json")}


def claims(src):
    key, quote, text = next(x for x in SECOND if x[0] in src)
    return [{"claim_id": "C1", "type": "observed", "text": "대상 기업은 평판 출력기 6대를 보유한다.", "evidence": [{"source_id": src["cap-1"], "quote": QUOTES["cap"]}]},
            {"claim_id": "C2", "type": "observed", "text": text, "evidence": [{"source_id": src[key], "quote": quote}]},
            {"claim_id": "C3", "type": "inferred", "text": "출력·설치 역량은 안내물 정기 갱신에 쓸 수 있다.", "premises": ["C1", "C2"]},
            {"claim_id": "C4", "type": "assumed", "text": "구매자는 정기 관리비를 낼 의사가 있다."},
            {"claim_id": "C5", "type": "unknown", "text": "갱신 빈도는 확인하지 못했다."}]


def hypothesis(src, lid, title, derived=None):
    h = {"local_id": lid, "title": title, "body": {
        "problem_need": "작업장 안내물의 갱신이 늦다.", "capability": "대형 출력과 설치.", "novel_relationship": f"{title}: 인쇄 역량과 갱신 필요의 연결.",
        "mechanism": "변경이 생기면 묶음으로 다시 만들어 교체한다.", "actors_transaction": "제조시설이 정기 관리비를 낸다.",
        "economic_logic": "미검증.", "falsification_experiment": "갱신이 드물면 틀린 것이다."},
        "human_social_impact": {"user_benefit": "작업자의 이해", "human_capability": "설치 인력의 활용", "employment": "변화 작음",
                                "social_externality": "폐기물 증가 가능", "harms": "확인된 것 없음. 자료에 단서가 없다"},
        "claims": claims(src), "provenance": {"notes": "시험용"}}
    return {**h, "derived_from": derived} if derived else h


def submission(folder, run, stage, n=2):
    """실행 패킷에 맞는 제출물."""
    folder, src = Path(folder), sources(folder)
    if "elements" in load(folder / "contract.schema.json")["properties"]:
        return {"schema": "mutation.stage_output/0.2", "run_id": run, "stage_id": stage,
                "elements": [{"element_id": "E1", "kind": "function", "text": "물리적 정보의 제작과 설치"}], "claims": claims(src)}
    prior = [(p.stem, h) for p in sorted((folder / "in/stages").glob("*.json")) for h in load(p).get("hypotheses", [])]
    if prior:
        hyps = [hypothesis(src, f"H{i}", h["title"], f"{s}#{h['local_id']}") for i, (s, h) in enumerate(prior, 1)]
    elif "`derived_from`은 쓰지 않는다" in (folder / "CONTRACT.md").read_text("utf-8"):
        hyps = [hypothesis(src, f"H{i}", f"정기 갱신 방안 {'가나다라마바사'[i - 1]}") for i in range(1, n + 1)]
    else:
        hyps = []
    return {"schema": "mutation.submission/0.2", "run_id": run, "stage_id": stage, "generated_candidates": len(hyps) + 3, "hypotheses": hyps}


def record(folder):
    """평가 패킷의 template.json을 채운 기록."""
    t, cards = load(Path(folder) / "template.json"), load(Path(folder) / "cards.json")["cards"]
    role = t["role"]
    if role == "cluster":
        t["clusters"] = [{"members": [c["anon_id"]], "rationale": "혼자"} for c in cards]
    for it in t.get("items", []):
        for d in it.get("dimensions", []):
            d.update(claim_examined="C3", supporting="C1, C2", opposing="없음", conditions="정기 계약", unknowns="C5", further_verification="면담",
                     verdict="조건부 성립")
        if role == "assessor":
            it["novelty"].update(value="신규 후보", basis="자료에 없다")
            it["serious_harm"]["basis"] = "단서 없음"
        if role == "adversarial":
            it["basis"] = "문서 근거상 반증하지 못함"
            it["findings"] = [{"kind": "hidden_premise", "description": "지불 의사를 전제한다"}]
        for e in it.get("evidence_support", []):
            e["supports"] = "yes"
    if "partition" in t:
        ids = [c["anon_id"] for c in cards]
        t["partition"] = {"group_1": ids[::2], "group_2": ids[1::2]}
    return t


def main(folder):
    folder = Path(folder)
    if (folder / "template.json").exists():
        name, obj = "record.json", record(folder)
        if obj.get("slot") == "A2" and obj["items"]:  # 판정할 불일치를 하나 만들어 둔다
            obj["items"][0]["dimensions"][0]["verdict"] = "판단 유보"
    else:
        line = next(x for x in (folder / "BRIEF.md").read_text("utf-8").splitlines() if x.startswith("- 실행 ID:"))
        name, obj = "submission.json", submission(folder, *line.split("`")[1::2])
    (folder / "out" / name).write_bytes(json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8"))
    print(f"out/{name} written")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1], "BRIEF.md").is_file():
        sys.exit("usage: python stand_in.py <packet folder>")
    main(sys.argv[1])
