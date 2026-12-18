"""인수 조건 4의 준비: docs/PRACTICE.md의 명령을 적힌 그대로 PowerShell에서 실행한다. 사람이 해 보는 것을 대신하지는 않는다."""
import json
import re
import shutil
import subprocess
import sys

import pytest

from world import REPO

FILL = """$j = Get-Content -Raw -Encoding UTF8 "$env:MWB_VAULT\\derived\\EXP-0001\\adjudication.json" | ConvertFrom-Json
foreach ($x in $j.items) { $x.operator_eligible = $true; $x.basis = "ok" }
[IO.File]::WriteAllText("$env:MWB_VAULT\\derived\\EXP-0001\\adjudication.json", ($j | ConvertTo-Json -Depth 9))"""


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="Windows PowerShell 안내")
def test_every_command_in_the_guide_works(tmp_path):
    text = (REPO / "docs/PRACTICE.md").read_text("utf-8")
    blocks = re.findall(r"^```powershell\n(.*?)\n```$", text, re.M | re.S)
    assert len(blocks) > 30 and all("\n" not in b for b in blocks)  # 앱의 실행 단추는 한 줄짜리에만 붙는다
    script = ["$ErrorActionPreference = 'Stop'"]
    for b in blocks:
        b = b.replace(r"cd C:\Users\chpyo\Project_MUTATION", f"cd '{REPO}'").replace(r"C:\Users\chpyo\wb_practice", str(tmp_path / "practice"))
        if b.startswith("notepad") and b.endswith('adjudication.json"'):
            b = FILL
        elif b.startswith("notepad"):
            b = "if (-not (Test-Path " + b.split(" ", 1)[1] + ")) { throw 'no file' }"
        script += [b, f"if ($LASTEXITCODE) {{ Write-Output 'FAILED: {len(script)}'; exit 9 }}"]
    f = tmp_path / "guide.ps1"
    f.write_bytes(b"\xef\xbb\xbf" + "\n".join(script).encode("utf-8"))
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f)], capture_output=True, timeout=900)
    out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
    assert r.returncode == 0, out[-3000:]
    d = tmp_path / "practice/vault/derived/EXP-0001"
    rep = (d / "report.md").read_text("utf-8")
    assert "시험용 — 연구 기록 아님" in rep and "기준선 없음" not in rep and "### 3.5 한쪽에만 있는 관계의 내역" in rep
    assert "초안을 따로 검토한 주체: AI 세션(Claude" in rep and "Codex CLI" in rep and "| duplicate |" in rep and "armG: 2개" in rep
    assert "불일치 **mechanistic_validity**: A1 조건부 성립, A2 판단 유보" in (d / "adjudication.md").read_text("utf-8")
    assert "RUN-" not in (d / "adjudication.md").read_text("utf-8")
    assert len(json.loads((d / "summary.json").read_bytes())["union"]["all"]) == 2
