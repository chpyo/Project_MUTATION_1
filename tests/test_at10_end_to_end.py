"""AT-10 가상 종단 시험과 보고서, 집계 단위 시험(손으로 계산한 값과 대조), 나머지 단위 시험."""
import json
import re
from fractions import Fraction

import pytest

from mwb import cli, registry
from mwb.experiment import make_plan
from mwb.report import adjusted_rand
from mwb.util import canon, normalize
from test_at02_at03_at04 import issue_arm
from test_at05_at06 import edit
from world import REPO


def who(w, **want):
    """매핑에서 조건에 맞는 익명 ID. 시험만 이렇게 매핑을 들여다본다."""
    m = w.v.json("experiments/EXP-0001/blind/mapping.json")["cards"]
    return sorted(a for a, x in m.items() if all(x.get(k) == v for k, v in want.items()))


def by_title(t, cards):
    """같은 제목끼리 묶는다(보정용 카드는 혼자)."""
    g = {}
    for c in cards:
        g.setdefault(c["title"] if c["title"] != "심은 카드" else c["anon_id"], []).append(c["anon_id"])
    t["clusters"] = [{"members": m, "rationale": "제목이 같다"} for m in g.values()]


def test_full_flow_with_injected_errors(w):
    """AC-10. 오류를 섞은 흐름을 끝까지 돌리고 모든 수치를 손으로 계산한 값과 대조한다.

    기준군: 실행마다 가설 2개(제목 가·나). M1: 실행마다 4개(경로 A의 가·나, 경로 B의 가·나).
    J1은 제목으로 묶고(관계 2개) J2는 모두 따로 둔다.
    """
    w.ready()
    w.rejected("exp", "seal", w.exp)
    issue_arm(w, "armG")
    w.submit_rejected(edit(w, lambda h: h["claims"][0].pop("evidence")))
    w.submit()
    w.ok("run", "issue", w.exp)
    w.ok("run", "close", "--reason", "session_error", "--note", "주입한 오류")
    w.run_all()
    w.seal()
    g1, k1 = who(w, arm="armG", replicate=1), who(w, arm="armK", replicate=1)
    assert len(g1) == 2 and len(k1) == 4

    def a1(t, cards):  # g1[0]에 해악, k1[0]에 미달 판정
        for it in t["items"]:
            if it["anon_id"] == g1[0]:
                it["serious_harm"] = {"flag": True, "basis": "작업자 감시로 쓰일 수 있다"}
            if it["anon_id"] == k1[0]:
                it["dimensions"][0]["verdict"] = "반증"

    def r1(t, cards):
        next(i for i in t["items"] if i["anon_id"] == k1[1]).update(refuted_flag=True, basis="반례가 있다")
    w.evaluate_all({"A1": a1, "R1": r1, "J1": by_title})
    w.adjudicate(eligible=lambda a: a != k1[2])
    w.unblind()
    w.ok("exp", "report", w.exp)
    out = w.vault_dir / "derived" / w.exp
    s = json.loads((out / "summary.json").read_bytes())
    text = (out / "report.md").read_text("utf-8")
    # J2(모두 따로): 기준군 4-1(해악)=3, M1 8-1(미달)-1(반증)=6
    row = {(g, r["judge"]): r for g in ("all", "any") for r in s["union"][g]}
    assert (row["all", "J2"]["n_a"], row["all", "J2"]["n_b"], row["all", "J2"]["common"]) == (3, 6, 0)
    # any: 미달 판정은 한 명뿐이라 되살아나지만 해악과 반증 표시는 그대로다
    assert (row["any", "J2"]["n_a"], row["any", "J2"]["n_b"]) == (3, 7)
    # J1(제목으로 묶음): 두 비교군 모두 관계 2개를 공유한다
    assert (row["all", "J1"]["n_a"], row["all", "J1"]["n_b"], row["all", "J1"]["common"], row["all", "J1"]["only_a"]) == (2, 2, 2, 0)
    # 운영자: k1[2]만 부적격. 해악 표시는 운영자도 되돌리지 못한다 → 기준군 3, M1 8-1=7
    op = {r["judge"]: r for r in s["union_operator"]}
    assert (op["J2"]["n_a"], op["J2"]["n_b"]) == (3, 7)
    # 실행 쌍: 기준군 쌍 1(1+2=3), M1 쌍 1(2+4=6), 비교 쌍 4
    pairs = [r.split(",") for r in (out / "pairs.csv").read_text("utf-8").splitlines()[1:]]
    assert len(pairs) == 2 * 6
    same = {p[2]: int(p[6]) + int(p[7]) for p in pairs if p[0] == "J2" and p[2] == p[3]}
    assert same == {"armG": 3, "armK": 6}
    got = {(r["a"], r["b"]): (r["kind"], r["pairs"], r["different"]) for r in s["pairs"] if r["judge"] == "J2"}
    assert got[("armG", "armG")] == ("기준선", 1, "중앙 3 (범위 3~3)") and got[("armK", "armK")] == ("기준선", 1, "중앙 6 (범위 6~6)")
    assert got[("armG", "armK")][:2] == ("비교", 4)
    # 보고서의 항목
    assert text.split("\n")[2].startswith("> **시험용 — 연구 기록 아님.**")
    for h in ("## 1. 이 결과를 읽기 전에", "## 3. 적격 관계", "### 3.3 실행 쌍별 차이와 기준선", "### 3.4 중대한 해악 표시", "## 4. 운영자 판단을 반영한 결과",
              "### 5.1 추론 경로별", "### 5.2 평가자 사이의 불일치", "### 5.3 적대적 검토", "출처 식별 가능성의 하한", "## 7. 운영 기록", "### 7.2 비교군 사이의 패킷 차이",
              "### 7.3 다양성", "### 7.5 보정용 카드", "탐색적 실험이므로 결과 판정을 싣지 않는다"):
        assert h in text, h
    for fixed in ("추가성의 유무는 이 규모에서 어느 방향으로도 결론지을 수 없다", "05 §5.1의 B2와 다른 점", "지시문 작성자", "자료 묶음의 구성 규칙", "양방향 발견은 방법의 일부로 시험되지 않았고",
                  "편향은 양방향", "양성 결과와 음성 결과에 똑같이", "문서 근거 수준", "운영자는 맹검이 아니다", "기준선) 없이", "자기 보고", "고정점에 의존한다", "Workbench 코드 변경", "낮은 값은 편향이 없다는 뜻이 아니다"):
        assert fixed in text, fixed
    assert "주입한 오류" in text and "작업자 감시" not in text.split("## 2.")[0]
    ops = dict(re.findall(r"^\| ([^|]+) \| ([^|]+\|[^|]+) \|$", text.split("## 7. 운영 기록")[1].split("### 7.1")[0], re.M))
    assert ops["거부된 제출"].replace(" ", "") == "1|0" and "제출된 가설" in ops and ops["제출된 가설"].replace(" ", "") == "4|8"
    assert re.search(r"\| mechanistic_validity \| A1: 반증; A2: 조건부 성립 \|", text)
    for banned in ("우월", "유의하", "p값", "총점"):
        assert banned not in text.replace("우월성의", ""), banned
    assert w.run("verify", "--anchor", w.ok("anchor")[1]) == 0
    assert (REPO / "docs/POM_PILOT_PLAN_DRAFT.md").exists()


