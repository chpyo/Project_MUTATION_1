"""연습 앱 서버. 이 PC에서만 열리고(127.0.0.1) 정해진 mwb 명령만 실행한다. 표준 라이브러리만 쓴다.

    .venv\\Scripts\\python tools\\practice_app\\server.py --open

mwb 본체가 아니다. 본체(src/mwb)는 네트워크를 쓰지 않는다.
"""
import argparse
import hashlib
import importlib
import json
import secrets
import sys
import threading
import traceback
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
TOKEN = secrets.token_hex(16)
KINDS = ("막혔다", "설명이 모자라다", "틀렸다", "이렇게 바꾸면 좋겠다", "잘 됐다")


class Job:
    """한 번의 실행. 화면이 진행을 물어본다."""

    def __init__(self, action):
        self.action, self.lines, self.running, self.failed, self.done, self.total = action, [], True, False, 0, 0

    def add(self, cmd, out, code):
        self.lines.append({"cmd": cmd, "out": out, "code": code})

    def view(self):
        return {"action": self.action, "lines": self.lines[-80:], "running": self.running, "failed": self.failed, "done": self.done, "total": self.total}


class App:
    def __init__(self, home, feedback, reload=False):
        self.home, self.feedback, self.reload = Path(home), Path(feedback), reload
        self.job, self.lock, self.sig, self.steps = None, threading.RLock(), None, None

    # ------------------------------------------------ 고친 코드를 다시 읽기
    def logic(self):
        files = [HERE / "steps.py", *sorted((ROOT / "src/mwb").glob("*.py")), ROOT / "fixtures/practice/stand_in.py"]
        sig = [p.stat().st_mtime_ns for p in files]
        if self.steps is None:
            self.steps, self.sig = importlib.import_module("steps"), sig
        elif self.reload and sig != self.sig and not (self.job and self.job.running):
            # 고친 코드를 다시 읽는다. 모듈을 통째로 갈아 끼우므로 앱을 따로 켰을 때만 한다(시험 프로세스에서는 다른 시험이 같은 모듈을 쓴다)
            for m in [m for m in sys.modules if m in ("steps", "stand_in") or m.split(".")[0] == "mwb"]:
                del sys.modules[m]
            self.steps, self.sig = importlib.import_module("steps"), sig
        return self.steps

    def current(self):
        s, p = self.logic(), self.home / "current.txt"
        name = p.read_text("utf-8").strip() if p.exists() else ""
        return s.Practice(self.home / name) if name and (self.home / name).is_dir() else None

    # ------------------------------------------------ 화면이 부르는 것
    def state(self):
        with self.lock:
            s = self.logic()
            d = {"chapters": s.CHAPTERS, "kinds": KINDS, "page": page_sha(), "job": self.job.view() if self.job else None, "feedback": self.notes()}
            if not (self.job and self.job.running):
                p = self.current()
                d["step"] = p.describe() if p else {"key": "welcome", "chapter": 0, "events": 0}
            return d

    def act(self, name, args):
        with self.lock:
            if self.job and self.job.running:
                return {"error": "앞의 작업이 아직 끝나지 않았습니다."}
            s, p = self.logic(), self.current()
            if name == "new":
                p = s.Practice(s.new_folder(self.home))
                p.dir.mkdir(parents=True)
                (self.home / "current.txt").write_text(p.dir.name, "utf-8")
                name = "init"
            fn = getattr(p, "do_" + name, None) if p and name.replace("_", "").isalpha() else None
            if not fn:
                return {"error": "없는 동작입니다."}
            self.job = Job(name)
            threading.Thread(target=self._run, args=(s, fn, self.job, args), daemon=True).start()
            return {"ok": True}

    def _run(self, s, fn, job, args):
        try:
            fn(job, args)
        except s.Stop:
            job.failed = True
        except Exception:  # 앱의 결함. 의견에 함께 남도록 화면에 보인다
            job.failed = True
            job.add("앱 오류", traceback.format_exc()[-1500:], 1)
        job.running = False

    # ------------------------------------------------ 의견
    def notes(self):
        rows = [json.loads(x) for x in self.feedback.read_text("utf-8").splitlines() if x.strip()] if self.feedback.exists() else []
        r = self.feedback.with_name("responses.json")
        try:
            back = json.loads(r.read_bytes()) if r.exists() else {}
        except ValueError:  # 쓰는 중
            back = {}
        return [{**{k: x[k] for k in ("id", "at", "kind", "text", "where")}, "reply": back.get(x["id"])} for x in rows]

    def add_note(self, a):
        text = str(a.get("text", "")).strip()[:4000]
        if not text or a.get("kind") not in KINDS:
            return {"error": "내용을 적어 주세요."}
        with self.lock:
            last = self.job.view() if self.job else None
            row = {"id": f"FB-{len(self.notes()) + 1:03d}", "at": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": a["kind"], "text": text,
                   "where": str(a.get("where", ""))[:200], "practice": (self.home / "current.txt").read_text("utf-8") if (self.home / "current.txt").exists() else "",
                   "last": {"action": last["action"], "failed": last["failed"], "lines": [{**x, "out": x["out"][-600:]} for x in last["lines"][-3:]]} if last else None}
            self.feedback.parent.mkdir(parents=True, exist_ok=True)
            with open(self.feedback, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return {"ok": True, "id": row["id"]}


def page_sha():
    return hashlib.sha256((HERE / "index.html").read_bytes()).hexdigest()[:12]


def handler(app, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, x in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                         ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                         ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:")):
                self.send_header(k, x)
            self.end_headers()
            self.wfile.write(data)

        def allowed(self, api=True):
            """다른 웹 페이지가 이 서버에 명령을 보내지 못하게 한다."""
            if self.headers.get("Host") not in hosts or (api and not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN)):
                self.send(403, {"error": "허용되지 않은 요청"})
                return False
            return True

        def answer(self, fn):
            try:
                self.send(200, fn())
            except Exception:
                self.send(500, {"error": traceback.format_exc()[-1500:]})

        def do_GET(self):
            if self.path == "/" and self.allowed(api=False):
                html = (HERE / "index.html").read_bytes()
                self.send(200, html.replace(b"__TOKEN__", TOKEN.encode()).replace(b"__PAGE__", page_sha().encode()), "text/html")
            elif self.path == "/api/state" and self.allowed():
                self.answer(app.state)
            elif self.path not in ("/", "/api/state"):
                self.send(404, {"error": "없음"})

        def do_POST(self):
            if not self.allowed():
                return
            n = int(self.headers.get("Content-Length") or 0)
            if n > 2_000_000:
                return self.send(413, {"error": "너무 큽니다"})
            try:
                a = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self.send(400, {"error": "JSON이 아닙니다"})
            if self.path == "/api/do":
                self.answer(lambda: app.act(str(a.get("action", "")), a))
            elif self.path == "/api/feedback":
                self.answer(lambda: app.add_note(a))
            else:
                self.send(404, {"error": "없음"})
    return H


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # Windows에서는 켜면 같은 포트에 둘이 열린다
    daemon_threads = True


def serve(port, home, feedback, reload=False):
    app = App(home, feedback, reload)
    app.home.mkdir(parents=True, exist_ok=True)
    httpd = Server(("127.0.0.1", port), None)
    httpd.RequestHandlerClass = handler(app, httpd.server_address[1])
    return httpd, app


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--home", default=str(Path.home() / "wb_practice"))
    p.add_argument("--feedback", default=str(ROOT / "feedback" / "practice.jsonl"))
    p.add_argument("--open", action="store_true")
    a = p.parse_args()
    url = f"http://127.0.0.1:{a.port}/"
    try:
        httpd, _ = serve(a.port, a.home, a.feedback, reload=True)
    except OSError:
        print(f"이미 열려 있거나 포트를 쓸 수 없습니다: {url}")
        if a.open:
            webbrowser.open(url)
        return
    print(f"연습 앱: {url}  (끄려면 이 창을 닫습니다)", flush=True)
    if a.open:
        webbrowser.open(url)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
