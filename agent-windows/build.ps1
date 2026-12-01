# 트레이 앱 exe 빌드 (Windows PowerShell). GitHub Actions도 같은 명령을 쓴다(.github/workflows/agent-windows.yml).
# 사용: agent-windows 폴더에서  powershell -ExecutionPolicy Bypass -File .\build.ps1
# 결과: build\CatchTeacher.exe  (Nuitka로 컴파일, 서명 없음. SmartScreen·백신 반응을 그대로 docs/M0.md에 적는다)
# -Build: 빌드 번호(자동 업데이트가 비교한다). GitHub Actions는 실행 번호를 준다. 주지 않으면 0(개발용, 스스로 업데이트하지 않음).
param([int]$Build = 0)
$ErrorActionPreference = "Stop"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv가 필요합니다: https://docs.astral.sh/uv/ 의 설치 안내를 따르세요."
    exit 1
}

uv sync --group dev --group build
New-Item -ItemType Directory -Force build | Out-Null
uv run python make_ico.py build\app.ico

# 빌드 번호를 파일에 적어 컴파일하고, 끝나면 원래대로 돌려 둔다.
$buildInfo = "catchteacher_agent\build_info.py"
$buildInfoOrig = [IO.File]::ReadAllText((Resolve-Path $buildInfo))
$version = "0.4.$Build"

try {
[IO.File]::WriteAllText((Resolve-Path $buildInfo), ($buildInfoOrig -replace "(?m)^BUILD = \d+", "BUILD = $Build"), (New-Object Text.UTF8Encoding $false))
uv run python -m nuitka run.py `
    --mode=onefile `
    --enable-plugins=pyside6 `
    --windows-console-mode=disable `
    --windows-icon-from-ico=build\app.ico `
    --onefile-tempdir-spec="{CACHE_DIR}/CatchTeacher/{VERSION}" `
    --company-name="CatchTeacher" `
    --product-name="선생님 호출" `
    --file-description="선생님 호출 트레이 앱" `
    --product-version=$version `
    --file-version=$version `
    --output-dir=build `
    --output-filename=CatchTeacher.exe `
    --assume-yes-for-downloads
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    [IO.File]::WriteAllText((Resolve-Path $buildInfo), $buildInfoOrig, (New-Object Text.UTF8Encoding $false))
}
Write-Host "완료: build\CatchTeacher.exe"
