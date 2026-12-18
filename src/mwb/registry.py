"""사례, 원천 자료, 자료 묶음, 방법 명세, 결정 기록, 고정점. (F-01~F-03, F-13)"""
import unicodedata
from pathlib import Path

from .contract import Contracts, err, identifier_scan
from .util import Rejection, UsageError, decode_text, fold, pretty, read_json, same_or_under, sha256, sha_file, strict_json

SPEC_KINDS = ("operator", "refutation", "instruction", "procedure", "form", "rubric", "vocabulary", "quote_rule",
              "identifier_list")
DECISION_KINDS = ("spec_approval", "spec_review", "candidate_rejected", "prereg_item_approval", "prereg_approval", "unblind_approval", "external_transfer",
                  "result_judgment", "invalid_run", "deviation", "correction", "source_deletion", "vault_restored", "continuation")
RESULTS = ("Supported", "Contradicted", "Inconclusive", "Invalid Test")
# 명세가 누구의 패킷에 들어가는가. 그 사람에게 보이면 안 되는 식별자를 등록할 때 검사한다
AUDIENCES = {"form": ("baseline", "method"), "rubric": ("evaluator",), "operator": ("method",), "refutation": ("method",),
             "vocabulary": ("method",)}
# 자료 후보를 거절한 이유. 대상 기업에 맞는지로 고르면 답이 자료에 섞이므로 그 밖의 이유는 따로 센다(D-15)
REJECT_REASONS = {"not_found": "없는 자료", "not_public": "비공개", "off_topic": "주제 밖", "duplicate": "중복", "other": "그 밖"}
CONTINUATION = ("CONTINUE", "PIVOT", "SIMPLIFY", "PAUSE", "TERMINATE")


def contracts(v) -> Contracts:
    return Contracts(v.project / "method" / "contracts")


def case_add(v, name, usage, stage, test_data):
    if usage not in ("development", "evaluation") or stage not in ("V0", "V1", "V2"):
        raise UsageError("용도는 development/evaluation, 단계는 V0/V1/V2다")
    cid = v.next_id("CASE", "case.added")
    rec = {"schema": "mutation.case/0.2", "case_id": cid, "name": name, "usage": usage, "validation_stage": stage,
           "test_data": test_data}
    v.commit("case.added", cid, {"usage": usage, "stage": stage, "test_data": test_data},
             {f"cases/{cid}.json": pretty(rec)}, actor="operator")
    return cid


def case(v, cid):
    if not v.last("case.added", subject=cid):
        raise Rejection("case_unknown", f"없는 사례: {cid}")
    return v.json(f"cases/{cid}.json")


def source_add(v, meta_path, original, snapshot):
    meta = read_json(meta_path)
    errs = contracts(v).errors("source_meta", meta)
    if errs:
        raise Rejection("source_meta", "자료 메타가 계약과 맞지 않는다", errs)
    c = case(v, meta["case_id"])
    if c["test_data"] != meta["test_data"]:
        raise Rejection("test_data_mismatch", "사례와 자료의 가상 자료 표시가 다르다")
    if meta["found_by"]["kind"] == "ai_session" and meta["origin_checked"] != "opened":
        raise Rejection("origin_unchecked", "AI 세션이 찾은 자료는 운영자가 출처를 직접 열어 확인한 뒤(origin_checked: opened) 등록한다. "
                                            "AI는 없는 자료를 지어낼 수 있다")
    original = Path(original)
    text = unicodedata.normalize("NFC", decode_text(Path(snapshot).read_bytes())).encode("utf-8")
    if not text.strip():
        raise Rejection("snapshot_empty", "스냅샷이 비어 있다")
    sid = v.next_id("SRC", "source.added")
    orig = original.read_bytes()
    rec = dict(meta, source_id=sid, original={"stored_name": "original.bin", "original_name": original.name,
                                              "sha256": sha256(orig)})
    rec["snapshot"] = dict(meta["snapshot"], sha256=sha256(text))
    v.commit("source.added", sid, {"case_id": meta["case_id"], "classification": meta["classification"],
                                   "track": meta["collection_track"], "test_data": meta["test_data"],
                                   "found_by": meta["found_by"]["kind"]},
             {f"evidence/{sid}/original.bin": orig, f"evidence/{sid}/snapshot.txt": text,
              f"evidence/{sid}/meta.json": pretty(rec)}, actor="operator")
    return sid


