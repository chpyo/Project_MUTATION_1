"""시험 도우미: 임시 프로젝트·Vault·패킷 루트를 만들고 사람과 에이전트의 역할을 흉내 낸다. 모든 자료는 가상이다."""
import copy
import json
import shutil
from pathlib import Path

from mwb import cli
from mwb.experiment import Exp
from mwb.vault import Vault

REPO = Path(__file__).resolve().parents[1]
TEST_SPECS = ["OP-02", "OP-04", "OP-05", "RO-02", "brief-m1-s1", "brief-m1-s2a", "brief-m1-s2b", "brief-m1-s3", "brief-general",
              "eval-assessor", "eval-adversarial", "eval-cluster", "eval-operator", "m1-test", "general-test", "form-test", "rubric-test"]
QUOTES = {"cap": "UV 평판 출력기 6대", "need": "작업 안내물의 갱신이 공정 변경보다 평균 3주 늦다"}


def dump(path, obj):
    Path(path).write_bytes(json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8"))
    return path


class World:
    def __init__(self, tmp):
        self.tmp = Path(tmp)
        self.project, self.vault_dir, self.packets = self.tmp / "proj", self.tmp / "vault", self.tmp / "packets"
        self.project.mkdir()
        shutil.copytree(REPO / "method", self.project / "method")
        shutil.copytree(REPO / "fixtures", self.project / "fixtures")
        self.out, self.err = [], []
        self.ok("init", "--project", self.project, "--packet-root", self.packets)

    # ---------------------------------------------- 명령
    def run(self, *args, flags=()):
        code, self.out, self.err = cli.run(["--vault", str(self.vault_dir), *flags, *map(str, args)])
        return code

    def ok(self, *args, **k):
        code = self.run(*args, **k)
        assert code == 0, (args, self.err)
        return self.out

    def rejected(self, *args, code=None, kind=None):
        """거부되고, .rejected 사건이 정확히 하나 늘어야 한다."""
        before = len(self.v.events)
        assert self.run(*args) == cli.REJECTED, (args, self.out, self.err)
        new = [e for e in self.v.events[before:] if e["kind"].endswith(".rejected")]
        assert len(new) == 1, new
        if kind:
            assert new[0]["kind"] == kind
        if code:
            codes = {new[0]["data"].get("code")} | {e["code"] for e in new[0]["data"]["errors"]}
            assert code in codes, (code, codes, self.err)
        assert self.err and "거부" in self.err[0]
        return new[0]

    @property
    def v(self):
        return Vault(self.vault_dir)

    def anchor(self):
        h = self.ok("anchor")[1]
        self.ok("anchor", "--declared", h, "--medium", "시험용 종이")
        return h

    def decide(self, kind, target, *extra, text="승인"):
        return self.ok("decide", "--kind", kind, "--target", target, "--text", text, "--rationale", "시험", "--by", "시험 운영자", *extra)[0]

    # ---------------------------------------------- 준비
    def case(self, usage="evaluation", stage="V0", test=True):
        return self.ok("case", "add", "--name", "가상 기업 한빛산업인쇄", "--usage", usage, "--stage", stage, *(["--test-data"] if test else []))[0]

    def meta(self, case, key, **over):
        m = {"schema": "mutation.source_meta/0.2", "case_id": case, "title": f"[TEST] 가상 문서 {key}", "origin": "지어낸 자료",
             "collected_at": "2026-12-16", "collected_by": "시험", "collection_track": "capability" if key.startswith("cap") else "need",
             "collection_note": "시험용으로 작성", "collector_knew_firm": key == "need-1", "classification": "public",
             "use_restriction": "시험 전용", "contains_personal_data": False, "test_data": True,
             "snapshot": {"extractor": "직접 작성", "extractor_version": "-", "manual_edits": "없음", "fidelity_check": "전체 대조"}}
        m.update(over)
        return {k: x for k, x in m.items() if x is not ...}

    def source(self, case, key, text=None, **over):
        p = self.project / "fixtures" / "sources" / f"{key}.txt"
        if text is not None:
            p = self.tmp / f"{key}.snap.txt"
            p.write_bytes(text)
        return ["source", "add", "--meta", dump(self.tmp / "meta.json", self.meta(case, key, **over)), "--original", p, "--snapshot", p]

    def bundle(self, case, keys=("cap-1", "cap-2", "cap-3", "need-1", "need-2", "need-3")):
        self.src = {k: self.ok(*self.source(case, k))[0] for k in keys}
        return self.ok("bundle", "freeze", "--case", case, "--sources", ",".join(self.src.values()))[0]

    def approve_spec(self, ref):
        self.decide("spec_review", ref, "--reviewer", "ai_session", "--same-session", "yes", text="검토함")
        self.decide("spec_approval", ref)

    def specs(self, approve=True):
        refs = []
        for f in ["method/rules/quote-match.json", "method/rules/identifiers.json", *(f"fixtures/method/{s}.json" for s in TEST_SPECS)]:
            refs.append(self.ok("spec", "register", self.project / f)[0])
            if approve:
                self.approve_spec(refs[-1])
        return refs

    def prereg_obj(self, pairs, **over):
        prof = {"provider": "가상 공급자", "agent": "가상 에이전트", "agent_version": "0", "model": "가상 모델", "effort": "보통",
                "tools": "파일 읽기·쓰기", "network": "없음", "start_mode": "새 세션"}
        slot = lambda s, fam: {"slot": s, "kind": "ai", "provider": "가상 공급자", "model_family": fam, "same_family_as_generator": fam == "가"}
        r = {"schema": "mutation.prereg/0.2", "parent_experiment": None, "kind": "exploratory", "validation_stage": "V0", "question": "[TEST] 흐름이 끝까지 도는가",
             "cases": [{"case_id": c, "bundle_id": b} for c, b in pairs], "case_selection_rule": "시험용 하나", "bundle_composition_rule": "역량 3건, 필요 3건",
             "condition": "fixed_information", "evidence_tags_in_packet": False,
             "arms": [{"label": "armG", "role": "baseline", "procedure": "general-test@0.1.0", "instruction_author": "시험용", "differs_from_b2": "자료 조사 없음",
                       "profile": prof, "budget": {"sessions_max": 4, "minutes_max": 120}},
                      {"label": "armK", "role": "method", "procedure": "m1-test@0.1.0", "instruction_author": "시험용", "profile": prof,
                       "budget": {"sessions_max": 4, "minutes_max": 120}}],
             "form": "form-test@0.1.0", "quote_rule": "quote-match@0.1.0", "identifier_list": "identifiers@0.1.0", "rubric": "rubric-test@0.1.0",
             "replicates": 2, "order_seed_rule": "prereg_sha256", "resubmit_max": 1, "stage_attempt_max": 2, "min_valid_runs_per_arm": 1,
             "roles": {"assessors": [slot("A1", "가"), slot("A2", "나")], "adversarial": [slot("R1", "나")],
                       "cluster_judges": [slot("J1", "가"), slot("J2", "나")], "operator_review": True},
             "evaluation_instructions": {"assessor": "eval-assessor@0.1.0", "adversarial": "eval-adversarial@0.1.0", "cluster": "eval-cluster@0.1.0",
                                         "operator_review": "eval-operator@0.1.0"},
             "min_assessors_complete": 2, "identifiability_probe": True, "control_cards": 2,
             "eligibility": {"dimensions": {"mechanistic_validity": ["지지", "조건부 성립"], "evidence_strength": ["지지", "조건부 성립"],
                                            "novelty": ["신규 후보"]}, "assessor_agreement": "all", "adversarial_use": "exclude_if_refuted_flag"},
             "analysis": {"unit": "case", "replicate_aggregation": "union", "primary_outcome": "unique_vs_baseline", "diversity": "cluster_count"},
             "invalidation_rules": [{"id": "INV-1", "text": "비교군별 유효 실행이 최소값 미만", "kind": "min_valid_runs"},
                                    {"id": "INV-2", "text": "패킷 입력이 바뀜", "kind": "packet_input_changed"},
                                    {"id": "INV-3", "text": "누출 정황", "kind": "operator_judged"},
                                    {"id": "INV-4", "text": "Workbench 코드가 바뀜", "kind": "workbench_version_changed"}],
             "narrative": {"clustering_guidance": "필요, 역량, 작동 원리가 같으면 같은 관계로 본다", "disagreement_guidance": "유형을 적는다",
                           "stopping_guidance": "계획한 실행이 끝나면 멈춘다", "known_uncontrolled": ["가상 자료다"]}}
        r.update(over)
        return {k: x for k, x in r.items() if x is not ...}

    def prereg_file(self, obj, name="prereg.json"):
        return dump(self.tmp / name, obj)

    def ready(self, **over):
        """사전등록까지 마친 실험."""
        self.case_id = self.case()
        self.bnd = self.bundle(self.case_id)
        self.specs()
        return self.prereg(**over)

    def prereg(self, **over):
        obj = self.prereg_obj([(self.case_id, self.bnd)], **over)
        ref = self.ok("exp", "prereg", self.prereg_file(obj))[0]
        self.decide("prereg_approval", ref)
        self.anchor()
        self.exp = ref.split("/")[0]
        return self.exp

    # ---------------------------------------------- 에이전트 흉내
    @property
    def live(self):
        d = [p for p in self.packets.iterdir()]
        assert len(d) == 1, d
        return d[0]

    def profile(self, **over):
        v = lambda x, s="self-reported": {"value": x, "source": s}
        p = {"schema": "mutation.profile/0.2", **{k: v("가상") for k in ("agent", "agent_version", "model", "effort", "tools", "network", "start_mode")},
             "agent": v("가상 에이전트"), "agent_version": v("0"), "effort": v("보통"), "model": v("가상 모델"), "sessions": v(1), "usage": v("모름", "unknown"), "extra_input": v(False)}
        p.update(over)
        return dump(self.tmp / "profile.json", p)

    def ids(self):
        """지금 열린 패킷의 (실행 ID, 단계 ID)."""
        e = self.v.of("packet.issued")[-1]
        return e["subject"], e["data"]["stage"]

    def claims(self, quote_cap=QUOTES["cap"], quote_need=QUOTES["need"]):
        return [{"claim_id": "C1", "type": "observed", "text": "대상 기업은 평판 출력기 6대를 보유한다.", "evidence": [{"source_id": self.src["cap-1"], "quote": quote_cap}]},
                {"claim_id": "C2", "type": "observed", "text": "안내물 갱신이 평균 3주 늦다.", "evidence": [{"source_id": self.src["need-1"], "quote": quote_need}]},
                {"claim_id": "C3", "type": "inferred", "text": "출력·설치 역량은 안내물 정기 갱신에 쓸 수 있다.", "premises": ["C1", "C2"]},
                {"claim_id": "C4", "type": "assumed", "text": "구매자는 정기 관리비를 낼 의사가 있다."},
                {"claim_id": "C5", "type": "unknown", "text": "갱신 빈도는 확인하지 못했다."}]

    def hypothesis(self, lid, title, derived=None):
        h = {"local_id": lid, "title": title, "body": {
            "problem_need": "작업장 안내물의 갱신이 늦다.", "capability": "대형 출력과 설치.", "novel_relationship": f"{title}: 인쇄 역량과 갱신 필요의 연결.",
            "mechanism": "변경이 생기면 묶음으로 다시 만들어 교체한다.", "actors_transaction": "제조시설이 정기 관리비를 낸다.",
            "economic_logic": "미검증.", "falsification_experiment": "갱신이 드물면 틀린 것이다."},
            "human_social_impact": {"user_benefit": "작업자의 이해", "human_capability": "설치 인력의 활용", "employment": "변화 작음",
                                    "social_externality": "폐기물 증가 가능", "harms": "확인된 것 없음. 자료에 단서가 없다"},
            "claims": self.claims(), "provenance": {"notes": "시험용"}}
        if derived:
            h["derived_from"] = derived
        return h

    def good(self, n=2):
        """열린 패킷에 맞는 올바른 제출물."""
        run, stage = self.ids()
        self.src = {i["title"].split()[-1]: i["source_id"] for i in json.loads((self.live / "in/evidence/index.json").read_bytes())}
        brief = (self.live / "BRIEF.md").read_text("utf-8")
        assert run in brief
        schema = json.loads((self.live / "contract.schema.json").read_bytes())
        if "elements" in schema["properties"]:
            return {"schema": "mutation.stage_output/0.2", "run_id": run, "stage_id": stage,
                    "elements": [{"element_id": "E1", "kind": "function", "text": "물리적 정보의 제작과 설치"}], "claims": self.claims()}
        prior = sorted((self.live / "in" / "stages").glob("S2*.json")) if (self.live / "in" / "stages").exists() else []
        if prior:
            src = [(p.stem, h) for p in prior for h in json.loads(p.read_bytes())["hypotheses"]]
            hyps = [self.hypothesis(f"H{i}", h["title"], f"{s}#{h['local_id']}") for i, (s, h) in enumerate(src, 1)]
        else:
            hyps = [self.hypothesis(f"H{i}", f"정기 갱신 방안 {'가나다라마바사'[i - 1]}") for i in range(1, n + 1)]
        return {"schema": "mutation.submission/0.2", "run_id": run, "stage_id": stage, "generated_candidates": len(hyps) + 3, "hypotheses": hyps}

    def put(self, obj, name="submission.json"):
        p = self.live / "out" / name
        p.write_bytes(obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode("utf-8"))
        return p

    def submit(self, obj=None, **k):
        self.put(self.good() if obj is None else obj)
        return self.ok("run", "submit", "--profile", self.profile(), **k)

    def submit_rejected(self, obj, code=None):
        self.put(obj)
        return self.rejected("run", "submit", "--profile", self.profile(), code=code, kind="submission.rejected")

    def step(self):
        self.ok("run", "issue", self.exp)
        self.submit()

    def run_all(self):
        while any("run issue" in x for x in self.ok("status")):
            self.step()

    def controls(self):
        h = self.hypothesis("H1", "심은 카드")
        keep = {k: h[k] for k in ("title", "body", "human_social_impact", "claims")}
        bad = copy.deepcopy(keep)
        bad["claims"][1]["text"] = "구매자는 월 300만원을 낸다."
        exp = Exp(self.v, self.exp)
        first = next((r for r in exp.runs if exp.run_status(r)[0] == "valid"), "RUN-0001")  # 실패한 실행에는 원본이 없다
        return dump(self.tmp / "controls.json", {"schema": "mutation.control_cards/0.2", "cards": [
            {"control_kind": "duplicate", "duplicate_of": f"{first}#H1", "case_id": self.case_id, **keep},
            {"control_kind": "defective", "case_id": self.case_id, **bad}]})

    def seal(self):
        self.ok("exp", "seal", self.exp, "--control-cards", self.controls())
        self.anchor()

    # ---------------------------------------------- 평가자 흉내
    def record(self, role, tweak=None):
        t = json.loads((self.live / "template.json").read_bytes())
        cards = json.loads((self.live / "cards.json").read_bytes())["cards"]
        if role == "cluster":
            t["clusters"] = [{"members": [c["anon_id"]], "rationale": "혼자"} for c in cards]
        for it in t.get("items", []):
            for d in it.get("dimensions", []):
                d.update(claim_examined="C3", verdict="조건부 성립")
            if role == "assessor":
                it["novelty"].update(value="신규 후보", basis="자료에 없다")
                it["serious_harm"]["basis"] = "단서 없음"
            if role == "adversarial":
                it["basis"] = "문서 근거상 반증하지 못함"
                it["findings"] = [{"kind": "hidden_premise", "description": "지불 의사를 전제한다"}]
            for e in it.get("evidence_support", []):
                e["supports"] = "yes"
        if "partition" in t:
            ids = [c["anon_id"] for c in cards]
            t["partition"] = {"group_1": ids[::2], "group_2": ids[1::2]}
        if tweak:
            tweak(t, cards)
        return t

    def evaluate(self, role, slot=None, tweak=None):
        extra = ["--slot", slot] if slot else []
        self.ok("eval", "issue", self.exp, "--role", role, *extra)
        self.put(self.record(role, tweak), "record.json")
        self.ok("eval", "submit", self.exp, "--role", role, *extra)

    def evaluate_all(self, tweaks=None):
        tw = tweaks or {}
        for role, slot in (("assessor", "A1"), ("assessor", "A2"), ("adversarial", "R1"), ("cluster", "J1"), ("cluster", "J2"), ("operator_review", None)):
            self.evaluate(role, slot, tw.get(slot or role))

    def adjudicate(self, eligible=lambda anon: True):
        ids = [c["anon_id"] for c in self.v.json(f"experiments/{self.exp}/blind/cards.json")["cards"]]
        f = dump(self.tmp / "adj.json", {"schema": "mutation.eval/0.2", "experiment_id": self.exp, "role": "adjudication", "items": [
            {"anon_id": a, "disagreements": [], "operator_eligible": bool(eligible(a)), "basis": "시험"} for a in ids]})
        self.ok("eval", "submit", self.exp, "--role", "adjudication", "--file", f)
        self.anchor()

    def unblind(self):
        self.decide("unblind_approval", self.exp)
        self.ok("exp", "unblind", self.exp)

    def complete(self, tweaks=None, eligible=lambda a: True, **over):
        """사전등록부터 보고까지."""
        self.ready(**over)
        self.run_all()
        self.seal()
        self.evaluate_all(tweaks)
        self.adjudicate(eligible)
        self.unblind()
        self.ok("exp", "report", self.exp)
        return (self.vault_dir / "derived" / self.exp / "report.md").read_text("utf-8")
