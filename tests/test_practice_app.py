"""연습 앱(tools/practice_app): 화면이 보내는 요청으로 처음부터 끝까지 간다. 실제 mwb 명령이 돈다."""
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from world import REPO

sys.path.insert(0, str(REPO / "tools/practice_app"))
import server  # noqa: E402


@pytest.fixture
def app(tmp_path_factory):
    d = tmp_path_factory.mktemp("app")
    httpd, a = server.serve(0, d / "home", d / "feedback/practice.jsonl")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]

    def call(path, body=None, **headers):
        h = {"X-Token": server.TOKEN, **headers}
        r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(), headers=h)
        with urllib.request.urlopen(r, timeout=60) as f:
            return json.loads(f.read()) if path != "/" else f.read().decode()

    def do(action, fails=False, **args):
        assert call("/api/do", {"action": action, **args}) == {"ok": True}
        while (s := call("/api/state"))["job"]["running"]:
            time.sleep(0.1)
        assert s["job"]["failed"] is fails, s["job"]["lines"][-2:]
        return s
    a.call, a.do, a.port = call, do, port
    yield a
    httpd.shutdown()
    httpd.server_close()


def test_whole_practice_through_the_app(app):
    assert app.call("/api/state")["step"]["key"] == "welcome"
    seen = []

    def go(action, expect, **args):
        s = app.do(action, **args)
        seen.append(s["step"]["key"])
        assert s["step"]["key"] == expect, s["step"]["key"]
        return s["step"]
    go("new", "sources")
    d = go("sources", "candidates")
    assert [c["key"] for c in d["candidates"] if not c["opens"]] == ["need-9"] and all(c["file"] is None for c in d["candidates"])
    take = lambda *no: [{"key": c["key"], "take": c["key"] not in no, "reason": "not_found" if c["key"] == "need-9" else "off_topic"} for c in d["candidates"]]
    s = app.do("candidates", fails=True, choices=take())  # 열리지 않는 출처를 등록하려 하면 mwb가 거부하고 아무것도 등록하지 않는다
    assert "origin_unchecked" in s["job"]["lines"][-1]["out"] and s["step"]["key"] == "candidates" and len(app.current().have()) == 3
    app.do("candidates", fails=True, choices=take()[:2])
    go("candidates", "specs", choices=take("need-9", "need-8", "need-1"))
    v = app.current().v()
    assert sorted(app.current().have()) == ["cap-1", "cap-2", "cap-3", "need-2", "need-3"]
    assert [e["data"]["rule"] for e in v.of("decision.recorded") if e["data"]["kind"] == "candidate_rejected"] == ["off_topic", "off_topic", "not_found"]
    d = go("specs", "prereg")
    assert "eligibility" in d["files"]["prereg.json"]
    pick = {"반복 횟수": 1, "평가자 일치 조건": "any", "기준 방법의 실행 주체": "사람", "집계 방식": "없는 값"}
    assert "Codex" in d["reviewed"] and all(p["review"] for p in d["proposal"])
    go("prereg", "items", chosen=[pick.get(p.get("name")) for p in d["proposal"]])
    made = app.current().v().json("experiments/EXP-0001/v1/prereg.json")
    assert (made["replicates"], made["min_valid_runs_per_arm"], made["eligibility"]["assessor_agreement"]) == (1, 1, "any")
    assert made["analysis"]["replicate_aggregation"] == "per_replicate"  # 선택지에 없는 값은 받지 않는다
    assert made["arms"][0]["profile"]["agent"] == "사람" and made["arms"][1]["profile"]["agent"] == "연습용 대역"
    assert [c["item"] for c in made["draft"]["operator_changes"]] == ["replicates", "eligibility.assessor_agreement", "arms.0.profile.agent"]
    assert "한 명 이상이" in made["draft"]["rationale"]["eligibility"] and "기준선이 없어" in made["draft"]["rationale"]["analysis"]  # 이유가 고른 값을 따라간다
    d = app.call("/api/state")["step"]
    assert d["key"] == "items" and [x["item"] for x in d["items"]] == ["eligibility", "invalidation_rules", "analysis"] and "한 명만 인정해도 된다" in " ".join(d["items"][0]["what"])
    assert not __import__("re").search(r"[a-z]{4,}", " ".join(w for x in d["items"] for w in x["what"])), d["items"]  # 영어 이름을 그대로 보이지 않는다
    app.do("approve", fails=True)  # 하나씩 승인하기 전에는 전체 승인이 거부된다
    app.do("item", fails=True, item="replicates")
    go("item", "items", item="eligibility")
    go("item", "items", item="invalidation_rules")
    go("item", "approve", item="analysis")
    go("approve", "anchor")
    go("anchor", "issue", medium="공책")
    sys.path.insert(0, str(REPO / "fixtures/practice"))
    import stand_in
    p, wrote, closed = app.current(), 0, False
    while True:
        s = app.do("rest_runs")  # 대역의 과업은 이어서 하고, 직접 쓰기로 한 과업에서 멈춘다
        d = s["step"]
        if d["key"] != "work":
            break
        assert d["human"] and d["form"]["sources"][0]["text"] and list(d["files"])[:2] == ["BRIEF.md", "CONTRACT.md"]
        app.do("standin", fails=True)  # 직접 쓰기로 한 과업을 대역에게 맡길 수 없다
        if not closed:
            go("close", "issue", note="다시 받기")
            closed = True
            continue
        s = app.do("write", fails=True, obj={"schema": "mutation.submission/0.2"})  # 거부되면 같은 자리에서 다시 쓴다
        assert s["step"]["key"] == "work" and s["step"]["rejected"] == 1 and "거부" in s["job"]["lines"][-1]["out"]
        app.do("write", obj=stand_in.submission(d["packet"], d["run"], d["stage"]))
        ev = p.v().last("submission.accepted")
        assert ev["data"]["profile"]["agent"]["value"] == "사람" and ev["data"]["profile_mismatch"] == []
        wrote += 1
    assert wrote == 1 and d["key"] == "seal" and d["progress"]["runs_done"] == 5
    assert sorted({e["data"]["profile"]["agent"]["value"] for e in p.v().of("submission.accepted")}) == ["사람", "연습용 대역"]
    go("seal", "anchor")
    sealed = p.v().last("exp.sealed")["data"]
    assert sealed["controls"] == 2 and sealed["mechanically_invalid"] == {} and sealed["cards"] == 8  # 직접 쓴 2 + 대역 4 + 심은 카드 2
    go("anchor", "eval_issue")
    d = go("eval_issue", "eval_work")
    assert d["who"] == "평가자 A1" and "RUN-" not in d["files"]["cards.json"]
    go("standin", "eval_work")
    go("submit", "eval_issue")
    d = go("rest_evals", "adjudicate")
    assert any("불일치" in n for c in d["cards"] for n in c["notes"])
    go("adjudicate", "anchor", items=[{"anon_id": c["anon_id"], "operator_eligible": True, "basis": "이유"} for c in d["cards"]])
    go("anchor", "unblind")
    go("unblind", "report")
    d = go("report", "verify")
    assert "시험용 — 연구 기록 아님" in d["report"] and "기준선 없음 — 해석 불가" in d["report"] and "### 7.5 보정용 카드" in d["report"]
    go("verify", "finished")
    old = p.dir
    assert go("new", "sources") and app.current().dir != old and old.is_dir()


