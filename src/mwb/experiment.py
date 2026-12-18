"""실험: 사전등록, 상태, 봉인, 해제, 종료. 상태는 원장에서 유도한다. (F-04, F-05, F-09, F-11)"""
import random
import re
import secrets

from . import __version__
from .contract import Contracts, card_text, err, identifier_scan
from .registry import bundle_changed, case, contracts, decided, identifier_groups, load_spec, require_anchor
from .util import Rejection, UsageError, code_sha, fold, pretty, read_json, sha256, sha_file, strict_json

CARD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CLOSED = ("UNBLINDED", "ABORTED", "INVALID")


class Exp:
    def __init__(self, v, eid):
        self.v, self.id = v, eid
        self.ev = v.last("exp.preregistered", subject=eid)
        if not self.ev:
            raise Rejection("exp_unknown", f"없는 실험: {eid}")
        self.dir = self.ev["data"]["dir"]
        self.ref = f"{eid}/v{self.ev['data']['version']}"
        self.rec = v.json(f"{self.dir}/prereg.json")
        self.plan = v.json(f"{self.dir}/plan.json")["runs"]
        self.runs = {r["run_id"]: r for r in self.plan}
        self.arms = {a["label"]: a for a in self.rec["arms"]}
        self.contracts = Contracts(v.path(f"{self.dir}/frozen/method/contracts"))
        self._specs = {}

    def spec(self, ref):
        if ref not in self._specs:
            self._specs[ref] = load_spec(self.v, ref)
        return self._specs[ref]

    def stages(self, arm):
        return self.spec(self.arms[arm]["procedure"])["body"]["stages"]

    def event(self, kind):
        return self.v.last(kind, subject=self.id)

    @property
    def state(self):
        for kind, name in (("exp.aborted", "ABORTED"), ("exp.invalidated", "INVALID"),
                           ("exp.unblinded", "UNBLINDED")):
            if self.event(kind):
                return name
        if self.adjudication:
            return "ADJUDICATED"
        if self.event("exp.sealed"):
            return "SEALED"
        return "RUNNING" if any(self.v.of("packet.issued", subject=r) for r in self.runs) else "PREREGISTERED"

    def evals(self, role=None):
        return [e for e in self.v.of("evalrecord.accepted", subject=self.id) if role in (None, e["data"]["role"])]

    @property
    def adjudication(self):
        r = self.evals("adjudication")
        return r[-1] if r else None

    def bundle(self, case_id):
        return next(c["bundle_id"] for c in self.rec["cases"] if c["case_id"] == case_id)

    def cards(self):
        return self.v.json(f"experiments/{self.id}/blind/cards.json")["cards"]

    def mapping(self):
        return self.v.json(f"experiments/{self.id}/blind/mapping.json")

    # ------------------------------------------------ 실행의 상태
    def stage_info(self, run_id, stage_id):
        def mine(kind):
            return [e for e in self.v.of(kind, subject=run_id) if e["data"].get("stage") == stage_id]
        acc, issued = mine("submission.accepted"), mine("packet.issued")
        closed = mine("attempt.failed") + mine("attempt.abandoned")
        return {"accepted": acc[-1] if acc else None, "attempts": len(issued), "closed": len(closed),
                "rejected": mine("submission.rejected"), "closed_events": closed, "issued": issued}

    def run_status(self, run_id):
        """('valid'|'failed'|'open', 지금 발급할 수 있는 단계 ID들)"""
        stages = self.stages(self.runs[run_id]["arm"])
        info = {s["stage_id"]: self.stage_info(run_id, s["stage_id"]) for s in stages}
        if info[stages[-1]["stage_id"]]["accepted"]:
            return "valid", []
        if any(not i["accepted"] and i["closed"] >= self.rec["stage_attempt_max"] for i in info.values()):
            return "failed", []
        ready = [s["stage_id"] for s in stages if not info[s["stage_id"]]["accepted"]
                 and all(info[d]["accepted"] for d in s["input_stages"])]
        return "open", ready

    def next_run(self):
        return next((r["run_id"] for r in self.plan if self.run_status(r["run_id"])[0] == "open"), None)

    def mechanical_invalid(self):
        """사전등록의 기계 판정 규칙에 걸린 실행 {run_id: [규칙 ID]}"""
        out = {}
        for rule in self.rec["invalidation_rules"]:
            for r in self.runs:
                evs = [e for e in self.v.events if e["subject"] == r and not e["kind"].endswith(".rejected")]
                if rule["kind"] == "packet_input_changed":
                    used = {e["data"]["token"] for e in evs if e["kind"] == "submission.accepted"}  # 버린 시도는 결과에 들어가지 않는다
                    hit = any(e["kind"] == "packet.input_changed" and e["data"]["token"] in used for e in evs)
                elif rule["kind"] == "workbench_version_changed":
                    hit = any(e["wb"]["code_sha256"] != self.rec["workbench"]["code_sha256"] for e in evs)
                elif rule["kind"] in ("model_mismatch", "profile_mismatch"):
                    hit = any(e["kind"] == "submission.accepted" and e["data"].get(rule["kind"]) for e in evs)
                else:
                    hit = False
                if hit:
                    out.setdefault(r, []).append(rule["id"])
        return out

    def operator_invalid(self):
        """운영자가 무효로 결정한 실행 {run_id: [규칙 ID]}. 집계에서 지우지 않고 포함본·제외본을 병기한다."""
        out = {}
        for e in self.v.of("decision.recorded"):
            if e["data"]["kind"] == "invalid_run" and e["data"]["target"] in self.runs:
                out.setdefault(e["data"]["target"], []).append(e["data"]["rule"])
        return out

    def drift(self):
        """사전등록한 입력과 지금 파일의 차이."""
        bad = []
        for rel, h in self.rec["frozen_manifest"].items():
            for p, name in ((self.v.project / rel, rel),
                            (self.v.path(f"{self.dir}/frozen/{rel}"), f"frozen/{rel}")):
                if not p.exists() or sha_file(p) != h:
                    bad.append(name)
        for c in self.rec["cases"]:
            bad += bundle_changed(self.v, c["bundle_id"])
        return bad


