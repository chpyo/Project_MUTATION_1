"""명령줄. 08 §5.1의 19개 명령. 화면 출력은 모든 쓰기가 끝난 뒤에 한다(FR-11)."""
import argparse
import os
import sys
from pathlib import Path

from . import __version__, evaluation, experiment, packet, registry, report
from .util import Rejection, UsageError, read_json
from .vault import Vault

OK, USAGE, REJECTED, VERIFY_FAILED = 0, 1, 2, 3


def build_parser():
    p = argparse.ArgumentParser(prog="mwb", description="MUTATION Research Workbench")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--vault", default=os.environ.get("MWB_VAULT"), help="Vault 폴더(또는 환경 변수 MWB_VAULT)")
    p.add_argument("--break-stale-lock", action="store_true", help="죽은 프로세스의 잠금을 해제한다")
    sub = p.add_subparsers(dest="cmd", required=True)

    def cmd(path, help_, fn, reject=None):
        parts = path.split()
        if len(parts) == 1:
            q = sub.add_parser(parts[0], help=help_)
        else:
            if parts[0] not in groups:
                g = sub.add_parser(parts[0])
                groups[parts[0]] = g.add_subparsers(dest="sub", required=True)
            q = groups[parts[0]].add_parser(parts[1], help=help_)
        q.set_defaults(fn=fn, reject=reject, name=path)
        return q
    groups = {}

    q = cmd("init", "Vault 생성", c_init)
    q.add_argument("--project", required=True)
    q.add_argument("--packet-root", required=True)
    q = cmd("verify", "무결성 검사", c_verify)
    q.add_argument("--anchor")
    cmd("status", "상태와 가능한 다음 행동", c_status)
    q = cmd("anchor", "고정점 출력·선언", c_anchor, "anchor.rejected")
    q.add_argument("--declared")
    q.add_argument("--medium", default="")
    q = cmd("case add", "사례 등록", c_case, "case.rejected")
    q.add_argument("--name", required=True)
    q.add_argument("--usage", required=True, choices=["development", "evaluation"])
    q.add_argument("--stage", required=True, choices=["V0", "V1", "V2"])
    q.add_argument("--test-data", action="store_true")
    q = cmd("source add", "원천 자료 등록", c_source, "source.rejected")
    for a in ("--meta", "--original", "--snapshot"):
        q.add_argument(a, required=True)
    q = cmd("bundle freeze", "자료 묶음 동결", c_bundle, "bundle.rejected")
    q.add_argument("--case", required=True)
    q.add_argument("--sources", required=True, help="쉼표로 구분한 SRC ID")
    q = cmd("spec register", "명세 판본 등록", c_spec, "spec.rejected")
    q.add_argument("file")
    q = cmd("decide", "결정 기록", c_decide, "decision.rejected")
    q.add_argument("--kind", required=True, choices=registry.DECISION_KINDS)
    for a in ("--target", "--text", "--rationale", "--by"):
        q.add_argument(a, required=True)
    q.add_argument("--rule")
    q.add_argument("--reviewer", choices=["human", "ai_session"])
    q.add_argument("--same-session", choices=["yes", "no"])
    q = cmd("exp prereg", "사전등록", c_prereg, "exp.prereg.rejected")
    q.add_argument("file")
    q.add_argument("--revise")
    q = cmd("exp seal", "봉인", c_seal, "exp.seal.rejected")
    q.add_argument("exp")
    q.add_argument("--control-cards")
    q = cmd("exp unblind", "맹검 해제", c_unblind, "exp.unblind.rejected")
    q.add_argument("exp")
    q = cmd("exp report", "비교 보고 생성", c_report, "exp.report.rejected")
    q.add_argument("exp")
    q = cmd("exp close", "중단 또는 무효", c_close, "exp.close.rejected")
    q.add_argument("exp")
    q.add_argument("--outcome", required=True, choices=["aborted", "invalid"])
    q.add_argument("--rationale", required=True)
    q.add_argument("--by", required=True)
    q.add_argument("--rule")
    q = cmd("run issue", "다음 단계의 패킷 발급", c_issue, "packet.rejected")
    q.add_argument("exp")
    q.add_argument("--run")
    q.add_argument("--stage")
    q = cmd("run submit", "열린 패킷의 제출 접수", c_submit, "submission.rejected")
    q.add_argument("--profile", required=True, help="실행 프로파일 보고 JSON")
    q.add_argument("--session-log", action="append", default=[])
    q = cmd("run close", "열린 패킷의 실패·중단 기록", c_runclose, "attempt.rejected")
    q.add_argument("--reason", required=True, choices=packet.FAIL_KINDS)
    q.add_argument("--note", required=True)
    q.add_argument("--session-log", action="append", default=[])
    q = cmd("eval issue", "평가 패킷 발급", c_evissue, "evalpacket.rejected")
    q.add_argument("exp")
    q.add_argument("--role", required=True, choices=evaluation.ROLES)
    q.add_argument("--slot")
    q = cmd("eval submit", "평가 기록 접수", c_evsubmit, "evalrecord.rejected")
    q.add_argument("exp")
    q.add_argument("--role", required=True, choices=[*evaluation.ROLES, "adjudication"])
    q.add_argument("--slot")
    q.add_argument("--file")
    q.add_argument("--profile", help="평가 세션의 프로파일 보고 JSON(운영자 검토와 판정에는 필요 없다)")
    return p


