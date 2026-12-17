"""코드 리뷰(2026-12-16)가 찾은 결함의 회귀 시험. 이름의 번호는 docs/review/CODE_REVIEW.md의 ID다."""
import json
import os
import random
import shutil
import unicodedata

import pytest

from mwb import cli, contract, packet
from test_at02_at03_at04 import issue_arm
from test_at07_at08_at09 import junction
from world import REPO, dump


def finish(w, tweaks=None):
    w.run_all()
    w.seal()
    w.evaluate_all(tweaks)
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    return (w.vault_dir / "derived" / w.exp / "report.md").read_text("utf-8")


def test_c1_oversized_then_everything_still_works(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    good = w.good()
    w.put(b"x" * (packet.OUT_MAX_BYTES + 1))
    w.rejected("run", "submit", "--profile", w.profile(), code="too_big")
    (w.live / "out/submission.json").unlink()
    junction(w.live / "out/submission.json", w.tmp)
    w.rejected("run", "submit", "--profile", w.profile(), code="reparse")
    os.rmdir(w.live / "out/submission.json")
    w.submit(good)
    finish(w)
    assert w.run("verify") == 0


def test_c2_names_differing_only_in_case(w):
    case = w.case()
    bnd = w.bundle(case)
    w.specs()
    r = w.prereg_obj([(case, bnd)])
    r["roles"]["assessors"][1]["slot"] = "a1"
    w.rejected("exp", "prereg", w.prereg_file(r), code="slot")
    src = w.project / "fixtures/method/OP-04.json"
    low = {**json.loads(src.read_bytes()), "id": "op-04"}
    before = (w.vault_dir / "specs/OP-04@0.1.0/OP-04.json").read_bytes()
    (w.project / "fixtures/method/x").mkdir()
    shutil.copy(w.project / "fixtures/method/OP-04.md", w.project / "fixtures/method/x/OP-04.md")
    w.rejected("spec", "register", dump(w.project / "fixtures/method/x/OP-04.json", low), code="path_conflict")
    assert (w.vault_dir / "specs/OP-04@0.1.0/OP-04.json").read_bytes() == before and w.run("verify") == 0


def test_c2_session_logs(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    w.put(w.good())
    nfd = unicodedata.normalize("NFD", "기록.jsonl")
    for d, n in (("a", "Log.txt"), ("b", "log.txt"), ("a", nfd)):
        (w.tmp / d).mkdir(exist_ok=True)
        (w.tmp / d / n).write_text(d)
    assert w.run("run", "submit", "--profile", w.profile(), "--session-log", w.tmp / "a/Log.txt", "--session-log", w.tmp / "b/log.txt") == cli.USAGE
    w.ok("run", "submit", "--profile", w.profile(), "--session-log", w.tmp / "a" / nfd)
    assert w.run("verify") == 0


def test_h1_operator_cannot_cite_mechanical_rule(w):
    w.ready()
    run = issue_arm(w, "armK")
    w.rejected("decide", "--kind", "invalid_run", "--target", run, "--rule", "INV-2", "--text", "x", "--rationale", "x", "--by", "x", code="rule_kind")


def test_h3_closed_rule_needs_union(w):
    case = w.case()
    bnd = w.bundle(case)
    w.specs()
    rule = {"decision_rule": {"type": "closed", "outcome": "net_eligible_relations", "arm": "armK", "versus": "armG", "supported_if_at_least": 1,
                              "contradicted_if_at_most": 0}, "null_result_meaning": "x"}
    r = w.prereg_obj([(case, bnd)], kind="confirmatory", confirmatory=rule)
    r["analysis"]["replicate_aggregation"] = "per_replicate"
    w.rejected("exp", "prereg", w.prereg_file(r), code="decision_rule")


@pytest.mark.parametrize("label", ["A1", "role", "items", "카드".encode().hex()[:3] + "X"])
def test_h4_reserved_labels_fail_at_prereg(w, label):
    case = w.case()
    bnd = w.bundle(case)
    w.specs()
    r = w.prereg_obj([(case, bnd)])
    r["arms"][0]["label"] = label
    if label.endswith("X"):
        w.ok("exp", "prereg", w.prereg_file(r))
    else:
        w.rejected("exp", "prereg", w.prereg_file(r), code="arm_label_reserved")


def test_h4_equipment_named_like_a_run_id(w):
    """자료의 설비명 RUN-2024는 인용할 수 있고, 실제 실행 ID와 같은 문자열만 제출에서 막는다."""
    w.case_id = w.case()
    p = w.project / "fixtures/sources/cap-1.txt"
    p.write_bytes(p.read_bytes() + "설비 RUN-2024 와 설비 RUN-0001 을 함께 쓴다.\n".encode())
    w.bnd = w.bundle(w.case_id)
    w.specs()
    w.prereg(resubmit_max=3)
    w.ok("run", "issue", w.exp)
    g = w.good()
    c = g["claims"] if "claims" in g else g["hypotheses"][0]["claims"]
    c[0]["evidence"][0]["quote"] = "설비 RUN-2024 와 설비"
    if "claims" not in g:
        bad = json.loads(json.dumps(g))
        bad["hypotheses"][0]["claims"][0]["evidence"][0]["quote"] = "설비 RUN-0001 을 함께"
        w.submit_rejected(bad, "run_id_in_body")
    w.submit(g)
    finish(w)


def test_h5_unicode_twins_in_out(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    w.put(w.good())
    for f in ("NFC", "NFD"):
        for d in ("out", "in"):
            (w.live / d / unicodedata.normalize(f, "메모.txt")).write_text(f)
    w.ok("run", "submit", "--profile", w.profile())
    assert any("겹침" in r["reason"] for r in w.v.last("packet.collected")["data"]["refused"])
    w.ok("run", "issue", w.exp)
    assert w.run("verify") == 0


def test_m1_card_fields_follow_the_form(w):
    w.ready(control_cards=0)
    plan = {r["run_id"]: r["arm"] for r in w.v.json("experiments/EXP-0001/v1/plan.json")["runs"]}
    while any("run issue" in x for x in w.ok("status")):
        w.ok("run", "issue", w.exp)
        g = w.good()
        if plan[w.ids()[0]] == "armK":
            for h in g.get("hypotheses", []):
                h["body"] = dict(reversed(h["body"].items()))
                h["human_social_impact"] = dict(reversed(h["human_social_impact"].items()))
        w.submit(g)
    w.ok("exp", "seal", w.exp)
    cards = w.v.json("experiments/EXP-0001/blind/cards.json")["cards"]
    assert len({(tuple(c["body"]), tuple(c["human_social_impact"])) for c in cards}) == 1


@pytest.mark.parametrize("name", ["form-test", "rubric-test", "OP-04"])
def test_m2_labels_are_scanned(w, name):
    p = w.project / f"fixtures/method/{name}.json"
    w.rejected("spec", "register", dump(p, {**json.loads(p.read_bytes()), "title": "기준군과 비교"}), code="identifier")


def test_m3_report_refuses_altered_records(w):
    w.complete()
    p = w.vault_dir / "experiments/EXP-0001/v1/prereg.json"
    p.write_bytes(p.read_bytes().replace("조건부 성립".encode(), "반증".encode(), 1))
    assert w.run("exp", "report", w.exp) == cli.USAGE and "원장과 다르다" in w.err[0]


def test_m4_m7_report_shows_altered_eval_packet_and_candidates(w):
    w.ready()
    w.run_all()
    w.seal()
    w.ok("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1")
    rec = w.record("assessor")
    c = w.live / "cards.json"
    c.write_bytes(c.read_bytes() + b" ")
    w.put(rec, "record.json")
    w.ok("eval", "submit", w.exp, "--role", "assessor", "--slot", "A1", "--profile", w.profile())
    for role, slot in (("assessor", "A2"), ("adversarial", "R1"), ("cluster", "J1"), ("cluster", "J2"), ("operator_review", None)):
        w.evaluate(role, slot)
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    text = (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")
    assert "| EXP-0001 | 평가 패킷 | cards.json |" in text
    assert "| 생성한 전체 후보(자기 보고, 단계별) | S1 10 | S2a 10; S2b 10; S3 14 |" in text


def test_m5_trivial_things_do_not_invalidate(w, monkeypatch):
    w.ready()
    w.ok("run", "issue", w.exp)
    run, _ = w.ids()
    (w.live / ".claude").mkdir()
    (w.live / ".claude/settings.local.json").write_text("{}")
    w.submit()
    assert not w.v.of("packet.input_changed") and w.v.last("packet.collected")["data"]["added"] == [".claude/settings.local.json"]
    from mwb.experiment import Exp
    monkeypatch.setattr("mwb.vault.code_sha", lambda: "f" * 64)
    last = w.v.json("experiments/EXP-0001/v1/plan.json")["runs"][-1]["run_id"]
    w.rejected("run", "issue", w.exp, "--run", last)
    assert Exp(w.v, w.exp).mechanical_invalid() == {}
    w.ok("run", "issue", w.exp)  # 바뀐 코드로 실제 일을 하면 걸린다
    assert list(Exp(w.v, w.exp).mechanical_invalid().values()) == [["INV-4"]]


@pytest.mark.parametrize("started", [1, None])
def test_m6_reused_pid(w, started):
    """다른 프로세스가 번호를 이어받은 잠금은 풀 수 있다. 시작 시각이 없는 옛 잠금은 살아 있는 것으로 본다."""
    (w.vault_dir / "ledger/lock.json").write_text(json.dumps({"pid": os.getpid(), "started": started, "ts": ""}))
    code = w.run("case", "add", "--name", "x", "--usage", "evaluation", "--stage", "V0", flags=["--break-stale-lock"])
    assert code == (cli.OK if started else cli.USAGE)


def test_m8_report_after_source_deletion(w):
    w.complete()
    shutil.rmtree(w.vault_dir / "evidence/SRC-0003")
    w.decide("source_deletion", "SRC-0003", text="삭제 요구")
    w.ok("exp", "report", w.exp)
    assert "실험 뒤 삭제된 자료: SRC-0003" in (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")
    assert w.run("verify") == 0


def test_m9_gates_respect_order(w):
    w.ready()
    w.rejected("decide", "--kind", "unblind_approval", "--target", w.exp, "--text", "x", "--rationale", "x", "--by", "x", code="state")
    w.ok("run", "issue", w.exp)
    w.put(w.good())
    w.ok("exp", "close", w.exp, "--outcome", "aborted", "--rationale", "x", "--by", "x")
    w.rejected("run", "submit", "--profile", w.profile(), code="state")
    w.ok("run", "close", "--reason", "operator_abandoned", "--note", "실험 중단")
    assert not list(w.packets.iterdir()) and not w.v.of("submission.accepted")


def test_m10_no_tracebacks(w):
    w.ready(resubmit_max=9)
    assert w.run("exp", "prereg", w.tmp) == cli.USAGE
    assert w.run("exp", "prereg", w.tmp / "없다.json") == cli.USAGE
    assert w.run("exp", "prereg", "a|b?.json") == cli.USAGE
    w.ok("run", "issue", w.exp)
    g = w.good()
    c = g["claims"] if "claims" in g else g["hypotheses"][0]["claims"]
    c += [{"claim_id": f"C{i}", "type": "inferred", "text": "x", "premises": [f"C{i + 1}"]} for i in range(10, 4000)]
    w.submit_rejected(g, "premise_unknown")
    c[-1]["premises"] = ["C10"]
    w.submit_rejected(g, "premise_cycle")
    w.submit()
    led = w.v.ledger
    raw = led.read_bytes()
    for junk in (b"[]\n", b"{}\n", b"\n", b"\xff\n"):
        led.write_bytes(raw + junk)
        assert w.run("verify") == cli.VERIFY_FAILED
    led.write_bytes(raw)
    (w.vault_dir / "vault.json").write_bytes(b"{")
    assert w.run("verify") == cli.USAGE


def test_l2_unknown_original(w):
    w.ready()
    w.run_all()
    p = w.controls()
    o = json.loads(p.read_bytes())
    o["cards"][0]["duplicate_of"] = "RUN-9999#H1"
    w.rejected("exp", "seal", w.exp, "--control-cards", dump(p, o), code="duplicate_of")


def test_l4_narrative_judgment_in_report(w):
    w.complete(kind="confirmatory", confirmatory={"decision_rule": {"type": "narrative", "text": "기준을 본다"}, "null_result_meaning": "x"})
    w.decide("result_judgment", w.exp, text="Inconclusive — 실행이 적다")
    w.ok("exp", "report", w.exp)
    assert "Inconclusive — 실행이 적다" in (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")


def test_two_cases_three_arms_by_hand(w):
    """사례 2, 비교군 3(기준군 둘), 반복 2. 실행마다 기준군 2개·M1 4개(제목 2종).
    J2(따로): 기준군 2×2×2=8, M1 4×2×2=16. J1(사례별 제목): 사례마다 2 → 4, 모두 공통."""
    cases = []
    for _ in range(2):
        c = w.case()
        cases.append((c, w.bundle(c)))
    w.specs()
    r = w.prereg_obj(cases, control_cards=0)
    r["arms"].append({**r["arms"][0], "label": "armH"})
    ref = w.ok("exp", "prereg", w.prereg_file(r))[0]
    w.decide("prereg_approval", ref)
    w.anchor()
    w.exp, w.case_id = "EXP-0001", cases[0][0]
    w.run_all()
    w.ok("exp", "seal", w.exp)
    w.anchor()

    def titles(t, cards):
        g = {}
        for c in cards:
            g.setdefault((c["case_id"], c["title"]), []).append(c["anon_id"])
        t["clusters"] = [{"members": m, "rationale": "x"} for m in g.values()]
    w.evaluate_all({"J1": titles})
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    s = json.loads((w.vault_dir / "derived/EXP-0001/summary.json").read_bytes())
    got = {(x["judge"], x["a"], x["b"]): (x["n_a"], x["n_b"], x["common"]) for x in s["union"]["all"]}
    assert got == {("J1", "armG", "armK"): (4, 4, 4), ("J1", "armG", "armH"): (4, 4, 4), ("J1", "armK", "armH"): (4, 4, 4),
                   ("J2", "armG", "armK"): (8, 16, 0), ("J2", "armG", "armH"): (8, 8, 0), ("J2", "armK", "armH"): (16, 8, 0)}
    base = {(x["judge"], x["a"], x["b"]): (x["pairs"], x["different"]) for x in s["pairs"]}
    assert base["J2", "armK", "armK"] == (2, "중앙 8 (범위 8~8)") and base["J1", "armG", "armG"] == (2, "중앙 0 (범위 0~0)")
    assert base["J2", "armG", "armK"] == (8, "중앙 6 (범위 6~6)") and s["has_baseline"] is True


def test_random_agent_garbage_never_crashes(w):
    """에이전트 산출물을 무작위로 망가뜨려도 거부되거나 수락될 뿐 예외가 새지 않는다."""
    w.ready(resubmit_max=500, stage_attempt_max=50)
    issue_arm(w, "armG")
    base, rnd = w.good(), random.Random(7)
    junk = [None, 1, -1, "", "x" * 700, [], {}, True, "\u0000", "RUN-0001", ["C1"], {"a": 1}, "\ud55c" * 3, 10 ** 30]

    def mangle(o):
        if isinstance(o, dict) and o and rnd.random() < 0.9:
            k = rnd.choice(list(o))
            if rnd.random() < 0.25:
                o.pop(k)
            elif rnd.random() < 0.35:
                o[k] = rnd.choice(junk)
            else:
                o[k] = mangle(o[k])
            return o
        if isinstance(o, list) and o and rnd.random() < 0.9:
            i = rnd.randrange(len(o))
            o[i] = mangle(o[i])
            return o
        return rnd.choice(junk)
    for _ in range(120):
        w.put(mangle(json.loads(json.dumps(base))))
        assert w.run("run", "submit", "--profile", w.profile()) in (cli.OK, cli.REJECTED), w.err
        if not list(w.packets.iterdir()):
            break
    assert w.run("verify") == 0




# ------------------------------------------------------------------ M5에서 실제 세션으로 드러난 것
def test_m5_guide_is_outside_packet_and_mentions_derived_from(w):
    w.ready()
    issue_arm(w, "armG")
    assert not (w.live / "START.md").exists()
    run, stage = w.ids()
    assert "새 세션" in (w.vault_dir / "runs" / run / stage / "a1/START.md").read_text("utf-8")
    assert "`derived_from`은 쓰지 않는다" in (w.live / "CONTRACT.md").read_text("utf-8")


def test_m5_safeguard_stop_keeps_log_and_is_counted(w):
    w.ready()
    run = issue_arm(w, "armK")
    log = w.tmp / "s.jsonl"
    log.write_text("{}\n")
    w.ok("run", "close", "--reason", "provider_safeguard", "--note", "중단", "--session-log", log)
    assert next((w.vault_dir / "runs" / run).rglob("s.jsonl")).read_text() == "{}\n"
    text = finish(w)
    assert "공급자의 안전장치 중단: armG 0, armK 1" in text and "| 공급자 안전장치의 중단 | 0 | 1 |" in text
    assert w.run("verify") == 0


@pytest.mark.parametrize("rule", [False, True])
def test_m5_model_switch_is_detected(w, rule):
    """보고한 모델이 사전등록과 다르면 표시하고, 규칙을 등록했으면 집계에서 뺀다."""
    rules = [{"id": "INV-1", "text": "x", "kind": "min_valid_runs"}] + ([{"id": "INV-5", "text": "x", "kind": "model_mismatch"}] if rule else [])
    w.ready(invalidation_rules=rules)
    run = issue_arm(w, "armG")
    w.put(w.good())
    out = w.ok("run", "submit", "--profile", w.profile(model={"value": "가상 모델, 다른 모델", "source": "observed"}))
    assert "사전등록과 다르다" in out[1]
    text = finish(w)
    assert "armG: model 1; armK: 없음" in text
    assert w.v.last("exp.sealed")["data"]["mechanically_invalid"] == ({run: ["INV-5"]} if rule else {})


@pytest.mark.parametrize("key", ["agent", "agent_version", "effort"])
def test_m5_tool_version_drift_is_detected(w, key):
    """M5: 도구가 자동 업데이트되어 사전등록과 다른 판본으로 실행됐는데 아무도 몰랐다."""
    w.ready(invalidation_rules=[{"id": "INV-1", "text": "x", "kind": "min_valid_runs"}, {"id": "INV-6", "text": "x", "kind": "profile_mismatch"}])
    assert "판본이 0인가" in w.ok("run", "issue", w.exp)[2]
    run, _ = w.ids()
    w.put(w.good())
    out = w.ok("run", "submit", "--profile", w.profile(**{key: {"value": "다른 값", "source": "observed"}}))
    assert key in out[1] and w.v.last("submission.accepted")["data"]["model_mismatch"] is False
    text = finish(w)
    assert f"{key} 1" in text and w.v.last("exp.sealed")["data"]["mechanically_invalid"] == {run: ["INV-6"]}


# ------------------------------------------------------------------ ADR-0013
V = json.loads((REPO / "method/contracts/vectors.json").read_bytes())
RULE2 = json.loads((REPO / "method/rules/quote-match-0.2.0.json").read_bytes())["body"]


@pytest.mark.parametrize("snap,quote,want", V["quote_0.2.0"])
def test_quote_rule_2_vectors(snap, quote, want):
    assert contract.quote_found(snap, quote, RULE2) is want


def test_each_experiment_uses_its_preregistered_quote_rule(w):
    """같은 제출이 0.1.0에서는 거부되고 0.2.0에서는 수락된다. 숫자를 바꾸면 둘 다 거부한다."""
    def broken(quote):
        g = w.good()
        c = g["claims"] if "claims" in g else g["hypotheses"][0]["claims"]
        c[0]["evidence"][0]["quote"] = quote
        return g
    w.ready(resubmit_max=5)
    w.ok("run", "issue", w.exp)
    w.submit_rejected(broken("UV 평판 출 력기 6대"), "quote_not_found")
    w.ok("run", "close", "--reason", "other", "--note", "x")
    w.ok("exp", "close", w.exp, "--outcome", "aborted", "--rationale", "x", "--by", "x")
    w.approve_spec(w.ok("spec", "register", w.project / "method/rules/quote-match-0.2.0.json")[0])
    w.prereg(quote_rule="quote-match@0.2.0", resubmit_max=5)
    w.ok("run", "issue", w.exp)
    w.submit_rejected(broken("UV 평판 출 력기 7대"), "quote_not_found")
    w.submit(broken("UV 평판 출 력기 6대"))
