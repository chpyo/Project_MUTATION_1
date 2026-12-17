"""바이트, 해시, 정규화, 엄격한 JSON. (ADR-0005)"""
import functools
import hashlib
import json
import os
import stat
import unicodedata
from pathlib import Path

CANON_RULE = "canon/0.1"


class Rejection(Exception):
    """규칙에 따른 거부. 원장에 .rejected 사건으로 남는다."""

    def __init__(self, code, message, details=None, subject=None):
        super().__init__(message)
        self.code, self.message = code, message
        self.details = details or []
        self.subject = subject
        self.logged = False

    def mark_logged(self):
        """이미 더 자세한 사건으로 기록했다는 표시."""
        self.logged = True
        return self


class UsageError(Exception):
    """명령을 잘못 쓴 경우나 Vault 상태 때문에 쓸 수 없는 경우. 사건을 남기지 않는다."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def normalize(obj):
    """원장 사건에 쓸 수 있는 값으로 바꾼다. 실수, 짝 없는 서로게이트, NFC 뒤의 중복 키는 거부한다."""
    if obj is None or isinstance(obj, (bool, int)):
        return obj
    if isinstance(obj, str):
        try:
            obj.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("짝 없는 서로게이트는 기록할 수 없다") from None
        return unicodedata.normalize("NFC", obj)
    if isinstance(obj, (list, tuple)):
        return [normalize(x) for x in obj]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if not isinstance(k, str):
                raise ValueError("키는 문자열이어야 한다")
            k = normalize(k)
            if k in out:
                raise ValueError("정규화 뒤 중복되는 키")
            out[k] = normalize(v)
        return out
    raise ValueError(f"기록할 수 없는 형식: {type(obj).__name__}")


def canon(obj) -> bytes:
    """사건 자기 해시 전용 정규화(CANON_RULE)."""
    return json.dumps(normalize(obj), ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def fold(rel: str) -> str:
    """대소문자와 유니코드 형태를 구분하지 않는 파일 시스템에서 같은 이름인지 비교하는 열쇠."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", rel).casefold())


def pretty(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _no_dup(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("중복 키")
        out[k] = v
    return out


def _no_float(_):
    raise ValueError("실수는 쓸 수 없다. 정수나 문자열로 적는다")


def decode_text(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        raise Rejection("encoding", "UTF-16으로 저장된 파일이다. UTF-8로 다시 저장해야 한다")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Rejection("encoding", "UTF-8이 아니다(CP949 등). UTF-8로 다시 저장해야 한다") from None


def strict_json(data: bytes):
    text = decode_text(data)
    try:
        obj = json.loads(text, object_pairs_hook=_no_dup, parse_float=_no_float, parse_constant=_no_float)
        normalize(obj)
        return obj
    except json.JSONDecodeError as e:
        raise Rejection("json", f"JSON이 아니다: {e.lineno}행 {e.colno}열") from None
    except RecursionError:
        raise Rejection("json", "JSON의 중첩이 너무 깊다") from None
    except ValueError as e:
        raise Rejection("json", f"JSON 규칙 위반: {e}") from None


def read_json(path):
    return strict_json(Path(path).read_bytes())


def is_reparse(path) -> bool:
    """심볼릭 링크, 정션 등 재분석점."""
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)


def long_path(path):
    """Windows가 특별하게 다루는 이름(nul, 끝이 점인 이름)과 긴 경로도 그대로 다룰 수 있는 경로."""
    p = os.path.abspath(path)
    return Path("\\\\?\\" + p) if os.name == "nt" and not p.startswith("\\\\") else Path(p)


def walk_files(root):
    """재분석점을 따라가지 않고 (상대 경로, 종류)를 낸다. 종류: file | reparse | other"""
    root = long_path(root)
    stack = [root]
    while stack:
        d = stack.pop()
        for name in sorted(os.listdir(d)):
            p = d / name
            rel = p.relative_to(root).as_posix()
            if is_reparse(p):
                yield rel, "reparse"
            elif p.is_dir():
                stack.append(p)
            elif p.is_file():
                yield rel, "file"
            else:
                yield rel, "other"


def remove_tree(root):
    """재분석점의 대상은 건드리지 않고 폴더를 지운다."""
    root = root if str(root).startswith("\\\\") else long_path(root)
    if is_reparse(root):
        raise UsageError(f"재분석점은 지우지 않는다: {root}")
    for name in os.listdir(root):
        p = root / name
        if is_reparse(p):
            if p.is_symlink() and not os.path.isdir(p):
                os.unlink(p)
            else:
                try:
                    os.rmdir(p)
                except NotADirectoryError:
                    os.unlink(p)
        elif p.is_dir():
            remove_tree(p)
        else:
            try:
                os.unlink(p)
            except PermissionError:
                os.chmod(p, stat.S_IWRITE)
                os.unlink(p)
    os.rmdir(root)


def same_or_under(child, parent) -> bool:
    c = os.path.normcase(os.path.realpath(child))
    p = os.path.normcase(os.path.realpath(parent))
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


@functools.lru_cache(maxsize=1)
def code_sha() -> str:
    """Workbench 코드 전체의 해시. 사건마다 남긴다."""
    here = Path(__file__).parent
    h = hashlib.sha256()
    for p in sorted(here.glob("*.py")):
        h.update(p.name.encode() + b"\0" + sha_file(p).encode() + b"\n")
    return h.hexdigest()
