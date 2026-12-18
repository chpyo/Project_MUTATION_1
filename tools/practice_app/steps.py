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


# 사전등록 화면: AI가 제안한 조건과 이유. choices가 있으면 사용자가 바꿀 수 있다. 값은 사전등록 파일의 자리.
# review는 두 AI(Claude, Codex)가 따로 검토한 결과와 그에 따라 고친 것이다(docs/review/CONDITIONS_REVIEW.md)
REVIEWED = "이 초안은 두 AI(Claude와 Codex)가 서로의 결과를 보지 않고 따로 검토했고, 두 검토를 비교해 고친 것입니다. 항목마다 무엇을 지적받아 어떻게 고쳤는지 적었습니다."
PROPOSAL = [
    {"ask": "두 방법을 각각 몇 번 돌릴까요?", "at": ["replicates"], "name": "반복 횟수",
     "choices": [[2, "두 번 (제안)"], [1, "한 번 (흐름만 익힐 때)"], [3, "세 번"]],
     "why": "두 번을 제안합니다. 같은 방법을 다시 했을 때 결과가 얼마나 달라지는지 모르면 두 방법의 차이를 해석할 수 없습니다. 한 번만 하면 보고서는 두 방법의 차이에 ‘기준선 없음 — 해석 불가’를 붙입니다. "
            "두 번이면 가설을 만드는 과업이 5개에서 10개로 늘고 평가할 카드도 늡니다. 두 번으로 잰 차이도 거친 값입니다.",
     "review": "두 검토 모두: 처음 초안의 ‘한 번’은 초안이 스스로 적은 이유와 어긋난다. 두 번으로 고치고, 방법마다 필요한 유효 실행 수도 같은 수로 맞춘다. → 그대로 고쳤습니다."},
    {"ask": "평가자 둘 가운데 몇 명이 인정해야 적격으로 셀까요?", "at": ["eligibility", "assessor_agreement"], "name": "평가자 일치 조건",
     "choices": [["all", "둘 다 (제안)"], ["any", "한 명 이상"]],
     "why": "엄격한 쪽을 제안합니다. 보고서에는 두 기준의 결과가 모두 실리지만 여기서 고른 쪽이 주 결과로 표시됩니다. 평가자가 ‘판단 유보’를 준 것은 인정하지 않은 것으로 셉니다.",
     "review": "두 검토 모두 값은 유지. 질문이 선택지와 맞지 않고 설명이 모자라다는 지적을 받아 문장을 고쳤습니다."},
    {"ask": "적대적 검토자가 ‘반증’이라고 표시한 가설은 어떻게 할까요?", "at": ["eligibility", "adversarial_use"], "name": "반증 표시의 처리",
     "choices": [["exclude_if_refuted_flag", "적격에서 뺀다 (제안)"], ["none", "빼지 않고 표시만 남긴다"]],
     "why": "적대적 검토자는 한 명입니다. 이 한 명이 반증 표시를 하면 평가자 둘이 인정했어도 그 가설은 빠집니다. 반례를 찾은 것만으로는 빠지지 않고 반증 표시를 했을 때만 빠집니다. "
            "어느 쪽을 고르든 보고서에는 뺀 결과와 빼지 않은 결과가 모두 실립니다.",
     "review": "검토가 갈렸습니다. Claude: 유지한다. 성과를 부풀리지 않는 쪽이다. Codex: 끈다. 한 사람의 표시로 빠지고, 구체적으로 쓴 가설일수록 반례를 찾기 쉬워 한쪽 방법에 불리할 수 있다. "
               "→ 값은 그대로 두고, 두 경우를 모두 보고서에 싣도록 프로그램을 고쳤습니다. 어느 쪽을 주 결과로 할지는 직접 정해 주세요."},
    {"ask": "어떤 가설을 적격으로 볼까요?",
     "value": "평가 차원 여섯 가운데 작동 원리, 근거 강도, 역량 적합이 모두 ‘지지’나 ‘조건부 성립’이고 신규성이 ‘신규 후보’인 것. 경제적 개연성, 인간·사회적 가치, 검증 가능성은 적격을 가르는 데 쓰지 않고 따로 보여 줍니다. "
              "평가자가 ‘중대한 해악’을 표시한 가설은 언제나 빠집니다.",
     "why": "근거가 약한 것, 회사의 역량으로 하기 어려운 것, 준 자료에서 이미 하고 있다고 확인되는 것을 세지 않으려는 것입니다. 평가자는 회사가 실제로 무엇을 아는지 알 수 없으므로 "
            "‘신규 후보’는 ‘이미 하고 있다는 근거를 준 자료에서 찾지 못했다’는 뜻입니다. 같은 관계로 묶인 가설 가운데 하나라도 적격이면 그 관계를 적격으로 셉니다. "
            "그래서 가설을 많이 낸 쪽이 유리할 수 있고, 보고서는 낸 가설의 수를 함께 싣습니다.",
     "review": "두 검토 모두: 역량 적합이 ‘반증’이어도 적격이 되는 것은 잘못이다. → 역량 적합을 더했습니다. 허용 값은 갈렸습니다(Claude: ‘반증’만 뺀다, Codex: ‘지지’와 ‘조건부 성립’만 받는다). "
               "다른 두 차원과 같게 Codex 쪽을 따랐습니다. ‘신규 후보’의 뜻과 해악 표시의 자동 제외를 설명에 넣으라는 지적도 반영했습니다."},
    {"ask": "가장 먼저 볼 결과는 무엇인가요?", "at": ["analysis", "primary_outcome"], "name": "주 결과",
     "choices": [["unique_vs_baseline", "한쪽 방법에만 있는 적격 관계의 수 (제안)"], ["eligible_relations", "방법마다의 적격 관계의 수"]],
     "why": "이 실험이 묻는 것은 구조화 방법이 기준 방법이 못 찾은 것을 더 찾느냐입니다. 다만 한 방향만 보면 무언가를 더 찾은 것처럼 읽히기 쉽습니다. 그래서 보고서는 어느 것을 고르든 "
            "구조화 방법에만 있는 것, 기준 방법에만 있는 것, 둘 다에 있는 것을 나란히 싣고, 한쪽에만 있는 관계 가운데 상대도 냈지만 적격이 못 된 것을 따로 셉니다. "
            "탐색 실험이므로 어느 방법이 낫다는 판정은 싣지 않습니다.",
     "review": "처음 초안에는 이 항목이 화면에 아예 없었습니다(Claude의 지적). 값은 갈렸습니다. Codex: 양쪽을 똑같이 보는 ‘적격 관계의 수’로 바꾼다. Claude: 양쪽 내역을 나란히 싣는다면 그대로 둬도 된다. "
               "→ 항목을 화면에 올리고, 한쪽에만 있는 관계의 내역을 싣도록 프로그램을 고쳤습니다. 어느 쪽으로 할지는 직접 정해 주세요."},
    {"ask": "반복한 결과를 어떻게 셀까요?", "at": ["analysis", "replicate_aggregation"], "name": "집계 방식",
     "choices": [["per_replicate", "실행 하나씩 짝지어 센다 (제안)"], ["union", "반복을 합쳐서 센다"]],
     "why": "같은 방법을 두 번 돌린 차이(기준선)는 실행 하나와 하나 사이에서 잽니다. 두 방법의 차이도 같은 눈금으로 재야 나란히 놓을 수 있습니다. 합쳐서 세면 실행이 많이 남은 쪽의 수가 커집니다. "
            "보고서에는 두 방식이 모두 실립니다.",
     "review": "두 검토 모두: 처음 초안의 ‘합쳐서 센다’는 기준선과 눈금이 달라 나란히 볼 수 없다. → 그대로 고쳤습니다."},
    {"ask": "누가 평가하나요?", "value": "평가자 2, 적대적 검토자 1, 같은 가설을 묶는 판정자 2, 그리고 운영자(나). 판정자 둘의 결과는 합치지 않고 따로 싣습니다.",
     "why": "역할을 나눠 한 자리가 모든 것을 정하지 않게 했습니다. 다만 이 연습에서는 다섯 자리를 모두 같은 대역 프로그램이 맡습니다. 실제 실험에서도 모두 가설을 만든 AI와 같은 계열이면 독립된 판단으로 보기 어려우므로, "
            "평가자 한 명 이상은 다른 회사의 AI나 사람으로 둡니다. 적대적 검토자 한 명의 반증 표시와 평가자 한 명의 해악 표시는 혼자서 가설을 뺍니다. "
            "나는 어느 카드가 어느 방법의 것인지 알 수 있는 위치라서, 내 판정은 주 결과를 바꾸지 않고 따로 실립니다.",
     "review": "두 검토 모두: 처음 초안의 ‘한 사람의 판단이 결과를 정하지 않게 나눴습니다’는 사실과 다르다. → 설명을 사실대로 고쳤습니다. 다른 계열의 평가자를 두는 일은 실제 실험에서 정할 것으로 남겼습니다."},
    {"ask": "가림이 통했는지 어떻게 확인하나요?",
     "value": "평가를 마친 평가자에게 카드를 두 묶음으로 나누게 해 출처를 알아봤는지 잽니다. 일부러 심은 카드 2장(있는 가설의 복제 1, 결함이 있는 가설 1)을 평가자와 판정자가 알아채는지 봅니다.",
     "why": "구조화 방법의 결과는 문체나 구성으로 드러날 수 있습니다. 심은 카드는 집계에서 빠지고, 평가할 카드가 2장 늡니다.",
     "review": "두 검토 모두: 처음 초안은 두 장치를 꺼 두어 가림과 평가의 품질을 잴 방법이 없었다. → 둘 다 켰습니다."},
    {"ask": "거부되거나 세션이 실패하면 몇 번까지 다시 할 수 있나요?",
     "value": "형식 검사에서 거부되면 같은 과업에서 1번 다시 냅니다. 세션이 실패하면 같은 단계를 새로 1번 더 받습니다(모두 합쳐 2번).",
     "why": "한도를 미리 정해, 결과를 보고 기회를 더 주지 못하게 합니다. 한도는 과업마다 같지만 구조화 방법은 과업이 4개라 실패할 곳도 다시 할 기회도 4배입니다. "
            "그래서 다시 한 횟수와 버린 시도를 방법별로 보고서에 싣습니다. 세션 수의 한도도 이에 맞춰 기준 방법 2개, 구조화 방법 8개로 정했습니다.",
     "review": "두 검토 모두: 거부와 실패가 한 문장에 섞였고 ‘기회가 같다’는 과업 단위에서만 참이다. Claude는 세션 한도가 4개면 구조화 방법은 한 번도 다시 할 수 없다는 점도 찾았습니다. "
               "검토자가 확신하지 못한 곳을 확인하다가 처음 초안의 ‘새로 받기 2번’이 실제 동작(모두 합쳐 2번)과 다르다는 것도 드러났습니다. → 모두 고쳤습니다."},
    {"ask": "어떤 실행을 무효로 하나요?",
     "value": "세션 중에 준 자료가 바뀌었을 때, 실험 중에 프로그램이 바뀌었을 때, 실제로 쓴 도구·모델·네트워크 설정이 사전등록과 다를 때는 프로그램이 자동으로 무효로 합니다. "
              "정보가 샌 정황은 내가 판단하고, 그때는 그 실행을 넣은 결과와 뺀 결과가 둘 다 실립니다. 두 방법 가운데 어느 한쪽이라도 유효한 실행이 반복 횟수에 못 미치면 실험은 봉인되지 않습니다.",
     "why": "결과를 본 뒤에 마음에 안 드는 실행을 빼지 못하게 합니다. 누출 판단만은 내 재량이므로 무엇을 누출로 볼지 미리 적어 두었습니다: 한 방법의 세션이 다른 방법이나 다른 반복의 결과를 본 것, "
            "두 갈래 단계가 서로의 결과를 본 것, 평가자가 출처를 본 것, 세션이 준 자료 밖의 정보를 쓴 것. 실험 중에는 프로그램과 도구를 업데이트하지 않습니다.",
     "review": "두 검토 모두: 설정이 달라진 실행을 거르는 규칙이 없고, ‘누출 정황’ 네 글자만으로는 재량이 너무 크다. → 규칙을 더하고 누출로 볼 경우를 열거했습니다."},
    {"ask": "기준 방법의 가설은 누가 쓰나요?", "at": ["arms", 0, "profile", "agent"], "name": "기준 방법의 실행 주체",
     "choices": [["연습용 대역", "연습용 대역 (제안)"], ["사람", "내가 직접 쓴다"]],
     "why": "위의 무효 규칙 때문에, 사전등록한 것과 다른 주체가 쓰면 그 실행은 무효가 됩니다. 직접 써 보려면 여기서 미리 정해야 합니다. 그러면 기준 방법의 과업을 반복 횟수만큼 직접 씁니다. "
            "직접 쓴 제출이 수락되면 인수 시험에 필요한 ‘사람이 쓴 제출’이 됩니다.",
     "review": "검토에서 나온 항목이 아니라, 무효 규칙을 더하면서 필요해진 선택입니다."}]


