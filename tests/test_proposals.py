"""AI가 제안하고 사용자가 승인한 것의 기록: 자료 후보(D-15)와 사전등록 초안(D-20). 연습 의견 FB-001, FB-002."""
import json

import pytest

from mwb import cli
from test_rereview_regressions import prep
from world import dump

AI = {"kind": "ai_session", "note": "[TEST] 가상 조사 세션"}
WHY = {"eligibility": "근거 없는 가설을 세지 않는다", "invalidation_rules": "결과를 본 뒤 빼지 못하게 한다", "analysis": "관계 단위로 센다"}


def ai_draft(**over):
    return {"author": AI, "session_also_generates_or_evaluates": False, "author_saw_results_of_these_cases": False, "rationale": dict(WHY),
            "operator_changes": [{"item": "replicates", "note": "1을 2로"}],
            "reviews": [{"by": {"kind": "ai_session", "note": "[TEST] 다른 계열의 검토 세션"}, "saw_other_reviews": False, "result": "반복을 2로 올리라고 함"}], **over}


# ------------------------------------------------------------------ 자료 후보
def test_source_says_who_found_it(w):
    case = w.case()
    for k in ("found_by", "origin_checked"):
        w.rejected(*w.source(case, "need-1", **{k: ...}), code="missing", kind="source.rejected")
    w.rejected(*w.source(case, "need-1", found_by=AI, origin_checked="not_opened"), code="origin_unchecked")  # AI가 지어낸 자료일 수 있다
    sid = w.ok(*w.source(case, "need-1", found_by=AI, origin_checked="opened"))[0]
    assert w.v.last("source.added", subject=sid)["data"]["found_by"] == "ai_session"
    w.ok(*w.source(case, "cap-1", origin_checked="not_opened"))  # 운영자가 직접 가져온 자료는 막지 않고 적어 둔다


def test_rejected_candidates_are_recorded(w):
    case = w.case()
    no = lambda *extra: ("decide", "--kind", "candidate_rejected", "--target", case, "--text", "가상 출처 x", "--rationale", "x", "--by", "x", *extra)
    w.rejected(*no(), code="rule")
    w.rejected(*no("--rule", "회사에 안 맞음"), code="rule")
    w.rejected("decide", "--kind", "candidate_rejected", "--target", "CASE-0009", "--text", "x", "--rationale", "x", "--by", "x", "--rule", "off_topic", code="case_unknown")
    w.ok(*no("--rule", "off_topic"))
    assert w.v.last("decision.recorded")["data"]["rule"] == "off_topic" and w.run("verify") == 0


def test_report_shows_how_sources_were_chosen(w):
    w.case_id = w.case()
    keys = ("cap-1", "cap-2", "cap-3", "need-1", "need-2", "need-3")
    w.src = {k: w.ok(*w.source(w.case_id, k, **({"found_by": AI} if k != "need-3" and k.startswith("need") else {})))[0] for k in keys}
    for rule in ("not_found", "off_topic", "other"):
        w.ok("decide", "--kind", "candidate_rejected", "--target", w.case_id, "--text", f"후보 {rule}", "--rationale", "x", "--by", "x", "--rule", rule)
    w.bnd = w.ok("bundle", "freeze", "--case", w.case_id, "--sources", ",".join(w.src.values()))[0]
    w.specs()
    w.prereg()
    w.ok("decide", "--kind", "candidate_rejected", "--target", w.case_id, "--text", "늦은 거절", "--rationale", "x", "--by", "x", "--rule", "duplicate")
    w.run_all()
    w.seal()
    w.evaluate_all()
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    head = (w.vault_dir / "derived" / w.exp / "report.md").read_text("utf-8").split("## 2.")[0]
    assert "자료를 찾은 주체: 운영자 4건, AI 세션 2건(필요 자료 3건 가운데 2건)" in head
    assert "사전등록 전에 거절한 후보 3건(없는 자료 1, 주제 밖 1, 그 밖 1)" in head and "사전등록 뒤에 거절한 후보 1건" in head
    assert "‘그 밖’의 이유로 거절한 후보가 있다" in head