def find_run(v, run_id):
    for e in v.of("exp.preregistered"):
        if run_id in e["data"]["runs"]:
            return e["subject"]
    raise Rejection("run_unknown", f"없는 실행: {run_id}")


# ---------------------------------------------------------------- 사전등록
def prereg(v, path, revise=None):
    rec = read_json(path)
    errs = contracts(v).errors("prereg", rec)
    if errs:
        raise Rejection("prereg_incomplete", "사전등록 항목이 빠졌거나 형식이 맞지 않는다", errs)
    if revise:
        old = Exp(v, revise)
        if old.state != "PREREGISTERED":
            raise Rejection("state", "패킷을 발급한 뒤에는 사전등록을 바꿀 수 없다. parent_experiment를 적은 새 실험으로 "
                                     "등록한다", subject=revise)
        eid, version = revise, old.ev["data"]["version"] + 1
    else:
        eid, version = v.next_id("EXP", "exp.preregistered"), 1
    if rec["parent_experiment"]:
        Exp(v, rec["parent_experiment"])
    specs, errs = _resolve_specs(v, rec)
    if errs:
        raise Rejection("prereg_specs", "쓸 수 없는 명세가 있다", errs)
    cases = {c["case_id"]: case(v, c["case_id"]) for c in rec["cases"]}
    errs = _semantics(v, rec, specs) + _case_rules(v, rec, specs, cases)
    if errs:
        raise Rejection("prereg_rules", "사전등록의 내용이 서로 맞지 않는다", errs)

    frozen = {rel: (v.project / rel).read_bytes() for s in specs.values() for rel in s["event"]["data"]["paths"]}
    for p in sorted((v.project / "method" / "contracts").iterdir()):
        if p.is_file():
            frozen[f"method/contracts/{p.name}"] = p.read_bytes()
    manifest = {rel: sha256(b) for rel, b in sorted(frozen.items())}
    base = f"experiments/{eid}/v{version}"
    raw = pretty(dict(rec, experiment_id=eid, version=version, frozen_manifest=manifest,
                      workbench={"version": __version__, "code_sha256": code_sha()}))
    count = sum(len(e["data"]["runs"]) for e in v.of("exp.preregistered"))
    runs = [{"case_id": c["case_id"], "arm": a["label"], "replicate": k + 1}
            for c in rec["cases"] for a in rec["arms"] for k in range(rec["replicates"])]
    plan = make_plan(eid, runs, sha256(raw), count)
    files = {f"{base}/frozen/{rel}": b for rel, b in frozen.items()}
    files[f"{base}/prereg.json"] = raw
    files[f"{base}/plan.json"] = pretty({"schema": "mutation.plan/0.2", "runs": plan})
    v.commit("exp.preregistered", eid, {
        "version": version, "dir": base, "prereg_sha256": sha256(raw), "frozen_manifest": manifest,
        "runs": [r["run_id"] for r in plan], "cases": list(cases), "bundles": [c["bundle_id"] for c in rec["cases"]],
        "specs": sorted(specs), "test_data": next(iter(cases.values()))["test_data"]}, files, actor="operator")
    return f"{eid}/v{version}"