def rationales(obj):
    """결과를 좌우하는 세 항목의 이유. 고른 값에 맞춰 쓴다(검토 지적: 값을 바꾸면 이유 문장이 어긋났다)."""
    e, a = obj["eligibility"], obj["analysis"]
    return {
        "eligibility": "근거가 약한 것, 회사의 역량으로 하기 어려운 것, 준 자료에서 이미 하고 있다고 확인되는 것을 세지 않는다. 평가자 "
                       + ("둘이 모두" if e["assessor_agreement"] == "all" else "한 명 이상이") + " 인정해야 적격으로 본다. 적대적 검토자의 반증 표시가 있는 가설은 "
                       + ("적격에서 뺀다" if e["adversarial_use"] == "exclude_if_refuted_flag" else "빼지 않고 표시만 남긴다") + ". 뺀 결과와 빼지 않은 결과를 모두 싣는다.",
        "invalidation_rules": "결과를 본 뒤에 마음에 안 드는 실행을 빼지 못하게, 무효로 할 경우를 미리 정한다. 운영자가 판단하는 누출은 무엇을 누출로 볼지 열거해 둔다.",
        "analysis": "같은 내용의 가설을 하나의 관계로 묶은 뒤 한쪽 방법에만 있는 관계와 둘 다에 있는 관계를 센다. "
                    + ("실행 하나씩 짝지어 세어, 같은 방법을 다시 돌린 차이(기준선)와 방법 사이의 차이를 같은 눈금으로 본다." if a["replicate_aggregation"] == "per_replicate"
                       else "반복을 합쳐서 센다. 기준선과 눈금이 달라 나란히 비교하기 어렵다.")
                    + (" 반복이 한 번이라 기준선이 없어 방법 사이의 차이는 해석하지 않는다." if obj["replicates"] < 2 else "")}


