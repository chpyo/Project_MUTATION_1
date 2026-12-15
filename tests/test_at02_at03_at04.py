"""AT-02 판본 추적, AT-03 잘못된 전이와 누락, AT-04 비교군 격리와 대조."""
import json
import shutil

import pytest

from mwb.util import sha256, sha_file
from world import dump


# ------------------------------------------------------------------ AT-02
@pytest.mark.parametrize("rel", ["fixtures/method/OP-04.md", "fixtures/method/m1-test.json", "fixtures/method/rubric-test.json",
                                 "method/rules/quote-match.json", "method/contracts/submission.schema.json"])
def test_e02_changed_spec_blocks_issue_and_frozen_copy_survives(w, rel):
    w.ready()
    p = w.project / rel
    original = p.read_bytes()
    p.write_bytes(original + b" ")
    w.rejected("run", "issue", w.exp, code="input_drift")
    ev = w.v.last("exp.preregistered")["data"]
    frozen = w.vault_dir / ev["dir"] / "frozen" / rel
    assert frozen.read_bytes() == original
    assert sha256(original) == ev["frozen_manifest"][rel]
    p.write_bytes(original)
    w.ok("run", "issue", w.exp)


def test_at02_changed_evidence_blocks_issue(w):
    w.ready()
    p = w.vault_dir / "evidence" / "SRC-0001" / "snapshot.txt"
    p.write_bytes(p.read_bytes() + b"!")
    w.rejected("run", "issue", w.exp, code="input_drift")
    assert w.run("verify") == 3


def test_at02_every_frozen_file_restores_from_vault_alone(w):
    w.ready()
    shutil.rmtree(w.project)
    ev = w.v.last("exp.preregistered")["data"]
    assert len(ev["frozen_manifest"]) > 30
    for rel, h in ev["frozen_manifest"].items():
        assert sha_file(w.vault_dir / ev["dir"] / "frozen" / rel) == h


def test_e35_same_version_different_content(w):
    w.specs(approve=False)
    p = w.project / "fixtures" / "method" / "OP-04.json"
    s = json.loads(p.read_bytes())
    s["title"] += " 고침"
    dump(p, s)
    w.rejected("spec", "register", p, code="spec_conflict")


# ------------------------------------------------------------------ AT-03
def test_e01_issue_without_prereg(w):
    w.rejected("run", "issue", "EXP-0001", code="exp_unknown")


def test_prereg_needs_approval_then_anchor(w):
    """FR-09, FR-32: 승인과 고정점 선언이 없으면 발급하지 않는다."""
    w.case_id = w.case()
    w.bnd = w.bundle(w.case_id)
    w.specs()
    w.ok("exp", "prereg", w.prereg_file(w.prereg_obj([(w.case_id, w.bnd)])))
    w.rejected("run", "issue", "EXP-0001", code="approval_missing")
    w.decide("prereg_approval", "EXP-0001/v1")
    w.rejected("run", "issue", "EXP-0001", code="anchor_missing")
    w.anchor()
    w.ok("run", "issue", "EXP-0001")


REQUIRED = ["question", "cases", "arms", "replicates", "resubmit_max", "stage_attempt_max", "rubric", "roles", "eligibility", "analysis",
            "invalidation_rules", "narrative", "bundle_composition_rule", "kind", "condition", "min_valid_runs_per_arm"]


def test_e03_missing_prereg_fields_are_listed_not_defaulted(w):
    case = w.case()
    bnd = w.bundle(case)
    w.specs()
    for key in REQUIRED:
        e = w.rejected("exp", "prereg", w.prereg_file(w.prereg_obj([(case, bnd)], **{key: ...})), code="missing")
        assert any(key in d["message"] for d in e["data"]["errors"]), key
    both = w.prereg_obj([(case, bnd)], question=..., analysis=...)
    e = w.rejected("exp", "prereg", w.prereg_file(both))
    assert {"빠진 항목: question", "빠진 항목: analysis"} <= {d["message"] for d in e["data"]["errors"]}