def make_plan(eid, runs, seed, offset=0):
    """실행 순서는 사전등록 해시에서 유도한다(FR-33). 실행 ID는 순서대로 붙어 비교군을 드러내지 않는다."""
    runs = list(runs)
    random.Random(seed).shuffle(runs)
    return [{"run_id": f"RUN-{offset + i:04d}", "experiment_id": eid, "order_index": i, **r}
            for i, r in enumerate(runs, 1)]


def _resolve_specs(v, rec):
    """참조한 명세를 모은다. 승인·검토 기록과 파일 해시를 확인한다."""
    want = {rec["form"]: ("form",), rec["quote_rule"]: ("quote_rule",),
            rec["identifier_list"]: ("identifier_list",), rec["rubric"]: ("rubric",)}
    for r in rec["evaluation_instructions"].values():
        want[r] = ("instruction",)
    for a in rec["arms"]:
        want[a["procedure"]] = ("procedure",)
        if v.last("spec.registered", subject=a["procedure"]):
            for s in load_spec(v, a["procedure"])["body"].get("stages", []):
                want[s["instruction"]] = ("instruction",)
                for r in s["specs"]:
                    want.setdefault(r, ("operator", "refutation", "vocabulary"))
    errs, out = [], {}
    for ref, kinds in want.items():
        e = v.last("spec.registered", subject=ref)
        if not e:
            errs.append(err("spec_unregistered", ref, "등록되지 않은 명세"))
            continue
        if e["data"]["kind"] not in kinds:
            errs.append(err("spec_kind", ref, f"명세 종류가 {'/'.join(kinds)}이어야 한다"))
        for k, name in (("spec_approval", "승인"), ("spec_review", "검토")):
            if not decided(v, k, ref):
                errs.append(err(k, ref, f"{name} 기록이 없다"))
        for rel, h in e["data"]["paths"].items():
            p = v.project / rel
            if not p.exists() or sha_file(p) != h:
                errs.append(err("spec_changed", ref, f"등록 뒤 파일이 바뀌었다: {rel}"))
        out[ref] = dict(load_spec(v, ref), event=e)
    return out, errs


def rubric_keys(rubric):
    """차원의 키. 하위 항목이 있으면 '차원/하위 항목'."""
    return [f"{d['id']}/{s}" if s else d["id"] for d in rubric["dimensions"] for s in (d["sub_items"] or [None])]


def key_items(rec):
    """결과를 좌우하는 사전등록 항목. AI가 쓴 초안이면 항목마다 이유가 있어야 하고 운영자가 하나씩 승인한다(D-20)."""
    return ["eligibility", "invalidation_rules", "analysis", *(["confirmatory"] if "confirmatory" in rec else [])]


