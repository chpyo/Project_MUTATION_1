"""제출·기록의 계약 검사. 형식·참조·유형 규칙만 본다. 내용의 타당성은 보지 않는다.
오류 메시지에 자료나 제출물의 원문을 싣지 않는다(FR-11)."""
import json
import re
import unicodedata
from pathlib import Path

from jsonschema import Draft202012Validator

LATIN = "A-Za-z0-9"


class Contracts:
    def __init__(self, folder):
        self.folder = Path(folder)
        self._cache = {}

    def validator(self, name):
        if name not in self._cache:
            p = self.folder / f"{name}.schema.json"
            schema = json.loads(p.read_bytes())
            Draft202012Validator.check_schema(schema)
            self._cache[name] = Draft202012Validator(schema)
        return self._cache[name]

    def errors(self, name, obj):
        out = []
        for e in sorted(self.validator(name).iter_errors(obj), key=lambda e: [str(x) for x in e.absolute_path]):
            out += [x for x in _explain(e) if x not in out]
        return out


def ptr(*parts):
    return "/" + "/".join(str(p) for p in parts)


def err(code, pointer, message):
    return {"code": code, "pointer": pointer, "message": message}


def _explain(e):
    at = ptr(*e.absolute_path) if e.absolute_path else "/"
    v = e.validator
    if v == "required":
        return [err("missing", at, f"빠진 항목: {k}") for k in e.validator_value if k not in e.instance]
    if v == "additionalProperties" and isinstance(e.instance, dict):
        extra = [k for k in e.instance if k not in e.schema.get("properties", {})]
        names = ", ".join(re.sub(r"[^\w.-]", "?", k)[:30] for k in extra[:5])
        return [err("unexpected", at, f"계약에 없는 항목: {names}")]
    if v == "pattern" and e.validator_value == r"\S":
        return [err("blank", at, "비어 있다. 해당하는 것이 없으면 '없음'이라고 적는다")]
    rule = {"type": f"형식은 {e.validator_value}여야 한다", "enum": f"허용 값: {e.validator_value}",
            "const": f"값은 {e.validator_value!r}여야 한다", "pattern": f"형태가 {e.validator_value}와 맞지 않는다",
            "minLength": "비어 있다", "minItems": f"항목이 {e.validator_value}개 이상이어야 한다",
            "minimum": f"{e.validator_value} 이상이어야 한다", "minProperties": "비어 있다",
            "not": "이 종류에는 쓸 수 없는 항목이 있다", "oneOf": "허용된 형태 가운데 하나여야 한다"}
    return [err(v, at, rule.get(v, f"계약 위반({v})"))]


# ---------------------------------------------------------------- 인용과 식별자
def quote_normalize(text, rule):
    chars = "".join(re.escape(chr(int(c[2:], 16))) for c in rule["collapse_to_space"])
    text = re.sub(f"[{chars}]+", " ", unicodedata.normalize(rule["unicode_form"], text)).strip()
    if rule.get("spaces") == "ignore_unless_between_digits":  # PDF는 낱말을 아무 데서나 자른다(ADR-0013)
        text = re.sub(r"(?<!\d) | (?!\d)", "", text)
    if rule.get("spaces") == "ignore_unless_numeric":  # "2. 5"와 "2.5", "3 -5"와 "3-5"를 구분한다(ADR-0014)
        text = re.sub(r"(?<![\d.,-]) | (?![\d.,-])", "", text)
    return text


def quote_found(snapshot, quote, rule):
    q, s = quote_normalize(quote, rule), quote_normalize(snapshot, rule)
    if len(q) < rule["min_chars"]:
        return False
    at = s.find(q)
    while at >= 0:
        if rule.get("number_edges") != "whole" or not _cuts_number(s, at, at + len(q)):
            return True
        at = s.find(q, at + 1)
    return False


def _cuts_number(s, a, b):
    """s[a:b]의 양 끝이 숫자 한가운데이거나 음수 부호를 떼어 냈는가(ADR-0014). "15%"에서 "5%", "12,300"에서 "300"."""
    left = re.search(r"(\d[.,]?|[-\u2212\u25b3\u25b2])$", s[max(0, a - 2):a]) and re.match(r"\d", s[a:])
    left = left or (s[a - 1:a].isdigit() and re.match(r"[.,]\d", s[a:b]))
    right = re.search(r"\d$", s[a:b]) and re.match(r"[.,]?\d", s[b:])
    return bool(left or right or (re.search(r"\d[.,]$", s[a:b]) and s[b:b + 1].isdigit()))