def bundle_freeze(v, case_id, sources):
    c = case(v, case_id)
    if not sources or len(set(sources)) != len(sources):
        raise Rejection("bundle_sources", "자료 목록이 비었거나 중복이 있다")
    items, errs = [], []
    for sid in sources:
        e = v.last("source.added", subject=sid)
        if not e or e["data"]["case_id"] != case_id:
            errs.append(err("source_unknown", sid, "이 사례의 자료가 아니다"))
            continue
        if e["data"]["classification"] != "public":
            errs.append(err("classification", sid, "public 등급의 자료만 묶을 수 있다"))
        if e["data"]["test_data"] != c["test_data"]:
            errs.append(err("test_data_mixed", sid, "가상 자료와 실제 자료를 섞을 수 없다"))
        if any(not v.path(r).exists() or sha_file(v.path(r)) != s for r, s in e["files"].items()):
            errs.append(err("source_changed", sid, "등록 뒤 파일이 바뀌었다"))
        items.append({"source_id": sid, "files": e["files"]})
    if errs:
        raise Rejection("bundle", "묶음을 동결할 수 없다", errs)
    bid = v.next_id("BND", "bundle.frozen")
    v.commit("bundle.frozen", bid, {"case_id": case_id, "sources": list(sources), "test_data": c["test_data"]},
             {f"bundles/{bid}.json": pretty({"schema": "mutation.bundle/0.2", "bundle_id": bid, "case_id": case_id,
                                            "test_data": c["test_data"], "sources": items})}, actor="operator")
    return bid


def bundle_changed(v, bid):
    """동결 뒤 바뀐 자료 파일."""
    rec = v.json(f"bundles/{bid}.json")
    return [r for s in rec["sources"] for r, h in s["files"].items()
            if not v.path(r).exists() or sha_file(v.path(r)) != h]


def snapshots(v, bid):
    return {s["source_id"]: v.bytes(f"evidence/{s['source_id']}/snapshot.txt").decode("utf-8")
            for s in v.json(f"bundles/{bid}.json")["sources"]}


# ---------------------------------------------------------------- 명세
def spec_register(v, path):
    path = Path(path).resolve()
    root = v.project.resolve()
    if not same_or_under(path, root):
        raise UsageError("명세는 프로젝트 폴더 안에 있어야 한다")
    raw = path.read_bytes()
    spec = strict_json(raw)
    kind = spec.get("kind") if isinstance(spec, dict) else None
    if kind not in SPEC_KINDS:
        raise Rejection("spec_kind", "알 수 없는 명세 종류")
    errs = contracts(v).errors(f"spec.{kind}", spec)
    if errs:
        raise Rejection("spec", "명세가 계약과 맞지 않는다", errs)
    ref = f"{spec['id']}@{spec['version']}"
    blobs = {path.relative_to(root).as_posix(): raw}
    if spec["prose"]:
        prose = (path.parent / spec["prose"]).resolve()
        if not same_or_under(prose, root) or not prose.is_file():
            raise Rejection("prose", "산문 파일이 프로젝트 안에 없다", subject=ref)
        blobs[prose.relative_to(root).as_posix()] = prose.read_bytes()
    seen = "\n".join([decode_text(b) for r, b in blobs.items() if not r.endswith(".json")]
                     + ([spec["title"], pretty(spec["body"]).decode()] if kind in AUDIENCES else []))
    for audience in AUDIENCES.get(kind, (spec["body"]["audience"],) if kind == "instruction" else ()):
        hits = identifier_scan(identifier_groups(v)[audience], seen)
        if hits:
            raise Rejection("identifier", "패킷에 들어갈 글에 상대 비교군이나 실험 설계를 드러내는 식별자가 있다: "
                            + ", ".join(hits), subject=ref)
    if kind == "procedure":
        bad = procedure_errors(spec["body"]["stages"])
        if bad:
            raise Rejection("procedure", "지원하지 않는 절차 형태", bad, subject=ref)
    files = {r: sha256(b) for r, b in blobs.items()}
    digest = sha256("\n".join(f"{k} {files[k]}" for k in sorted(files)).encode())
    old = v.last("spec.registered", subject=ref)
    if old and old["data"]["sha256"] == digest:
        raise Rejection("spec_same", "이미 등록된 판본이다", subject=ref)
    if old:
        raise Rejection("spec_conflict", "같은 판본 문자열에 다른 내용이 이미 등록되어 있다. 판본을 올려야 한다", subject=ref)
    v.commit("spec.registered", ref, {"kind": kind, "id": spec["id"], "sha256": digest, "paths": files,
                                      "test_spec": spec["test_spec"], "author": spec["author"]},
             {f"specs/{ref}/{Path(r).name}": b for r, b in blobs.items()}, actor="operator")
    return ref


