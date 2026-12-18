"""비교 보고. 맹검 기록에 사전등록된 규칙을 적용해 집계한다. 파생물이며 같은 Vault에서 항상 같은 내용이 나온다. (F-12)

Workbench는 우월성, 효과크기, 유의성을 말하지 않는다. 차원을 합친 점수를 만들지 않는다.
"""
import csv
import io
import itertools
import random
from collections import Counter
from datetime import datetime
from fractions import Fraction
from statistics import median

from .evaluation import PREREG_KEY, record_of
from .experiment import Exp, key_items, rubric_keys, submission_of
from .registry import REJECT_REASONS, decided
from .util import Rejection, code_sha, pretty, sha256

NOT_INDEPENDENT = "가설은 독립 표본이 아니다. 같은 실행·같은 기업에서 나온 가설은 서로 관련되어 있다."


class Analysis:
    def __init__(self, v, eid):
        self.v, self.exp = v, Exp(v, eid)
        if self.exp.state != "UNBLINDED":
            raise Rejection("state", f"보고는 해제 뒤에만 만든다(현재 {self.exp.state})", subject=eid)
        exp = self.exp
        self.rec = exp.rec
        self.map = exp.mapping()["cards"]
        self.cards = {c["anon_id"]: c for c in exp.cards()}
        self.real = sorted(a for a, m in self.map.items() if not m["control"])
        self.assessors = {e["data"]["slot"]: {i["anon_id"]: i for i in record_of(exp, e)["items"]}
                          for e in exp.evals("assessor")}
        self.partitions = {e["data"]["slot"]: record_of(exp, e).get("partition") for e in exp.evals("assessor")}
        self.adversarial = {e["data"]["slot"]: {i["anon_id"]: i for i in record_of(exp, e)["items"]}
                            for e in exp.evals("adversarial")}
        self.judges = {e["data"]["slot"]: record_of(exp, e)["clusters"] for e in exp.evals("cluster")}
        self.operator = [record_of(exp, e) for e in exp.evals("operator_review")]
        self.adjudication = {i["anon_id"]: i for i in record_of(exp, exp.adjudication)["items"]}
        sealed = exp.event("exp.sealed")["data"]
        self.mechanical = sealed["mechanically_invalid"]
        self.judged = exp.operator_invalid()
        self.valid = [r for r in sealed["valid_runs"] if r not in self.mechanical]
        self.failed = sealed["failed_runs"]
        self.every = self.real
        self.real = [a for a in self.every if self.map[a]["run_id"] in self.valid]  # 모든 절이 같은 실행 집합을 쓴다
        self.use_adversarial = self.rec["eligibility"]["adversarial_use"] == "exclude_if_refuted_flag"
        marked = {(r, w["local_id"]) for r in self.valid for w in
                  exp.stage_info(r, exp.stages(exp.runs[r]["arm"])[-1]["stage_id"])["accepted"]["data"]["warnings"] if w["code"] == "identifier_in_body"}
        self.flagged = {a for a in self.real if (self.map[a]["run_id"], self.map[a]["local_id"]) in marked}

    # ------------------------------------------------ 적격
    def verdicts(self, slot, anon):
        it = self.assessors[slot][anon]
        out = {f"{d['dimension']}/{d['sub_item']}" if d.get("sub_item") else d["dimension"]: d["verdict"]
               for d in it["dimensions"]}
        return dict(out, novelty=it["novelty"]["value"])

    def harmed(self, anon):
        return sorted(s for s, items in self.assessors.items() if items[anon]["serious_harm"]["flag"])

    def eligible(self, anon, agreement, operator=False):
        if self.harmed(anon):  # 끌 수 없는 규칙(FR-70). 운영자 판단으로도 되돌리지 않는다
            return False
        if operator:
            return self.adjudication[anon]["operator_eligible"]
        e = self.rec["eligibility"]
        if self.use_adversarial and any(i[anon]["refuted_flag"] for i in self.adversarial.values()):
            return False
        votes = [all(self.verdicts(s, anon)[k] in ok for k, ok in e["dimensions"].items()) for s in self.assessors]
        return (all if agreement == "all" else any)(votes)

    # ------------------------------------------------ 관계 집합
    def relations(self, judge, runs, agreement, operator=False, drop=()):
        """실행들에서 나온 적격 가설이 속한 군집의 집합."""
        ok = {a for a in self.real if a not in drop and self.map[a]["run_id"] in runs and self.eligible(a, agreement, operator)}
        return {i for i, c in enumerate(self.judges[judge]) if ok & set(c["members"])}

    def runs_of(self, arm, case=None, skip=()):
        return [r for r in self.valid if self.exp.runs[r]["arm"] == arm and r not in skip
                and case in (None, self.exp.runs[r]["case_id"])]

    def union_table(self, agreement, operator=False, skip=(), drop=()):
        rows = []
        for judge in sorted(self.judges):
            for a, b in itertools.combinations(self.exp.arms, 2):
                x = self.relations(judge, self.runs_of(a, skip=skip), agreement, operator, drop)
                y = self.relations(judge, self.runs_of(b, skip=skip), agreement, operator, drop)
                rows.append({"judge": judge, "a": a, "b": b, "n_a": len(x), "n_b": len(y), "common": len(x & y),
                             "only_a": len(x - y), "only_b": len(y - x)})
        return rows

    def flipped(self, agreement):
        """적대적 검토의 반증 표시를 사전등록과 반대로 다뤘을 때의 집계. 어느 쪽을 골랐든 둘 다 싣는다."""
        self.use_adversarial = not self.use_adversarial
        try:
            return self.union_table(agreement)
        finally:
            self.use_adversarial = not self.use_adversarial

    def unique_split(self, agreement):
        """한쪽에만 있는 적격 관계를 나눈다: 상대가 그 관계의 가설을 아예 내지 않은 것과, 냈지만 적격이 되지 못한 것."""
        rows = []
        for judge in sorted(self.judges):
            def made(runs):
                cards = {a for a in self.real if self.map[a]["run_id"] in runs}
                return {i for i, c in enumerate(self.judges[judge]) if cards & set(c["members"])}
            for a, b in itertools.combinations(self.exp.arms, 2):
                ra, rb = self.runs_of(a), self.runs_of(b)
                x, y = self.relations(judge, ra, agreement), self.relations(judge, rb, agreement)
                rows.append({"judge": judge, "a": a, "b": b, "a_absent": len(x - y - made(rb)), "a_ineligible": len((x - y) & made(rb)),
                             "b_absent": len(y - x - made(ra)), "b_ineligible": len((y - x) & made(ra))})
        return rows

    def pair_table(self, agreement, skip=()):
        """실행 쌍마다 서로에게 없는 관계의 수. 같은 비교군의 쌍이 기준선이다(FR-72)."""
        rows = []
        for judge in sorted(self.judges):
            for case in self.exp.ev["data"]["cases"]:
                runs = [(a, r) for a in self.exp.arms for r in self.runs_of(a, case, skip)]
                for (a, r), (b, s) in itertools.combinations(runs, 2):
                    x, y = self.relations(judge, [r], agreement), self.relations(judge, [s], agreement)
                    rows.append({"judge": judge, "case": case, "a": a, "b": b, "run_a": r, "run_b": s,
                                 "only_a": len(x - y), "only_b": len(y - x), "common": len(x & y)})
        return rows

    def pair_summary(self, rows):
        out = []
        kinds = [(a, a) for a in self.exp.arms] + list(itertools.combinations(self.exp.arms, 2))
        for judge in sorted(self.judges):
            for a, b in kinds:
                sel = [r for r in rows if r["judge"] == judge and (r["a"], r["b"]) == (a, b)]
                d = [r["only_a"] + r["only_b"] for r in sel]
                out.append({"judge": judge, "a": a, "b": b, "kind": "기준선" if a == b else "비교", "pairs": len(d),
                            "different": span(d), "common": span([r["common"] for r in sel])})
        return out

    def has_baseline(self):
        return all(len(self.runs_of(a, c)) >= 2 for c in self.exp.ev["data"]["cases"] for a in self.exp.arms)