def identifier_hit(entry, text):
    if entry["type"] == "phrase":
        return entry["value"] in text
    pat = entry["value"] if entry["type"] == "pattern" else re.escape(entry["value"])
    return re.search(f"(?<![{LATIN}])(?:{pat})(?![{LATIN}])", text, re.I) is not None


def identifier_scan(entries, text):
    return [e["value"] for e in entries if identifier_hit(e, text)]


# ---------------------------------------------------------------- 주장과 근거
def check_claims(claims, at, snapshots, rule):
    errs, ids = [], [c["claim_id"] for c in claims]
    for i in {x for x in ids if ids.count(x) > 1}:
        errs.append(err("duplicate_id", at, f"주장 ID 중복: {i}"))
    graph = {}
    for n, c in enumerate(claims):
        p, ev, pre = f"{at}/{n}", c.get("evidence", []), c.get("premises", [])
        graph[c["claim_id"]] = pre
        if c["type"] in ("observed", "counter") and not ev:
            errs.append(err("evidence_required", p, f"{c['claim_id']}: {c['type']} 주장에는 근거가 있어야 한다"))
        if c["type"] == "inferred" and not pre:
            errs.append(err("premise_required", p, f"{c['claim_id']}: inferred 주장에는 전제가 있어야 한다"))
        if c["type"] in ("assumed", "unknown") and ev:
            errs.append(err("evidence_forbidden", p, f"{c['claim_id']}: {c['type']} 주장에는 근거를 붙일 수 없다"))
        for x in pre:
            if x not in ids:
                errs.append(err("premise_unknown", p + "/premises", f"{c['claim_id']}: 전제 주장이 없다"))
        for k, e in enumerate(ev):
            errs += check_citation(e, f"{p}/evidence/{k}", snapshots, rule, c["claim_id"])
    left = {k: {p for p in pre if p in graph} for k, pre in graph.items()}
    while ready := [k for k, pre in left.items() if not pre & set(left)]:
        for k in ready:
            del left[k]
    if left:
        errs.append(err("premise_cycle", at, "전제가 순환한다"))
    return errs


def check_citation(e, at, snapshots, rule, label):
    if e["source_id"] not in snapshots:
        return [err("source_unknown", at + "/source_id", f"{label}: 묶음에 없는 자료 {e['source_id']}")]
    if len(quote_normalize(e["quote"], rule)) < rule["min_chars"]:
        return [err("quote_short", at + "/quote", f"{label}: 인용문이 {rule['min_chars']}자보다 짧다")]
    if not quote_found(snapshots[e["source_id"]], e["quote"], rule):
        return [err("quote_not_found", at + "/quote",
                    f"{label}: 인용문이 {e['source_id']} 스냅샷에 없다. 한 글자도 바꾸지 말고 옮겨야 한다")]
    return []


def _fields(values, spec, at):
    errs, want = [], {f["id"]: f for f in spec}
    for k in want:
        if k not in values:
            errs.append(err("missing", at, f"빠진 항목: {k}"))
        elif len(values[k]) > want[k]["max_chars"]:
            errs.append(err("too_long", f"{at}/{k}", f"{want[k]['max_chars']}자를 넘는다"))
    if set(values) - set(want):
        errs.append(err("unexpected", at, "가설 양식에 없는 항목이 있다"))
    return errs


def card_text(h):
    """평가 카드에 보이는 모든 글."""
    return "\n".join([body_text(h), *(e["quote"] for c in h["claims"] for e in c.get("evidence", []))])


def check_hypothesis_content(h, at, form, snapshots, rule, run_ids):
    errs = _fields(h["body"], form["fields"], at + "/body")
    errs += _fields(h["human_social_impact"], form["impact_items"], at + "/human_social_impact")
    if len(h["title"]) > form["title_max_chars"]:
        errs.append(err("too_long", at + "/title", f"{form['title_max_chars']}자를 넘는다"))
    if identifier_scan([{"type": "token", "value": r} for r in run_ids], card_text(h)):
        errs.append(err("run_id_in_body", at, "제목·본문·주장·인용에 실행 ID(이 실험의 것과 같은 문자열)를 쓸 수 없다"))
    if [c["claim_id"] for c in h["claims"]] != [f"C{i}" for i in range(1, len(h["claims"]) + 1)]:
        errs.append(err("claim_order", at + "/claims", "주장 ID는 C1부터 빠짐없이 차례로 붙인다. 평가 카드에서 번호가 달라지면 본문의 참조가 어긋난다"))
    return errs + check_claims(h["claims"], at + "/claims", snapshots, rule)


