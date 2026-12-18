"""원문 저장 도구(tools/collect, mwb 본체 아님)의 네트워크를 쓰지 않는 부분."""
import importlib.util

import pytest

from world import REPO

spec = importlib.util.spec_from_file_location("save_page", REPO / "tools/collect/save_page.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def test_text_keeps_words_and_drops_code():
    page = "<html><head><title>t</title><style>p{}</style></head><body><script>alert(1)</script><nav>메뉴</nav><p>본문 &amp; 글</p><div>둘째  줄</div></body></html>"
    assert tool.page_text(page) == "메뉴\n본문 & 글\n둘째 줄"


def test_korean_addresses_are_encoded():
    assert tool.wire_url("https://ko.wikipedia.org/wiki/안전표지?a=가#조각") == "https://ko.wikipedia.org/wiki/%EC%95%88%EC%A0%84%ED%91%9C%EC%A7%80?a=%EA%B0%80"
    assert tool.wire_url("https://example.org/a%20b?x=1") == "https://example.org/a%20b?x=1"


@pytest.mark.parametrize("url,nn", [("http://127.0.0.1:8765/", "01"), ("file:///C:/x", "01"), ("https://example.org/", "1"), ("ftp://example.org/x", "01")])
def test_refuses_private_addresses_and_bad_input(url, nn, capsys):
    with pytest.raises(SystemExit) as e:
        tool.main(url, nn)
    assert e.value.code == 2 and "저장하지 않음" in capsys.readouterr().out