# 하나씩 승인할 항목을 풀어 쓴 말
ITEMS = {"eligibility": "무엇을 적격으로 셀까", "invalidation_rules": "어떤 실행을 무효로 할까", "analysis": "어떻게 집계할까", "confirmatory": "결과를 어떻게 판정할까"}
REASONS = [["not_found", "없는 자료다(출처가 열리지 않는다)"], ["off_topic", "주제와 맞지 않는다"], ["not_public", "공개 자료가 아니다"], ["duplicate", "이미 있는 자료와 겹친다"],
           ["other", "그 밖의 이유"]]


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

    def have(self):
        """등록된 자료 {이름: SRC}"""
        v = self.v()
        return {v.json(f"evidence/{e['subject']}/meta.json")["title"].split()[-1]: e["subject"] for e in v.of("source.added")}

    def do_sources(self, job, _):
        if not self.v().of("case.added"):
            self.mwb(job, "case", "add", "--name", "가상 기업 한빛산업인쇄", "--usage", "development", "--stage", "V0", "--test-data")
        for n in NAMES[:3]:
            if n not in self.have():
                src = ROOT / f"fixtures/sources/{n}.txt"
                self.mwb(job, "source", "add", "--meta", PRACTICE / f"{n}.meta.json", "--original", src, "--snapshot", src)

    def do_candidates(self, job, a):
        """AI가 찾은 후보를 운영자의 결정대로 등록하거나 거절한다. 열리지 않는 출처를 등록하려 하면 mwb가 거부한다."""
        said = {str(x.get("key")): x for x in a.get("choices", []) if isinstance(x, dict)}
        cands = json.loads((PRACTICE / "candidates.json").read_bytes())["candidates"]
        if any(said.get(c["key"], {}).get("take") not in (True, False) for c in cands):
            job.add("후보 검토", "후보마다 등록할지 거절할지 정해 주세요.", 1)
            raise Stop
        base = json.loads((PRACTICE / "need-1.meta.json").read_bytes())
        for c in sorted(cands, key=lambda c: c["opens"]):  # 거부될 것을 먼저 해 보아, 거부되면 아무것도 등록하지 않는다
            if said[c["key"]]["take"] and c["key"] not in self.have():
                meta = {**base, "title": f"[TEST] 가상 문서 {c['key']}", "collection_note": f"검색어: {c['query']}", "origin_checked": "opened" if c["opens"] else "not_opened"}
                f = self.dir / "candidate.meta.json"
                f.write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
                src = ROOT / (c["file"] or "fixtures/practice/need-8.txt")
                self.mwb(job, "source", "add", "--meta", f, "--original", src, "--snapshot", src)
        v = self.v()
        noted = {v.json(f"decisions/{e['subject']}.json")["text"] for e in v.of("decision.recorded") if e["data"]["kind"] == "candidate_rejected"}
        for c in cands:
            x = said[c["key"]]
            if not x["take"] and c["key"] not in noted:
                rule = x.get("reason") if x.get("reason") in dict(REASONS) else "other"
                self.mwb(job, "decide", "--kind", "candidate_rejected", "--target", "CASE-0001", "--rule", rule, "--text", c["key"],
                         "--rationale", dict(REASONS)[rule], "--by", "연습")
        self.mwb(job, "bundle", "freeze", "--case", "CASE-0001", "--sources", ",".join(sorted(self.have().values())))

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
                if box[p["at"][-1]] != got:
                    obj["draft"]["operator_changes"].append({"item": ".".join(map(str, p["at"])), "note": f"{p['name']}: {dict(map(tuple, p['choices']))[got]}"})
                box[p["at"][-1]] = got
        obj["min_valid_runs_per_arm"] = obj["replicates"]
        obj["draft"]["rationale"] = rationales(obj)
        f = self.dir / "prereg.json"
        f.write_text(json.dumps(obj, ensure_ascii=False, indent=1), "utf-8")
        self.mwb(job, "exp", "prereg", f)

    def items(self):
        """하나씩 승인할 항목 [(이름, 승인했는가)]"""
        from mwb.experiment import key_items
        v = self.v()
        exp = Exp(v, E)
        return [(k, decided(v, "prereg_item_approval", f"{exp.ref}#{k}")) for k in key_items(exp.rec)]

    def do_item(self, job, a):
        if a.get("item") not in [k for k, ok in self.items() if not ok]:
            job.add("항목 승인", "승인할 항목이 아닙니다.", 1)
            raise Stop
        self.mwb(job, "decide", "--kind", "prereg_item_approval", "--target", f"{E}/v1#{a['item']}", "--text", "승인", "--rationale", "읽고 동의함", "--by", "연습")

    def do_approve(self, job, _):
        self.mwb(job, "decide", "--kind", "prereg_approval", "--target", f"{E}/v1", "--text", "승인", *BY)

    def do_anchor(self, job, a):
        h = self.mwb(job, "anchor")[1]
        self.mwb(job, "anchor", "--declared", h, "--medium", str(a.get("medium") or "").strip() or "연습이라 남기지 않음")

    def do_issue(self, job, _):
        self.mwb(job, "run", "issue", E)

    def human(self, run_id):
        """사전등록에서 사람이 직접 쓰기로 한 방법의 실행인가."""
        exp = Exp(self.v(), E)
        return run_id in exp.runs and exp.arms[exp.runs[run_id]["arm"]]["profile"]["agent"] == "사람"

    def do_standin(self, job, _):
        ev, folder = self.live()
        if self.human(ev["subject"]):
            job.add("연습용 대역", "이 과업은 사전등록에서 직접 쓰기로 정했습니다. 대역이 쓰면 그 실행은 무효가 됩니다.", 1)
            raise Stop
        stand_in_write(folder)
        self.note(writer="대역", token=ev["data"]["token"])
        job.add("연습용 대역", f"out/{'record' if is_eval(ev) else 'submission'}.json을 썼습니다.", 0)

    def do_write(self, job, a):
        ev, folder = self.live()
        if not self.human(ev["subject"]):
            job.add("직접 쓴 글", "이 과업은 사전등록에서 대역이 하기로 정했습니다. 직접 쓰면 그 실행은 무효가 됩니다.", 1)
            raise Stop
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
        """대역이 할 과업을 이어서 한다. 직접 쓰기로 한 과업을 만나면 멈춘다."""
        job.total = self.progress()["runs_total"] - self.progress()["runs_done"]
        while True:
            ev, _f = self.live()
            if not ev:
                if not Exp(self.v(), E).next_run():
                    break
                self.do_issue(job, {})
                ev, _f = self.live()
            if self.human(ev["subject"]):
                job.add("연습용 대역", "다음 과업은 직접 쓰기로 정한 과업이라 여기서 멈춥니다.", 0)
                break
            self.do_standin(job, {})
            self.do_submit(job, {})
            job.done += 1

    def controls(self):
        """심어 둘 보정용 카드 2장: 이미 있는 가설의 복제와, 근거 없는 수치를 넣은 결함 카드."""
        from mwb.experiment import submission_of
        exp = Exp(self.v(), E)
        bad_runs = exp.mechanical_invalid()
        for run in (x["run_id"] for x in exp.plan if exp.run_status(x["run_id"])[0] == "valid" and x["run_id"] not in bad_runs):
            hyps = submission_of(exp, run)["hypotheses"]
            if hyps:
                h = hyps[0]
                keep = {k: h[k] for k in ("title", "body", "human_social_impact", "claims")}
                bad = json.loads(json.dumps(keep))
                first = next(iter(bad["body"]))
                bad["title"], bad["body"][first] = "심은 카드", (bad["body"][first] + " 구매자는 월 300만원을 낸다고 한다.")[:600]
                f = self.dir / "controls.json"
                f.write_text(json.dumps({"schema": "mutation.control_cards/0.2", "cards": [
                    {"control_kind": "duplicate", "duplicate_of": f"{run}#{h['local_id']}", "case_id": "CASE-0001", **keep},
                    {"control_kind": "defective", "case_id": "CASE-0001", **bad}]}, ensure_ascii=False, indent=1), "utf-8")
                return f
        return None

    def do_seal(self, job, _):
        want, f = Exp(self.v(), E).rec["control_cards"], None
        if want:
            f = self.controls()
            if not f:
                job.add("봉인", "심어 둘 카드를 만들 가설이 하나도 없습니다. 유효한 실행이 가설을 내지 않았습니다.", 1)
                raise Stop
        self.mwb(job, "exp", "seal", E, *(["--control-cards", f] if f else []))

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
        if len(v.of("source.added")) < 3:
            return "sources", 1
        if not v.of("bundle.frozen"):
            return "candidates", 1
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
                return ("items", 2) if any(not ok for _, ok in self.items()) else ("approve", 2)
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
        if key == "candidates":
            c = json.loads((PRACTICE / "candidates.json").read_bytes())
            d["topic"], d["reasons"] = c["topic"], REASONS
            d["candidates"] = [{**x, "text": (ROOT / x["file"]).read_text("utf-8") if x["opens"] else None, "file": None} for x in c["candidates"]]
        if key == "items":
            rec = Exp(v, E).rec
            d["items"] = [{"item": k, "ask": ITEMS[k], "done": ok, "why": rec["draft"]["rationale"][k], "what": plain_item(rec, k, {x["id"]: x["label"] for x in Exp(v, E).spec(rec["rubric"])["body"]["dimensions"]} | {"novelty": "신규성"})} for k, ok in self.items()]
        if key == "prereg":
            d["files"] = {"prereg.json": (PRACTICE / "prereg.json").read_text("utf-8")}
            d["proposal"], d["reviewed"] = PROPOSAL, REVIEWED
        if key in ("work", "eval_work"):
            ev, folder = self.live()
            d["files"] = {p.relative_to(folder).as_posix(): p.read_text("utf-8", "replace") for p in sorted(folder.rglob("*"), key=order) if p.is_file()}
            d["packet"] = str(folder)
            d["written"] = next((n for n in ("submission.json", "record.json") if (folder / "out" / n).exists()), None)
            if key == "work":
                d["run"], d["stage"] = ev["subject"], ev["data"]["stage"]
                d["rejected"] = sum(1 for e in v.of("submission.rejected", subject=ev["subject"]) if e["data"].get("token") == ev["data"]["token"])
                d["human"] = self.human(ev["subject"])
                d["form"] = self.form(ev, folder) if d["human"] else None
            else:
                d["who"] = next(n for r, s, n in EVALS if (r, s or "operator") == (ev["data"]["role"], ev["data"]["slot"]))
        if key == "eval_issue":
            d["who"] = self.next_eval()[2]
        if key == "adjudicate":
            d["cards"], d["planted"] = self.sheet(), Exp(v, E).rec["control_cards"]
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