def span(xs):
    if not xs:
        return "없음"
    m = median(xs)
    return f"중앙 {fmt(m)} (범위 {min(xs)}~{max(xs)})"


def fmt(x):
    return str(int(x)) if x == int(x) else f"{float(x):.2f}"


def adjusted_rand(labels, groups):
    """조정 랜드 지수. 라벨을 바꿔 불러도 값이 같다."""
    c2 = lambda n: n * (n - 1) // 2
    n = len(labels)
    cell = sum(c2(x) for x in Counter(zip(labels, groups)).values())
    a, b = (sum(c2(x) for x in Counter(z).values()) for z in (labels, groups))
    if n < 2:
        return None
    expected, top = Fraction(a * b, c2(n)), Fraction(a + b, 2)
    return None if top == expected else Fraction(cell - expected) / (top - expected)


def ari_chance(labels, groups, seed, rounds=1000):
    """실제 비교군을 무작위로 섞었을 때 나오는 값의 95% 범위. 관측값이 이 안이면 우연과 구별되지 않는다."""
    rnd, labels = random.Random(seed), list(labels)
    xs = []
    for _ in range(rounds):
        rnd.shuffle(labels)
        xs.append(adjusted_rand(labels, groups))
    xs.sort()
    return xs[int(0.025 * rounds)], xs[int(0.975 * rounds)]


# ---------------------------------------------------------------- 보고서
def md_table(head, rows):
    esc = lambda x: str(x).replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(head) + " |", "|" + " --- |" * len(head),
                      *("| " + " | ".join(esc(c) for c in r) + " |" for r in rows)]) + "\n"