def identifier_groups(v):
    """등록된 가장 최근의 금칙 목록. 없으면 프로젝트의 파일."""
    regs = [e for e in v.of("spec.registered") if e["data"]["kind"] == "identifier_list"]
    if regs:
        return load_spec(v, regs[-1]["subject"])["body"]["groups"]
    return read_json(v.project / "method" / "rules" / "identifiers.json")["body"]["groups"]


def path_hits(groups, path):
    """세션은 작업 폴더의 경로를 본다. 거기에 실험을 드러내는 식별자가 있는가(FR-38)."""
    return sorted({x for g in groups.values() for x in identifier_scan(g, str(path))})


def load_spec(v, ref):
    e = v.last("spec.registered", subject=ref)
    if not e:
        raise Rejection("spec_unknown", f"등록되지 않은 명세: {ref}")
    spec = v.json(next(r for r in e["files"] if r.endswith(".json")))
    spec["prose_text"] = decode_text(v.bytes(f"specs/{ref}/{Path(spec['prose']).name}")) \
        if spec["prose"] else ""
    return spec


def procedure_errors(stages):
    """허용: 선형 순서와, 한 단계 뒤에서 갈라져 한 단계 앞에서 만나는 병렬 가지 하나."""
    errs, level = [], {}
    for i, s in enumerate(stages):
        at = f"/stages/{i}"
        if fold(s["stage_id"]) in {fold(x) for x in level}:
            errs.append(err("duplicate_id", at, "단계 ID 중복"))
        if any(d not in level for d in s["input_stages"]):
            errs.append(err("order", at, "앞에 나온 단계만 입력으로 쓸 수 있다(반복 불가)"))
            continue
        level[s["stage_id"]] = 1 + max((level[d] for d in s["input_stages"]), default=0)
    if errs:
        return errs
    groups = {}
    for s in stages:
        groups.setdefault(level[s["stage_id"]], []).append(s)
    n = max(groups)
    wide = [k for k, g in groups.items() if len(g) > 1]
    if len(wide) > 1 or (wide and wide[0] in (1, n)):
        errs.append(err("shape", "/stages", "병렬 가지는 한 번만, 한 단계 뒤에서 갈라져 한 단계 앞에서 만나야 한다"))
    for k in range(2, n + 1):
        need = {p["stage_id"] for p in groups[k - 1]}
        for s in groups[k]:
            if not need <= set(s["input_stages"]):
                errs.append(err("shape", s["stage_id"], "바로 앞 단계의 산출물을 모두 받아야 한다"))
    for k in wide:
        for s in groups[k]:
            if not s["path"]:
                errs.append(err("path", s["stage_id"], "병렬 가지에는 경로 표시가 있어야 한다"))
    last = stages[-1]
    if level[last["stage_id"]] != n or last["output"] != "submission" or last["candidate_cap"] < 1:
        errs.append(err("final", last["stage_id"], "마지막 단계는 submission을 내고 후보 상한이 있어야 한다"))
    return errs


