"""연습 앱의 내용: 지금 어느 단계인지 Vault에서 읽고, 단계마다 무엇을 실행할지 정한다.

파일을 고치면 서버가 다시 읽는다(server.py). 명령은 여기 적힌 것만 실행한다. 화면에서 명령을 받지 않는다.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRACTICE = ROOT / "fixtures" / "practice"
for p in (ROOT / "src", PRACTICE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import stand_in  # noqa: E402
from mwb.evaluation import ROLES  # noqa: E402,F401
from mwb.experiment import Exp, missing_records  # noqa: E402
from mwb.packet import is_eval, live_packet  # noqa: E402
from mwb.registry import decided  # noqa: E402
from mwb.vault import Vault  # noqa: E402

E = "EXP-0001"
NAMES = ("cap-1", "cap-2", "cap-3", "need-1", "need-2", "need-3")
CHAPTERS = ["준비", "자료와 명세", "사전등록", "실행", "봉인과 평가", "판정", "해제와 보고", "점검"]
EVALS = (("assessor", "A1", "평가자 A1"), ("assessor", "A2", "평가자 A2"), ("adversarial", "R1", "적대적 검토자"),
         ("cluster", "J1", "군집 판정자 J1"), ("cluster", "J2", "군집 판정자 J2"), ("operator_review", None, "운영자 근거 검토"))
BY = ("--rationale", "연습", "--by", "연습")


# 사전등록 화면: AI가 제안한 조건과 이유. choices가 있으면 사용자가 바꿀 수 있다. 값은 사전등록 파일의 자리
PROPOSAL = [
    {"ask": "두 방법을 각각 몇 번 돌릴까요?", "at": ["replicates"], "choices": [[1, "한 번 (제안)"], [2, "두 번"]],
     "why": "연습이라 짧게 끝내려고 한 번을 제안합니다. 실제 실험이라면 두 번 이상이어야 합니다. 같은 방법을 다시 했을 때 결과가 얼마나 달라지는지 모르면 두 방법의 차이를 해석할 수 없습니다. 두 번을 고르면 과업이 5개에서 10개로 늘어납니다."},
    {"ask": "평가자 둘의 의견이 갈리면 적격으로 셀까요?", "at": ["eligibility", "assessor_agreement"], "choices": [["all", "둘 다 인정해야 적격 (제안)"], ["any", "한 명만 인정해도 적격"]],
     "why": "엄격한 쪽을 제안합니다. 어느 쪽을 고르든 보고서에는 두 결과가 모두 실립니다."},
    {"ask": "적대적 검토자가 반증했다고 표시한 가설은 어떻게 할까요?", "at": ["eligibility", "adversarial_use"],
     "choices": [["exclude_if_refuted_flag", "적격에서 뺀다 (제안)"], ["none", "빼지 않고 참고만 한다"]], "why": "반례가 나온 가설을 성과로 세지 않으려는 것입니다."},
    {"ask": "어떤 가설을 적격으로 볼까요?", "value": "작동 원리와 근거 강도가 모두 ‘지지’나 ‘조건부 성립’이고, 신규성이 ‘신규 후보’인 것",
     "why": "그럴듯하지만 근거가 없거나 회사가 이미 아는 것을 세지 않으려는 것입니다."},
    {"ask": "누가 평가하나요?", "value": "평가자 2, 적대적 검토자 1, 같은 가설을 묶는 판정자 2, 그리고 운영자(나)", "why": "한 사람의 판단이 결과를 정하지 않게 나눴습니다."},
    {"ask": "거부되면 몇 번까지 다시 낼 수 있나요?", "value": "다시 내기 1번, 같은 과업을 새로 받기 2번까지", "why": "한쪽 방법에만 기회를 더 주는 일이 없도록 미리 정합니다."},
    {"ask": "어떤 실행을 무효로 하나요?", "value": "준 자료가 바뀌었을 때, 프로그램이 바뀌었을 때, 정보가 샌 정황이 있을 때. 유효한 실행이 하나도 없으면 실험 전체가 무효입니다", "why": "결과를 본 뒤에 마음에 안 드는 실행을 빼지 못하게 합니다."}]


class Stop(Exception):
    """명령이 거부되었거나 실패했다. 내용은 작업 기록에 있다."""


def spec_files():
    return [ROOT / "method/rules/quote-match-0.3.0.json", ROOT / "method/rules/identifiers.json", *sorted((ROOT / "fixtures/method").glob("*.json"))]


class Practice:
    """연습 폴더 하나. home/<시각>/{vault,packets}"""

    def __init__(self, folder):
        self.dir = Path(folder)
        self.vault, self.packets = self.dir / "vault", self.dir / "packets"

    # ------------------------------------------------ 명령
    def mwb(self, job, *args, stop=True):
        args = [str(a) for a in args]
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"}
        r = subprocess.run([sys.executable, "-X", "utf8", "-m", "mwb", "--vault", str(self.vault), *args], cwd=ROOT, env=env, capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
        shown = " ".join(f'"{a}"' if " " in a else a for a in ["mwb", *(a.replace(str(ROOT) + os.sep, "") for a in args)])
        job.add(shown, out, r.returncode)
        if r.returncode and stop:
            raise Stop
        return out.splitlines()

    def v(self):
        return Vault(self.vault)

    def live(self):
        ev = live_packet(self.v())
        return (ev, self.packets / ev["data"]["token"]) if ev else (None, None)

    def note(self, **kw):
        """앱이 기억할 것(누가 썼는가). 실험 기록이 아니다."""
        p = self.dir / "app.json"
        d = json.loads(p.read_bytes()) if p.exists() else {}
        if kw:
            p.write_text(json.dumps({**d, **kw}, ensure_ascii=False), "utf-8")
        return {**d, **kw}

    def profile(self, human=False):
        p = json.loads((PRACTICE / "profile.json").read_bytes())
        if human:
            p["agent"]["value"], p["sessions"]["value"] = "사람", 1
        f = self.dir / "profile.json"
        f.write_text(json.dumps(p, ensure_ascii=False, indent=1), "utf-8")
        return f

    # ------------------------------------------------ 단계마다 하는 일
    def do_init(self, job, _):
        self.mwb(job, "init", "--project", ROOT, "--packet-root", self.packets)

    def do_sources(self, job, _):
        v = self.v()
        if not v.of("case.added"):
            self.mwb(job, "case", "add", "--name", "가상 기업 한빛산업인쇄", "--usage", "development", "--stage", "V0", "--test-data")
        done = len(v.of("source.added"))
        for n in NAMES[done:]:
            src = ROOT / f"fixtures/sources/{n}.txt"
            self.mwb(job, "source", "add", "--meta", PRACTICE / f"{n}.meta.json", "--original", src, "--snapshot", src)
        self.mwb(job, "bundle", "freeze", "--case", "CASE-0001", "--sources", ",".join(f"SRC-{i:04d}" for i in range(1, 7)))

    def do_specs(self, job, _):
        v, files = self.v(), spec_files()
        job.total = len(files)
        for i, f in enumerate(files):
            s = json.loads(f.read_bytes())
            ref = f"{s['id']}@{s['version']}"
            if not v.last("spec.registered", subject=ref):
                self.mwb(job, "spec", "register", f)
            if not decided(v, "spec_review", ref):
                self.mwb(job, "decide", "--kind", "spec_review", "--target", ref, "--reviewer", "ai_session", "--same-session", "yes", "--text", "연습", *BY)
            if not decided(v, "spec_approval", ref):
                self.mwb(job, "decide", "--kind", "spec_approval", "--target", ref, "--text", "승인", *BY)
            job.done = i + 1

    def do_prereg(self, job, a):
        obj = json.loads((PRACTICE / "prereg.json").read_bytes())
        for p, got in zip(PROPOSAL, a.get("chosen") or []):
            if got is not None and got in [c[0] for c in p.get("choices", [])]:
                box = obj
                for k in p["at"][:-1]:
                    box = box[k]
                box[p["at"][-1]] = got
        f = self.dir / "prereg.json"
        f.write_text(json.dumps(obj, ensure_ascii=False, indent=1), "utf-8")
        self.mwb(job, "exp", "prereg", f)

    def do_approve(self, job, _):
        self.mwb(job, "decide", "--kind", "prereg_approval", "--target", f"{E}/v1", "--text", "승인", *BY)

    def do_anchor(self, job, a):
        h = self.mwb(job, "anchor")[1]
        self.mwb(job, "anchor", "--declared", h, "--medium", str(a.get("medium") or "").strip() or "연습이라 남기지 않음")

    def do_issue(self, job, _):
        self.mwb(job, "run", "issue", E)

    def do_standin(self, job, _):
        ev, folder = self.live()
        stand_in_write(folder)
        self.note(writer="대역", token=ev["data"]["token"])
        job.add("연습용 대역", f"out/{'record' if is_eval(ev) else 'submission'}.json을 썼습니다.", 0)

    def do_write(self, job, a):
        ev, folder = self.live()
        (folder / "out/submission.json").write_text(json.dumps(a["obj"], ensure_ascii=False, indent=1), "utf-8")
        self.note(writer="사람", token=ev["data"]["token"])
        job.add("직접 쓴 글", "out/submission.json에 저장했습니다.", 0)
        self.do_submit(job, a)

    def do_submit(self, job, _):
        ev, _f = self.live()
        if is_eval(ev):
            role, slot = ev["data"]["role"], ev["data"]["slot"]
            extra = [] if role == "operator_review" else ["--slot", slot, "--profile", self.profile()]
            self.mwb(job, "eval", "submit", E, "--role", role, *extra)
        else:
            n = self.note()
            self.mwb(job, "run", "submit", "--profile", self.profile(n.get("writer") == "사람" and n.get("token") == ev["data"]["token"]))

    def do_rest_runs(self, job, _):
        job.total = self.progress()["runs_total"] - self.progress()["runs_done"]
        while True:
            ev, _f = self.live()
            if not ev:
                if not Exp(self.v(), E).next_run():
                    break
                self.do_issue(job, {})
            self.do_standin(job, {})
            self.do_submit(job, {})
            job.done += 1

    def do_seal(self, job, _):
        self.mwb(job, "exp", "seal", E)

    def do_eval_issue(self, job, _):
        role, slot, _n = self.next_eval()
        self.mwb(job, "eval", "issue", E, "--role", role, *(["--slot", slot] if slot else []))

    def do_rest_evals(self, job, _):
        job.total = len(EVALS) - self.progress()["evals_done"]
        while self.next_eval():
            if not self.live()[0]:
                self.do_eval_issue(job, {})
            self.do_standin(job, {})
            self.do_submit(job, {})
            job.done += 1

    def do_adjudicate(self, job, a):
        f = self.vault / "derived" / E / "adjudication.json"
        obj = json.loads(f.read_bytes())
        given = {i["anon_id"]: i for i in a["items"]}
        for it in obj["items"]:
            g = given.get(it["anon_id"], {})
            it.update(operator_eligible=g.get("operator_eligible"), basis=g.get("basis", ""), disagreements=g.get("disagreements", []))
        f.write_text(json.dumps(obj, ensure_ascii=False, indent=1), "utf-8")
        self.mwb(job, "eval", "submit", E, "--role", "adjudication", "--file", f)

    def do_unblind(self, job, _):
        v = self.v()
        if not decided(v, "unblind_approval", E):
            self.mwb(job, "decide", "--kind", "unblind_approval", "--target", E, "--text", "승인", *BY)
        self.mwb(job, "exp", "unblind", E)

    def do_report(self, job, _):
        self.mwb(job, "exp", "report", E)

    def do_verify(self, job, _):
        h = self.mwb(job, "anchor")[1]
        self.mwb(job, "verify", "--anchor", h)
        self.note(verified=True)

    def do_close(self, job, a):
        self.mwb(job, "run", "close", "--reason", "operator_abandoned", "--note", str(a.get("note") or "").strip() or "연습 중에 버림")

    # ------------------------------------------------ 지금 어디인가
    def progress(self):
        exp = Exp(self.v(), E)
        total = sum(len(exp.stages(r["arm"])) for r in exp.plan)
        done = sum(1 for e in self.v().of("submission.accepted") if e["subject"] in exp.runs)
        return {"runs_total": total, "runs_done": done, "evals_total": len(EVALS), "evals_done": len([e for e in exp.evals() if e["data"]["role"] != "adjudication"])}

    def next_eval(self):
        have = {(e["data"]["role"], e["data"]["slot"]) for e in Exp(self.v(), E).evals()}
        return next((x for x in EVALS if (x[0], x[1] or "operator") not in have), None)

    def step(self):
        """(단계 이름, 장 번호)"""
        if not (self.vault / "ledger/events.jsonl").exists():
            return "init", 0
        v = self.v()
        if not v.of("bundle.frozen"):
            return "sources", 1
        approved = {e["data"]["target"] for e in v.of("decision.recorded") if e["data"]["kind"] == "spec_approval"}
        if len(approved) < len(spec_files()):
            return "specs", 1
        if not v.of("exp.preregistered"):
            return "prereg", 2
        exp = Exp(v, E)
        anchored = lambda seq: any(e["data"]["head_seq"] >= seq for e in v.of("anchor.declared"))
        live = live_packet(v)
        if exp.state in ("PREREGISTERED", "RUNNING"):
            if not decided(v, "prereg_approval", exp.ref):
                return "approve", 2
            if not anchored(exp.ev["seq"]):
                return "anchor", 2
            if live:
                return "work", 3
            return ("issue", 3) if exp.next_run() else ("seal", 4)
        if exp.state == "SEALED":
            if not anchored(exp.event("exp.sealed")["seq"]):
                return "anchor", 4
            if live:
                return "eval_work", 4
            return ("eval_issue", 4) if self.next_eval() else ("adjudicate", 5)
        if exp.state == "ADJUDICATED":
            return ("unblind", 6) if anchored(exp.adjudication["seq"]) else ("anchor", 5)
        if exp.state == "UNBLINDED":
            if not v.of("report.generated", ):
                return "report", 6
            return ("finished", 7) if self.note().get("verified") else ("verify", 7)
        return "closed", 7

    def describe(self):
        """화면에 보일 것 전부."""
        key, chapter = self.step()
        d = {"key": key, "chapter": chapter, "folder": str(self.dir), "events": 0}
        if key == "init":
            return d
        v = self.v()
        d["events"], d["head"] = len(v.events), v.events[-1]["hash"]
        if chapter >= 3:
            d["progress"] = self.progress()
        if key == "prereg":
            d["files"] = {"prereg.json": (PRACTICE / "prereg.json").read_text("utf-8")}
            d["proposal"] = PROPOSAL
        if key in ("work", "eval_work"):
            ev, folder = self.live()
            d["files"] = {p.relative_to(folder).as_posix(): p.read_text("utf-8", "replace") for p in sorted(folder.rglob("*"), key=order) if p.is_file()}
            d["packet"] = str(folder)
            d["written"] = next((n for n in ("submission.json", "record.json") if (folder / "out" / n).exists()), None)
            if key == "work":
                d["run"], d["stage"] = ev["subject"], ev["data"]["stage"]
                d["rejected"] = sum(1 for e in v.of("submission.rejected", subject=ev["subject"]) if e["data"].get("token") == ev["data"]["token"])
                d["form"] = self.form(ev, folder)
            else:
                d["who"] = next(n for r, s, n in EVALS if (r, s or "operator") == (ev["data"]["role"], ev["data"]["slot"]))
        if key == "eval_issue":
            d["who"] = self.next_eval()[2]
        if key == "adjudicate":
            d["cards"] = self.sheet()
        if chapter == 7:
            d["report"] = (self.vault / "derived" / E / "report.md").read_text("utf-8")
        return d

    def form(self, ev, folder):
        """직접 쓸 때 쓰는 양식. 앞 단계의 가설을 고치는 단계는 양식을 만들지 않는다."""
        exp = Exp(self.v(), E)
        st = next(s for s in exp.stages(exp.runs[ev["subject"]]["arm"]) if s["stage_id"] == ev["data"]["stage"])
        idx = json.loads((folder / "in/evidence/index.json").read_bytes())
        f = {"output": st["output"], "run": ev["subject"], "stage": st["stage_id"], "sources": [
            {"id": i["source_id"], "title": i["title"], "text": (folder / f"in/evidence/{i['source_id']}.txt").read_text("utf-8")} for i in idx]}
        if "`derived_from`은 쓰지 않는다" in (folder / "CONTRACT.md").read_text("utf-8"):
            b = exp.spec(exp.rec["form"])["body"]
            f.update(fields=b["fields"], impact=b["impact_items"], title_max=b["title_max_chars"])
        elif st["output"] == "submission":
            return None
        return f

    def sheet(self):
        """판정용 정리(adjudication.md)를 카드마다 나눈다."""
        exp = Exp(self.v(), E)
        text = (self.vault / "derived" / E / "adjudication.md").read_text("utf-8")
        notes = {s.split(" ", 1)[0]: [x[2:].replace("**", "") for x in s.splitlines() if x.startswith("- ")] for s in text.split("\n## ")[1:]}
        words = {d["id"]: d["label"] for d in exp.spec(exp.rec["rubric"])["body"]["dimensions"]} | {
            "novelty": "신규성", "hidden_premise": "숨은 전제", "counterexample": "반례", "substitute": "대체재", "economic_breakpoint": "경제성이 무너지는 조건",
            "harm": "해악", "user_benefit": "사용자 편익", "human_capability": "사람의 역량", "employment": "일자리", "social_externality": "사회적 외부효과"}
        plain = lambda s: re.sub(r"[a-z]+(?:_[a-z]+)*", lambda m: words.get(m.group(), m.group()), s)
        b = exp.spec(exp.rec["form"])["body"]
        label = {f["id"]: f["label"] for f in (*b["fields"], *b["impact_items"])}
        return [{"anon_id": c["anon_id"], "title": c["title"], "notes": [plain(x) for x in notes.get(c["anon_id"], [])], "claims": c["claims"],
                 "body": [[label[k], x] for k, x in (*c["body"].items(), *c["human_social_impact"].items())]} for c in exp.cards()]


def order(p):
    """패킷 파일을 읽을 순서로."""
    first = ("BRIEF.md", "CONTRACT.md", "cards.json", "rubric.json", "template.json")
    return (first.index(p.name) if p.name in first else 9, p.as_posix())


def stand_in_write(folder):
    stand_in.main(folder)


def new_folder(home):
    return Path(home) / datetime.now().strftime("%Y%m%d-%H%M%S")