def build(v, eid):
    an = Analysis(v, eid)
    rec, exp = an.rec, an.exp
    agree = rec["eligibility"]["assessor_agreement"]
    other = "any" if agree == "all" else "all"
    S = []
    add = S.append
    test = exp.ev["data"]["test_data"]
    add(f"# 비교 보고 — {exp.ref}\n")
    if test:
        add("> **시험용 — 연구 기록 아님.** 가상 자료로 만든 보고서다. 방법론의 유효성이나 수요에 관해 아무것도 말하지 않는다.\n")
    add("## 1. 이 결과를 읽기 전에\n")
    add("\n".join("- " + x for x in limitations(an)) + "\n")

    add("## 2. 실험 개요\n")
    add(md_table(["항목", "값"], [
        ["질문", rec["question"]], ["종류 / 단계", f"{rec['kind']} / {rec['validation_stage']}"],
        ["비교 조건", rec["condition"]], ["사례", ", ".join(exp.ev["data"]["cases"])], ["분석 단위", rec["analysis"]["unit"]],
        ["비교군", "; ".join(f"{a['label']}({a['role']}, {a['procedure']})" for a in rec["arms"])],
        ["반복", rec["replicates"]], ["1차 결과 변수", rec["analysis"]["primary_outcome"]],
        ["적격성 규칙", "; ".join(f"{k} ∈ {{{', '.join(x)}}}" for k, x in rec["eligibility"]["dimensions"].items())
         + f"; 평가자 일치 {agree}; 적대적 검토 {rec['eligibility']['adversarial_use']}"],
        ["유효 실행", "; ".join(f"{a}: {len(an.runs_of(a))}개({', '.join(an.runs_of(a)) or '없음'})" for a in exp.arms)], ["실패 실행", ", ".join(an.failed) or "없음"],
        ["기계 판정 무효", "; ".join(f"{k}({', '.join(x)})" for k, x in an.mechanical.items()) or "없음"],
        ["운영자 판단 무효", "; ".join(f"{k}({', '.join(x)})" for k, x in an.judged.items()) or "없음"]]))
    if len({len(an.runs_of(a)) for a in exp.arms}) > 1:
        add("**비교군의 유효 실행 수가 다르다.** 반복을 합친 집계는 실행이 많은 쪽의 관계 수를 키운다.\n")
    if len(an.every) != len(an.real):
        add(f"기계 판정으로 무효인 실행의 가설 {len(an.every) - len(an.real)}개는 아래 모든 절의 가설 집계에서 뺐다. 세션·제출·경고 건수(7절)는 무효 실행의 것도 센다. CSV에는 `run_valid=0`으로 남아 있다.\n")

    add("## 3. 적격 관계 (맹검 기록에 규칙을 적용한 결과)\n")
    add("관계는 군집 판정자가 같은 것으로 묶은 가설의 묶음이다. 판정자마다 입도가 다르므로 따로 싣는다.\n")
    primary = rec["analysis"]["replicate_aggregation"]
    heads = ["판정자", "A", "B", "A 적격", "B 적격", "공통", "A 고유", "B 고유"]
    row = lambda r: [r["judge"], r["a"], r["b"], r["n_a"], r["n_b"], r["common"], r["only_a"], r["only_b"]]
    mark = "" if an.has_baseline() else " **기준선 없음 — 해석 불가.** (유효 실행이 2개 미만인 사례·비교군이 있다)"
    add(f"### 3.1 반복을 합친 집계{' (주 집계)' if primary == 'union' else ''} — 평가자 일치 {agree}\n")
    add(f"고유 수는 3.3의 기준선과 함께만 읽는다.{mark}\n")
    add(md_table(heads, [row(r) for r in an.union_table(agree)]))
    add(f"### 3.2 같은 집계 — 평가자 일치 {other}\n")
    add(md_table(heads, [row(r) for r in an.union_table(other)]))
    pairs = an.pair_table(agree)
    add(f"### 3.3 실행 쌍별 차이와 기준선{' (주 집계)' if primary == 'per_replicate' else ''}\n")
    add("두 실행 가운데 한쪽에만 있는 적격 관계의 수. **같은 비교군을 두 번 돌렸을 때의 차이가 기준선이다.** 비교군 사이의 차이가 "
        f"기준선과 비슷하면 방법의 차이라고 볼 근거가 없다. 제출한 가설이 많은 비교군은 차이도 커지므로 제출 수(7절)와 함께 본다.{mark}\n")
    add(md_table(["판정자", "종류", "A", "B", "쌍의 수", "서로 다른 관계", "공통 관계"],
                 [[r["judge"], r["kind"], r["a"], r["b"], r["pairs"], r["different"] if r["pairs"] else "계산 불가", r["common"]]
                  for r in an.pair_summary(pairs)]))
    harmed = [a for a in an.real if an.harmed(a)]
    add("### 3.4 중대한 해악 표시\n")
    add("표시된 가설은 적격 수에 넣지 않았다. 다른 차원의 판정이나 운영자 판단으로 되돌리지 않는다.\n")
    add(md_table(["가설", "비교군", "표시한 평가자", "표시하지 않은 평가자"],
                 [[hyp(an, a), an.map[a]["arm"], ", ".join(an.harmed(a)),
                   ", ".join(sorted(set(an.assessors) - set(an.harmed(a)))) or "없음"] for a in harmed])
        if harmed else "없음.\n")

    add("### 3.5 한쪽에만 있는 관계의 내역\n")
    add("한쪽에만 있는 적격 관계에는 두 가지가 섞여 있다. 상대 방법이 그 관계의 가설을 아예 내지 않은 것과, 냈지만 평가에서 적격이 되지 못한 것이다. "
        "뒤의 것은 발견의 차이가 아니라 평가의 차이다.\n")
    add(md_table(["판정자", "A", "B", "A 고유: B가 내지 않음", "A 고유: B도 냈으나 부적격", "B 고유: A가 내지 않음", "B 고유: A도 냈으나 부적격"],
                 [list(r.values()) for r in an.unique_split(agree)]))
    add(f"### 3.6 적대적 검토의 반증 표시를 {'반영하지 않았을 때' if an.use_adversarial else '반영해 뺐을 때'}\n")
    add(f"사전등록은 반증 표시가 있는 가설을 {'적격에서 뺀다' if an.use_adversarial else '빼지 않는다'}(3.1). 아래는 그 반대로 다뤘을 때다. "
        "적대적 검토자 한 사람의 표시가 결과를 얼마나 움직이는지 본다.\n")
    add(md_table(heads, [row(r) for r in an.flipped(agree)]))
    add("## 4. 운영자 판단을 반영한 결과 (민감도)\n")
    add("운영자는 맹검이 아니다. 아래는 3절의 결과를 대신하지 않는다.\n")
    variants = [("규칙(3.1과 같음)", False, ())]
    variants.append(("운영자 적격 판정 반영", True, ()))
    if an.judged:
        variants += [("운영자 판단 무효 실행 제외", False, tuple(an.judged)),
                     ("둘 다 반영", True, tuple(an.judged))]
    add(md_table(["경우", *heads], [[n, *row(r)] for n, op, sk in variants for r in an.union_table(agree, op, sk)]))
    diff = [a for a in an.real if an.eligible(a, agree) != an.eligible(a, agree, True)]
    add(f"규칙과 운영자의 적격 판정이 다른 가설: {len(diff)}개" + (" — " + ", ".join(hyp(an, a) for a in diff) if diff else "") + "\n")
    sup = Counter((an.map[i["anon_id"]]["arm"], e["supports"]) for o in an.operator for i in o["items"]
                  if i["anon_id"] in an.real for e in i["evidence_support"])
    if an.operator:
        add("운영자 근거 검토(인용이 주장을 뒷받침하는가):\n")
        add(md_table(["비교군", "yes", "partly", "no"], [[a, *(sup[(a, k)] for k in ("yes", "partly", "no"))] for a in exp.arms]))

    add("## 5. 차원별 판정 (합치지 않는다)\n")
    add("모든 판정은 **문서 근거 수준**이다. \"지지\"는 \"문서 근거상 지지\"를 뜻한다.\n")
    rubric = exp.spec(rec["rubric"])["body"]
    add(dist_table(an, rubric, an.real, lambda a: an.map[a]["arm"], "비교군"))
    paths = sorted({m["path"] for a in an.real for m in [an.map[a]] if m["path"]})
    if paths:
        add("### 5.1 추론 경로별\n")
        sel = [a for a in an.real if an.map[a]["path"]]
        add(md_table(["비교군", "경로", "가설", f"적격({agree})"],
                     [[arm, p, len(x), sum(an.eligible(a, agree) for a in x)] for arm in exp.arms for p in paths
                      if (x := [a for a in sel if (an.map[a]["arm"], an.map[a]["path"]) == (arm, p)])]))
        add(dist_table(an, rubric, sel, lambda a: f"{an.map[a]['arm']}/{an.map[a]['path']}", "비교군/경로"))
    add("### 5.2 평가자 사이의 불일치\n")
    dis = [(a, k, {s: an.verdicts(s, a)[k] for s in sorted(an.assessors)}) for a in an.real
           for k in [*rubric_keys(rubric), "novelty"]]
    dis = [d for d in dis if len(set(d[2].values())) > 1]
    add(md_table(["가설", "비교군", "차원", "판정"], [[hyp(an, a), an.map[a]["arm"], k, "; ".join(f"{s}: {x}" for s, x in d.items())]
                                            for a, k, d in dis]) if dis else "없음(또는 평가자가 한 명).\n")
    notes = [[hyp(an, a), d["type"], d["description"]] for a in an.real for d in an.adjudication[a]["disagreements"]]
    if notes:
        add("운영자의 불일치 분류:\n")
        add(md_table(["가설", "유형", "설명"], notes))
    add("### 5.3 적대적 검토\n")
    fc = Counter((an.map[a]["arm"], f["kind"]) for i in an.adversarial.values() for a in an.real for f in i[a]["findings"])
    rf = Counter(an.map[a]["arm"] for i in an.adversarial.values() for a in an.real if i[a]["refuted_flag"])
    fk = ("counterexample", "hidden_premise", "substitute", "economic_breakpoint", "harm")
    add(md_table(["비교군", *fk, "반증 표시"], [[a, *(fc[(a, k)] for k in fk), rf[a]] for a in exp.arms]))

    add("## 6. 평가가 출처에 끌렸는가\n")
    add(style_section(an, agree))

    add("## 7. 운영 기록\n")
    ops = {a: operations(an, a) for a in exp.arms}
    add(md_table(["항목", *exp.arms], [[k, *(ops[a][k] for a in exp.arms)] for k in next(iter(ops.values()))]))
    add("### 7.0 실행 프로파일의 값과 출처\n")
    add(profile_table(an))
    chg = [[e["subject"], exp.runs[e["subject"]]["arm"] if e["subject"] in exp.runs else "평가 패킷", ", ".join(e["data"]["paths"])]
           for e in v.of("packet.input_changed") if e["subject"] in exp.runs or e["subject"] == eid]
    add("### 7.1 입력이 바뀐 패킷과 실패한 시도\n")
    add(md_table(["대상", "비교군", "세션 중 바뀌거나 지워진 입력 파일"], chg) if chg else "바뀐 입력 없음.\n")
    fails = [[e["subject"], exp.runs[e["subject"]]["arm"], e["data"]["stage"], e["data"]["attempt"], e["data"]["reason"], e["data"]["note"]]
             for e in v.of("attempt.failed", "attempt.abandoned") if e["subject"] in exp.runs]
    add(md_table(["실행", "비교군", "단계", "시도", "사유", "설명"], fails) if fails else "실패한 시도 없음.\n")
    add("### 7.2 비교군 사이의 패킷 차이\n")
    add(packet_diff(an))
    add("### 7.3 다양성\n")
    add(diversity(an, agree))
    dev = [e for e in v.of("decision.recorded") if e["data"]["kind"] in ("deviation", "correction")
           and (e["data"]["target"].startswith(eid) or e["data"]["target"] in exp.runs)]
    add("### 7.4 일탈과 정정\n")
    add(md_table(["기록", "종류", "대상", "내용"], [[e["subject"], e["data"]["kind"], e["data"]["target"],
                                             v.json(f"decisions/{e['subject']}.json")["text"]] for e in dev]) if dev else "없음.\n")
    controls = sorted(a for a, m in an.map.items() if m["control"])
    if controls:
        add("### 7.5 보정용 카드\n")
        add("집계에서 모두 뺐다.\n")
        add(control_table(an, controls))
    add("### 7.6 평가 과정\n")
    add(eval_process(an))
    if rec["kind"] == "confirmatory":
        add("## 8. 사전등록한 판정 규칙\n")
        add(confirmatory(an, agree))
    else:
        add("## 8. 판정\n\n탐색적 실험이므로 결과 판정을 싣지 않는다.\n")
    return an, "\n".join(S), pairs