def body_text(h):
    return "\n".join([h["title"], *h["body"].values(), *h["human_social_impact"].values(),
                      *(c["text"] for c in h["claims"])])


def check_submission(obj, ctx):
    """ctx: contracts, run_id, stage, form, snapshots, rule, sources({단계: {local_id}} 와 상한)"""
    name = ctx["stage"]["output"]
    errs = ctx["contracts"].errors(name, obj)
    if errs:
        return errs, "schema"
    for k, want in (("run_id", ctx["run_id"]), ("stage_id", ctx["stage"]["stage_id"])):
        if obj[k] != want:
            errs.append(err("wrong_target", "/" + k, f"{want}이어야 한다"))
    if name == "stage_output":
        return errs + check_claims(obj["claims"], "/claims", ctx["snapshots"], ctx["rule"]), "claims"
    hyps = obj["hypotheses"]
    ids = [h["local_id"] for h in hyps]
    if len(set(ids)) != len(ids):
        errs.append(err("duplicate_id", "/hypotheses", "가설 ID 중복"))
    for i, h in enumerate(hyps):
        errs += check_hypothesis_content(h, f"/hypotheses/{i}", ctx["form"], ctx["snapshots"], ctx["rule"],
                                         ctx["run_ids"])
    if len(hyps) > ctx["stage"]["candidate_cap"]:
        errs.append(err("too_many", "/hypotheses", f"후보 상한 {ctx['stage']['candidate_cap']}개를 넘는다"))
    if obj["generated_candidates"] < len(hyps):
        errs.append(err("count", "/generated_candidates", "제출한 가설 수보다 작다"))
    return errs + _check_derivation(hyps, ctx["sources"]), "claims"


def _check_derivation(hyps, sources):
    errs, used = [], {}
    for i, h in enumerate(hyps):
        src, at = h.get("derived_from"), f"/hypotheses/{i}"
        if not sources:
            if src:
                errs.append(err("unexpected", at + "/derived_from", "이 단계에는 원본 가설이 없다"))
            continue
        stage, _, lid = (src or "").partition("#")
        if lid not in sources.get(stage, {}).get("ids", ()):
            errs.append(err("derivation", at, "derived_from에 앞 단계의 가설(단계ID#가설ID)을 적어야 한다"))
        elif src in used:
            errs.append(err("derivation", at + "/derived_from", "같은 원본에서 나온 가설이 둘이다"))
        used[src] = 1
    for stage, s in (sources or {}).items():
        if sum(1 for x in used if x and x.startswith(stage + "#")) > s["cap"]:
            errs.append(err("too_many", "/hypotheses", f"{stage}에서 온 가설이 상한을 넘는다"))
    return errs


def warnings(obj, identifiers):
    """거부하지 않고 건수만 남기는 것(FR-43)."""
    out = []
    for i, h in enumerate(obj.get("hypotheses", [])):
        at = f"/hypotheses/{i}"
        if identifier_scan(identifiers, body_text(h)):
            out.append({"code": "identifier_in_body", "pointer": at, "local_id": h["local_id"]})
        num = lambda t: {x.replace(",", "").rstrip(".") for x in re.findall(r"\d[\d,.]*", unicodedata.normalize("NFKC", t))}
        known = num(" ".join(c["text"] + " " + " ".join(e["quote"] for e in c.get("evidence", [])) for c in h["claims"]))
        prose = num(" ".join([*h["body"].values(), *h["human_social_impact"].values()]))
        if prose - known:
            out.append({"code": "number_not_in_claims", "pointer": at, "local_id": h["local_id"], "count": len(prose - known)})
        if not any(c["type"] in ("counter", "unknown") for c in h["claims"]):
            out.append({"code": "no_counter_or_unknown", "pointer": at, "local_id": h["local_id"]})
    return out


def flatten(obj, at=""):
    if isinstance(obj, dict) and obj:
        return {k2: v2 for k, v in obj.items() for k2, v2 in flatten(v, f"{at}/{k}").items()}
    if isinstance(obj, list) and obj:
        return {k2: v2 for i, v in enumerate(obj) for k2, v2 in flatten(v, f"{at}/{i}").items()}
    return {at or "/": obj}


def changes_outside(old, new, flagged):
    """지적된 위치 밖에서 바뀐 위치의 목록(FR-46)."""
    a, b = flatten(old), flatten(new)
    changed = [k for k in sorted(set(a) | set(b)) if a.get(k, None) != b.get(k, None) or (k in a) != (k in b)]
    under = lambda k: any(f == "/" or k == f or k.startswith(f.rstrip("/") + "/") for f in flagged)
    return [k for k in changed if not under(k)]
