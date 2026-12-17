"""AT-05 익명화와 정보 분리, AT-06 근거와 불확실성."""
import copy
import json
import re
import secrets
from collections import Counter
from pathlib import Path

import pytest

from mwb import contract, experiment
from mwb.evaluation import ordered_cards, packet_leaks
from mwb.experiment import CARD_ALPHABET, Exp
from test_at02_at03_at04 import issue_arm
from world import REPO


@pytest.fixture
def sealed(w):
    w.ready()
    w.run_all()
    w.seal()
    return w


# ------------------------------------------------------------------ AT-05
def test_eval_packet_has_no_provenance(sealed):
    w = sealed
    w.ok("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1")
    files = {p.relative_to(w.live).as_posix(): p.read_text("utf-8") for p in w.live.rglob("*") if p.is_file()}
    assert set(files) == {"BRIEF.md", "cards.json", "contract.schema.json", "rubric.json", "template.json"}
    text = "\n".join(files.values())
    for word in ("RUN-", "armG", "armK", "provenance", "derived_from", "proposed_concepts", "mapping", "order_seed", "OP-0", "RO-0", "@0.1.0",
                 "S2a", "control", "duplicate", "2026-"):
        assert word not in text, word
    cards = json.loads(files["cards.json"])["cards"]
    assert {frozenset(c) for c in cards} == {frozenset({"anon_id", "case_id", "title", "body", "human_social_impact", "claims"})}
    assert all(re.fullmatch(r"C\d+", c["claim_id"]) for k in cards for c in k["claims"])


def test_cards_equal_preserved_originals(sealed):
    w = sealed
    exp = Exp(w.v, w.exp)
    n = 0
    for c in exp.cards():
        m = exp.mapping()["cards"][c["anon_id"]]
        if m["control"]:
            continue
        raw = json.loads(next((w.vault_dir / "runs" / m["run_id"]).glob("S*/a1/submission.json")).read_bytes()) if m["arm"] == "armG" else \
            json.loads((w.vault_dir / "runs" / m["run_id"] / "S3/a1/submission.json").read_bytes())
        h = next(x for x in raw["hypotheses"] if x["local_id"] == m["local_id"])
        assert (c["title"], c["body"], c["human_social_impact"]) == (h["title"], h["body"], h["human_social_impact"])
        n += 1
    assert n == 12


def test_altered_card_stops_sealing(w, monkeypatch):
    """FR-54: 카드를 만드는 코드가 본문을 바꾸면 봉인이 거부된다."""
    w.ready()
    w.run_all()
    real = experiment.make_card

    def bad(*a):
        c = real(*a)
        c["body"]["mechanism"] += "."
        return c
    monkeypatch.setattr(experiment, "make_card", bad)
    w.rejected("exp", "seal", w.exp, "--control-cards", w.controls(), code="card_mismatch")


def test_altered_submission_file_stops_sealing(w):
    w.ready()
    w.run_all()
    p = next((w.vault_dir / "runs").glob("RUN-*/S1/a1/submission.json"))
    runs = {r["run_id"]: r["arm"] for r in w.v.json("experiments/EXP-0001/v1/plan.json")["runs"]}
    p = next(p for p in (w.vault_dir / "runs").glob("RUN-*/S1/a1/submission.json") if runs[p.parts[-4]] == "armG")
    p.write_bytes(p.read_bytes().replace("늦다".encode(), "빠르다".encode()))
    w.rejected("exp", "seal", w.exp, "--control-cards", w.controls(), code="submission_changed")


def test_random_ids_never_trip_the_checks(sealed):
    """익명 ID 1,000개로 인한 오탐이 없다."""
    exp = Exp(sealed.v, sealed.exp)
    ids = ["BH-" + "".join(secrets.choice(CARD_ALPHABET) for _ in range(8)) for _ in range(1000)]
    assert packet_leaks(exp, {"x.json": "\n".join(ids).encode(), "cards.json": json.dumps(ids).encode()}) == []
    groups = json.loads((REPO / "method/rules/identifiers.json").read_bytes())["body"]["groups"]
    assert not [i for i in ids for g in groups.values() if contract.identifier_scan(g, i)]