def hyp(an, anon):
    m = an.map[anon]
    return f"{m['run_id']}#{m['local_id']}"


def dist_table(an, rubric, anons, key, name):
    groups = sorted({key(a) for a in anons})
    rows = []
    for k in [*rubric_keys(rubric), "novelty"]:
        values = [n["value"] for n in rubric["novelty_values"]] if k == "novelty" else rubric["verdicts"]
        for g in groups:
            c = Counter(an.verdicts(s, a)[k] for s in an.assessors for a in anons if key(a) == g)
            rows.append([k, g, "; ".join(f"{x} {c[x]}" for x in values if c[x]) or "—"])
    return md_table(["차원", name, "판정 수(평가자 합산 건수)"], rows)


def card_length(card):
    return len(card["title"]) + sum(map(len, card["body"].values())) + sum(map(len, card["human_social_impact"].values())) \
        + sum(len(c["text"]) for c in card["claims"])


def style_section(an, agree):
    out = ["모든 판정 분포를 카드의 길이와 주장 수로 나눠 본다. 구간에 따라 크게 다르면 평가가 내용이 아니라 분량에 끌렸을 수 있다.\n"]
    rubric = an.exp.spec(an.rec["rubric"])["body"]
    for name, f in (("카드 길이(글자)", lambda a: card_length(an.cards[a])), ("주장 수", lambda a: len(an.cards[a]["claims"]))):
        if an.real:
            m = median(f(a) for a in an.real)
            rows = []
            for label, test in ((f"{fmt(m)} 이하", lambda a: f(a) <= m), (f"{fmt(m)} 초과", lambda a: f(a) > m)):
                for arm in an.exp.arms:
                    x = [a for a in an.real if test(a) and an.map[a]["arm"] == arm]
                    rows.append([label, arm, len(x), sum(an.eligible(a, agree) for a in x)])
            out.append(md_table([name, "비교군", "가설", f"적격({agree})"], rows))
            out.append(dist_table(an, rubric, an.real, lambda a: f"{an.map[a]['arm']} / {fmt(m)} {'이하' if f(a) <= m else '초과'}", f"비교군 / {name}"))
    if an.flagged:
        out.append(f"본문에 고유 식별자가 표시된 카드 {len(an.flagged)}장을 뺀 집계(3.1과 비교한다):\n")
        out.append(md_table(["판정자", "A", "B", "A 적격", "B 적격", "공통", "A 고유", "B 고유"],
                            [list(r.values()) for r in an.union_table(agree, drop=an.flagged)]))
    else:
        out.append("본문에 고유 식별자가 표시된 카드는 없다.\n")
    if an.rec["identifiability_probe"]:
        rows = []
        for s, p in sorted(an.partitions.items()):
            g1 = set(p["group_1"])
            labels, groups = [an.map[a]["arm"] for a in an.real], [a in g1 for a in an.real]
            x = adjusted_rand(labels, groups)
            ci = ari_chance(labels, groups, sha256(f"{an.exp.id}|{s}".encode())) if x is not None else None
            rows.append([s, "계산 불가" if x is None else f"{float(x):.2f}",
                         f"{float(ci[0]):.2f} ~ {float(ci[1]):.2f}" if ci else "—"])
        out.append("**출처 식별 가능성의 하한.** 평가자가 카드를 두 묶음으로 나눈 결과와 실제 비교군의 조정 랜드 지수"
                   "(1이면 완전히 일치). 우연 범위 안이면 우연과 구별되지 않는다."
                   + (" 비교군이 셋 이상이면 두 묶음으로는 1에 이를 수 없다." if len(an.exp.arms) > 2 else "") + "\n")
        out.append(md_table(["평가자", "조정 랜드 지수", "비교군을 무작위로 섞었을 때의 95% 범위"], rows))
        out.append("**낮은 값은 편향이 없다는 뜻이 아니다.** 평가자가 출처를 의식하지 못해도 특정 문체나 구조를 선호할 수 있다.\n")
    return "\n".join(out) or "가설이 없다.\n"


