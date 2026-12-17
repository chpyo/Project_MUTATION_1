"""Vault: 추가 전용 원장, 원자적 쓰기와 복구, 잠금, 검증, 고정점. (ADR-0003, ADR-0004)

쓰기 순서: tmp/<tx>/ 에 파일 -> 원장에 사건 추가(한 번의 쓰기 + fsync) -> 정식 위치로 이름 변경.
수락 여부는 파일의 존재가 아니라 원장의 사건으로 판정한다.
"""
import json
import os
import secrets
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .util import (CANON_RULE, Rejection, UsageError, canon, code_sha, fold, normalize, pretty, remove_tree, same_or_under,
                   sha256, sha_file, strict_json, walk_files)

ZERO = "0" * 64
NOT_RECORDS = ("ledger", "tmp", "quarantine", "derived")
# 강제 종료 시험용. 시험이 함수로 바꿔 넣는다. 제품 경로에서는 아무 일도 하지 않는다.
FAULT_HOOK = None

VAULT_MD = """# MUTATION Research Vault

형식 판본: vault/0.1. 이 폴더는 Workbench 없이도 텍스트 편집기로 읽을 수 있다. 손으로 고치지 않는다.

| 위치 | 내용 |
| --- | --- |
| `vault.json` | 이 Vault의 설정(프로젝트 폴더, 패킷 루트) |
| `ledger/events.jsonl` | 일어난 일의 원본. 한 줄이 사건 하나. 상태는 여기서 계산한다 |
| `cases/`, `evidence/`, `bundles/` | 사례, 원천 자료(원본 + 메타 + 스냅샷), 자료 묶음 |
| `specs/` | 등록된 명세 판본의 사본 |
| `decisions/` | 사람의 승인·검토·무효·일탈 등의 기록 |
| `experiments/<EXP>/v<n>/` | 사전등록, 실행 계획, 동결한 명세 사본(`frozen/`) |
| `experiments/<EXP>/blind/` | 평가 카드와 출처 매핑. **매핑은 평가자에게 주지 않는다** |
| `experiments/<EXP>/eval/` | 평가·적대적 검토·군집·운영자 검토·판정 기록 |
| `runs/<RUN>/` | 제출물(받은 바이트 그대로), 거부된 제출물, 회수한 패킷 |
| `derived/` | 파생물. 지워도 다시 만들 수 있다 |
| `tmp/`, `quarantine/` | 쓰는 중인 파일, 중단된 쓰기의 잔여물 |

파일의 해시는 원 바이트의 SHA-256이다. 사건의 해시만 정규화(canon/0.1) 뒤 계산한다.

## 탐지하지 못하는 것

- 에이전트 세션 안에서의 패킷 밖 파일 접근, 실행 프로파일의 실제 적용 여부, 계정 수준의 커넥터·플러그인.
- 운영자가 지시문 외에 입력한 것(자기 보고와 첨부한 세션 기록에 의존한다).
- 고정점 없이는: 원장 마지막 줄들의 삭제, 원장을 통째로 다시 계산해 바꾸는 것.
- 고정점을 실제로 이 PC 밖에 남겼는지(선언만 기록한다).
- 인용은 맞지만 주장을 뒷받침하지 않는 근거. 스냅샷과 원본의 차이.
- 결정 기록을 사람이 썼는지 에이전트가 썼는지.
"""