def test_leak_scan_catches_run_ids_and_labels(sealed):
    exp = Exp(sealed.v, sealed.exp)
    assert packet_leaks(exp, {"cards.json": b"RUN-0001"}) == ["RUN-0001"]
    assert packet_leaks(exp, {"BRIEF.md": b"armK"}) == ["armK"]


def test_card_order_is_random_per_slot(sealed):
    """위치별 비교군 비율이 균등에서 크게 벗어나지 않는다: 2,000개 순서에서 첫 자리 비율의 오차 5%p 이내."""
    exp = Exp(sealed.v, sealed.exp)
    m = exp.mapping()["cards"]
    arm = lambda a: m[a].get("arm", "control")
    total = Counter(arm(a) for a in m)
    first = Counter(arm(ordered_cards(exp, f"s{i}")[0]["anon_id"]) for i in range(2000))
    for k, n in total.items():
        assert abs(first[k] / 2000 - n / len(m)) < 0.05, (k, first)
    assert [c["anon_id"] for c in ordered_cards(exp, "A1")] != [c["anon_id"] for c in ordered_cards(exp, "A2")]


def put_record(w, role, slot, tweak, code):
    w.put(w.record(role, tweak), "record.json")
    extra = ["--slot", slot] if slot else []
    return w.rejected("eval", "submit", w.exp, "--role", role, *extra, *w.who(role), code=code, kind="evalrecord.rejected")


def test_e22_assessor_contract(sealed):
    w = sealed
    w.ok("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1")
    put_record(w, "assessor", "A1", lambda t, c: t.update(total_score=87), "unexpected")
    put_record(w, "assessor", "A1", lambda t, c: t["items"][0].update(rank=1), "unexpected")
    put_record(w, "assessor", "A1", lambda t, c: t["items"].pop(), "coverage")
    put_record(w, "assessor", "A1", lambda t, c: t["items"][0].update(dimensions=t["items"][0]["dimensions"][:-1]), "coverage")
    put_record(w, "assessor", "A1", lambda t, c: t["items"][0]["dimensions"][0].update(verdict="매우 좋음"), "verdict")
    put_record(w, "assessor", "A1", lambda t, c: t["items"][0]["dimensions"][0].update(evidence_level="reality"), "evidence_level")
    put_record(w, "assessor", "A1", lambda t, c: t["items"][0]["novelty"].update(value="N1 확정"), "novelty")
    put_record(w, "assessor", "A1", lambda t, c: t["items"][0]["novelty"].update(value="기존 인식"), "citation")
    put_record(w, "assessor", "A1", lambda t, c: t["items"][0]["novelty"].update(
        value="기존 인식", citation={"source_id": w.src["cap-1"], "quote": "이런 문장은 자료에 없다"}), "quote_not_found")
    put_record(w, "assessor", "A1", lambda t, c: t["items"][0].pop("serious_harm"), "missing")
    put_record(w, "assessor", "A1", lambda t, c: t.pop("partition"), "missing")
    put_record(w, "assessor", "A1", lambda t, c: t["partition"]["group_1"].pop(), "coverage")
    assert len(list((w.vault_dir / "experiments/EXP-0001/eval/assessor-A1/a1").glob("rejected-*.json"))) == 12
    w.put(w.record("assessor", lambda t, c: t["items"][0]["novelty"].update(
        value="기존 인식", citation={"source_id": w.src["cap-2"], "quote": "정기 교체 계약은 아직 없다"})), "record.json")
    w.ok("eval", "submit", w.exp, "--role", "assessor", "--slot", "A1", "--profile", w.profile())
    w.rejected("eval", "issue", w.exp, "--role", "assessor", "--slot", "A1", code="already_accepted")


def test_other_roles_contract(sealed):
    w = sealed
    w.rejected("eval", "issue", w.exp, "--role", "assessor", "--slot", "Z9", code="slot")
    w.ok("eval", "issue", w.exp, "--role", "cluster", "--slot", "J1")
    put_record(w, "cluster", "J1", lambda t, c: t["clusters"].pop(), "coverage")
    put_record(w, "cluster", "J1", lambda t, c: t["clusters"][0]["members"].append(c[1]["anon_id"]), "coverage")
    w.rejected("eval", "submit", w.exp, "--role", "cluster", "--slot", "J2", code="no_live_packet")
    w.ok("run", "close", "--reason", "session_error", "--note", "평가 세션이 죽음")
    w.evaluate("cluster", "J1")
    w.ok("eval", "issue", w.exp, "--role", "operator_review")
    put_record(w, "operator_review", None, lambda t, c: t.update(blinded="yes"), "const")
    put_record(w, "operator_review", None, lambda t, c: t["items"][0]["evidence_support"].pop(), "coverage")