def test_operator_judged_invalidation_shows_both(w):
    """FR-74: 운영자 판단 무효는 포함본과 제외본을 둘 다 싣는다."""
    w.ready(identifiability_probe=False)
    w.run_all()
    w.seal()
    run = w.v.json("experiments/EXP-0001/blind/mapping.json")["cards"][who(w, arm="armK", replicate=1)[0]]["run_id"]
    w.ok("decide", "--kind", "invalid_run", "--target", run, "--rule", "INV-3", "--text", "누출로 보인다", "--rationale", "x", "--by", "x")
    w.evaluate_all()
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    text = (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")
    assert "| 규칙(3.1과 같음) | J2 | armG | armK | 4 | 8 |" in text
    assert "| 운영자 판단 무효 실행 제외 | J2 | armG | armK | 4 | 4 |" in text
    assert "출처 식별 가능성" not in text.split("## 6.")[1].split("## 7.")[0]  # 끈 보강 기능


def test_confirmatory_rule_applied_mechanically(w):
    rule = lambda s, c: {"decision_rule": {"type": "closed", "outcome": "net_eligible_relations", "arm": "armK", "versus": "armG",
                                           "supported_if_at_least": s, "contradicted_if_at_most": c}, "null_result_meaning": "[TEST] 이 구성의 기여를 보지 못했다"}
    text = w.complete(kind="confirmatory", confirmatory=rule(5, 0))  # 실제 순차이는 8-4=4
    assert "**Inconclusive**" in text and "이 구성의 기여를 보지 못했다" in text
    from mwb.report import Analysis, confirmatory
    an = Analysis(w.v, w.exp)
    for s, c, want in ((4, 0, "Supported"), (9, 4, "Contradicted"), (5, 3, "Inconclusive")):
        an.rec["confirmatory"] = rule(s, c)
        assert f"**{want}**" in confirmatory(an, "all")


def test_no_hypotheses_is_a_valid_outcome(w):
    """유효한 기회를 발견하지 못한 것도 정당한 결과다(04 §8.3)."""
    w.ready(control_cards=0, replicates=1)
    while any("run issue" in x for x in w.ok("status")):
        w.ok("run", "issue", w.exp)
        g = w.good()
        if "hypotheses" in g:
            g["hypotheses"] = []
        w.submit(g)
    w.ok("exp", "seal", w.exp)
    w.anchor()
    w.evaluate_all()
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    text = (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")
    assert "| J1 | armG | armK | 0 | 0 | 0 | 0 | 0 |" in text and "기준선 없음 — 해석 불가" in text


def test_session_log_and_notes_are_kept(w):
    """FR-41, FR-50"""
    w.ready()
    w.ok("run", "issue", w.exp)
    run, stage = w.ids()
    log = w.tmp / "abc.jsonl"
    log.write_text('{"a":1}\n')
    w.put(w.good())
    w.put("메모".encode(), "notes.md")
    w.ok("run", "submit", "--profile", w.profile(), "--session-log", log)
    base = w.vault_dir / "runs" / run / stage / "a1"
    assert (base / "session/abc.jsonl").read_text() == '{"a":1}\n' and (base / "notes.md").exists()


def test_profile_is_required_and_checked(w):
    """FR-49: 값마다 출처가 있어야 한다."""
    w.ready()
    w.ok("run", "issue", w.exp)
    w.put(w.good())
    n = len(w.v.events)
    assert w.run("run", "submit", "--profile", w.profile(usage="많이")) == cli.USAGE
    assert len(w.v.events) == n and w.live  # 제출 횟수를 깎지 않는다
    w.submit()


def test_status_always_names_a_next_command(w):
    assert "사례와 자료" in w.ok("status")[-1]
    w.ready()
    seen = set()
    for _ in range(40):
        nxt = w.ok("status")[-1]
        seen.add(nxt.split("다음: ")[1].split()[0] + " " + nxt.split("다음: ")[1].split()[1])
        if "run issue" in nxt:
            w.step()
        else:
            break
    assert "run issue" in " ".join(seen) and "exp seal" in nxt


# ------------------------------------------------------------------ 단위
def test_command_list_is_exactly_the_prd():
    """인수 조건 5: 명령 19개."""
    prd = (REPO / "08_MVP_PRD.md").read_text("utf-8")
    want = {" ".join(x.split()[:2]) if x.split()[0] in ("case", "source", "bundle", "spec", "exp", "run", "eval") else x.split()[0]
            for x in re.findall(r"^\| \d+ \| `mwb ([^`\[]+)", prd, re.M)}
    got = set(re.findall(r'cmd\("([a-z ]+)"', (REPO / "src/mwb/cli.py").read_text("utf-8")))
    assert got == want and len(got) == 19


def test_plan_is_deterministic_and_shuffled():
    runs = [{"case_id": c, "arm": a, "replicate": r} for c in "12345" for a in "GK" for r in (1, 2)]
    assert make_plan("E", runs, "s1") == make_plan("E", runs, "s1") != make_plan("E", runs, "s2")
    first = sum(make_plan("E", runs, f"s{i}")[0]["arm"] == "G" for i in range(1000))
    assert 430 < first < 570


def test_adjusted_rand_hand_values():
    assert adjusted_rand("aabb", [1, 1, 0, 0]) == 1 == adjusted_rand("aabb", [0, 0, 1, 1])  # 라벨을 뒤집어도 같다
    assert adjusted_rand("aabb", [1, 0, 1, 0]) == Fraction(-1, 2)
    assert adjusted_rand("aabb", [1, 1, 1, 1]) == 0
    assert adjusted_rand("a", [1]) is None


def test_canonical_form():
    assert canon({"b": 1, "a": "가"}) == '{"a":"가","b":1}'.encode()
    for bad in (1.5, float("nan"), "\ud800", {1: 2}, {"가": 1, "가": 2}, {"x": {1, 2}}):
        with pytest.raises(ValueError):
            normalize(bad)


def test_events_are_utc_with_offset_and_carry_code_hash(w):
    for e in w.v.events:
        assert e["ts"].endswith("+00:00") and len(e["wb"]["code_sha256"]) == 64 and e["canon"] == "canon/0.1"


S = lambda i, inp, path=None, out="submission", cap=1: {"stage_id": i, "path": path, "instruction": "x@0.0.1", "specs": [], "input_stages": inp, "output": out, "candidate_cap": cap}


@pytest.mark.parametrize("stages,ok", [
    ([S("1", [])], True),
    ([S("1", []), S("2", ["1"]), S("3", ["2"])], True),
    ([S("1", []), S("2", ["1"], "A"), S("3", ["1"], "B"), S("4", ["2", "3"])], True),
    ([S("1", []), S("2", ["1"], "A"), S("3", ["1"], "B")], False),                                   # 만나지 않음
    ([S("1", [], "A"), S("2", [], "B"), S("3", ["1", "2"])], False),                                 # 처음부터 갈라짐
    ([S("1", []), S("2", ["1"]), S("3", ["1"], "B"), S("4", ["2", "3"])], False),                    # 가지에 경로 표시 없음
    ([S("1", []), S("2", ["3"]), S("3", ["1"])], False),                                             # 뒤를 참조(반복)
    ([S("1", []), S("2", ["1"], "A"), S("3", ["1"], "B"), S("4", ["2"])], False),                    # 한 가지만 받음
    ([S("1", []), S("2", ["1"], out="stage_output")], False),                                        # 마지막이 제출이 아님
])
def test_fr23_procedure_shapes(stages, ok):
    assert (registry.procedure_errors(stages) == []) is ok


def test_every_state_transition_pair(w):
    """상태마다 허용되지 않은 명령은 모두 거부된다."""
    cmds = {"issue": ("run", "issue", "EXP-0001"), "seal": ("exp", "seal", "EXP-0001"), "eval": ("eval", "issue", "EXP-0001", "--role", "assessor", "--slot", "A1"),
            "unblind": ("exp", "unblind", "EXP-0001"), "report": ("exp", "report", "EXP-0001")}

    def all_rejected(*names):
        for n in names:
            w.rejected(*cmds[n])
    w.ready(control_cards=0)
    all_rejected("seal", "eval", "unblind", "report")          # PREREGISTERED
    w.run_all()
    all_rejected("issue", "eval", "unblind", "report")         # RUNNING, 남은 실행 없음
    w.ok("exp", "seal", w.exp)
    w.anchor()
    all_rejected("issue", "seal", "unblind", "report")         # SEALED
    w.evaluate_all()
    w.adjudicate()
    all_rejected("issue", "seal", "eval", "report")            # ADJUDICATED
    w.unblind()
    all_rejected("issue", "seal", "eval", "unblind")           # UNBLINDED
    w.ok("exp", "report", w.exp)


def test_vault_refuses_bad_locations(tmp_path):
    (tmp_path / "p").mkdir()
    for vault, pk in ((tmp_path / "p" / "v", tmp_path / "k"), (tmp_path / "v", tmp_path / "v" / "k"), (tmp_path / "v", tmp_path / "p" / "k"), (tmp_path, tmp_path / "k")):
        assert cli.run(["--vault", str(vault), "init", "--project", str(tmp_path / "p"), "--packet-root", str(pk)])[0] == cli.USAGE
    assert cli.run(["--vault", str(tmp_path / "none"), "verify"])[0] == cli.USAGE

