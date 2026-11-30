# M0 트레이 시험 exe 빌드 (Windows PowerShell)
# 사용: agent-windows\m0 폴더에서  powershell -ExecutionPolicy Bypass -File .\build_m0.ps1
# 결과: dist\teachercall-m0-probe.exe  (서명 없음. SmartScreen·백신 반응을 그대로 docs/M0.md에 적는다)
$ErrorActionPreference = "Stop"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv가 필요합니다: https://docs.astral.sh/uv/ 의 설치 안내를 따르세요."
    exit 1
}

uv venv --python 3.12 .venv
uv pip install --python .venv -r requirements.txt
.\.venv\Scripts\pyinstaller.exe --onefile --console --name teachercall-m0-probe probe.py
Write-Host "완료: dist\teachercall-m0-probe.exe"