def test_confirmatory_needs_decision_rule(w):
    case = w.case()
    bnd = w.bundle(case)
    w.specs()
    w.rejected("exp", "prereg", w.prereg_file(w.prereg_obj([(case, bnd)], kind="confirmatory")), code="missing")
    extra = {"decision_rule": {"type": "narrative", "text": "x"}, "null_result_meaning": "x"}
    w.rejected("exp", "prereg", w.prereg_file(w.prereg_obj([(case, bnd)], confirmatory=extra)))
    w.ok("exp", "prereg", w.prereg_file(w.prereg_obj([(case, bnd)], kind="confirmatory", confirmatory=extra)))


@pytest.mark.parametrize("change,code", [
    (lambda r: r["arms"][0].pop("differs_from_b2"), "missing"),
    (lambda r: r["arms"][1].update(label="armG"), "arm_label"),
    (lambda r: r["arms"][0].update(procedure="m1-test@0.1.0"), "audience"),
    (lambda r: r["eligibility"]["dimensions"].update(nothing=["지지"]), "eligibility"),
    (lambda r: r["eligibility"]["dimensions"].update(novelty=["지지"]), "eligibility"),
    (lambda r: r["narrative"].update(clustering_guidance="armK의 것은 따로"), "arm_label_leak"),
    (lambda r: r["roles"]["cluster_judges"].pop(), "minItems"),
    (lambda r: r.update(min_assessors_complete=3), "min_assessors"),
    (lambda r: r["cases"][0].update(bundle_id="BND-0009"), "bundle"),
    (lambda r: r.update(validation_stage="V2"), "stage")])
def test_prereg_contradictions(w, change, code):
    case = w.case()
    bnd = w.bundle(case)
    w.specs()
    r = w.prereg_obj([(case, bnd)])
    change(r)
    w.rejected("exp", "prereg", w.prereg_file(r), code=code)


def test_prereg_revision_only_before_first_packet(w):
    """FR-30"""
    w.ready()
    obj = w.prereg_obj([(w.case_id, w.bnd)], question="[TEST] 고친 질문")
    assert w.ok("exp", "prereg", w.prereg_file(obj), "--revise", w.exp)[0] == "EXP-0001/v2"
    assert (w.vault_dir / "experiments/EXP-0001/v1/prereg.json").exists()
    w.rejected("run", "issue", w.exp, code="approval_missing")  # 승인은 판본마다
    w.decide("prereg_approval", "EXP-0001/v2")
    w.anchor()
    w.ok("run", "issue", w.exp)
    w.rejected("exp", "prereg", w.prereg_file(obj), "--revise", w.exp, code="state")
    child = w.prereg_obj([(w.case_id, w.bnd)], parent_experiment=w.exp)
    assert w.ok("exp", "prereg", w.prereg_file(child))[0] == "EXP-0002/v1"
    assert w.run("verify") == 0


def issue_arm(w, arm):
    """원하는 비교군의 차례가 올 때까지 진행하고 패킷을 연다."""
    while True:
        w.ok("run", "issue", w.exp)
        run, _ = w.ids()
        plan = {r["run_id"]: r for r in w.v.json(f"experiments/{w.exp}/v1/plan.json")["runs"]}
        if plan[run]["arm"] == arm:
            return run
        w.submit()


def test_e10_e14_missing_field_and_too_many(w):
    w.ready(resubmit_max=3)
    issue_arm(w, "armG")
    g = w.good()
    del g["hypotheses"][0]["body"]["falsification_experiment"]
    e = w.submit_rejected(g, "missing")
    assert "falsification_experiment" in json.dumps(e["data"]["errors"], ensure_ascii=False)
    w.submit_rejected(w.good(n=5), "too_many")
    g = w.good()
    del g["hypotheses"][1]["claims"]
    w.submit_rejected(g, "missing")
    w.submit()


def test_e16_accepted_submission_cannot_be_replaced(w):
    w.ready()
    run = issue_arm(w, "armG")
    w.submit()
    ev = w.v.last("submission.accepted", subject=run)
    path = next(f for f in ev["files"] if f.endswith("submission.json"))
    before = sha_file(w.vault_dir / path)
    w.rejected("run", "submit", "--profile", w.profile(), code="no_live_packet")
    w.rejected("run", "issue", w.exp, "--run", run, code="already_accepted")
    assert sha_file(w.vault_dir / path) == before