def _semantics(v, rec, specs):
    errs = []

    def add(*a):
        errs.append(err(*a))
    if rec["draft"]["author"]["kind"] == "ai_session":
        for k in key_items(rec):
            if k not in rec["draft"]["rationale"]:
                add("draft_rationale", f"/draft/rationale/{k}", f"AI 세션이 쓴 초안에는 {k}을(를) 그렇게 정한 이유가 있어야 한다")
    labels = [a["label"] for a in rec["arms"]]
    if len(set(map(fold, labels))) != len(labels):
        add("arm_label", "/arms", "비교군 라벨 중복")
    if {a["role"] for a in rec["arms"]} != {"baseline", "method"}:
        add("arm_role", "/arms", "baseline과 method가 각각 하나 이상 있어야 한다")
    caps = set()
    for a in rec["arms"]:
        stages = specs[a["procedure"]]["body"]["stages"]
        caps.add(stages[-1]["candidate_cap"])
        if a["role"] == "baseline" and "differs_from_b2" not in a:
            add("missing", f"/arms/{a['label']}", "빠진 항목: differs_from_b2 (05 §5.1의 B2와 어떻게 다른가)")
        for s in stages:
            at = f"/arms/{a['label']}/{s['stage_id']}"
            if specs[s["instruction"]]["body"]["audience"] != a["role"]:
                add("audience", at, f"지시문의 대상이 {a['role']}이 아니다")
            if a["role"] == "baseline" and s["specs"]:
                add("baseline_specs", at, "기준군 단계에는 연산 명세를 줄 수 없다")
    if len(caps) > 1:
        add("cap_mismatch", "/arms", "비교군의 최종 후보 상한이 서로 다르다")
    for r in rec["evaluation_instructions"].values():
        if specs[r]["body"]["audience"] != "evaluator":
            add("audience", r, "평가 지시문이 아니다")
    if identifier_scan([{"type": "token", "value": x} for x in labels], rec["narrative"]["clustering_guidance"]):
        add("arm_label_leak", "/narrative/clustering_guidance", "평가자에게 주는 지침에 비교군 라벨이 있다")

    from .evaluation import static_text  # 봉인 뒤에야 막히지 않도록 평가 패킷의 고정된 글을 미리 검사한다
    fixed = static_text(contracts(v), rec, {k: specs[r] for k, r in rec["evaluation_instructions"].items()},
                        specs[rec["rubric"]]["body"])
    hits = identifier_scan([{"type": "token", "value": x} for x in labels], fixed)
    hits += [x for x in labels if re.fullmatch(r"C?\d+", x, re.I)]  # 카드의 주장 번호, 실험 번호와 겹친다
    if hits:
        add("arm_label_reserved", "/arms", "평가 패킷에 나오는 말과 같은 라벨이다. 다른 이름을 쓴다: " + ", ".join(hits))
    if identifier_scan([{"type": "pattern", "value": r"RUN-\d{4,}"}], fixed):
        add("run_id_reserved", "/evaluation_instructions", "평가 지시문·평가 기준·묶는 지침에 실행 ID 모양(RUN-0001)의 글이 있다. 같은 번호의 실행이 생기면 "
            "봉인 뒤 평가를 발급할 수 없다")
    groups = identifier_groups(v)
    for a in rec["arms"]:
        for s in specs[a["procedure"]]["body"]["stages"]:
            if identifier_scan(groups[a["role"]], s["stage_id"]):
                add("identifier", f"/arms/{a['label']}/{s['stage_id']}", "단계 ID가 패킷에 나가는데 실험 설계를 드러낸다")
        if identifier_scan(groups[a["role"]], "\n".join(a["profile"].values())):
            add("identifier", f"/arms/{a['label']}/profile", "시작 안내에 들어갈 값에 실험 설계를 드러내는 식별자가 있다")
    rubric = specs[rec["rubric"]]["body"]
    for k, allowed in rec["eligibility"]["dimensions"].items():
        values = [n["value"] for n in rubric["novelty_values"]] if k == "novelty" else rubric["verdicts"]
        if k != "novelty" and k not in rubric_keys(rubric):
            add("eligibility", f"/eligibility/{k}", "평가 기준에 없는 차원")
        elif not set(allowed) <= set(values):
            add("eligibility", f"/eligibility/{k}", "평가 기준에 없는 판정 값")
    slots = [s["slot"] for k in ("assessors", "adversarial", "cluster_judges") for s in rec["roles"][k]]
    if len(set(map(fold, slots))) != len(slots):
        add("slot", "/roles", "평가 주체의 slot 이름 중복")
    if rec["min_assessors_complete"] > len(rec["roles"]["assessors"]):
        add("min_assessors", "/min_assessors_complete", "평가자 수보다 크다")
    if rec["min_valid_runs_per_arm"] > rec["replicates"] * len(rec["cases"]):
        add("min_valid", "/min_valid_runs_per_arm", "계획된 실행 수보다 크다")
    ids = [r["id"] for r in rec["invalidation_rules"]]
    if len(set(ids)) != len(ids):
        add("rule_id", "/invalidation_rules", "무효 규칙 ID 중복")
    rule = rec.get("confirmatory", {}).get("decision_rule", {})
    if rule.get("type") == "closed":
        if {rule["arm"], rule["versus"]} - set(labels) or rule["arm"] == rule["versus"]:
            add("decision_rule", "/confirmatory/decision_rule", "비교군 라벨이 맞지 않는다")
        if rule["contradicted_if_at_most"] >= rule["supported_if_at_least"]:
            add("decision_rule", "/confirmatory/decision_rule", "두 임계값이 겹친다")
        if rec["analysis"]["replicate_aggregation"] != "union":
            add("decision_rule", "/confirmatory/decision_rule", "닫힌 규칙은 반복을 합친 집계(union)에만 정의되어 있다")
    return errs