def test_proposal_defaults_match_the_draft():
    """화면에 보이는 제안과 실제 사전등록 파일이 같다. 이유 문장도 값에서 만든 것과 같다."""
    import steps
    obj = json.loads((steps.PRACTICE / "prereg.json").read_bytes())
    for p in steps.PROPOSAL:
        if "choices" in p:
            x = obj
            for k in p["at"]:
                x = x[k]
            assert x == p["choices"][0][0] and "(제안)" in p["choices"][0][1], p["ask"]
    assert obj["draft"]["rationale"] == steps.rationales(obj) and obj["min_valid_runs_per_arm"] == obj["replicates"] == 2
    assert obj["resubmit_max"] == 1 and obj["stage_attempt_max"] == 2 and [len(obj["roles"][k]) for k in ("assessors", "adversarial", "cluster_judges")] == [2, 1, 2]
    assert set(obj["eligibility"]["dimensions"]) == {"mechanistic_validity", "evidence_strength", "capability_fit", "novelty"}
    assert {r["kind"] for r in obj["invalidation_rules"]} == {"min_valid_runs", "packet_input_changed", "operator_judged", "workbench_version_changed", "profile_mismatch"}
    assert obj["identifiability_probe"] is True and obj["control_cards"] == 2 and [a["budget"]["sessions_max"] for a in obj["arms"]] == [2, 8]
    assert [r["saw_other_reviews"] for r in obj["draft"]["reviews"]] == [False, False]