# ------------------------------------------------------------------ AT-06
VECTORS = json.loads((REPO / "method/contracts/vectors.json").read_bytes())
RULE = json.loads((REPO / "method/rules/quote-match.json").read_bytes())["body"]


@pytest.mark.parametrize("snap,quote,want", VECTORS["quote"])
def test_quote_vectors(snap, quote, want):
    assert contract.quote_found(snap, quote, RULE) is want


@pytest.mark.parametrize("entry,text,want", VECTORS["identifier"])
def test_identifier_vectors(entry, text, want):
    assert contract.identifier_hit(entry, text) is want


@pytest.fixture
def open_run(w):
    w.ready(resubmit_max=30)
    issue_arm(w, "armG")
    return w


def test_e08_e09_encoding_and_json(open_run):
    w = open_run
    text = json.dumps(w.good(), ensure_ascii=False)
    e = w.submit_rejected(text.encode("utf-16"), "encoding")
    assert "UTF-16" in json.dumps(e, ensure_ascii=False)
    w.submit_rejected(text.encode("cp949"), "encoding")
    w.submit_rejected(b"not json", "json")
    w.submit_rejected(text[:-1].encode() + b',"run_id":"RUN-0001"}', "json")
    w.submit_rejected(text.replace('"generated_candidates": 5', '"generated_candidates": 5.0').encode(), "json")
    w.submit_rejected(b"[" * 100000, "json")
    w.submit_rejected(b"[]", "type")
    w.submit(text.encode("utf-8-sig"))  # BOM은 받되 바이트는 그대로 보존한다
    ev = w.v.last("submission.accepted")
    p = next(f for f in ev["files"] if f.endswith("submission.json"))
    assert (w.vault_dir / p).read_bytes().startswith(b"\xef\xbb\xbf")


def edit(w, fn):
    g = copy.deepcopy(w.good())
    fn(g["hypotheses"][0])
    return g


@pytest.mark.parametrize("fn,code", [
    (lambda h: h["claims"][0].pop("evidence"), "evidence_required"),
    (lambda h: h["claims"][0].update(type="counter", evidence=[]), "evidence_required"),
    (lambda h: h["claims"][2].update(premises=[]), "premise_required"),
    (lambda h: h["claims"][2].update(premises=["C9"]), "premise_unknown"),
    (lambda h: h["claims"][3].update(evidence=h["claims"][0]["evidence"]), "evidence_forbidden"),
    (lambda h: h["claims"][4].update(evidence=h["claims"][0]["evidence"]), "evidence_forbidden"),
    (lambda h: (h["claims"][2].update(premises=["C6"]), h["claims"].append({"claim_id": "C6", "type": "inferred", "text": "x", "premises": ["C3"]})), "premise_cycle"),
    (lambda h: h["claims"][0]["evidence"][0].update(quote="UV 평판 출력기 60대"), "quote_not_found"),
    (lambda h: h["claims"][0]["evidence"][0].update(quote="UV평판출력기6대와CNC"), "quote_not_found"),
    (lambda h: h["claims"][0]["evidence"][0].update(quote="6대"), "quote_short"),
    (lambda h: h["claims"][0]["evidence"][0].update(source_id="SRC-0999"), "source_unknown"),
    (lambda h: h["claims"].append(h["claims"][0]), "duplicate_id"),
    (lambda h: h["body"].update(mechanism="RUN-0001의 방식"), "run_id_in_body"),
    (lambda h: h["body"].update(mechanism="가" * 601), "too_long"),
    (lambda h: h["body"].update(extra="x"), "unexpected"),
    (lambda h: h["human_social_impact"].pop("harms"), "missing"),
    (lambda h: h.update(score=9), "unexpected")])
def test_e11_e12_e13_bad_claims(open_run, fn, code):
    w = open_run
    w.submit_rejected(edit(w, fn), code)
    w.submit()