# 각 함수는 화면에 보일 줄의 목록을 돌려준다.
def c_init(a):
    rules = Path(a.project) / "method" / "rules" / "identifiers.json"
    hits = registry.path_hits(read_json(rules)["body"]["groups"], Path(a.packet_root).resolve()) if rules.is_file() else []
    if hits:
        raise UsageError("패킷 루트의 경로에 실험을 드러내는 말이 있다. 세션이 이 경로를 본다: " + ", ".join(hits))
    v = Vault.create(a.vault, a.project, a.packet_root)
    return [f"Vault를 만들었다: {v.root}", "구조와 탐지하지 못하는 것의 목록은 VAULT.md에 있다."]


def c_verify(v, a):
    res = v.verify(a.anchor)
    mark = {"ok": "통과", "fail": "실패", "warn": "알림"}
    a.exit = VERIFY_FAILED if any(r[1] == "fail" for r in res) else OK
    return [f"[{mark[s]}] {n}" + (f" — {m}" if m else "") for n, s, m in res]


def c_anchor(v, a):
    if a.declared:
        registry.anchor_declare(v, a.declared, a.medium)
        return ["고정점 선언을 기록했다. 실제로 남겼는지는 Workbench가 확인하지 못한다."]
    e = v.events[-1]
    return [f"순번 {e['seq']}", e["hash"], "이 해시를 이 PC 밖에 남긴 뒤 `mwb anchor --declared <해시> --medium <어디에>`로 선언한다."]


def c_case(v, a):
    return [registry.case_add(v, a.name, a.usage, a.stage, a.test_data)]


def c_source(v, a):
    return [registry.source_add(v, a.meta, a.original, a.snapshot)]


def c_bundle(v, a):
    return [registry.bundle_freeze(v, a.case, [s.strip() for s in a.sources.split(",") if s.strip()])]


def c_spec(v, a):
    return [registry.spec_register(v, a.file), "사전등록에 쓰려면 승인(spec_approval)과 검토(spec_review) 기록이 필요하다."]


def c_decide(v, a):
    return [registry.decide(v, a.kind, a.target, a.text, a.rationale, a.by, a.rule, a.reviewer, a.same_session)]


def c_prereg(v, a):
    ref = experiment.prereg(v, a.file, a.revise)
    exp = experiment.Exp(v, ref.split("/")[0])
    if exp.rec["draft"]["author"]["kind"] == "ai_session":
        return [ref, "AI 세션이 쓴 초안이다. 남은 일: " + ", ".join(experiment.key_items(exp.rec)) + f" 을 하나씩 읽고 `mwb decide --kind prereg_item_approval "
                f"--target {ref}#항목 …`으로 승인한 뒤 `mwb decide --kind prereg_approval --target {ref} …`, 그다음 `mwb anchor`."]
    return [ref, f"남은 일: `mwb decide --kind prereg_approval --target {ref} …`, 그다음 `mwb anchor`로 고정점을 남기고 선언한다."]


def c_seal(v, a):
    n = experiment.seal(v, a.exp, a.control_cards)
    return [f"봉인했다. 평가 카드 {n}장.", "다음 단계 전에 `mwb anchor`로 고정점을 남기고 선언한다."]


def c_unblind(v, a):
    experiment.unblind(v, a.exp)
    return ["맹검을 해제했다. 이제 평가 기록을 받지 않는다."]


def c_report(v, a):
    return [f"보고서: {report.generate(v, a.exp) / 'report.md'}"]


def c_close(v, a):
    experiment.close(v, a.exp, a.outcome, a.rationale, a.by, a.rule)
    return [f"{a.exp}를 종료했다."]


def c_issue(v, a):
    folder, run, stage, n, prof, guide = packet.run_issue(v, a.exp, a.run, a.stage)
    return [f"패킷: {folder}", f"{run} / {stage} / 시도 {n}", f"시작 전에 확인: {prof['agent']} 판본이 {prof['agent_version']}인가, 모델이 {prof['model']}인가",
            f"이 폴더에서 새 세션을 연다. 운영자용 안내: {guide}"]


def c_submit(v, a):
    run, stage, d = packet.run_submit(v, a.profile, a.session_log)
    more = [f"주의: 보고한 프로파일이 사전등록과 다르다({', '.join(d['profile_mismatch'])}). 보고서에 표시되고, 무효 규칙 model_mismatch(모델)나 "
            "profile_mismatch(전체)를 등록했으면 이 실행은 집계에서 빠진다."] if d["profile_mismatch"] else []
    return [f"수락: {run} / {stage}. 경고 {len(d['warnings'])}건. 패킷은 Vault로 옮겼다.", *more]


def c_runclose(v, a):
    return [f"기록했다: {packet.run_close(v, a.reason, a.note, a.session_log)}. 패킷은 Vault로 옮겼다."]