def fault(point):
    if FAULT_HOOK:
        FAULT_HOOK(point)


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":  # os.kill(pid, 0)은 Windows에서 안전하지 않다
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return ctypes.get_last_error() == 5
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
        k.CloseHandle(ctypes.c_void_p(h))
        return bool(ok) and code.value == 259
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def pid_started(pid: int):
    """프로세스의 시작 시각(비교용 정수). 알 수 없으면 None. 재부팅 뒤 번호가 재사용된 경우를 가려낸다."""
    if sys.platform == "win32":
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return None
        t = [ctypes.c_ulonglong() for _ in range(4)]
        ok = k.GetProcessTimes(ctypes.c_void_p(h), *(ctypes.byref(x) for x in t))
        k.CloseHandle(ctypes.c_void_p(h))
        return t[0].value if ok else None
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def check_line(line: bytes, seq: int, prev: str):
    """사건 한 줄을 검사하고 사건을 돌려준다. 틀리면 ValueError."""
    ev = strict_json(line)
    if not isinstance(ev, dict) or not {"kind", "subject", "data", "files", "tx", "wb", "ts"} <= set(ev):
        raise ValueError("사건의 형태가 아니다")
    body = {k: v for k, v in ev.items() if k != "hash"}
    if canon(ev) != line:
        raise ValueError("정규화된 형태가 아니다")
    if ev.get("hash") != sha256(canon(body)):
        raise ValueError("자기 해시가 맞지 않는다")
    if ev.get("seq") != seq or ev.get("prev") != prev:
        raise ValueError("순번이나 직전 해시가 이어지지 않는다")
    return ev


