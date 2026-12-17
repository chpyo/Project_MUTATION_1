"""재검토(2026-12-17)가 찾은 결함의 회귀 시험. 번호는 docs/review/CODE_REVIEW.md의 F-번호다."""
import json
import os
import re
import shutil
import sys

import pytest

from mwb import cli, contract
from mwb.experiment import Exp
from test_at02_at03_at04 import issue_arm
from test_at07_at08_at09 import bump
from test_review_regressions import finish
from world import REPO, dump

SLOTS = (("assessor", "A1"), ("assessor", "A2"), ("adversarial", "R1"), ("cluster", "J1"), ("cluster", "J2"), ("operator_review", None))


def prep(w, **over):
    """명세까지 등록하고 사전등록 자료를 돌려준다."""
    w.case_id = w.case()
    w.bnd = w.bundle(w.case_id)
    w.specs()
    return w.prereg_obj([(w.case_id, w.bnd)], **over)


def rest(w):
    """평가부터 보고서까지."""
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    return (w.vault_dir / "derived" / w.exp / "report.md").read_text("utf-8")


def test_f1_empty_sub_item(w, monkeypatch):
    def a1(t, cards):
        for it in t["items"]:
            for d in it["dimensions"]:
                d.setdefault("sub_item", "")
    w.ready()
    w.run_all()
    w.seal()
    w.ok("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1")
    w.put(w.record("assessor", a1), "record.json")
    w.rejected("eval", "submit", w.exp, "--role", "assessor", "--slot", "A1", "--profile", w.profile(), code="minLength")
    w.ok("run", "close", "--reason", "other", "--note", "x")
    real = contract.Contracts.errors  # 고치기 전에 이미 수락된 기록이 있어도 보고서가 나온다
    monkeypatch.setattr(contract.Contracts, "errors", lambda self, name, obj: [] if name == "eval.assessor" else real(self, name, obj))
    w.evaluate_all({"A1": a1})
    assert "## 5. 차원별 판정" in rest(w)


@pytest.mark.parametrize("change,code", [
    (lambda r: r["arms"][0].update(label="C1"), "arm_label_reserved"), (lambda r: r["arms"][0].update(label="0001"), "arm_label_reserved"),
    (lambda r: r["narrative"].update(clustering_guidance="RUN-0001#H1처럼 적는다"), "run_id_reserved")])
def test_f2_nothing_blocks_evaluation_after_sealing(w, change, code):
    r = prep(w)
    change(r)
    w.rejected("exp", "prereg", w.prereg_file(r), code=code)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows의 예약된 이름")