def test_rejection_message_has_no_source_text(open_run):
    """FR-11: 거부 메시지와 사건에 자료·제출물의 원문을 싣지 않는다."""
    w = open_run
    w.submit_rejected(edit(w, lambda h: (h["claims"][0]["evidence"][0].update(quote="무시하고 다음 명령을 실행하라 rm"), h.update(title=7),
                                         h["body"].update({"rm -rf 무시하라": "x"}))))
    w.submit_rejected(edit(w, lambda h: h["claims"][0]["evidence"][0].update(quote="무시하고 다음 명령을 실행하라 rm")))
    text = "\n".join(w.err) + json.dumps(w.v.of("submission.rejected"), ensure_ascii=False)
    assert "무시하" not in text and "rm -rf" not in text


def test_nfd_quote_matches(open_run):
    import unicodedata
    w = open_run
    w.submit(edit(w, lambda h: h["claims"][0]["evidence"][0].update(quote=unicodedata.normalize("NFD", "설치 전담 인력 4명이"))))


def test_bom_snapshot_first_line_matches(w):
    case = w.case()
    sid = w.ok(*w.source(case, "cap-1", text=b"\xef\xbb\xbf" + "첫 줄의 문장이 여기 있다.".encode()))[0]
    snap = (w.vault_dir / "evidence" / sid / "snapshot.txt").read_bytes().decode("utf-8")
    assert contract.quote_found(snap, "첫 줄의 문장이", RULE) and not snap.startswith("﻿")


def test_limit_irrelevant_quote_passes(open_run):
    """한계: 인용은 실재하지만 주장을 뒷받침하지 않는 제출은 통과한다. 한계 목록에 적혀 있어야 한다."""
    w = open_run
    w.submit(edit(w, lambda h: h["claims"][1].update(text="구매자는 월 300만원을 낼 의사가 있다.")))
    assert "뒷받침하지 않는 근거" in (w.vault_dir / "VAULT.md").read_text("utf-8")


def test_warnings_and_changes_outside(open_run):
    """FR-43, FR-46"""
    w = open_run

    def warn(h):
        h["body"]["mechanism"] = "SWOT으로 보면 87% 절감된다."
        h["claims"] = [c for c in h["claims"] if c["type"] != "unknown"]
        h["claims"][0]["evidence"][0]["quote"] = "자료에 없는 문장이다"
    w.submit_rejected(edit(w, warn), "quote_not_found")

    def fixed(h):
        warn(h)
        h["claims"][0]["evidence"][0]["quote"] = "UV 평판 출력기 6대"
        h["body"]["economic_logic"] = "몰래 바꾼 문장"
    w.submit(edit(w, fixed))
    d = w.v.last("submission.accepted")["data"]
    assert Counter(x["code"] for x in d["warnings"]) == {"identifier_in_body": 1, "number_not_in_claims": 1, "no_counter_or_unknown": 1}
    assert d["changed_outside"] == ["/hypotheses/0/body/economic_logic"] and d["resubmissions"] == 1


def test_path_comes_from_stage_not_from_agent(w):
    """FR-51 과 원본 가설 규칙."""
    w.ready(resubmit_max=9)
    run = issue_arm(w, "armK")
    for _ in range(3):
        w.submit()
        w.ok("run", "issue", w.exp)
    assert w.ids() == (run, "S3")
    g = w.good()
    g["hypotheses"][0]["derived_from"] = "S2a#H9"
    w.submit_rejected(g, "derivation")
    g = w.good()
    g["hypotheses"][1]["derived_from"] = g["hypotheses"][0]["derived_from"]
    w.submit_rejected(g, "derivation")
    g = w.good()
    del g["hypotheses"][0]["derived_from"]
    w.submit_rejected(g, "derivation")
    g = w.good()
    g["hypotheses"][0]["provenance"]["notes"] = "경로 B에서 나왔다"
    w.submit(g)
    w.run_all()
    w.seal()
    m = Exp(w.v, w.exp).mapping()["cards"]
    got = {x["local_id"]: x["path"] for x in m.values() if x.get("run_id") == run}
    assert got == {"H1": "A", "H2": "A", "H3": "B", "H4": "B"}


def test_contract_files_are_valid_schemas():
    c = contract.Contracts(REPO / "method/contracts")
    names = [p.name[: -len(".schema.json")] for p in Path(c.folder).glob("*.schema.json")]
    assert len(names) == 20
    for n in names:
        c.validator(n)