def c_evissue(v, a):
    return [f"평가 패킷: {evaluation.eval_issue(v, a.exp, a.role, a.slot)}"]


def c_evsubmit(v, a):
    evaluation.eval_submit(v, a.exp, a.role, a.slot, a.file, a.profile)
    if a.role == "adjudication":
        return ["평가 기록을 수락했다.", "다음 단계 전에 `mwb anchor`로 고정점을 남기고 선언한다."]
    folder = evaluation.adjudication_sheet(v, a.exp)
    more = [f"필요한 평가 기록이 모두 모였다. 불일치 정리: {folder / 'adjudication.md'}",
            f"판정 양식을 채운 뒤 낸다: mwb eval submit {a.exp} --role adjudication --file {folder / 'adjudication.json'}"] if folder else []
    return ["평가 기록을 수락했다.", *more]


def c_status(v, a):
    out = [f"Vault {v.root} — 사건 {len(v.events)}개"]
    live = packet.live_packet(v)
    if live:
        out.append(f"열린 패킷: {live['subject']} ({v.packet_root / live['data']['token']}) → 제출 또는 close")
    for eid in dict.fromkeys(e["subject"] for e in v.of("exp.preregistered")):
        exp = experiment.Exp(v, eid)
        out.append(f"{exp.ref}: {exp.state}" + (" [시험용]" if exp.ev["data"]["test_data"] else ""))
        out.append("  다음: " + next_action(v, exp))
    if len(out) == 1:
        out.append("다음: 사례와 자료를 등록하고 명세를 올린 뒤 사전등록한다.")
    return out


def next_action(v, exp):
    anchored = lambda seq: any(e["data"]["head_seq"] >= seq for e in v.of("anchor.declared"))
    if exp.state in ("PREREGISTERED", "RUNNING"):
        if not registry.decided(v, "prereg_approval", exp.ref):
            left = [k for k in experiment.key_items(exp.rec) if not registry.decided(v, "prereg_item_approval", f"{exp.ref}#{k}")]
            if exp.rec.get("draft", {}).get("author", {}).get("kind") == "ai_session" and left:
                return f"decide --kind prereg_item_approval --target {exp.ref}#{left[0]} (AI가 쓴 초안: 남은 항목 {len(left)}개)"
            return f"decide --kind prereg_approval --target {exp.ref}"
        if not anchored(exp.ev["seq"]):
            return "anchor (사전등록 뒤의 고정점)"
        run = exp.next_run()
        if run:
            left = sum(1 for r in exp.runs if exp.run_status(r)[0] == "open")
            return f"run issue {exp.id} — {run} 단계 {'/'.join(exp.run_status(run)[1]) or '(진행 중)'}, 남은 실행 {left}개"
        return f"exp seal {exp.id}"
    if exp.state == "SEALED":
        if not anchored(exp.event("exp.sealed")["seq"]):
            return "anchor (봉인 뒤의 고정점)"
        left = experiment.missing_records(exp)
        return "eval issue/submit — " + ", ".join(left) if left else f"eval submit {exp.id} --role adjudication --file …"
    if exp.state == "ADJUDICATED":
        if not anchored(exp.adjudication["seq"]):
            return "anchor (판정 뒤의 고정점)"
        if not registry.decided(v, "unblind_approval", exp.id):
            return f"decide --kind unblind_approval --target {exp.id}"
        return f"exp unblind {exp.id}"
    return f"exp report {exp.id}" if exp.state == "UNBLINDED" else "종료됨"


READ_ONLY = ("verify", "status")


def run(argv):
    """(종료 코드, 표준 출력 줄, 오류 줄)"""
    a = build_parser().parse_args(argv)
    a.exit = OK
    if not a.vault:
        return USAGE, [], ["Vault를 지정한다: --vault 또는 환경 변수 MWB_VAULT"]
    try:
        if a.name == "init":
            return OK, c_init(a), []
        v = Vault(a.vault)
        if a.name in READ_ONLY or (a.name == "anchor" and not a.declared):
            out = a.fn(v, a)
            return a.exit, out, []
        with v.writing(a.break_stale_lock):
            try:
                return OK, a.fn(v, a), []
            except Rejection as r:
                if not r.logged:
                    v.commit(a.reject, r.subject or getattr(a, "exp", None) or "-",
                             {"code": r.code, "message": r.message, "errors": r.details, "command": a.name})
                return REJECTED, [], [f"거부({r.code}): {r.message}",
                                      *(f"  - {d['pointer']}: {d['message']}" for d in r.details[:30]),
                                      *([f"  … 외 {len(r.details) - 30}건"] if len(r.details) > 30 else [])]
    except UsageError as e:
        return USAGE, [], [f"오류: {e}"]
    except Rejection as r:
        return REJECTED, [], [f"거부({r.code}): {r.message}"]
    except OSError as e:
        return USAGE, [], [f"오류: 파일을 쓰거나 읽을 수 없다: {Path(str(e.filename or '')).name} ({e.strerror or type(e).__name__})"]


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(errors="replace")
    code, out, errs = run(sys.argv[1:] if argv is None else argv)
    for line in out:
        print(line)
    for line in errs:
        print(line, file=sys.stderr)
    return code
