"""AT-07 실패·중단·복구·변조, AT-08 이식성, AT-09 변경 승인과 보안 경계."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import mwb.util
from mwb import cli, packet
from mwb.util import canon, sha256, sha_file
from mwb.vault import Vault
from test_at02_at03_at04 import issue_arm
from test_at05_at06 import edit
from world import REPO, dump


def kill_at(w, point, *args, skip=0):
    """별도 프로세스에서 명령을 돌리다가 지정한 지점에서 프로세스를 즉시 끝낸다(잠금도 남는다)."""
    code = ("import os,sys;sys.path[:0]=[sys.argv[1]];import mwb.vault as v,mwb.cli as c;n=[int(sys.argv[3])];\n"
            "def h(p):\n if p==sys.argv[2]:\n  n[0]-=1\n  if n[0]<0: os._exit(99)\n"
            "v.FAULT_HOOK=h;sys.exit(c.main(sys.argv[4:]))")
    r = subprocess.run([sys.executable, "-c", code, str(REPO / "src"), point, str(skip), "--vault", str(w.vault_dir), *map(str, args)],
                       capture_output=True)
    assert r.returncode == 99, r
    assert w.run(*args) == cli.USAGE and "잠금" in w.err[0]  # 저절로 풀지 않고 알린다


# ------------------------------------------------------------------ AT-07: 실패와 재시도
def test_e15_e18_failures_are_preserved(w):
    w.ready()  # 재제출 1회, 단계 시도 2회
    run = issue_arm(w, "armG")
    bad = edit(w, lambda h: h["claims"][0].pop("evidence"))
    w.submit_rejected(bad)
    assert w.live.exists()  # 한도가 남으면 같은 패킷에서 고친다
    w.submit_rejected(bad)
    assert not list(w.packets.iterdir())
    f = w.v.of("attempt.failed", subject=run)
    assert [e["data"]["reason"] for e in f] == ["contract_violation"]
    base = w.vault_dir / "runs" / run / "S1" / "a1"
    assert len(list(base.glob("rejected-*.json"))) == 2 and (base / "collected/out/submission.json").exists()
    w.ok("run", "issue", w.exp)
    assert w.ids()[0] == run and w.v.last("packet.issued")["data"]["attempt"] == 2
    w.ok("run", "close", "--reason", "quota", "--note", "한도 소진")
    w.rejected("run", "issue", w.exp, "--run", run, code="attempts_exhausted")
    w.run_all()
    w.seal()
    assert run in w.v.last("exp.sealed")["data"]["failed_runs"]
    assert w.run("verify") == 0


def test_e17_interrupted_session(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    run, stage = w.ids()
    issued = w.v.last("packet.issued")["data"]["packet_files"]
    w.put("쓰다 만 메모".encode(), "notes.md")
    w.ok("run", "close", "--reason", "session_error", "--note", "세션이 죽음")
    kept = w.vault_dir / "runs" / run / stage / "a1" / "collected"
    assert (kept / "out/notes.md").read_text("utf-8") == "쓰다 만 메모" and (kept / "BRIEF.md").exists()
    w.ok("run", "issue", w.exp)
    assert w.v.last("packet.issued")["data"]["packet_files"] == issued  # 같은 입력
    w.submit()


def test_min_valid_runs_blocks_seal(w):
    w.ready(stage_attempt_max=1, min_valid_runs_per_arm=2)
    issue_arm(w, "armG")
    w.ok("run", "close", "--reason", "operator_abandoned", "--note", "x")
    assert w.v.of("attempt.abandoned")
    w.run_all()
    w.rejected("exp", "seal", w.exp, "--control-cards", w.controls(), code="min_valid_runs")


def test_changed_packet_input_is_flagged_and_excluded(w):
    """FR-47과 기계 판정 무효 규칙(INV-2)."""
    w.ready()
    run = issue_arm(w, "armG")
    g = w.good()
    (w.live / "in/evidence/index.json").write_text("[]")
    w.submit(g)
    assert w.v.last("packet.input_changed")["data"]["paths"] == ["in/evidence/index.json"]
    w.run_all()
    w.seal()
    assert w.v.last("exp.sealed")["data"]["mechanically_invalid"] == {run: ["INV-2"]}
    w.evaluate_all()
    w.adjudicate()
    w.unblind()
    w.ok("exp", "report", w.exp)
    s = json.loads((w.vault_dir / "derived/EXP-0001/summary.json").read_bytes())
    assert s["union"]["all"][0]["n_a"] == 2 and s["has_baseline"] is False
    text = (w.vault_dir / "derived/EXP-0001/report.md").read_text("utf-8")
    assert "기준선 없음 — 해석 불가" in text and "이 실험에는 기준선이 없다" in text
    # 다른 절도 같은 실행 집합을 쓴다(리뷰 C-H2): 기준군의 가설은 4개가 아니라 2개
    assert "| mechanistic_validity | armG | 조건부 성립 4 |" in text and "유효 실행 수가 다르다" in text
    rows = [r.split(",") for r in (w.vault_dir / "derived/EXP-0001/cards.csv").read_text("utf-8").splitlines()[2:]]
    assert sorted(r[7] for r in rows if r[1] == run) == ["0", "0"] and all(r[7] == "1" for r in rows if r[1] != run)


# ------------------------------------------------------------------ AT-07: 변조
def lines(w):
    return w.v.ledger.read_bytes().split(b"\n")[:-1]


def rewrite(w, ls):
    w.v.ledger.write_bytes(b"".join(x + b"\n" for x in ls))


def test_e25_edited_record(w):
    w.ready()
    w.step()
    p = next((w.vault_dir / "runs").rglob("submission.json"))
    p.write_bytes(p.read_bytes() + b" ")
    assert w.run("verify") == cli.VERIFY_FAILED and any("해시 다름" in x for x in w.out)


def test_e26_middle_of_ledger(w):
    w.case()
    w.case()
    good = lines(w)
    for ls in (good[:1] + good[2:], [good[0], good[1].replace(b"evaluation", b"development"), good[2]], [good[0], good[2], good[1]],
               [good[0], good[1].replace(b'","', b'", "', 1), good[2]]):
        rewrite(w, ls)
        assert w.run("verify") == cli.VERIFY_FAILED
        assert w.run("case", "add", "--name", "x", "--usage", "evaluation", "--stage", "V0") == cli.USAGE and "손상" in w.err[0]
        assert lines(w) == ls  # 쓰지 않았다
    rewrite(w, good)
    assert w.run("verify") == 0


def test_e27_tail_deletion_needs_anchor(w):
    """한계와 방어를 함께 확인한다."""
    w.ready()
    w.rejected("exp", "seal", w.exp)  # 파일이 딸리지 않은 불리한 사건
    h = w.ok("anchor")[1]
    rewrite(w, lines(w)[:-1])
    assert w.run("verify") == 0  # 고정점이 없으면 알 수 없다
    assert any("확인되지 않았다" in x for x in w.out)
    assert w.run("verify", "--anchor", h) == cli.VERIFY_FAILED


def test_rewritten_chain_needs_anchor(w):
    """원장을 통째로 다시 계산해 바꾼 경우도 고정점으로만 드러난다."""
    w.case()
    h = w.ok("anchor")[1]
    evs, prev = [], "0" * 64
    for ln in lines(w):
        e = json.loads(ln)
        e.pop("hash")
        e.update(prev=prev, ts="2020-01-01T00:00:00.000+00:00")
        e["hash"] = prev = sha256(canon(e))
        evs.append(canon(e))
    rewrite(w, evs)
    assert w.run("verify") == 0 and w.run("verify", "--anchor", h) == cli.VERIFY_FAILED


def test_anchor_must_exist_in_ledger(w):
    w.rejected("anchor", "--declared", "0" * 64, "--medium", "종이", code="anchor")


def test_e32_unknown_file_is_reported(w):
    (w.vault_dir / "stray.txt").write_text("x")
    assert w.run("verify") == 0 and any("stray.txt" in x and "알림" in x for x in w.out)


# ------------------------------------------------------------------ AT-07: 강제 종료
def case_args():
    return "case", "add", "--name", "가", "--usage", "evaluation", "--stage", "V0", "--test-data"


def test_e28_torn_last_line(w):
    n = len(w.v.events)
    kill_at(w, "mid_append", *case_args())
    raw = w.v.ledger.read_bytes()
    assert not raw.endswith(b"\n")
    assert w.run("verify") == cli.VERIFY_FAILED
    w.ok(*case_args(), flags=["--break-stale-lock"])
    kinds = [e["kind"] for e in w.v.events[n:]]
    assert kinds == ["ledger.tail_discarded", "recovery.quarantined", "case.added"]
    q = w.v.events[n]["data"]
    assert (w.vault_dir / q["quarantined"]).read_bytes() == raw[raw.rfind(b"\n") + 1:]
    assert w.run("verify") == 0


def test_e29_killed_before_event(w):
    kill_at(w, "after_stage", *case_args())
    assert not w.v.of("case.added") and not (w.vault_dir / "cases").exists()
    assert w.ok(*case_args(), flags=["--break-stale-lock"]) == ["CASE-0001"]
    assert w.v.of("recovery.quarantined") and w.run("verify") == 0


def test_e30_killed_after_event(w):
    kill_at(w, "after_append", *case_args())
    assert w.v.of("case.added") and not (w.vault_dir / "cases/CASE-0001.json").exists()
    w.ok("anchor", "--declared", w.ok("anchor")[1], "--medium", "종이", flags=["--break-stale-lock"])
    assert (w.vault_dir / "cases/CASE-0001.json").exists() and w.v.of("recovery.completed")
    assert w.run("verify") == 0


@pytest.mark.parametrize("point", ["after_stage", "mid_append", "after_append"])
@pytest.mark.parametrize("skip", [0, 1])
def test_killed_while_issuing_then_submitting(w, point, skip):
    """발급·제출의 여러 사건 사이 어디에서 죽어도 이어서 끝나고 verify가 통과한다."""
    w.ready()
    kill_at(w, point, "run", "issue", w.exp, skip=skip)
    w.run("run", "issue", w.exp, flags=["--break-stale-lock"])
    assert len(list(w.packets.iterdir())) == 1
    w.put(w.good())
    prof = w.profile()
    kill_at(w, point, "run", "submit", "--profile", prof, skip=skip)
    w.run("run", "submit", "--profile", prof, flags=["--break-stale-lock"])
    assert len(w.v.of("submission.accepted")) == 1
    w.run("run", "issue", w.exp)
    w.run_all() if not list(w.packets.iterdir()) else (w.submit(), w.run_all())
    assert len(w.v.of("packet.issued")) == len(w.v.of("packet.collected")) == len(w.v.of("submission.accepted")) == 10
    assert not list(w.packets.iterdir()) and w.run("verify") == 0


def test_e31_concurrent_writer_is_refused(w):
    with w.v.writing():
        t = time.time()
        assert w.run(*case_args()) == cli.USAGE and "진행 중" in w.err[0]
        assert w.run(*case_args(), flags=["--break-stale-lock"]) == cli.USAGE  # 살아 있는 잠금은 풀지 않는다
        assert time.time() - t < 3
    w.ok(*case_args())


def test_racing_writers_never_corrupt(w):
    codes = []
    ts = [threading.Thread(target=lambda: codes.append(cli.run(["--vault", str(w.vault_dir), *case_args()])[0])) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert set(codes) <= {cli.OK, cli.USAGE}
    assert len(w.v.of("case.added")) == codes.count(cli.OK) >= 1 and w.run("verify") == 0


# ------------------------------------------------------------------ AT-08
def test_copy_restore_and_regenerate(w):
    """주의: 같은 디스크 안의 복제만 시험한다. 다른 물리 매체로의 시험은 백업 매체가 정해진 뒤(D-07)."""
    w.complete()
    h = w.anchor()
    derived = w.vault_dir / "derived" / w.exp
    before = {p.name: sha_file(p) for p in derived.iterdir() if not p.name.startswith("adjudication")}  # 판정용 정리는 해제 전에만 만든다
    assert set(before) == {"report.md", "hypotheses.md", "cards.csv", "verdicts.csv", "pairs.csv", "summary.json"}
    copy = w.tmp / "restored"
    shutil.copytree(w.vault_dir, copy)
    shutil.rmtree(w.vault_dir)
    assert cli.run(["--vault", str(copy), "verify", "--anchor", h])[0] == 0
    shutil.rmtree(copy / "derived")
    assert cli.run(["--vault", str(copy), "exp", "report", w.exp])[0] == 0
    assert {p.name: sha_file(p) for p in (copy / "derived" / w.exp).iterdir()} == before
    for p in copy.rglob("*"):  # Workbench 없이 텍스트로 읽힌다
        if p.is_file() and p.name != "original.bin":
            p.read_text("utf-8")


def test_nf06_verify_speed(tmp_path, monkeypatch):
    """NF-06: 사례 10, 실행 100, 가설 500 규모. 사건과 파일의 수를 그 규모로 맞춘 가상 Vault."""
    (tmp_path / "p").mkdir()
    v = Vault.create(tmp_path / "v", tmp_path / "p", tmp_path / "k")
    monkeypatch.setattr(os, "fsync", lambda fd: None)
    blob = json.dumps({"hypotheses": ["가" * 900] * 5}, ensure_ascii=False).encode()
    with v.writing():
        for r in range(100):
            for s in range(4):
                for k, n in (("x.issued", 14), ("x.materialized", 0), ("x.accepted", 1), ("x.collected", 15)):
                    v.commit(k, f"R{r}", {"pad": "x" * 300}, {f"runs/R{r}/{s}/{k}/{i}.json": blob for i in range(n)})
    t = time.time()
    res = Vault(v.root).verify()
    took = time.time() - t
    print(f"\nNF-06 verify: 사건 {len(v.events)}개, 파일 {sum(len(e['files']) for e in v.events)}개, {took:.1f}초")
    assert all(r[1] != "fail" for r in res) and took < 60


# ------------------------------------------------------------------ AT-09
def test_e33_missing_meta(w):
    case = w.case()
    for k in ("origin", "collected_at", "collection_track", "collector_knew_firm", "classification", "use_restriction", "contains_personal_data", "test_data"):
        w.rejected(*w.source(case, "cap-1", **{k: ...}), code="missing", kind="source.rejected")


def test_e34_mixed_or_non_public(w):
    case, real = w.case(), w.case(test=False)
    w.rejected(*w.source(case, "cap-1", test_data=False), code="test_data_mismatch")
    for c in ("restricted", "sensitive"):
        sid = w.ok(*w.source(case, "cap-1", classification=c))[0]
        w.rejected("bundle", "freeze", "--case", case, "--sources", sid, code="classification")
    a = w.ok(*w.source(case, "cap-1"))[0]
    b = w.ok(*w.source(real, "cap-2", test_data=False))[0]
    w.rejected("bundle", "freeze", "--case", case, "--sources", f"{a},{b}", code="source_unknown")


def test_test_specs_cannot_serve_real_data(w):
    w.specs()
    case = w.case(test=False)
    sid = w.ok(*w.source(case, "cap-1", test_data=False))[0]
    bnd = w.ok("bundle", "freeze", "--case", case, "--sources", sid)[0]
    w.rejected("exp", "prereg", w.prereg_file(w.prereg_obj([(case, bnd)])), code="test_spec")


def test_e36_unapproved_or_unreviewed_spec(w):
    case = w.case()
    bnd = w.bundle(case)
    refs = w.specs(approve=False)
    f = w.prereg_file(w.prereg_obj([(case, bnd)]))
    w.rejected("exp", "prereg", f, code="spec_approval")
    for r in refs:
        w.decide("spec_approval", r)
    w.rejected("exp", "prereg", f, code="spec_review")
    for r in refs:
        w.decide("spec_review", r, "--reviewer", "human", "--same-session", "no")
    w.ok("exp", "prereg", f)


def bump(w, name, ver):
    p = w.project / f"fixtures/method/{name}.json"
    s = json.loads(p.read_bytes())
    s["version"] = ver
    return w.ok("spec", "register", dump(w.project / f"fixtures/method/{name}-{ver}.json", s))[0]


def test_e37_evaluation_case_after_unblinding(w):
    w.complete()
    ref = bump(w, "rubric-test", "0.2.0")
    w.approve_spec(ref)
    r = w.prereg_obj([(w.case_id, w.bnd)], rubric=ref)
    w.rejected("exp", "prereg", w.prereg_file(r), code="evaluation_case_exposed")
    w.ok("exp", "prereg", w.prereg_file(w.prereg_obj([(w.case_id, w.bnd)])))  # 그 전에 등록된 판본은 된다


def test_development_case_may_use_new_specs(w):
    w.case_id = w.case(usage="development")
    w.bnd = w.bundle(w.case_id)
    w.specs()
    w.prereg()
    w.run_all()
    w.seal()
    w.evaluate_all()
    w.adjudicate()
    w.unblind()
    ref = bump(w, "rubric-test", "0.2.0")
    w.approve_spec(ref)
    w.ok("exp", "prereg", w.prereg_file(w.prereg_obj([(w.case_id, w.bnd)], rubric=ref)))


def junction(link, target):
    if sys.platform != "win32":
        os.symlink(target, link)
    else:
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def test_e38_out_folder_is_restricted(w):
    w.ready()
    secret = w.tmp / "secret"
    secret.mkdir()
    (secret / "id_rsa").write_text("비밀")
    w.ok("run", "issue", w.exp)
    run, stage = w.ids()
    out = w.live / "out"
    (out / "tool.py").write_text("print(1)")
    (out / "notes.md").write_bytes(b"x" * (packet.OUT_MAX_BYTES + 1))
    junction(out / "link", secret)
    junction(w.live / "in" / "link", secret)
    w.put(w.good())
    w.rejected("run", "submit", "--profile", w.profile(), code="too_big")
    (out / "notes.md").unlink()
    w.ok("run", "submit", "--profile", w.profile())
    refused = {r["path"]: r["reason"] for r in w.v.last("packet.collected")["data"]["refused"]}
    assert refused == {"out/tool.py": "허용되지 않은 이름", "out/link": "reparse", "in/link": "reparse"}
    assert (secret / "id_rsa").read_text() == "비밀"  # 링크의 대상은 지워지지 않는다
    stored = [p.name for p in w.vault_dir.rglob("*")]
    assert "id_rsa" not in stored and "tool.py" not in stored
    assert not list(w.packets.iterdir())


def test_submission_that_is_a_link_is_refused(w):
    w.ready()
    w.ok("run", "issue", w.exp)
    d = w.tmp / "elsewhere"
    d.mkdir()
    junction(w.live / "out" / "submission.json", d)
    w.rejected("run", "submit", "--profile", w.profile(), code="reparse")


def test_e39_real_spec_needs_transfer_approval(w):
    """시험용 표시가 없는 명세가 든 패킷은 외부 전송 승인 없이 발급되지 않는다."""
    for n in ("brief-general", "brief-m1-s1"):
        p = w.project / f"fixtures/method/{n}.json"
        dump(p, {**json.loads(p.read_bytes()), "test_spec": False})
    w.ready()
    w.rejected("run", "issue", w.exp, code="transfer_approval_missing")
    w.decide("external_transfer", "다른 공급자")
    w.rejected("run", "issue", w.exp, code="transfer_approval_missing")
    w.decide("external_transfer", "가상 공급자", text="계정의 학습 사용 설정을 확인했고 전송을 승인한다")
    w.ok("run", "issue", w.exp)


def test_spec_must_be_inside_project_and_complete(w):
    p = w.project / "fixtures/method/OP-04.json"
    s = json.loads(p.read_bytes())
    outside = dump(w.tmp / "OP-04.json", s)
    assert w.run("spec", "register", outside) == cli.USAGE
    for k in ("failure_conditions", "degrees_of_freedom", "evidence_requirements"):  # 04 §5.3의 계약 항목
        bad = {**s, "body": {x: y for x, y in s["body"].items() if x != k}}
        w.rejected("spec", "register", dump(p, bad), code="missing")


def test_source_deletion_is_recorded(w):
    case = w.case()
    sid = w.ok(*w.source(case, "cap-1"))[0]
    shutil.rmtree(w.vault_dir / "evidence" / sid)
    assert w.run("verify") == cli.VERIFY_FAILED
    w.decide("source_deletion", sid, text="제공자의 삭제 요구")
    assert w.run("verify") == 0


def test_vault_md_lists_what_is_not_detected(w):
    text = (w.vault_dir / "VAULT.md").read_text("utf-8").split("## 탐지하지 못하는 것")[1]
    for word in ("패킷 밖 파일 접근", "지시문 외에 입력", "마지막 줄들의 삭제", "통째로", "뒷받침하지 않는", "스냅샷과 원본", "사람이 썼는지", "커넥터"):
        assert word in text, word


def test_no_network_no_secrets_no_models():
    """NF-02, NF-03, NF-10"""
    src = "\n".join(p.read_text("utf-8") for p in (REPO / "src/mwb").glob("*.py"))
    for word in ("import socket", "urllib", "http.client", "requests", "subprocess", "anthropic", "openai", "api_key", "token_env"):
        assert word not in src, word
    assert 'dependencies = ["jsonschema>=4.23"]' in (REPO / "pyproject.toml").read_text("utf-8")


def test_console_that_cannot_print_korean_does_not_break_writes(w):
    """FR-11: cp437 콘솔에서도 쓰기가 끝나고 종료 코드가 0이다."""
    env = {**os.environ, "PYTHONIOENCODING": "cp437:strict", "PYTHONPATH": str(REPO / "src")}
    r = subprocess.run([sys.executable, "-m", "mwb", "--vault", str(w.vault_dir), "status"], capture_output=True, env=env)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([sys.executable, "-m", "mwb", "--vault", str(w.vault_dir), "anchor"], capture_output=True, env=env)
    assert r.returncode == 0


def test_locked_packet_folder_is_finished_later(w, monkeypatch):
    """세션이 폴더를 잡고 있어 지우지 못해도 기록은 완결되고, 다음 명령이 정리한다."""
    w.ready()
    w.ok("run", "issue", w.exp)
    w.put(w.good())
    real = mwb.util.remove_tree

    def busy(p):
        if Path(p).parent == w.packets:
            raise PermissionError(13, "사용 중")
        real(p)
    monkeypatch.setattr(packet, "remove_tree", busy)
    assert w.run("run", "submit", "--profile", w.profile()) == cli.USAGE and "세션을 닫고" in w.err[0]
    monkeypatch.undo()
    assert w.v.of("packet.collected")
    w.ok("run", "issue", w.exp)
    assert len(list(w.packets.iterdir())) == 1
