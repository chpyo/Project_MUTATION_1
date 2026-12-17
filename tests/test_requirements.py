"""요구 대조(docs/verification/REQUIREMENTS_TRACE.md)에서 시험이 없던 요구. 이름의 번호는 08 §5의 FR이다."""
import json
import unicodedata

import pytest

from mwb import cli
from mwb.experiment import make_plan
from mwb.util import canon, sha256, sha_file
from test_at02_at03_at04 import issue_arm
from test_at05_at06 import put_record
from test_at07_at08_at09 import bump, lines, rewrite
from world import dump


def failed_items(w):
    assert w.run("verify") == cli.VERIFY_FAILED
    return {x.split()[1] for x in w.out if x.startswith("[실패]")}


def forge(w, change):
    """원장을 고치고 사슬을 다시 계산한다. 사슬 검사(1번)는 통과하게 된다."""
    evs, prev = [], "0" * 64
    for ln in lines(w):
        e = json.loads(ln)
        e.pop("hash")
        change(e)
        e["prev"] = prev
        e["hash"] = prev = sha256(canon(e))
        evs.append(canon(e))
    rewrite(w, evs)


def report(w):
    return (w.vault_dir / "derived" / w.exp / "report.md").read_text("utf-8")


# ------------------------------------------------------------------ Vault와 자료
def test_fr08_references_spec_versions_and_frozen_copies(w):
    """verify의 3, 5, 6번 항목이 각각 실패할 수 있다."""
    w.ready()
    good = lines(w)

    def lost_source(e):
        if e["kind"] == "bundle.frozen":
            e["data"]["sources"][0] = "SRC-0999"
    forge(w, lost_source)
    assert failed_items(w) == {"3"}
    rewrite(w, good)

    def twin(e):  # OP-05의 등록 사건을 OP-04의 두 번째 등록으로 바꾼다
        if e["kind"] == "spec.registered" and e["subject"] == "OP-05@0.1.0":
            e["subject"] = "OP-04@0.1.0"
    forge(w, twin)
    assert "5" in failed_items(w)
    rewrite(w, good)
    p = w.vault_dir / "experiments/EXP-0001/v1/frozen/fixtures/method/OP-04.md"
    p.write_bytes(p.read_bytes() + b" ")
    assert failed_items(w) == {"2", "6"}


def test_fr12_fr82_restore_and_continuation_decisions(w):
    w.decide("vault_restored", "vault", text="백업에서 되돌림. 기준 고정점 abc")
    assert w.run("decide", "--kind", "continuation", "--target", "x", "--text", "계속하자", "--rationale", "x", "--by", "x") == cli.USAGE
    w.decide("continuation", "x", text="PIVOT 기준군을 바꾼다")
    assert [e["data"]["kind"] for e in w.v.of("decision.recorded")] == ["vault_restored", "continuation"]
    assert w.run("verify") == 0


def test_fr15_fr16_neutral_name_and_nfc_snapshot(w):
    case = w.case()
    text = unicodedata.normalize("NFD", "설치 전담 인력 4명이 있다.").encode()
    sid = w.ok(*w.source(case, "한빛 내부자료", text=text, collection_track="need"))[0]
    d = w.vault_dir / "evidence" / sid
    meta = json.loads((d / "meta.json").read_bytes())
    assert sorted(p.name for p in d.iterdir()) == ["meta.json", "original.bin", "snapshot.txt"]
    assert meta["original"]["original_name"] == "한빛 내부자료.snap.txt"
    assert (d / "original.bin").read_bytes() == text and meta["original"]["sha256"] == sha256(text)
    assert (d / "snapshot.txt").read_text("utf-8") == "설치 전담 인력 4명이 있다."
    assert meta["snapshot"]["sha256"] == sha_file(d / "snapshot.txt")
    m = w.meta(case, "cap-1")
    for k in ("extractor", "extractor_version", "manual_edits", "fidelity_check"):
        bad = {**m, "snapshot": {a: b for a, b in m["snapshot"].items() if a != k}}
        src = w.project / "fixtures/sources/cap-1.txt"
        w.rejected("source", "add", "--meta", dump(w.tmp / "m.json", bad), "--original", src, "--snapshot", src, code="missing")


# ------------------------------------------------------------------ 사전등록과 실행
@pytest.mark.parametrize("change", [
    lambda r: r["eligibility"].update(assessor_agreement="majority"), lambda r: r["eligibility"].update(adversarial_use="운영자가 정한다"),
    lambda r: r["analysis"].update(unit="가설"), lambda r: r["analysis"].update(replicate_aggregation="best"),
    lambda r: r["analysis"].update(primary_outcome="총점"), lambda r: r["analysis"].update(diversity="임베딩"),
    lambda r: r["invalidation_rules"][0].update(kind="느낌")])