class Vault:
    def __init__(self, root):
        self.root = Path(root)
        self.ledger = self.root / "ledger" / "events.jsonl"
        self.lock_path = self.root / "ledger" / "lock.json"
        self.writable = False
        self._events, self._files, self._files_at = None, {}, -1
        if not self.ledger.exists():
            raise UsageError(f"Vault가 아니다: {self.root}")
        try:
            cfg = json.loads((self.root / "vault.json").read_bytes())
            self.project, self.packet_root = Path(cfg["project_root"]), Path(cfg["packet_root"])
        except (OSError, ValueError, KeyError, TypeError):
            raise UsageError("vault.json을 읽을 수 없다. 백업에서 되돌린다") from None

    # ------------------------------------------------------------ 생성
    @classmethod
    def create(cls, root, project_root, packet_root):
        root = Path(root)
        if root.exists() and any(root.iterdir()):
            raise UsageError("내용이 있는 폴더에는 만들지 않는다")
        project_root, packet_root = Path(project_root).resolve(), Path(packet_root).resolve()
        if not project_root.is_dir():
            raise UsageError("프로젝트 폴더가 없다")
        if same_or_under(root, project_root) or same_or_under(project_root, root):
            raise UsageError("Vault는 프로젝트 폴더와 서로 포함 관계가 아니어야 한다")
        if same_or_under(packet_root, project_root) or same_or_under(packet_root, root):
            raise UsageError("패킷 루트는 프로젝트와 Vault의 하위가 아니어야 한다")
        (root / "ledger").mkdir(parents=True)
        cfg = pretty({"schema": "vault/0.1", "project_root": str(project_root), "packet_root": str(packet_root)})
        (root / "vault.json").write_bytes(cfg)
        (root / "ledger" / "events.jsonl").write_bytes(b"")
        v = cls(root)
        with v.writing():
            v.commit("vault.created", "vault", {}, {"VAULT.md": VAULT_MD.encode("utf-8")},
                     existing={"vault.json": sha256(cfg)})
        return v

    # ------------------------------------------------------------ 읽기
    def load(self):
        """(사건 목록, 꼬리 조각, 오류). 오류가 있으면 그 앞까지만 읽는다."""
        raw = self.ledger.read_bytes()
        cut = raw.rfind(b"\n") + 1
        body, tail = raw[:cut], raw[cut:]
        events, prev = [], ZERO
        for i, line in enumerate(body.split(b"\n")[:-1], 1):
            try:
                ev = check_line(line, i, prev)
            except (ValueError, Rejection) as e:
                return events, tail, f"{i}번째 줄: {e}"
            events.append(ev)
            prev = ev["hash"]
        return events, tail, None

    @property
    def events(self):
        if self._events is None:
            self._events, _, err = self.load()
            if err:
                raise UsageError(f"원장이 손상되었다({err}). `mwb verify`로 확인하고 백업에서 복원한다")
        return self._events

    def of(self, *kinds, subject=None):
        return [e for e in self.events if e["kind"] in kinds and (subject is None or e["subject"] == subject)]

    def last(self, *kinds, subject=None):
        r = self.of(*kinds, subject=subject)
        return r[-1] if r else None

    def next_id(self, prefix, kind, width=4):
        return f"{prefix}-{len({e['subject'] for e in self.of(kind)}) + 1:0{width}d}"

    def path(self, rel):
        return self.root / rel

    def bytes(self, rel):
        """기록 파일을 읽는다. 원장의 해시와 다르면 쓰지 않는다."""
        if self._files_at != len(self.events):
            self._files, self._files_at = self.recorded_files(), len(self.events)
        data = self.path(rel).read_bytes()
        if self._files.get(rel) != sha256(data):
            raise UsageError(f"기록 파일이 원장과 다르다: {rel}. `mwb verify`로 확인하고 백업에서 되돌린다")
        return data

    def json(self, rel):
        return strict_json(self.bytes(rel))

    def recorded_files(self):
        """원장이 아는 파일. 같은 경로는 한 번만 기록된다."""
        out = {}
        for e in self.events:
            out.update(e["files"])
        return out

    # ------------------------------------------------------------ 쓰기
    def writing(self, break_stale_lock=False):
        return _Writing(self, break_stale_lock)

    def _append(self, kind, subject, data, files, tx, actor):
        if not self.writable:
            raise RuntimeError("잠금 없이 쓰려 했다")
        evs = self.events
        body = normalize({
            "seq": len(evs) + 1, "ts": now_utc(), "kind": kind, "subject": subject, "data": data, "files": files,
            "tx": tx, "actor": actor, "wb": {"version": __version__, "code_sha256": code_sha()}, "canon": CANON_RULE,
            "prev": evs[-1]["hash"] if evs else ZERO})
        body["hash"] = sha256(canon(body))
        line = canon(body) + b"\n"
        with open(self.ledger, "ab", buffering=0) as f:
            if FAULT_HOOK:  # 쓰다 만 줄을 시험하기 위해 나눠 쓴다
                f.write(line[:40])
                fault("mid_append")
                f.write(line[40:])
            else:
                f.write(line)
            os.fsync(f.fileno())
        evs.append(body)
        return body

    def commit(self, kind, subject, data, files=None, existing=None, actor="workbench"):
        """files: {상대 경로: bytes 또는 복사할 Path}. existing: 이미 제자리에 있는 파일의 해시."""
        given, files = files or {}, {}
        known = {fold(r): r for r in self.recorded_files()} if given else {}
        for rel, src in given.items():
            rel = unicodedata.normalize("NFC", rel)
            if fold(rel) in known:  # NTFS는 대소문자를 구분하지 않는다
                raise Rejection("path_conflict", f"이미 있는 기록과 이름이 겹친다: {known[fold(rel)]}")
            known[fold(rel)] = rel
            files[rel] = src
        tx = secrets.token_hex(8)
        shas = dict(existing or {})
        stage = self.root / "tmp" / tx
        for rel, src in files.items():
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            data_bytes = src if isinstance(src, bytes) else Path(src).read_bytes()
            with open(dst, "wb") as f:
                f.write(data_bytes)
                f.flush()
                os.fsync(f.fileno())
            shas[rel] = sha256(data_bytes)
        fault("after_stage")
        ev = self._append(kind, subject, data, shas, tx if files else None, actor)
        fault("after_append")
        if files:
            self._install(stage, files)
        return ev

    def _install(self, stage, rels):
        for rel in rels:
            src, dst = stage / rel, self.root / rel
            if src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src, dst)
        remove_tree(stage)

    def recover(self):
        """쓰다가 죽은 흔적을 정리한다. 쓰기 명령이 시작할 때마다 부른다."""
        events, tail, err = self.load()
        if err:
            raise UsageError(f"원장이 손상되었다({err}). 쓰기를 중단한다. 백업에서 복원한다")
        self._events = events
        if tail:
            name = f"quarantine/ledger-tail-{len(events) + 1}-{secrets.token_hex(4)}.bin"
            self.path(name).parent.mkdir(exist_ok=True)
            self.path(name).write_bytes(tail)
            with open(self.ledger, "r+b") as f:
                f.truncate(self.ledger.stat().st_size - len(tail))
                os.fsync(f.fileno())
            self._append("ledger.tail_discarded", "ledger",
                         {"quarantined": name, "sha256": sha256(tail), "bytes": len(tail)}, {}, None, "workbench")
        tmp = self.root / "tmp"
        if not tmp.is_dir():
            return
        by_tx = {e["tx"]: e for e in self.events if e["tx"]}
        for d in sorted(tmp.iterdir()):
            ev = by_tx.get(d.name)
            if ev:
                for rel, _ in walk_files(d):
                    if sha_file(d / rel) != ev["files"].get(rel):
                        raise UsageError(f"중단된 쓰기의 파일이 원장과 다르다: {rel}")
                self._install(d, list(ev["files"]))
                self._append("recovery.completed", "vault", {"tx": d.name, "seq": ev["seq"]}, {}, None, "workbench")
            else:
                dst = self.root / "quarantine" / f"tx-{d.name}"
                dst.parent.mkdir(exist_ok=True)
                os.replace(d, dst)
                self._append("recovery.quarantined", "vault", {"tx": d.name}, {}, None, "workbench")

    # ------------------------------------------------------------ 검증
    def verify(self, anchor=None):
        """[(항목, ok|fail|warn, 설명)]. ADR-0004의 일곱 항목."""
        res = []
        add = lambda item, ok, msg="": res.append((item, "ok" if ok else "fail", msg))
        events, tail, err = self.load()
        add("1 원장 사슬", not err and not tail, err or ("쓰다 만 마지막 줄이 있다. 다음 쓰기 명령이 정리한다" if tail else
                                                    f"사건 {len(events)}개"))
        redacted = {e["data"]["target"] for e in events
                    if e["kind"] == "decision.recorded" and e["data"]["kind"] == "source_deletion"}
        files, bad = {}, []
        for e in events:
            files.update(e["files"])
        gone = lambda rel: any(rel.startswith(f"evidence/{s}/") or rel.endswith(f"/in/evidence/{s}.txt") for s in redacted)

        def actual(rel):
            try:
                return sha_file(self.root / rel)
            except FileNotFoundError:
                return None
        with ThreadPoolExecutor(8) as pool:  # 처음 여는 파일은 백신 검사로 느리다. 읽기만 나란히 한다
            found = dict(zip(files, pool.map(actual, files)))
        for rel, sha in files.items():
            if found[rel] is None:
                if not gone(rel):
                    bad.append(f"없음: {rel}")
            elif found[rel] != sha:
                bad.append(f"해시 다름: {rel}")
        add("2 기록 파일", not bad, "; ".join(bad) or f"파일 {len(files)}개")
        left = [rel for rel in files if redacted and gone(rel) and found[rel]]
        if left:
            res.append(("2 기록 파일", "warn", f"삭제하기로 한 자료의 남은 사본 {len(left)}개: " + "; ".join(left)))
        bad = self._check_refs(events)
        add("3 참조", not bad, "; ".join(bad))
        extra = [r for r, _ in walk_files(self.root) if r.split("/")[0] not in NOT_RECORDS and r not in files]
        res.append(("4 원장에 없는 파일", "warn" if extra else "ok", "; ".join(extra)))
        seen, bad = {}, []
        for e in events:
            if e["kind"] == "spec.registered" and seen.setdefault(e["subject"], e["data"]["sha256"]) != e["data"]["sha256"]:
                bad.append(e["subject"])
        add("5 명세 판본", not bad, "해시가 둘인 판본: " + ", ".join(bad) if bad else "")
        bad = []
        for e in events:
            if e["kind"] == "exp.preregistered":
                base = e["data"]["dir"]
                for rel, sha in e["data"]["frozen_manifest"].items():
                    p = self.root / base / "frozen" / rel
                    if not p.exists() or sha_file(p) != sha:
                        bad.append(f"{e['subject']}:{rel}")
        add("6 동결 사본", not bad, "; ".join(bad))
        if anchor:
            hit = [e["seq"] for e in events if e["hash"] == anchor]
            add("7 고정점", bool(hit), f"순번 {hit[0]}에 있다" if hit else
                "고정점이 사슬에 없다. 원장의 끝부분이 지워졌거나 원장이 바뀌었다")
        else:
            res.append(("7 고정점", "warn", "고정점을 주지 않았다. 원장 끝부분의 삭제는 확인되지 않았다"))
        return res

    @staticmethod
    def _check_refs(events):
        known, bad = {"vault", "ledger"}, []
        for e in events:
            d = e["data"]
            refs = []
            if e["kind"] == "source.added":
                refs = [d["case_id"]]
            elif e["kind"] == "bundle.frozen":
                refs = [d["case_id"], *d["sources"]]
            elif e["kind"] == "exp.preregistered":
                refs = [*d["bundles"], *d["cases"], *d["specs"]]
            elif e["kind"] in ("packet.issued", "submission.accepted", "attempt.failed", "attempt.abandoned"):
                refs = [e["subject"]]
            elif e["kind"] == "decision.recorded" and d["target_is_ref"]:
                refs = [d["target"]]
            bad += [f"순번 {e['seq']}: {r}" for r in refs if r not in known]
            if not e["kind"].endswith(".rejected"):
                known.add(e["subject"])
            known.update(d.get("runs", []) if e["kind"] == "exp.preregistered" else [])
        return bad