def _case_rules(v, rec, specs, cases):
    errs = []

    def add(*a):
        errs.append(err(*a))
    if len(cases) != len(rec["cases"]):
        add("case_duplicate", "/cases", "사례 중복")
    if len({c["test_data"] for c in cases.values()}) > 1:
        add("test_data_mixed", "/cases", "가상 사례와 실제 사례를 섞을 수 없다")
    if not next(iter(cases.values()))["test_data"]:
        for ref, s in specs.items():
            if s["test_spec"]:
                add("test_spec", ref, "시험용 명세는 실제 자료의 실험에 쓸 수 없다")
    for c in rec["cases"]:
        cid, cs = c["case_id"], cases[c["case_id"]]
        b = v.last("bundle.frozen", subject=c["bundle_id"])
        if not b or b["data"]["case_id"] != cid:
            add("bundle", f"/cases/{cid}", "이 사례의 묶음이 아니다")
            continue
        if bundle_changed(v, c["bundle_id"]):
            add("bundle_changed", f"/cases/{cid}", "동결 뒤 자료가 바뀌었다")
        if cs["validation_stage"] != rec["validation_stage"]:
            add("stage", f"/cases/{cid}", "사례의 검증 단계가 다르다")
        if cs["usage"] == "evaluation":  # FR-26
            seen = [u["seq"] for u in v.of("exp.unblinded")
                    if cid in Exp(v, u["subject"]).ev["data"]["cases"]]
            late = [r for r, s in specs.items() if seen and s["event"]["seq"] > min(seen)]
            if late:
                add("evaluation_case_exposed", f"/cases/{cid}",
                    "이 사례의 결과를 본 뒤 등록된 명세를 평가용으로 쓸 수 없다: " + ", ".join(late))
    return errs


# ---------------------------------------------------------------- 봉인
def submission_of(exp, run_id):
    """최종 제출을 보존된 원본 바이트에서 다시 읽는다."""
    last = exp.stages(exp.runs[run_id]["arm"])[-1]["stage_id"]
    ev = exp.stage_info(run_id, last)["accepted"]
    rel = next(r for r in ev["files"] if r.endswith("/submission.json"))
    raw = exp.v.path(rel).read_bytes()
    if sha256(raw) != ev["files"][rel]:
        raise Rejection("submission_changed", f"{run_id}: 보존된 제출 파일이 바뀌었다", subject=exp.id)
    return strict_json(raw)


def make_card(anon, case_id, h, form):
    """평가자에게 보이는 것만 옮긴다(FR-53). 칸은 제출물의 순서가 아니라 양식의 순서로 놓는다."""
    def ordered(values, spec):
        return {f["id"]: values[f["id"]] for f in spec}
    ids = {c["claim_id"]: f"C{i}" for i, c in enumerate(h["claims"], 1)}
    return {"anon_id": anon, "case_id": case_id, "title": h["title"],
            "body": ordered(h["body"], form["fields"]),
            "human_social_impact": ordered(h["human_social_impact"], form["impact_items"]),
            "claims": [{"claim_id": ids[c["claim_id"]], "type": c["type"], "text": c["text"],
                        "evidence": [{"source_id": e["source_id"], "quote": e["quote"]}
                                     for e in c.get("evidence", [])],
                        "premises": [ids[p] for p in c.get("premises", [])]} for c in h["claims"]]}


def hypothesis_path(exp, run_id, h):
    """경로는 그 가설을 처음 낸 단계의 표시에서 붙인다(FR-51). 고친 단계가 여럿이면 끝까지 거슬러 올라간다."""
    stages = exp.stages(exp.runs[run_id]["arm"])
    sid = stages[-1]["stage_id"]
    while h.get("derived_from"):
        sid, lid = h["derived_from"].split("#")
        files = exp.stage_info(run_id, sid)["accepted"]["files"]
        h = next(x for x in exp.v.json(next(f for f in files if f.endswith("/submission.json")))["hypotheses"] if x["local_id"] == lid)
    return next(s["path"] for s in stages if s["stage_id"] == sid)