# ------------------------------------------------------------------ 사전등록 초안
def test_prereg_says_who_drafted_it(w):
    r = prep(w)
    w.rejected("exp", "prereg", w.prereg_file({k: x for k, x in r.items() if k != "draft"}), code="missing")
    w.rejected("exp", "prereg", w.prereg_file({**r, "draft": ai_draft(rationale={"eligibility": "x"})}), code="draft_rationale")
    r2 = {**r, "kind": "confirmatory", "confirmatory": {"decision_rule": {"type": "narrative", "text": "x"}, "null_result_meaning": "x"}, "draft": ai_draft()}
    e = w.rejected("exp", "prereg", w.prereg_file(r2), code="draft_rationale")
    assert "confirmatory" in json.dumps(e["data"]["errors"], ensure_ascii=False)
    w.ok("exp", "prereg", w.prereg_file({**r, "draft": ai_draft()}))


def test_ai_drafted_prereg_is_approved_item_by_item(w):
    r = prep(w)
    ref = w.ok("exp", "prereg", w.prereg_file({**r, "draft": ai_draft()}))[0]
    assert "prereg_item_approval" in w.out[1]
    ok = lambda *a: ("decide", "--text", "승인", "--rationale", "읽었다", "--by", "운영자", *a)
    e = w.rejected(*ok("--kind", "prereg_approval", "--target", ref), code="item_approval_missing")
    assert all(k in e["data"]["message"] for k in WHY)
    assert f"prereg_item_approval --target {ref}#eligibility" in w.ok("status")[-1]
    w.rejected(*ok("--kind", "prereg_item_approval", "--target", f"{ref}#replicates"), code="target")
    w.rejected(*ok("--kind", "prereg_item_approval", "--target", "EXP-0001/v9#analysis"), code="target")
    for k in list(WHY)[:2]:
        w.ok(*ok("--kind", "prereg_item_approval", "--target", f"{ref}#{k}"))
    w.rejected(*ok("--kind", "prereg_approval", "--target", ref), code="item_approval_missing")
    w.ok(*ok("--kind", "prereg_item_approval", "--target", f"{ref}#analysis"))
    w.ok(*ok("--kind", "prereg_approval", "--target", ref))
    # 고친 판본은 다시 하나씩 승인한다
    ref2 = w.ok("exp", "prereg", w.prereg_file({**r, "draft": ai_draft(), "question": "[TEST] 고침"}), "--revise", "EXP-0001")[0]
    w.rejected(*ok("--kind", "prereg_approval", "--target", ref2), code="item_approval_missing")
    assert w.run("verify") == 0


def test_operator_drafted_prereg_needs_no_item_approvals(w):
    w.ready()
    assert w.v.json("experiments/EXP-0001/v1/prereg.json")["draft"]["author"]["kind"] == "operator"


@pytest.mark.parametrize("flags,warn", [({}, False), ({"session_also_generates_or_evaluates": True}, True), ({"author_saw_results_of_these_cases": True}, True)])
def test_report_shows_the_draft(w, flags, warn):
    r = prep(w, control_cards=0, replicates=1)
    ref = w.ok("exp", "prereg", w.prereg_file({**r, "draft": ai_draft(**flags)}))[0]
    for k in WHY:
        w.decide("prereg_item_approval", f"{ref}#{k}")
    w.decide("prereg_approval", ref)
    w.anchor()
    w.exp = "EXP-0001"
    w.run_all()
    w.ok("exp", "seal", w.exp)
    w.anchor()
    w.evaluate_all()
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    head = (w.vault_dir / "derived" / w.exp / "report.md").read_text("utf-8").split("## 2.")[0]
    assert "사전등록 초안을 쓴 주체: AI 세션([TEST] 가상 조사 세션)" in head and "운영자가 바꾼 항목: replicates(1을 2로)" in head
    assert "하나씩 승인한 항목: eligibility, invalidation_rules, analysis" in head
    assert ("**초안을 쓴" in head) is warn
    assert "초안을 따로 검토한 주체: AI 세션([TEST] 다른 계열의 검토 세션) — 반복을 2로 올리라고 함." in head and "검토하지 않았다" not in head