def minutes(a, b):
    return (datetime.fromisoformat(b["ts"]) - datetime.fromisoformat(a["ts"])).total_seconds() / 60


def checked(rejections):
    """내용을 검사받고 거부된 제출. 파일이 너무 크다거나 상태가 맞지 않아 돌려보낸 명령은 세지 않는다."""
    return [e for e in rejections if e["data"].get("token")]


def extra_input(e):
    return str(e["data"]["profile"]["extra_input"]["value"]).strip().lower() not in ("false", "0", "없음", "no", "")


def mismatches(accepted):
    """제출 때 보고한 도구·판본·모델·추론 강도 가운데 사전등록과 다른 것 {항목: 제출 수}"""
    return Counter(k for e in accepted for k in e["data"].get("profile_mismatch", ["model"] if e["data"].get("model_mismatch") else []))


def operations(an, arm):
    v, exp = an.v, an.exp
    runs = [r for r in exp.runs if exp.runs[r]["arm"] == arm]
    ev = lambda *k: [e for e in v.of(*k) if e["subject"] in runs]
    issued, acc = ev("packet.issued"), ev("submission.accepted")
    end = {e["data"]["token"]: e for e in ev("submission.accepted", "attempt.failed", "attempt.abandoned")}
    mins = [minutes(i, end[i["data"]["token"]]) for i in issued if i["data"]["token"] in end]
    finals = {r: submission_of(exp, r) for r in an.runs_of(arm)}
    bad = sum(r in an.mechanical and r not in an.failed for r in runs)
    gen = Counter()
    for e in acc:
        gen[e["data"]["stage"]] += e["data"]["generated"]
    out = [x for e in acc for x in ([len(e["data"]["changed_outside"])] if e["data"]["changed_outside"] is not None else ["비교 불가"])]
    a = exp.arms[arm]
    refs = {a["procedure"], *(s["instruction"] for s in exp.stages(arm)), *(r for s in exp.stages(arm) for r in s["specs"])}
    ids = {r.split("@")[0] for r in refs}
    rev = sum(1 for e in v.of("spec.registered") if e["data"]["id"] in ids and e["seq"] < exp.ev["seq"]) - len(ids)
    warn = Counter(w["code"] for e in acc for w in e["data"]["warnings"])
    return {
        "실행(유효/기계 판정 무효/실패)": f"{len(finals)}/{bad}/{sum(r in an.failed for r in runs)}",
        "발급한 패킷": len(issued), "발급~접수 시간 합(분, 관측)": fmt(round(sum(mins), 1)),
        "자원 한도(실행당)": f"세션 {a['budget']['sessions_max']}, {a['budget']['minutes_max']}분",
        "거부된 제출": len(checked(ev("submission.rejected"))), "실패·중단한 시도": len(ev("attempt.failed", "attempt.abandoned")),
        "공급자 안전장치의 중단": sum(e["data"]["reason"] == "provider_safeguard" for e in ev("attempt.failed")),
        "사전등록과 다른 프로파일(보고 기준, 제출 수)": "; ".join(f"{k} {n}" for k, n in sorted(mismatches(acc).items())) or 0,
        "지적 밖 변경(재제출)": sum(x for x in out if isinstance(x, int)) if "비교 불가" not in out else
        f"{sum(x for x in out if isinstance(x, int))} + 비교 불가 {out.count('비교 불가')}건",
        "경고: 본문의 고유 식별자": warn["identifier_in_body"], "경고: 주장에 없는 수치": warn["number_not_in_claims"],
        "경고: 반대 근거·미확인 없음": warn["no_counter_or_unknown"],
        "생성한 전체 후보(자기 보고, 단계별)": "; ".join(f"{k} {n}" for k, n in sorted(gen.items()) if n) or 0,
        "제출된 가설": sum(len(s["hypotheses"]) for s in finals.values()),
        "세션 기록 첨부": f"{sum(1 for e in acc if any('/session/' in f for f in e['files']))}/{len(acc)}",
        "명세 개정 횟수(사전등록까지)": rev, "지시문 작성자": a["instruction_author"]}


def profile_table(an):
    """관측·자기 보고·미확인 값을 모두 싣는다(FR-80)."""
    rows = {}
    for e in an.v.of("submission.accepted"):
        if e["subject"] in an.exp.runs:
            for k, x in e["data"]["profile"].items():
                rows.setdefault((k, an.exp.runs[e["subject"]]["arm"], x["source"], str(x["value"])), []).append(
                    f"{e['subject']}/{e['data']['stage']}")
    return md_table(["항목", "비교군", "출처", "값", "제출"], [[*k, f"{len(x)}건" if len(x) > 4 else ", ".join(x)] for k, x in sorted(rows.items())])


def packet_diff(an):
    v, exp, rows = an.v, an.exp, []
    for case in exp.ev["data"]["cases"]:
        seen = {}
        for arm in exp.arms:
            seen[arm] = {}
            for e in v.of("packet.issued"):
                r = exp.runs.get(e["subject"])
                if r and (r["arm"], r["case_id"]) == (arm, case):
                    for f, h in e["data"]["packet_files"].items():
                        seen[arm].setdefault(f, set()).add(h)
        for a, b in itertools.combinations(exp.arms, 2):
            x, y = seen[a], seen[b]
            evid = lambda d: {f: sorted(h) for f, h in d.items() if f.startswith("in/evidence/")}
            rows.append([case, f"{a} / {b}", "같음" if evid(x) == evid(y) else "**다름**", ", ".join(sorted(set(x) - set(y))) or "없음",
                         ", ".join(sorted(set(y) - set(x))) or "없음", ", ".join(sorted(f for f in set(x) & set(y) if x[f] != y[f])) or "없음"])
    return md_table(["사례", "A / B", "자료", "A에만 있는 파일", "B에만 있는 파일", "내용이 다른 파일"], rows)