def test_fr28_rules_are_closed_choices(w, change):
    r = w.prereg_obj([("CASE-0001", "BND-0001")])
    change(r)
    w.rejected("exp", "prereg", w.prereg_file(r), code="enum")


def test_fr33_plan_comes_from_the_prereg_hash(w):
    w.ready()
    plan = w.v.json("experiments/EXP-0001/v1/plan.json")["runs"]
    seed = sha_file(w.vault_dir / "experiments/EXP-0001/v1/prereg.json")
    todo = [{"case_id": "CASE-0001", "arm": a, "replicate": k} for a in ("armG", "armK") for k in (1, 2)]
    assert plan == make_plan("EXP-0001", todo, seed) and w.v.last("exp.preregistered")["data"]["prereg_sha256"] == seed


def test_fr48_accepted_stage_is_not_issued_again(w):
    w.ready()
    issue_arm(w, "armK")
    w.submit()
    w.rejected("run", "issue", w.exp, "--stage", "S1", code="already_accepted")
    w.rejected("run", "issue", w.exp, "--stage", "S9", code="stage_unknown")


# ------------------------------------------------------------------ 평가
def test_fr55_eval_packets_obey_location_rules_and_order_is_kept(w):
    w.ready()
    w.run_all()
    w.seal()
    issue = ("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1")
    (w.tmp / "AGENTS.md").write_text("x")
    w.rejected(*issue, code="instruction_file")
    (w.tmp / "AGENTS.md").unlink()
    (w.packets / "stray").mkdir()
    w.rejected(*issue, code="not_empty")
    (w.packets / "stray").rmdir()
    w.ok(*issue)
    shown = [c["anon_id"] for c in json.loads((w.live / "cards.json").read_bytes())["cards"]]
    assert w.v.last("evalpacket.issued")["data"]["order"] == shown != sorted(shown)


def test_fr57_enough_assessors_is_enough(w):
    """두 평가자 가운데 최소 한 명. 남은 평가자의 패킷이 열려 있어도 끝까지 간다."""
    w.ready(min_assessors_complete=1)
    w.run_all()
    w.seal()
    for role, slot in (("assessor", "A2"), ("adversarial", "R1"), ("cluster", "J1"), ("cluster", "J2"), ("operator_review", None)):
        w.evaluate(role, slot)
    w.ok("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1")
    w.adjudicate()
    w.put(w.record("assessor"), "record.json")
    w.rejected("eval", "submit", w.exp, "--role", "assessor", "--slot", "A1", code="state")
    w.ok("run", "close", "--reason", "other", "--note", "판정이 끝남")
    w.unblind()
    w.ok("exp", "report", w.exp)
    s = json.loads((w.vault_dir / "derived/EXP-0001/summary.json").read_bytes())
    assert s["union"]["all"] == s["union"]["any"] and s["union"]["all"][1]["n_b"] == 8


def test_fr58_fr62_blank_grounds_are_refused(w):
    """빈칸은 '없음'과 '보지 않음'을 구분하지 못한다."""
    w.ready()
    w.run_all()
    w.seal()
    w.ok("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1")
    for k in ("claim_examined", "supporting", "opposing", "conditions", "unknowns", "further_verification"):
        for blank in ("", "  "):
            put_record(w, "assessor", "A1", lambda t, c: t["items"][0]["dimensions"][0].update({k: blank}), None)
    put_record(w, "assessor", "A1", lambda t, c: t["items"][0].update(serious_harm={"flag": True, "basis": ""}), None)
    assert "없음" in (w.live / "BRIEF.md").read_text("utf-8")
    w.put(w.record("assessor"), "record.json")
    w.ok("eval", "submit", w.exp, "--role", "assessor", "--slot", "A1", "--profile", w.profile())


# ------------------------------------------------------------------ 보고
def test_fr65_control_cards_are_reported_apart(w):
    def together(t, cards):
        twin = next(c for c in cards if c["title"] == "심은 카드" and c["claims"][1]["text"].startswith("안내물"))["anon_id"]
        m = w.v.json("experiments/EXP-0001/blind/mapping.json")["cards"]
        origin = next(a for a, x in m.items() if not x["control"] and f"{x['run_id']}#{x['local_id']}" == m[twin]["control"]["duplicate_of"])
        t["clusters"] = [c for c in t["clusters"] if c["members"][0] not in (twin, origin)] + [{"members": [twin, origin], "rationale": "같다"}]
    text = w.complete({"J1": together})
    part = text.split("### 7.5 보정용 카드")[1]
    assert "J1: 묶음; J2: 따로 둠" in part and "| defective |" in part
    s = json.loads((w.vault_dir / "derived/EXP-0001/summary.json").read_bytes())
    assert {(r["n_a"], r["n_b"]) for r in s["union"]["all"]} == {(4, 8)}