def test_old_experiments_without_these_records_still_report(w):
    """이 기능 이전의 Vault: 메타와 사전등록에 새 칸이 없다."""
    from mwb import report
    w.complete()
    an = report.Analysis(w.v, w.exp)
    an.rec.pop("draft")
    real = an.v.json
    an.v.json = lambda rel: {k: x for k, x in real(rel).items() if k not in ("found_by", "origin_checked")} if rel.endswith("meta.json") else real(rel)
    text = "\n".join(report.limitations(an))
    assert "사전등록 초안을 쓴 주체: 기록 없음" in text and "자료를 찾은 주체: 기록 없음 6건" in text


# ------------------------------------------------------------------ 두 AI의 독립 검토에서 나온 것 (docs/review/CONDITIONS_REVIEW.md)
def test_unreviewed_ai_draft_is_flagged(w):
    from mwb import report
    w.complete()
    an = report.Analysis(w.v, w.exp)
    an.rec["draft"] = ai_draft(reviews=[{"by": {"kind": "external", "note": "동료"}, "saw_other_reviews": True, "result": "문제없음"}])
    assert "외부 사람(동료, 다른 검토를 본 뒤에 검토함) — 문제없음" in "\n".join(report.drafted(an))
    an.rec["draft"] = ai_draft(reviews=[])
    assert "**AI 세션이 쓴 초안을 다른 주체가 검토하지 않았다.**" in report.drafted(an)


def test_report_shows_both_ways_of_using_the_refutation_flag(w):
    """어느 쪽을 사전등록했든 반증 표시를 반영한 집계와 반영하지 않은 집계를 모두 싣는다."""
    from test_at10_end_to_end import who
    w.ready(control_cards=0)
    w.run_all()
    w.ok("exp", "seal", w.exp)
    w.anchor()
    k = who(w, arm="armK", replicate=1)

    def r1(t, cards):
        next(i for i in t["items"] if i["anon_id"] == k[0]).update(refuted_flag=True, basis="반례가 있다")
    w.evaluate_all({"R1": r1})
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    s = json.loads((w.vault_dir / "derived/EXP-0001/summary.json").read_bytes())
    main = {r["judge"]: r["n_b"] for r in s["union"]["all"]}
    other = {r["judge"]: r["n_b"] for r in s["union_adversarial_flipped"]}
    assert (main["J2"], other["J2"]) == (7, 8)
    text = (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")
    assert "### 3.6 적대적 검토의 반증 표시를 반영하지 않았을 때" in text and "| J2 | armG | armK | 4 | 8 | 0 | 4 | 8 |" in text.split("### 3.6")[1].split("## 4.")[0]


def test_report_splits_unique_relations_by_why(w):
    """한쪽에만 있는 관계: 상대가 내지 않은 것과, 냈지만 적격이 못 된 것을 나눈다.
    J1은 제목으로 묶는다(관계 가·나, 두 방법 모두 낸다). 기준군의 '가' 카드를 모두 부적격으로 만들면 M1의 '가'는 고유가 되지만 기준군도 낸 관계다."""
    from test_at10_end_to_end import by_title, who
    w.ready(control_cards=0)
    w.run_all()
    w.ok("exp", "seal", w.exp)
    w.anchor()
    g = set(who(w, arm="armG"))

    def strict(t, cards):
        ga = {c["anon_id"] for c in cards if c["anon_id"] in g and c["title"].endswith("가")}
        for it in t["items"]:
            if it["anon_id"] in ga:
                it["dimensions"][0]["verdict"] = "반증"
    w.evaluate_all({"A1": strict, "J1": by_title})
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    s = json.loads((w.vault_dir / "derived/EXP-0001/summary.json").read_bytes())
    got = {r["judge"]: (r["a_absent"], r["a_ineligible"], r["b_absent"], r["b_ineligible"]) for r in s["unique_split"]}
    assert got == {"J1": (0, 0, 0, 1), "J2": (2, 0, 8, 0)}
    text = (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")
    assert "| J1 | armG | armK | 0 | 0 | 0 | 1 |" in text.split("### 3.5")[1].split("### 3.6")[0]