def diversity(an, agree):
    how = an.rec["analysis"]["diversity"]
    if how == "undefined":
        return "다양성: 미정의(사전등록에서 정하지 않았다).\n"
    if how == "cluster_count":
        return md_table(["판정자", "비교군", "적격 관계의 수"], [[j, a, len(an.relations(j, an.runs_of(a), agree))]
                                                    for j in sorted(an.judges) for a in an.exp.arms])
    c = Counter((an.map[a]["arm"], an.map[a]["path"] or "표시 없음") for a in an.real if an.eligible(a, agree))
    return md_table(["비교군", "경로", "적격 가설"], [[*k, n] for k, n in sorted(c.items())])


def control_table(an, controls):
    rows = []
    for a in controls:
        k = an.map[a]["control"]
        if k["kind"] == "duplicate":
            twin = next((x for x in an.real if hyp(an, x) == k["duplicate_of"]), None)
            got = "; ".join(f"{j}: " + ("묶음" if any({a, twin} <= set(c["members"]) for c in cl) else "따로 둠")
                            for j, cl in sorted(an.judges.items())) if twin else "원본을 찾지 못함"
        else:
            got = "; ".join(f"{s}: " + ", ".join(f"{d}={x}" for d, x in an.verdicts(s, a).items()) for s in sorted(an.assessors))
        rows.append([a, k["kind"], k["duplicate_of"] or "—", got])
    return md_table(["카드", "종류", "원본", "결과"], rows)


def confirmatory(an, agree):
    c = an.rec["confirmatory"]
    r, tail = c["decision_rule"], f"\n음성 결과의 의미(사전 서술): {c['null_result_meaning']}\n"
    if r["type"] == "narrative":
        ds = [an.v.json(f"decisions/{e['subject']}.json") for e in an.v.of("decision.recorded")
              if e["data"]["kind"] == "result_judgment" and e["data"]["target"] == an.exp.id]
        got = "\n".join(f"- {d['decision_id']}: {d['text']} (사유: {d['rationale']}, 작성자: {d['declared_by']})" for d in ds)
        return (f"규칙(서술): {r['text']}\n\nWorkbench는 서술 규칙을 적용하지 않는다. 아래는 운영자의 판정이며 운영자는 맹검이 아니다.\n\n"
                f"{got or '아직 없다. `mwb decide --kind result_judgment`로 남긴다.'}\n{tail}")
    nets = {}
    for t in an.union_table(agree):
        if {t["a"], t["b"]} == {r["arm"], r["versus"]}:
            nets[t["judge"]] = (t["n_a"] - t["n_b"]) * (1 if t["a"] == r["arm"] else -1)
    if all(x >= r["supported_if_at_least"] for x in nets.values()):
        out = "Supported"
    elif all(x <= r["contradicted_if_at_most"] for x in nets.values()):
        out = "Contradicted"
    else:
        out = "Inconclusive"
    if not an.has_baseline():
        tail = "\n**기준선이 없다.** 같은 방법을 반복했을 때의 차이를 모르는 채 나온 판정이다.\n" + tail
    counts = ", ".join(f"{a} {len(an.runs_of(a))}" for a in (r["arm"], r["versus"]))
    tail = f"\n집계에 들어간 유효 실행: {counts}. 수가 다르면 순차이에 실행 수의 효과가 섞인다.\n" + tail
    return (f"규칙: {r['arm']}의 적격 관계 수 − {r['versus']}의 적격 관계 수가 모든 군집 판정자에게서 {r['supported_if_at_least']} 이상이면 "
            f"Supported, {r['contradicted_if_at_most']} 이하이면 Contradicted, 그 밖에는 Inconclusive.\n\n"
            f"값: {', '.join(f'{j} {n}' for j, n in sorted(nets.items()))} → **{out}** (사전등록 규칙의 기계적 적용 결과)\n{tail}")


def judges_of(an):
    """[(역할, 사전등록한 주체, 기록을 냈는가)]"""
    done = {(e["data"]["role"], e["data"]["slot"]) for e in an.exp.evals()}
    return [(role, s, (role, s["slot"]) in done) for role, key in PREREG_KEY.items() for s in an.rec["roles"][key]]


def eval_process(an):
    """역할마다 몇 번 발급하고 버리고 거부했는가, 실제로 무엇이 평가했는가."""
    v, exp, rows = an.v, an.exp, []
    slots = [(r, s["slot"]) for r, s, _ in judges_of(an)] + [("operator_review", "operator")] * an.rec["roles"]["operator_review"]
    for role, slot in slots:
        mine = lambda kind: [e for e in v.of(kind, subject=exp.id) if (e["data"].get("role"), e["data"].get("slot")) == (role, slot)]
        why = Counter(e["data"]["reason"] for e in mine("evalattempt.closed"))
        got = mine("evalrecord.accepted")
        who = got[0]["data"].get("profile") if got else None
        rows.append([role, slot, len(mine("evalpacket.issued")), ", ".join(f"{k} {n}" for k, n in sorted(why.items())) or "없음",
                     len(mine("evalrecord.rejected")), "수락" if got else "**제출 안 함**",
                     f"{who['model']['value']} ({who['model']['source']})" if who else ("운영자" if role == "operator_review" else "보고 없음")])
    return md_table(["역할", "주체", "발급", "버린 세션(사유)", "거부된 기록", "결과", "보고한 모델"], rows)


WHO = {"operator": "운영자", "ai_session": "AI 세션", "external": "외부 사람", None: "기록 없음"}


def chosen(an, metas):
    """누가 자료를 찾았고 어떤 후보를 왜 거절했는가(D-15)."""
    v, exp = an.v, an.exp
    by = Counter(m.get("found_by", {}).get("kind") for m in metas)
    ai_need = sum(1 for m in metas if m["collection_track"] == "need" and m.get("found_by", {}).get("kind") == "ai_session")
    need = sum(1 for m in metas if m["collection_track"] == "need")
    out = ["자료를 찾은 주체: " + ", ".join(f"{WHO[k]} {by[k]}건" for k in ("operator", "ai_session", None) if by[k])
           + (f"(필요 자료 {need}건 가운데 {ai_need}건)" if by["ai_session"] else "") + ". "
           + f"운영자가 출처를 열어 보지 않은 자료 {sum(m.get('origin_checked') == 'not_opened' for m in metas)}건."]
    no = [e for e in v.of("decision.recorded") if e["data"]["kind"] == "candidate_rejected" and e["data"]["target"] in exp.ev["data"]["cases"]]
    early = Counter(e["data"]["rule"] for e in no if e["seq"] < exp.ev["seq"])
    if no:
        out.append(f"사전등록 전에 거절한 후보 {sum(early.values())}건(" + ", ".join(f"{name} {early[k]}" for k, name in REJECT_REASONS.items() if early[k])
                   + f"). 사전등록 뒤에 거절한 후보 {len(no) - sum(early.values())}건."
                   + (" **‘그 밖’의 이유로 거절한 후보가 있다. 대상 기업에 맞는지로 골랐다면 답이 자료에 섞인다.**" if early["other"] else ""))
    return out