def test_f3_reserved_names_in_packet(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    for name in ("nul", "끝에 점."):
        with open("\\\\?\\" + str(w.live / "out" / name), "wb") as f:
            f.write(b"x")
    w.submit()
    assert not list(w.packets.iterdir())
    w.ok("run", "issue", w.exp)
    assert w.run("verify") == 0


def test_f4_every_profile_value_is_compared(w):
    w.ready(invalidation_rules=[{"id": "INV-1", "text": "x", "kind": "min_valid_runs"}, {"id": "INV-6", "text": "x", "kind": "profile_mismatch"}])
    bad = issue_arm(w, "armG")
    w.put(w.good())
    v = lambda x, s="observed": {"value": x, "source": s}
    out = w.ok("run", "submit", "--profile", w.profile(network=v("웹 검색 켜짐"), tools=v("웹 검색"), start_mode=v("이전 대화 이어서"), extra_input=v(True)))
    assert "network" in out[1] and "tools" in out[1] and "start_mode" in out[1]
    issue_arm(w, "armK")
    w.put(w.good())
    w.ok("run", "submit", "--profile", w.profile(effort=v("모름", "unknown")))
    text = finish(w)
    assert w.v.last("exp.sealed")["data"]["mechanically_invalid"] == {bad: ["INV-6"]}  # 모른다고 적은 것은 다르다고 보지 않는다
    head = text.split("## 2.")[0]
    assert "network 1" in head and "지시문 외 입력이 있었다고 보고한 제출 — armG 1, armK 0" in head and "확인하지 못한 프로파일 — armG: 없음; armK: effort 1" in head


def test_f5_f13_dropped_evaluations_are_shown(w):
    w.ready(min_assessors_complete=1)
    w.run_all()
    w.seal()
    for _ in range(2):
        w.ok("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1")
        w.ok("run", "close", "--reason", "operator_abandoned", "--note", "마음에 안 든다")
    for role, slot in SLOTS:
        if slot != "A2":
            w.evaluate(role, slot)
    text = rest(w)
    head = text.split("## 2.")[0]
    assert "기록을 내지 않은 평가 주체: assessor:A2" in head and "버린 평가 세션 2개" in head
    assert "| assessor | A1 | 3 | operator_abandoned 2 | 0 | 수락 |" in text and "| assessor | A2 | 0 | 없음 | 0 | **제출 안 함** |" in text
    assert re.search(r"\| assessor \| A1 \|.*가상 모델 \(self-reported\)", text)


def test_f5_model_family_counts_only_submitted(w):
    r = {"min_assessors_complete": 1}
    r["roles"] = w.prereg_obj([("CASE-0001", "BND-0001")])["roles"]
    r["roles"]["assessors"][1]["model_family"] = "다"
    w.ready(**r)
    w.run_all()
    w.seal()
    for role, slot in SLOTS:
        if slot != "A2":
            w.evaluate(role, slot)
    assert "평가 주체의 모델 계열: 가, 나." in rest(w)


def test_f13_eval_needs_a_profile(w):
    w.ready()
    w.run_all()
    w.seal()
    w.ok("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1")
    w.put(w.record("assessor"), "record.json")
    assert w.run("eval", "submit", w.exp, "--role", "assessor", "--slot", "A1") == cli.USAGE and "--profile" in w.err[0]


def test_f6_claim_numbers_must_survive_anonymising(w):
    w.ready()
    issue_arm(w, "armG")
    g = w.good()
    h = g["hypotheses"][0]
    h["claims"] = [c for c in h["claims"] if c["claim_id"] != "C4"]
    assert "C1, C2" in (w.live / "CONTRACT.md").read_text("utf-8")
    w.submit_rejected(g, "claim_order")


RULE3 = json.loads((REPO / "method/rules/quote-match-0.3.0.json").read_bytes())["body"] if (REPO / "method/rules/quote-match-0.3.0.json").exists() else None


@pytest.mark.parametrize("snap,quote,want", json.loads((REPO / "method/contracts/vectors.json").read_bytes()).get("quote_0.3.0", [("", "", None)]))
def test_f7_quotes_do_not_cut_numbers(snap, quote, want):
    assert contract.quote_found(snap, quote, RULE3) is want


def test_f8_invalid_runs_leave_every_section(w):
    w.ready()
    run = issue_arm(w, "armG")
    g = w.good()
    (w.live / "in/evidence/index.json").write_text("[]")
    w.submit(g)
    text = finish(w)
    assert "| armG | 4 | 0 | 0 |" in text.split("운영자 근거 검토")[1]  # 가설 2개 × 근거 있는 주장 2개
    ops = text.split("## 7. 운영 기록")[1]
    assert "| 실행(유효/기계 판정 무효/실패) | 1/1/0 | 2/0/0 |" in ops and "| 제출된 가설 | 2 | 8 |" in ops
    rows = [x.split(",") for x in (w.vault_dir / "derived/EXP-0001/verdicts.csv").read_text("utf-8").splitlines()[1:]]
    assert rows[0] == ["anon_id", "arm", "run_valid", "assessor", "dimension", "verdict"]
    assert {r[0] for r in rows if r[2] == "0"} == {a for a, m in w.v.json("experiments/EXP-0001/blind/mapping.json")["cards"].items() if m.get("run_id") == run}


def test_f9_abandoned_attempt_does_not_taint_the_retry(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    (w.live / "in/evidence/index.json").unlink()
    w.ok("run", "close", "--reason", "session_error", "--note", "죽음")
    assert w.v.of("packet.input_changed")
    w.step()
    assert Exp(w.v, w.exp).mechanical_invalid() == {}


def test_f10_deletion_reaches_packet_copies(w):
    w.complete()
    copies = [p for p in (w.vault_dir / "runs").rglob("SRC-0003.txt")]
    assert copies
    shutil.rmtree(w.vault_dir / "evidence/SRC-0003")
    copies[0].unlink()
    assert w.run("verify") == cli.VERIFY_FAILED
    w.decide("source_deletion", "SRC-0003", text="삭제 요구")
    assert w.run("verify") == 0 and any("남은 사본" in x and str(len(copies) - 1) in x for x in w.out)
    for p in copies[1:]:
        p.unlink()
    assert w.run("verify") == 0 and not any("남은 사본" in x for x in w.out)
    next((w.vault_dir / "runs").rglob("SRC-0001.txt")).unlink()
    assert w.run("verify") == cli.VERIFY_FAILED


def test_f11_stage_ids_and_packet_root_are_scanned(w):
    p = w.project / "fixtures/method/general-test.json"
    s = json.loads(p.read_bytes())
    s["body"]["stages"][0]["stage_id"] = "B2"
    dump(p, s)
    w.rejected("exp", "prereg", w.prereg_file(prep(w)), code="identifier")
    assert w.run("init", "--project", w.project, "--packet-root", w.tmp / "MUTATION-B2") == cli.USAGE
    cfg = json.loads((w.vault_dir / "vault.json").read_bytes())
    (w.vault_dir / "vault.json").write_bytes(json.dumps({**cfg, "packet_root": str(w.tmp / "MUTATION_packets")}).encode())
    s["body"]["stages"][0]["stage_id"] = "S1"
    w.approve_spec(w.ok("spec", "register", dump(w.project / "fixtures/method/g2.json", {**s, "version": "0.2.0"}))[0])
    r = w.prereg_obj([(w.case_id, w.bnd)])
    r["arms"][0]["procedure"] = "general-test@0.2.0"
    w.decide("prereg_approval", w.ok("exp", "prereg", w.prereg_file(r))[0])
    w.anchor()
    w.rejected("run", "issue", "EXP-0001", code="identifier")


def test_f12_path_survives_two_audits(w):
    p = w.project / "fixtures/method/m1-test.json"
    s = json.loads(p.read_bytes())
    last = s["body"]["stages"][-1]
    s["body"]["stages"].append({**last, "stage_id": "S4", "input_stages": [last["stage_id"]]})
    dump(p, s)
    w.ready(control_cards=0, replicates=1)
    w.run_all()
    w.ok("exp", "seal", w.exp)
    m = Exp(w.v, w.exp).mapping()["cards"]
    assert sorted(x["path"] for x in m.values() if x["arm"] == "armK") == ["A", "A", "B", "B"]


def test_f14_closing_by_a_mechanical_rule_needs_the_fact(w):
    w.ready(stage_attempt_max=1)
    close = lambda rule: ("exp", "close", w.exp, "--outcome", "invalid", "--rule", rule, "--rationale", "x", "--by", "x")
    for rule in ("INV-1", "INV-2", "INV-4"):
        w.rejected(*close(rule), code="rule_not_met")
    for _ in range(2):
        issue_arm(w, "armG")
        w.ok("run", "close", "--reason", "session_error", "--note", "x")
    w.ok(*close("INV-1"))


def test_f15_report_notices_code_changed_after_unblinding(w, monkeypatch):
    w.complete()
    for name in ("mwb.report.code_sha", "mwb.vault.code_sha"):
        monkeypatch.setattr(name, lambda: "f" * 64, raising=False)
    w.ok("exp", "report", w.exp)
    assert "Workbench 코드 변경: 있음" in (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")


def test_f16_f17_counts_belong_to_the_experiment(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    w.put(w.good())
    w.put(b"x" * (5 * 1024 * 1024 + 1), "notes.md")
    w.rejected("run", "submit", "--profile", w.profile(), code="too_big")
    (w.live / "out/notes.md").unlink()
    w.submit()
    finish(w)
    bump(w, "OP-04", "0.1.1")
    w.ok("exp", "report", w.exp)
    text = (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")
    assert "| 명세 개정 횟수(사전등록까지) | 0 | 0 |" in text and "| 거부된 제출 | 0 | 0 |" in text


def test_f18_duplicate_card_needs_a_usable_original(w):
    w.ready()
    run = issue_arm(w, "armG")
    g = w.good()
    (w.live / "in/evidence/index.json").write_text("[]")
    w.submit(g)
    w.run_all()
    p = w.controls()
    o = json.loads(p.read_bytes())
    o["cards"][0]["duplicate_of"] = f"{run}#H1"
    w.rejected("exp", "seal", w.exp, "--control-cards", dump(p, o), code="duplicate_of")


def test_f19_guide_says_how_length_is_counted(w):
    r = prep(w, quote_rule="quote-match@0.2.0")
    w.approve_spec(w.ok("spec", "register", w.project / "method/rules/quote-match-0.2.0.json")[0])
    w.decide("prereg_approval", w.ok("exp", "prereg", w.prereg_file(r))[0])
    w.anchor()
    w.ok("run", "issue", "EXP-0001")
    assert "공백을 빼고 8자 이상" in (w.live / "CONTRACT.md").read_text("utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS의 이름")
def test_f20_unwritable_file_name(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    with open(os.path.join(w.live, "out", "\ud800.txt"), "wb") as f:
        f.write(b"x")
    w.submit()
    assert [r["path"] for r in w.v.last("packet.collected")["data"]["refused"]] == ["out/\\ud800.txt"]
    assert not list(w.packets.iterdir()) and w.run("verify") == 0


def test_adr7_result_without_flagged_cards(w):
    """ADR-0007 §4: 본문에 고유 식별자가 있는 카드를 뺀 집계를 함께 싣는다."""
    w.ready()
    issue_arm(w, "armG")
    g = w.good()
    g["hypotheses"][0]["body"]["mechanism"] = "SWOT으로 정리했다."
    w.submit(g)
    part = finish(w).split("## 6.")[1].split("## 7.")[0]
    assert "식별자가 표시된 카드 1장" in part and "| J2 | armG | armK | 3 | 8 | 0 | 3 | 8 |" in part


def test_half_written_lock_is_not_stale(w):
    """잠금 파일을 막 만들어 아직 비어 있으면 다른 명령이 진행 중인 것이다."""
    p = w.vault_dir / "ledger/lock.json"
    p.write_bytes(b"")
    args = ("case", "add", "--name", "x", "--usage", "evaluation", "--stage", "V0")
    assert w.run(*args, flags=["--break-stale-lock"]) == cli.USAGE and "진행 중" in w.err[0]
    os.utime(p, (1, 1))
    assert w.run(*args, flags=["--break-stale-lock"]) == cli.OK