# ---------------------------------------------------------------- 결정과 고정점
def decide(v, kind, target, text, rationale, by, rule=None, reviewer=None, same_session=None):
    from .experiment import Exp, find_run
    if kind not in DECISION_KINDS:
        raise UsageError("결정 종류: " + ", ".join(DECISION_KINDS))
    if not all(x and x.strip() for x in (target, text, rationale, by)):
        raise UsageError("대상, 내용, 사유, 작성자는 비울 수 없다")
    extra, is_ref = {}, False
    if kind in ("spec_approval", "spec_review"):
        is_ref = True
        if not v.last("spec.registered", subject=target):
            raise Rejection("target", f"등록되지 않은 명세: {target}")
        if kind == "spec_review":
            if reviewer not in ("human", "ai_session") or same_session not in ("yes", "no"):
                raise UsageError("검토 기록에는 --reviewer human|ai_session 과 --same-session yes|no 가 필요하다")
            extra = {"reviewer": reviewer, "same_session_as_author": same_session}
    elif kind == "candidate_rejected":
        is_ref = True
        case(v, target)
        if rule not in REJECT_REASONS:
            raise Rejection("rule", "거절한 이유를 --rule로 적는다: " + ", ".join(REJECT_REASONS))
    elif kind in ("prereg_item_approval", "prereg_approval"):
        from .experiment import key_items
        ref, _, item = target.partition("#")
        exp = Exp(v, ref.split("/")[0])
        if ref != exp.ref:
            raise Rejection("target", f"현재 판본은 {exp.ref}이다")
        items = key_items(exp.rec)
        if kind == "prereg_item_approval" and item not in items:
            raise Rejection("target", f"대상은 {exp.ref}#항목 이고 항목은 {', '.join(items)} 가운데 하나다")
        left = [k for k in items if not decided(v, "prereg_item_approval", f"{exp.ref}#{k}")]
        if kind == "prereg_approval" and (item or (exp.rec.get("draft", {}).get("author", {}).get("kind") == "ai_session" and left)):
            raise Rejection("item_approval_missing", "AI 세션이 쓴 초안은 결과를 좌우하는 항목을 하나씩 승인한 뒤에 전체를 승인한다. 남은 항목: "
                            + ", ".join(left) + f". `mwb decide --kind prereg_item_approval --target {exp.ref}#항목 …`")
    elif kind == "unblind_approval":
        is_ref = True
        if Exp(v, target).state != "ADJUDICATED":
            raise Rejection("state", "판정 기록이 수락된 뒤에만 해제를 승인할 수 있다")
    elif kind == "result_judgment":
        is_ref = True
        exp = Exp(v, target)
        if exp.state != "UNBLINDED" or exp.rec.get("confirmatory", {}).get("decision_rule", {}).get("type") != "narrative":
            raise Rejection("state", "서술 규칙을 사전등록한 확증적 실험을 해제한 뒤에만 쓸 수 있다")
        if not text.startswith(RESULTS):
            raise UsageError("내용은 " + " / ".join(RESULTS) + " 가운데 하나로 시작한다")
    elif kind == "invalid_run":
        is_ref = True
        exp = Exp(v, find_run(v, target))
        if exp.state in ("UNBLINDED", "ABORTED", "INVALID"):
            raise Rejection("state", "해제되거나 종료된 실험의 실행은 무효로 할 수 없다. 일탈(deviation)로 기록한다")
        kinds = {r["id"]: r["kind"] for r in exp.rec["invalidation_rules"]}
        if rule not in kinds:
            raise Rejection("rule", "사전등록에 있는 무효 규칙의 ID를 인용해야 한다")
        if kinds[rule] != "operator_judged":
            raise Rejection("rule_kind", "기계 판정 규칙은 Workbench만 적용한다. 운영자는 operator_judged 규칙을 인용한다")
    elif kind == "source_deletion":
        is_ref = True
        if not v.last("source.added", subject=target):
            raise Rejection("target", f"없는 자료: {target}")
    elif kind == "continuation" and text.split()[0] not in CONTINUATION:
        raise UsageError("내용은 " + " / ".join(CONTINUATION) + " 가운데 하나로 시작한다")
    did = v.next_id("DEC", "decision.recorded")
    rec = {"schema": "mutation.decision/0.2", "decision_id": did, "kind": kind, "target": target, "text": text,
           "rationale": rationale, "cited_rule": rule, "declared_by": by, **extra}
    v.commit("decision.recorded", did,
             {"kind": kind, "target": target, "target_is_ref": is_ref, "rule": rule, **extra},
             {f"decisions/{did}.json": pretty(rec)}, actor="operator")
    return did


def decided(v, kind, target, after=0):
    return any(e["data"]["kind"] == kind and e["data"]["target"] == target and e["seq"] > after
               for e in v.of("decision.recorded"))


def anchor_declare(v, value, medium):
    hit = [e["seq"] for e in v.events if e["hash"] == value]
    if not hit:
        raise Rejection("anchor", "이 원장에 없는 해시다. `mwb anchor`가 출력한 값을 그대로 적는다")
    if not medium.strip():
        raise UsageError("어디에 남겼는지 적어야 한다")
    v.commit("anchor.declared", "ledger", {"head": value, "head_seq": hit[0], "medium": medium}, actor="operator")


def require_anchor(v, seq, what):
    if not any(e["data"]["head_seq"] >= seq for e in v.of("anchor.declared")):
        raise Rejection("anchor_missing",
                        f"{what} 뒤의 고정점 선언이 없다. `mwb anchor`로 해시를 출력해 이 PC 밖에 남기고 "
                        "`mwb anchor --declared <해시> --medium <어디에>`로 선언한다")