def drafted(an):
    """사전등록의 초안을 누가 썼고 운영자가 무엇을 바꾸고 승인했는가(D-20)."""
    v, exp, d = an.v, an.exp, an.rec.get("draft")
    if not d:
        return ["사전등록 초안을 쓴 주체: 기록 없음(이 기록을 남기기 전의 실험)."]
    ok = [k for k in key_items(an.rec) if decided(v, "prereg_item_approval", f"{exp.ref}#{k}")]
    out = [f"사전등록 초안을 쓴 주체: {WHO[d['author']['kind']]}({d['author']['note']}). 운영자가 바꾼 항목: "
           + (", ".join(f"{c['item']}({c['note']})" for c in d["operator_changes"]) or "없음") + ". 하나씩 승인한 항목: " + (", ".join(ok) or "없음") + "."]
    rv = d.get("reviews", [])
    out.append("초안을 따로 검토한 주체: " + ("; ".join(
        f"{WHO[r['by']['kind']]}({r['by']['note']}{', 다른 검토를 본 뒤에 검토함' if r['saw_other_reviews'] else ''}) — {r['result']}" for r in rv) or "없음") + ".")
    if d["author"]["kind"] == "ai_session" and not rv:
        out.append("**AI 세션이 쓴 초안을 다른 주체가 검토하지 않았다.**")
    if d["session_also_generates_or_evaluates"]:
        out.append("**초안을 쓴 세션이 이 실험의 가설 생성이나 평가에도 쓰였다.** 조건을 정한 쪽과 결과를 낸 쪽이 나뉘지 않았다.")
    if d["author_saw_results_of_these_cases"]:
        out.append("**초안을 쓴 주체가 이 사례들의 앞선 결과를 본 뒤에 조건을 정했다.**")
    return out


def limitations(an):
    """07 §8.4의 고정 한계 문구를 이 실험의 값으로 채운다."""
    v, exp, rec = an.v, an.exp, an.rec
    panel = judges_of(an)
    gave = [s for _, s, done in panel if done]  # 사전등록한 주체가 아니라 실제로 기록을 낸 주체만 적는다
    fam = sorted({s["model_family"] for s in gave})
    same = sorted(s["slot"] for s in gave if s["same_family_as_generator"])
    ext = any(s["kind"] == "external" for s in gave)
    absent = [f"{r}:{s['slot']}" for r, s, done in panel if not done]
    dropped = len(v.of("evalattempt.closed", subject=exp.id))
    acc = [e for e in v.of("submission.accepted") if e["subject"] in exp.runs]
    src = Counter(x["source"] for e in acc for x in e["data"]["profile"].values())
    logs = sum(1 for e in acc if any("/session/" in f for f in e["files"]))
    media = sorted({e["data"]["medium"] for e in v.of("anchor.declared") if e["data"]["head_seq"] >= exp.ev["seq"]})
    wb = {e["wb"]["code_sha256"] for e in v.events if e["subject"] in exp.runs or e["subject"] == exp.id} | {code_sha()}
    used = [s for b in exp.ev["data"]["bundles"] for s in v.last("bundle.frozen", subject=b)["data"]["sources"]]
    gone = [s for s in used if any(e["data"]["kind"] == "source_deletion" and e["data"]["target"] == s for e in v.of("decision.recorded"))]
    metas = [v.json(f"evidence/{s}/meta.json") for s in used if s not in gone]
    knew = sum(m["collector_knew_firm"] for m in metas if m["collection_track"] == "need")
    need = sum(1 for m in metas if m["collection_track"] == "need")
    nofid = sum(m["snapshot"]["fidelity_check"].strip().startswith("대조 안 함") for m in metas)
    count = lambda *k: Counter(exp.runs[e["subject"]]["arm"] for e in v.of(*k) if e["subject"] in exp.runs)
    per = lambda c: ", ".join(f"{a} {c[a]}" for a in exp.arms)
    L = []
    L += drafted(an)
    if rec["kind"] == "exploratory":
        L.append(f"**이 규모(기업 {len(rec['cases'])}개, 운영자 1인, 평가자 계열 {len(fam)}개)에서 정당하게 말할 수 있는 것은 실행 가능성, 비용, 오류 유형, "
                 "반복 간 변동의 크기다. 추가성의 유무는 이 규모에서 어느 방향으로도 결론지을 수 없다.**")
    for a in rec["arms"]:
        if a["role"] == "baseline":
            L.append(f"기준군 {a['label']}이 05 §5.1의 B2와 다른 점: {a['differs_from_b2']}. 지시문 작성자: {a['instruction_author']}. "
                     "정의보다 약한 기준군이면 이 결과는 강한 범용 AI 대비 추가성의 증거가 아니다.")
    L.append(f"자료 묶음의 구성 규칙: {rec['bundle_composition_rule']}. 필요 자료 {need}건 가운데 {knew}건은 수집자가 대상 기업을 알고 모았다.")
    L += chosen(an, metas)
    if rec["condition"] == "fixed_information":
        L.append("Fixed Information 조건이다. 양방향 발견은 방법의 일부로 시험되지 않았고 관측 전략의 기여는 포함되지 않는다.")
    L += ["공통 가설 양식과 평가 차원이 MUTATION에서 왔다. 편향은 양방향이며 순효과의 방향은 모른다. 표현 체계의 기여는 분리되지 않는다.",
          "사용한 연산 조합은 방법론 전체가 아니다. 이 문장은 양성 결과와 음성 결과에 똑같이 적용된다.",
          f"평가 주체의 모델 계열: {', '.join(fam)}. 생성 모델과 같은 계열: {', '.join(same) or '없음'}. 외부 평가: {'있음' if ext else '없음'}. "
          "내부 평가 결과는 잠정이다. 모든 판정은 문서 근거 수준이며 기업 내 신규성, 실제 역량, 수요에 관한 증거가 아니다.",
          *([f"**기록을 내지 않은 평가 주체: {', '.join(absent) or '없음'}. 결과를 내지 않고 버린 평가 세션 {dropped}개.** 어떤 평가를 남길지 골랐을 수 있다(7.6절)."]
            if absent or dropped else []),
          "운영자는 맹검이 아니다. 운영자 판단이 들어간 결과는 4절에 따로 싣는다.",
          "같은 비교군을 반복했을 때의 차이(3.3의 기준선) 없이 비교군 간 고유 발견 수를 해석하지 않는다."
          + ("" if an.has_baseline() else " **이 실험에는 기준선이 없다.**"),
          f"실행 프로파일의 값: 관측 {src['observed']}, 자기 보고 {src['self-reported']}, 미확인 {src['unknown']}. 세션 기록 첨부 {logs}/{len(acc)}. "
          "세션 안에서 일어난 일은 확인되지 않았다.",
          f"사전등록의 선후 관계는 운영자가 남긴 고정점에 의존한다. 선언된 고정점: {', '.join(media) or '없음'}. 실제로 남겼는지는 확인하지 못한다.",
          f"스냅샷을 원본과 대조하지 않은 자료: {nofid}/{len(metas)}건.",
          f"비교군별 건수 — 시도 실패·중단: {per(count('attempt.failed', 'attempt.abandoned'))} / 제출 거부: {per(Counter(exp.runs[e['subject']]['arm'] for e in checked(v.of('submission.rejected')) if e['subject'] in exp.runs))}. 나머지는 7절.",
          f"실험 중 Workbench 코드 변경: {'있음' if len(wb | {rec['workbench']['code_sha256']}) > 1 else '없음'}."]
    if gone:
        L.append(f"실험 뒤 삭제된 자료: {', '.join(gone)}. 위의 자료 건수에서 빠졌고 인용을 다시 확인할 수 없다.")
    moved = {a: mismatches([e for e in acc if exp.runs[e["subject"]]["arm"] == a]) for a in exp.arms}
    changed = "; ".join(f"{a}: " + (", ".join(f"{k} {n}" for k, n in sorted(c.items())) or "없음") for a, c in moved.items())
    stops = Counter(exp.runs[e["subject"]]["arm"] for e in v.of("attempt.failed") if e["subject"] in exp.runs
                    and e["data"]["reason"] == "provider_safeguard")
    if stops or any(moved.values()):
        L.append(f"**공급자의 안전장치 중단: {per(stops)} / 사전등록과 다른 프로파일의 제출 수 — {changed}.** 비교군마다 다르면 결과의 차이가 방법이 아니라 "
                 "중단이나 모델·도구의 차이일 수 있다.")
    blind = {a: Counter(k for e in acc if exp.runs[e["subject"]]["arm"] == a for k in e["data"].get("profile_unknown", [])) for a in exp.arms}
    if any(blind.values()):
        L.append("사전등록과 같은지 확인하지 못한 프로파일 — " + "; ".join(
            f"{a}: " + (", ".join(f"{k} {n}" for k, n in sorted(c.items())) or "없음") for a, c in blind.items()) + ". 다른 값이었을 수 있다.")
    said = Counter(exp.runs[e["subject"]]["arm"] for e in acc if extra_input(e))
    if said:
        L.append(f"**지시문 외 입력이 있었다고 보고한 제출 — {per(said)}.** 비교군의 조건이 달라졌을 수 있다.")
    L += ["알려진 미통제 요소: " + x for x in rec["narrative"]["known_uncontrolled"]]
    return L