OUTCOME = {"eligible_relations": "적격 관계의 수", "unique_vs_baseline": "기준 방법에는 없고 이 방법에만 있는 적격 관계의 수", "verdict_distribution": "판정의 분포",
           "operations": "운영 기록(시간, 실패)"}
DIVERSITY = {"undefined": "정하지 않음", "cluster_count": "서로 다른 관계의 수로 본다", "tag_distribution:path": "추론 경로별 분포로 본다"}


def plain_item(rec, k, names):
    """사전등록의 항목을 읽을 수 있는 말로."""
    if k == "eligibility":
        e = rec["eligibility"]
        return [f"{names.get(d, d)}의 판정이 {', '.join(f'‘{v}’' for v in x)} 가운데 하나" for d, x in e["dimensions"].items()] + [
            "평가자 일치: " + {"all": "모두 인정해야 한다", "any": "한 명만 인정해도 된다"}[e["assessor_agreement"]],
            "적대적 검토: " + {"exclude_if_refuted_flag": "반증 표시가 있으면 뺀다", "none": "참고만 한다"}[e["adversarial_use"]]]
    if k == "invalidation_rules":
        return [f"{r['id']}: {r['text']}" + ("" if r["kind"] != "operator_judged" else " (운영자가 판단)") for r in rec["invalidation_rules"]]
    if k == "analysis":
        a = rec["analysis"]
        return ["반복을 " + {"union": "합쳐서 센다", "per_replicate": "하나씩 따로 센다"}[a["replicate_aggregation"]], "분석 단위: " + {"case": "회사(사례)", "run": "실행"}[a["unit"]], "가장 먼저 볼 결과: " + OUTCOME[a["primary_outcome"]],
                "다양성: " + DIVERSITY[a["diversity"]]]
    return [json.dumps(rec[k], ensure_ascii=False)]


def order(p):
    """패킷 파일을 읽을 순서로."""
    first = ("BRIEF.md", "CONTRACT.md", "cards.json", "rubric.json", "template.json")
    return (first.index(p.name) if p.name in first else 9, p.as_posix())


def stand_in_write(folder):
    stand_in.main(folder)


def new_folder(home):
    return Path(home) / datetime.now().strftime("%Y%m%d-%H%M%S")