class _Writing:
    def __init__(self, vault, break_stale):
        self.v, self.break_stale = vault, break_stale

    def __enter__(self):
        me = canon({"pid": os.getpid(), "started": pid_started(os.getpid()), "ts": now_utc()})
        for attempt in (1, 2):
            try:
                fd = os.open(self.v.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0))
                os.write(fd, me)
                os.close(fd)
                break
            except FileExistsError:
                try:
                    lock = json.loads(self.v.lock_path.read_bytes())
                    pid, started = int(lock["pid"]), lock.get("started")
                except (ValueError, KeyError, TypeError, FileNotFoundError, PermissionError):
                    pid, started = -1, None
                    if self._just_made():
                        raise UsageError("다른 쓰기 명령이 진행 중이다(막 시작했다). 잠시 뒤 다시 한다") from None
                # 번호가 재사용됐으면 시작 시각이 다르다. 남의 프로세스라 시각을 읽을 수 없는 경우도 mwb가 아니다
                if pid_alive(pid) and (started is None or pid_started(pid) == started):
                    raise UsageError(f"다른 쓰기 명령이 진행 중이다(프로세스 {pid})") from None
                if not self.break_stale or attempt == 2:
                    raise UsageError("죽은 프로세스의 잠금이 남아 있다. 진행 중인 mwb 명령이 없음을 확인하고 "
                                     "`--break-stale-lock`을 붙여 다시 실행한다") from None
                os.unlink(self.v.lock_path)
        self.v.writable = True
        try:
            self.v.recover()
        except BaseException:
            self.__exit__()
            raise
        return self.v

    def _just_made(self):
        """잠금 파일을 만들고 내용을 쓰기 전의 짧은 틈인가."""
        try:
            return time.time() - self.v.lock_path.stat().st_mtime < 10
        except OSError:
            return False

    def __exit__(self, *_):
        self.v.writable = False
        try:
            os.unlink(self.v.lock_path)
        except FileNotFoundError:
            pass
        return False