def seal(v, eid, control_path=None):
    exp = Exp(v, eid)
    if exp.state != "RUNNING":
        raise Rejection("state", f"봉인할 수 없는 상태: {exp.state}", subject=eid)
    status = {r: exp.run_status(r)[0] for r in exp.runs}
    left = sorted(r for r, s in status.items() if s == "open")
    if left:
        raise Rejection("runs_open", "끝나지 않은 실행: " + ", ".join(left), subject=eid)
    mech = exp.mechanical_invalid()
    for label in exp.arms:
        n = sum(1 for r, s in status.items() if s == "valid" and r not in mech and exp.runs[r]["arm"] == label)
        if n < exp.rec["min_valid_runs_per_arm"]:
            raise Rejection("min_valid_runs", f"{label}: 유효 실행이 {n}개로 최소값에 못 미친다. "
                                              "`mwb exp close`로 무효 처리할 수 있다", subject=eid)
    entries = []
    for run_id in (p["run_id"] for p in exp.plan if status[p["run_id"]] == "valid"):
        r = exp.runs[run_id]
        for h in submission_of(exp, run_id)["hypotheses"]:
            entries.append(({"run_id": run_id, "arm": r["arm"], "replicate": r["replicate"], "case_id": r["case_id"],
                             "local_id": h["local_id"], "path": hypothesis_path(exp, run_id, h), "control": None}, h))
    controls = _control_cards(exp, control_path, {f"{m['run_id']}#{m['local_id']}": m["case_id"] for m, _ in entries if m["run_id"] not in mech})
    for c in controls:
        entries.append(({"control": {"kind": c["control_kind"], "duplicate_of": c.get("duplicate_of")},
                         "case_id": c["case_id"]}, c))
    anons = set()
    while len(anons) < len(entries):
        anons.add("BH-" + "".join(secrets.choice(CARD_ALPHABET) for _ in range(8)))
    mapping, cards = {}, []
    for anon, (m, h) in zip(anons, entries):
        mapping[anon] = m
        cards.append(make_card(anon, m["case_id"], h, exp.spec(exp.rec["form"])["body"]))
    _compare_with_originals(exp, cards, mapping)
    cards.sort(key=lambda c: c["anon_id"])
    v.commit("exp.sealed", eid, {"cards": len(cards), "controls": len(controls),
                                 "valid_runs": sorted(r for r in status if status[r] == "valid"),
                                 "failed_runs": sorted(r for r in status if status[r] == "failed"),
                                 "mechanically_invalid": mech},
             {f"experiments/{eid}/blind/cards.json": pretty({"cards": cards}),
              f"experiments/{eid}/blind/mapping.json": pretty({"order_seed": secrets.token_hex(16),
                                                              "cards": dict(sorted(mapping.items()))})})
    return len(cards)


def _control_cards(exp, path, known):
    want = exp.rec["control_cards"]
    if not want and not path:
        return []
    if not path:
        raise Rejection("control_cards", f"사전등록한 보정용 카드 {want}장이 필요하다", subject=exp.id)
    obj = read_json(path)
    errs = exp.contracts.errors("control_cards", obj)
    if not errs:
        if len(obj["cards"]) != want:
            errs.append(err("count", "/cards", f"사전등록은 {want}장이다"))
        form = exp.spec(exp.rec["form"])["body"]
        for i, c in enumerate(obj["cards"]):
            at = f"/cards/{i}"
            if set(c["body"]) != {f["id"] for f in form["fields"]} or \
                    set(c["human_social_impact"]) != {f["id"] for f in form["impact_items"]}:
                errs.append(err("form", at, "가설 양식과 칸이 다르다"))
            ids = [x["claim_id"] for x in c["claims"]]
            if ids != [f"C{n}" for n in range(1, len(ids) + 1)]:
                errs.append(err("claim_order", at, "주장 ID는 C1부터 차례로 붙인다"))
            if any(p not in ids for x in c["claims"] for p in x.get("premises", [])):
                errs.append(err("premise_unknown", at, "전제 주장이 없다"))
            if c["case_id"] not in exp.ev["data"]["cases"]:
                errs.append(err("case", at, "이 실험의 사례가 아니다"))
            if c["control_kind"] == "duplicate" and known.get(c.get("duplicate_of")) != c["case_id"]:
                errs.append(err("duplicate_of", at, "원본 가설(RUN-…#H…)이 이 사례의 유효한 실행에 없다"))
            if identifier_scan([{"type": "token", "value": r} for r in exp.runs], card_text(c)):
                errs.append(err("run_id_in_body", at, "실행 ID를 쓸 수 없다"))
    if errs:
        raise Rejection("control_cards", "보정용 카드가 계약과 맞지 않는다", errs, subject=exp.id)
    return obj["cards"]