def test_app_does_not_swap_modules_under_other_tests(app):
    """앱의 '고친 코드 다시 읽기'가 시험 프로세스의 mwb 모듈을 갈아 끼우면 뒤의 시험이 다른 사본을 보게 된다."""
    import mwb.vault
    before = sys.modules["mwb.vault"]
    app.do("new")
    (REPO / "tools/practice_app/steps.py").touch()
    app.call("/api/state")
    assert sys.modules["mwb.vault"] is before is mwb.vault and app.reload is False


def test_feedback_is_saved_and_answered(app):
    assert app.call("/api/feedback", {"kind": "막혔다", "text": "  "})["error"]
    assert app.call("/api/feedback", {"kind": "막혔다", "text": "무슨 말인지\n모르겠다", "where": "첫 화면"})["id"] == "FB-001"
    app.do("new")
    app.call("/api/feedback", {"kind": "잘 됐다", "text": "좋다", "where": "x"})
    rows = [json.loads(x) for x in app.feedback.read_text("utf-8").splitlines()]
    assert rows[0]["text"] == "무슨 말인지\n모르겠다" and rows[1]["last"]["action"] == "init" and rows[1]["id"] == "FB-002"
    app.feedback.with_name("responses.json").write_text(json.dumps({"FB-001": {"status": "반영함", "note": "고쳤다"}}), "utf-8")
    got = app.call("/api/state")["feedback"]
    assert got[0]["reply"]["status"] == "반영함" and got[1]["reply"] is None


def test_other_pages_cannot_drive_the_app(app):
    for path, body, headers in (("/api/state", None, {"X-Token": "x"}), ("/api/do", {"action": "new"}, {"X-Token": ""}), ("/", None, {"Host": "evil.example"}),
                                ("/api/do", {"action": "new"}, {"Host": "evil.example"})):
        with pytest.raises(urllib.error.HTTPError) as e:
            app.call(path, body, **headers)
        assert e.value.code == 403
    for name in ("mwb", "__init__", "nothing", "../x", ""):
        assert "error" in app.call("/api/do", {"action": name})
    assert not app.home.joinpath("current.txt").exists()


def test_page_has_a_screen_for_every_step(app):
    page = app.call("/")
    steps = (REPO / "tools/practice_app/steps.py").read_text("utf-8").split("def step(self)")[1].split("def describe")[0]
    keys = set(re.findall(r'"([a-z_]+)", \d', steps)) | {"welcome"}
    assert len(keys) > 15 and not [k for k in keys if not re.search(rf"^{k}:", page, re.M)]
    used = set(re.findall(r'(?:go|alt)\("([a-z_]+)"', page)) - {"new"}
    assert used and all(hasattr(app.logic().Practice, "do_" + u) for u in used)
    assert server.TOKEN in page and "http" not in page.split("<script>")[1]