def test_e19_stage_before_its_input(w):
    w.ready()
    run = issue_arm(w, "armK")
    w.submit()  # S1
    w.rejected("run", "issue", w.exp, "--run", run, "--stage", "S3", code="stage_not_ready")
    w.ok("run", "issue", w.exp, "--stage", "S2b")  # 병렬 가지는 어느 쪽이 먼저여도 된다
    assert not list((w.live / "in" / "stages").glob("S2*"))  # 상대 가지의 산출물을 받지 않는다
    w.submit()
    w.ok("run", "issue", w.exp)
    assert w.ids()[1] == "S2a" and not (w.live / "in/stages/S2b.json").exists()


def test_runs_follow_preregistered_order(w):
    w.ready()
    last = w.v.json("experiments/EXP-0001/v1/plan.json")["runs"][-1]["run_id"]
    w.rejected("run", "issue", w.exp, "--run", last, code="order")


def test_e20_seal_with_open_runs(w):
    w.ready()
    w.step()
    w.rejected("exp", "seal", w.exp, "--control-cards", w.controls(), code="runs_open")


def test_e21_e23_e24_unblinding_gates(w):
    w.ready()
    w.run_all()
    w.rejected("exp", "unblind", w.exp, code="state")
    w.ok("exp", "seal", w.exp, "--control-cards", w.controls())
    w.rejected("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1", code="anchor_missing")
    w.anchor()
    e = w.rejected("exp", "unblind", w.exp, code="state")
    assert "cluster:J2" in e["data"]["message"]
    w.evaluate_all()
    w.rejected("exp", "report", w.exp, code="state")
    ids = [c["anon_id"] for c in w.v.json("experiments/EXP-0001/blind/cards.json")["cards"]]
    adj = dump(w.tmp / "a.json", {"schema": "mutation.eval/0.2", "experiment_id": w.exp, "role": "adjudication", "items": [
        {"anon_id": a, "disagreements": [], "operator_eligible": True, "basis": "x"} for a in ids]})
    w.ok("eval", "submit", w.exp, "--role", "adjudication", "--file", adj)
    w.rejected("exp", "unblind", w.exp, code="approval_missing")
    w.decide("unblind_approval", w.exp)
    w.rejected("exp", "unblind", w.exp, code="anchor_missing")
    w.anchor()
    w.ok("exp", "unblind", w.exp)
    w.rejected("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1", code="state")
    w.rejected("eval", "submit", w.exp, "--role", "adjudication", "--file", adj, code="state")
    w.rejected("exp", "close", w.exp, "--outcome", "invalid", "--rule", "INV-1", "--rationale", "x", "--by", "x", code="state")
    run = w.v.json("experiments/EXP-0001/v1/plan.json")["runs"][0]["run_id"]
    w.rejected("decide", "--kind", "invalid_run", "--target", run, "--rule", "INV-3", "--text", "x", "--rationale", "x", "--by", "x", code="state")
    w.decide("deviation", w.exp, text="해제 뒤에 발견한 문제")
    w.ok("exp", "report", w.exp)
    assert "해제 뒤에 발견한 문제" in (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")


def test_e24_invalid_needs_preregistered_rule(w):
    w.ready()
    w.rejected("exp", "close", w.exp, "--outcome", "invalid", "--rationale", "결과가 마음에 안 든다", "--by", "x", code="rule")
    w.rejected("exp", "close", w.exp, "--outcome", "invalid", "--rule", "INV-9", "--rationale", "x", "--by", "x", code="rule")
    w.ok("exp", "close", w.exp, "--outcome", "invalid", "--rule", "INV-1", "--rationale", "x", "--by", "x")
    w.rejected("run", "issue", w.exp, code="state")


def test_abort_keeps_history(w):
    w.ready()
    w.step()
    w.ok("exp", "close", w.exp, "--outcome", "aborted", "--rationale", "시험", "--by", "x")
    assert w.v.of("submission.accepted")
    assert w.run("verify") == 0


# ------------------------------------------------------------------ AT-04
def test_e04_packet_root_inside_project_or_vault(w):
    w.ready()
    for bad in (w.project / "p", w.vault_dir / "p"):
        cfg = json.loads((w.vault_dir / "vault.json").read_bytes())
        (w.vault_dir / "vault.json").write_bytes(json.dumps({**cfg, "packet_root": str(bad)}).encode())
        w.rejected("run", "issue", w.exp, code="location")
    assert w.run("init", "--project", w.project, "--packet-root", w.project / "x") == 1  # 애초에 만들 수도 없다


@pytest.mark.parametrize("name,code", [("AGENTS.md", "instruction_file"), ("CLAUDE.md", "instruction_file"), ("CLAUDE.local.md", "instruction_file"),
                                       (".git", "git"), (".claude", "agent_dir"), (".codex", "agent_dir")])
def test_e05_ambient_files_in_parents(w, name, code):
    w.ready()
    p = w.tmp / name
    p.mkdir() if name.startswith(".") else p.write_text("x")
    w.rejected("run", "issue", w.exp, code=code)
    p.rmdir() if p.is_dir() else p.unlink()
    w.ok("run", "issue", w.exp)
    assert "~/.claude/CLAUDE.md" in w.v.last("packet.issued")["data"]["ambient"]


@pytest.mark.parametrize("text", ["MUTATION의 방법을 쓴다", "OP-04를 적용한다", "기준군으로서 최선을 다한다", "B2의 절차다", "M1과 비교된다"])
def test_e06_identifier_in_baseline_brief(w, text):
    p = w.project / "fixtures/method/brief-general.md"
    p.write_text(text, "utf-8")
    w.rejected("spec", "register", w.project / "fixtures/method/brief-general.json", code="identifier")


def test_e07_one_packet_at_a_time(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    w.rejected("run", "issue", w.exp, code="packet_live")
    w.submit()
    (w.packets / "stray").mkdir()
    w.rejected("run", "issue", w.exp, code="not_empty")


def test_e40_ordinary_words_in_evidence_do_not_block(w):
    """need-2 스냅샷에는 SWOT, M1, B2B가 들어 있다."""
    w.ready()
    w.ok("run", "issue", w.exp)
    assert "SWOT" in (w.live / "in/evidence" / f"{w.src['need-2']}.txt").read_text("utf-8")


def test_packets_same_evidence_and_no_arm_names(w):
    """FR-37~FR-39: 두 비교군의 자료가 같고, 허용 목록 밖의 파일이 없고, 비교군을 드러내는 말이 없다."""
    w.ready()
    evidence, names = {}, {}
    plan = {r["run_id"]: r for r in w.v.json("experiments/EXP-0001/v1/plan.json")["runs"]}
    while any("run issue" in x for x in w.ok("status")):
        w.ok("run", "issue", w.exp)
        arm = plan[w.ids()[0]]["arm"]
        files = {p.relative_to(w.live).as_posix(): p for p in w.live.rglob("*") if p.is_file()}
        evidence.setdefault(arm, set()).add(tuple(sorted((f, sha_file(p)) for f, p in files.items() if f.startswith("in/evidence/"))))
        names.setdefault(arm, set()).update(files)
        text = "\n".join(p.read_text("utf-8") for f, p in files.items() if not f.startswith("in/evidence/")) + str(w.live.name) + " ".join(files)
        for word in ("armG", "armK", "MUTATION", "EXP-0001", "비교군", "기준군", "한빛"):
            assert word not in (text if word != "한빛" else w.live.name + " ".join(files)), (arm, word)
        if arm == "armG":
            assert "OP-0" not in text and "RO-0" not in text
        w.submit()
    assert evidence["armG"] == evidence["armK"] and len(evidence["armG"]) == 1
    base = {"BRIEF.md", "CONTRACT.md", "START.md", "contract.schema.json", "in/evidence/index.json", *(f"in/evidence/{s}.txt" for s in w.src.values())}
    assert names["armG"] == base
    assert names["armK"] == base | {f"in/specs/{x}.md" for x in ("OP-02", "OP-04", "OP-05", "RO-02")} | {f"in/stages/{x}.json" for x in ("S1", "S2a", "S2b")}


def test_report_lists_differences_and_uncontrolled(w):
    text = w.complete()
    assert "| CASE-0001 | armG / armK | 같음 | 없음 | in/specs/OP-02.md" in text
    assert "세션 4, 120분" in text and "알려진 미통제 요소" in text and "자기 보고" in text