@pytest.mark.parametrize("how,want", [("undefined", "다양성: 미정의"), ("tag_distribution:path", "| armK | A | 4 |")])
def test_fr73_fr79_aggregation_and_diversity(w, how, want):
    text = w.complete(analysis={"unit": "run", "replicate_aggregation": "per_replicate", "primary_outcome": "unique_vs_baseline", "diversity": how})
    assert want in text.split("### 7.3 다양성")[1].split("### 7.4")[0]
    assert "기준선 (주 집계)" in text and "합친 집계 (주 집계)" not in text and "| 분석 단위 | run |" in text
    assert "독립 표본이 아니다" in (w.vault_dir / "derived/EXP-0001/cards.csv").read_text("utf-8").splitlines()[0]


def test_fr78_operating_records(w):
    w.case_id = w.case()
    w.bnd = w.bundle(w.case_id)
    w.specs()
    bump(w, "OP-04", "0.1.1")  # M1 쪽 명세의 개정 한 번
    w.prereg()
    run = issue_arm(w, "armG")
    g = w.good()
    g["hypotheses"][0]["body"]["mechanism"] = "효과는 87% 절감이다."
    w.put(g)
    w.ok("run", "submit", "--profile", w.profile(extra_input={"value": True, "source": "self-reported"}, usage={"value": "토큰 1234", "source": "observed"}))
    w.run_all()
    w.seal()
    w.evaluate_all()
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    ops = report(w).split("## 7. 운영 기록")[1]
    assert "| 명세 개정 횟수(사전등록까지) | 0 | 1 |" in ops and "| 경고: 주장에 없는 수치 | 1 | 0 |" in ops
    assert f"| extra_input | armG | self-reported | True | {run}/S1 |" in ops and f"| usage | armG | observed | 토큰 1234 | {run}/S1 |" in ops


def test_fr59_adjudication_needs_every_card(w):
    w.ready()
    w.run_all()
    w.seal()
    w.evaluate_all()
    f = dump(w.tmp / "a.json", {"schema": "mutation.eval/0.2", "experiment_id": w.exp, "role": "adjudication", "items": []})
    w.rejected("eval", "submit", w.exp, "--role", "adjudication", "--file", f, code="coverage")
    assert w.run("verify") == 0


def test_ut11_adjudication_sheet(w):
    """판정에 필요한 기록이 모이면 정리와 양식이 생긴다. 출처는 드러내지 않고, 쓰던 양식을 덮어쓰지 않는다."""
    w.ready(min_assessors_complete=1)
    w.run_all()
    w.seal()
    ids = [c["anon_id"] for c in w.v.json("experiments/EXP-0001/blind/cards.json")["cards"]]

    def a1(t, cards):
        it = next(i for i in t["items"] if i["anon_id"] == ids[0])
        it["dimensions"][0]["verdict"] = "반증"
        it["serious_harm"] = {"flag": True, "basis": "감시 우려"}

    def r1(t, cards):
        next(i for i in t["items"] if i["anon_id"] == ids[1]).update(refuted_flag=True, basis="반례가 있다")
    d = w.vault_dir / "derived/EXP-0001"
    for role, slot, tw in (("assessor", "A1", a1), ("adversarial", "R1", r1), ("cluster", "J1", None), ("cluster", "J2", None)):
        w.evaluate(role, slot, tw)
        assert not d.exists()
    w.evaluate("operator_review")
    assert "adjudication.json" in w.out[2]
    form = json.loads((d / "adjudication.json").read_bytes())
    assert [i["anon_id"] for i in form["items"]] == ids
    give = ("eval", "submit", w.exp, "--role", "adjudication", "--file", d / "adjudication.json")
    w.rejected(*give, code="type")  # 빈 양식은 받지 않는다
    for i in form["items"]:
        i.update(operator_eligible=True, basis="봤다")
    dump(d / "adjudication.json", form)
    w.evaluate("assessor", "A2")
    text = (d / "adjudication.md").read_text("utf-8")
    assert "불일치 **mechanistic_validity**: A1 반증, A2 조건부 성립" in text and "해악 표시(A1): 감시 우려" in text and "반증 표시(R1): 반례가 있다" in text
    for word in ("armG", "armK", "RUN-", "control", "duplicate"):
        assert word not in text + json.dumps(form)
    w.ok(*give)