def _compare_with_originals(exp, cards, mapping):
    """카드와 보존된 원본 제출 파일을 대조한다(FR-54)."""
    def key(x):
        return (x["title"], x["body"], x["human_social_impact"],
                [(c["type"], c["text"], [(e["source_id"], e["quote"]) for e in c.get("evidence", [])])
                 for c in x["claims"]])
    cache = {}
    for c in cards:
        m = mapping[c["anon_id"]]
        if m["control"]:
            continue
        if m["run_id"] not in cache:
            cache[m["run_id"]] = submission_of(exp, m["run_id"])
        h = next(x for x in cache[m["run_id"]]["hypotheses"] if x["local_id"] == m["local_id"])
        if key(c) != key(h):
            raise Rejection("card_mismatch", "평가 카드가 원본 제출과 다르다", subject=exp.id)


# ---------------------------------------------------------------- 해제와 종료
def missing_records(exp):
    roles = exp.rec["roles"]
    done = {(e["data"]["role"], e["data"]["slot"]) for e in exp.evals()}
    n = sum(1 for s in roles["assessors"] if ("assessor", s["slot"]) in done)
    out = [f"assessor({n}/{exp.rec['min_assessors_complete']})"] if n < exp.rec["min_assessors_complete"] else []
    out += [f"adversarial:{s['slot']}" for s in roles["adversarial"] if ("adversarial", s["slot"]) not in done]
    out += [f"cluster:{s['slot']}" for s in roles["cluster_judges"] if ("cluster", s["slot"]) not in done]
    if roles["operator_review"] and ("operator_review", "operator") not in done:
        out.append("operator_review")
    return out


def unblind(v, eid):
    exp = Exp(v, eid)
    if exp.state != "ADJUDICATED":
        more = ". 빠진 기록: " + ", ".join(missing_records(exp) + ["adjudication"]) if exp.state == "SEALED" else ""
        raise Rejection("state", f"해제할 수 없는 상태: {exp.state}{more}", subject=eid)
    if not decided(v, "unblind_approval", eid, after=exp.adjudication["seq"]):
        raise Rejection("approval_missing", "해제 승인 기록이 없다", subject=eid)
    require_anchor(v, exp.adjudication["seq"], "판정 기록")
    v.commit("exp.unblinded", eid, {}, actor="operator")


def _rule_met(exp, rule_id):
    kind = next(r["kind"] for r in exp.rec["invalidation_rules"] if r["id"] == rule_id)
    if kind == "operator_judged":
        return True
    mech = exp.mechanical_invalid()
    if kind != "min_valid_runs":
        return any(rule_id in ids for ids in mech.values())
    can = [exp.runs[r]["arm"] for r in exp.runs if r not in mech and exp.run_status(r)[0] != "failed"]  # 아직 유효할 수 있는 실행
    return any(can.count(a) < exp.rec["min_valid_runs_per_arm"] for a in exp.arms)


def close(v, eid, outcome, rationale, by, rule=None):
    exp = Exp(v, eid)
    if exp.state in CLOSED:
        raise Rejection("state", f"{exp.state} 상태에서는 종료할 수 없다. 해제 뒤의 문제는 일탈(deviation) 결정으로 기록한다",
                        subject=eid)
    if not rationale.strip() or not by.strip():
        raise UsageError("사유와 작성자가 필요하다")
    data = {"rationale": rationale, "declared_by": by, "rule": rule, "from_state": exp.state}
    if outcome == "invalid":
        if rule not in {r["id"] for r in exp.rec["invalidation_rules"]}:
            raise Rejection("rule", "사전등록에 있는 무효 규칙의 ID를 인용해야 한다", subject=eid)
        if not _rule_met(exp, rule):
            raise Rejection("rule_not_met", "기계 판정 규칙인데 그 조건에 걸린 사실이 원장에 없다. 그만두려면 aborted로 종료한다", subject=eid)
        v.commit("exp.invalidated", eid, data, actor="operator")
    else:
        v.commit("exp.aborted", eid, data, actor="operator")