def to_csv(head, rows, note=None):
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    if note:
        w.writerow(["# " + note])
    w.writerow(head)
    w.writerows(rows)
    return f.getvalue().encode("utf-8")


def generate(v, eid):
    an, text, pairs = build(v, eid)
    rubric = rubric_keys(an.exp.spec(an.rec["rubric"])["body"]) + ["novelty"]
    out = {"report.md": text.encode("utf-8"),
           "cards.csv": to_csv(["anon_id", "run_id", "local_id", "arm", "case_id", "replicate", "path", "run_valid", "eligible_all", "eligible_any",
                                "operator_eligible", "serious_harm", "length", "claims"],
                               [[a, m["run_id"], m["local_id"], m["arm"], m["case_id"], m["replicate"], m["path"] or "", int(m["run_id"] in an.valid),
                                 *(int(an.eligible(a, g)) for g in ("all", "any")), int(an.adjudication[a]["operator_eligible"]),
                                 int(bool(an.harmed(a))), card_length(an.cards[a]), len(an.cards[a]["claims"])]
                                for a in an.every for m in [an.map[a]]], NOT_INDEPENDENT),
           "verdicts.csv": to_csv(["anon_id", "arm", "run_valid", "assessor", "dimension", "verdict"],
                                  [[a, an.map[a]["arm"], int(a in an.real), s, k, an.verdicts(s, a)[k]] for a in an.every for s in sorted(an.assessors)
                                   for k in rubric], NOT_INDEPENDENT),
           "pairs.csv": to_csv(list(pairs[0]) if pairs else ["judge"], [list(r.values()) for r in pairs]),
           "summary.json": pretty({"experiment": an.exp.ref, "test_data": an.exp.ev["data"]["test_data"],
                                   "union": {g: an.union_table(g) for g in ("all", "any")},
                                   "union_operator": an.union_table(an.rec["eligibility"]["assessor_agreement"], True),
                                   "pairs": an.pair_summary(pairs), "has_baseline": an.has_baseline(), "unique_split": an.unique_split(an.rec["eligibility"]["assessor_agreement"]),
                                   "union_adversarial_flipped": an.flipped(an.rec["eligibility"]["assessor_agreement"])}),
           **cards_md(an)}
    folder = v.root / "derived" / eid
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in out.items():
        (folder / name).write_bytes(data)
    v.commit("report.generated", eid, {"outputs": {n: sha256(d) for n, d in out.items()}})
    return folder


def cards_md(an):
    """사람이 읽는 가설 카드(F-19)."""
    S = ["# 가설 카드 (파생물)\n"]
    for a in an.real:
        c, m = an.cards[a], an.map[a]
        S.append(f"## {hyp(an, a)} — {c['title']}\n\n비교군 {m['arm']}, 경로 {m['path'] or '표시 없음'}, 카드 {a}\n")
        S += [f"- **{k}**: {x}" for k, x in {**c["body"], **c["human_social_impact"]}.items()]
        S.append("")
        S.append(md_table(["주장", "유형", "내용", "근거"], [[x["claim_id"], x["type"], x["text"],
                                                    "; ".join(f"{e['source_id']}: “{e['quote']}”" for e in x["evidence"])] for x in c["claims"]]))
    return {"hypotheses.md": "\n".join(S).encode("utf-8")}
