"""웹 페이지 하나를 그대로 저장한다. 운영자가 실행한다. 조사 세션이 낸 주소를 다시 열어 원문을 만든다(ADR-0016, 제안).

    python tools/collect/save_page.py "<주소>" <두 자리 번호>

mwb 본체가 아니다. 본체는 네트워크를 쓰지 않는다. 이 도구는 2026-12-18의 시험에서 썼고 연구 방법으로 승인된 것이 아니다.

out/found/NN.html(받은 그대로), NN.txt(본문 글), NN.meta.json(주소, 시각, 해시)을 쓴다. 글 페이지만 받는다(PDF 등은 받지 않는다).
"""
import hashlib
import html
import ipaddress
import json
import re
import socket
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

MAX = 3_000_000
SKIP = {"script", "style", "noscript", "svg", "template", "head", "iframe"}
BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "ul", "ol", "dd", "dt", "blockquote", "pre"}


class Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        elif tag in BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip:
            self.skip -= 1
        elif tag in BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def wire_url(url):
    """한글이 든 주소를 서버에 보낼 수 있는 꼴로 바꾼다. 조각(#…)은 뺀다."""
    u = urllib.parse.urlsplit(url)
    host = u.hostname.encode("idna").decode("ascii") + (f":{u.port}" if u.port else "")
    return urllib.parse.urlunsplit((u.scheme, host, urllib.parse.quote(u.path, safe="/%:@!$&'()*+,;=~-._"),
                                    urllib.parse.quote(u.query, safe="=&%:@!$'()*+,;/?~-._"), ""))


def page_text(page):
    """HTML에서 글만 뽑는다. 스크립트와 스타일은 버리고 메뉴는 남는다(무엇이 본문인지 판단하지 않는다)."""
    p = Text()
    p.feed(page)
    text = html.unescape("".join(p.out))
    return "\n".join(x for x in (re.sub(r"[ \t\r\f\v\u00a0]+", " ", ln).strip() for ln in text.split("\n")) if x)


def stop(msg):
    print("저장하지 않음: " + msg)
    sys.exit(2)


def main(url, nn):
    if not re.fullmatch(r"\d{2}", nn):
        stop("번호는 두 자리 숫자다(01, 02, …)")
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        stop("http(s) 주소가 아니다")
    try:
        for info in socket.getaddrinfo(u.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local:
                stop("공개된 주소가 아니다")
    except socket.gaierror:
        stop("주소를 찾을 수 없다")
    req = urllib.request.Request(wire_url(url), headers={"User-Agent": "Mozilla/5.0 (compatible; research-fetch/0.1)", "Accept": "text/html,text/plain;q=0.9",
                                               "Accept-Language": "ko,en;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            ctype, charset, final, status = r.headers.get_content_type(), r.headers.get_content_charset(), r.geturl(), r.status
            if ctype not in ("text/html", "text/plain", "application/xhtml+xml"):
                stop(f"글 페이지가 아니다({ctype})")
            raw = r.read(MAX + 1)
    except Exception as e:  # 열리지 않는 주소
        stop(f"열리지 않는다({type(e).__name__}: {str(e)[:120]})")
    if len(raw) > MAX:
        stop("너무 크다")
    if not charset:
        m = re.search(rb"charset=[\"']?([A-Za-z0-9_-]+)", raw[:4000])
        charset = m.group(1).decode("ascii") if m else "utf-8"
    try:
        page = raw.decode(charset)
    except (LookupError, UnicodeDecodeError):
        try:
            page = raw.decode("utf-8")
        except UnicodeDecodeError:
            page = raw.decode("cp949", "replace")
    text = page_text(page) if ctype != "text/plain" else "\n".join(x.strip() for x in page.split("\n") if x.strip())
    if len(text) < 200:
        stop(f"본문이 거의 없다(글자 {len(text)}). 스크립트로 그리는 페이지일 수 있다")
    out = Path("out/found")
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{nn}.html").write_bytes(raw)
    (out / f"{nn}.txt").write_text(text, "utf-8")
    meta = {"url": url, "final_url": final, "status": status, "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "content_type": ctype,
            "raw_sha256": hashlib.sha256(raw).hexdigest(), "text_sha256": hashlib.sha256(text.encode()).hexdigest(), "chars": len(text)}
    (out / f"{nn}.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
    print(f"저장: out/found/{nn}.txt (글자 {len(text)}), 조회 시각 {meta['retrieved_at']}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python tools/save_page.py <url> <NN>")
    main(sys.argv[1], sys.argv[2])
