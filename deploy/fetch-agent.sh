#!/bin/bash
# 교사 PC 프로그램 최신판을 GitHub Releases에서 받아 서버에 둔다. teachercall-agent.timer가 10분마다 root로 실행한다.
#
# - GitHub Actions(.github/workflows/agent-windows.yml)가 main 병합 때 태그 agent-b<번호>로 올린 릴리스 중 가장 새 것을 본다.
# - latest.json의 build가 지금 둔 것보다 클 때만 받는다. SHA-256과 크기가 latest.json과 같을 때만 둔다.
# - exe를 먼저, latest.json을 나중에 바꾼다. 서버 API는 둘이 맞을 때만 최신판으로 보여 준다(받는 도중에 PC가 가져가지 않는다).
# - 교사 PC는 이 서버에서만 받는다(GET /api/agent/latest, /api/agent/download). 학교 PC가 GitHub에 안 닿아도 된다.
# - 끄기: /etc/teachercall/env 에 TC_AGENT_FETCH=false. 로그: journalctl -u teachercall-agent
set -euo pipefail

main() {
	local DIR="${TC_AGENT_DIR:-/var/lib/teachercall/agent}"
	local REPO="${TC_AGENT_REPO:-ddagebi07/catchteacher}"
	local OWNER="${TC_AGENT_OWNER:-teachercall}" API="${TC_AGENT_API:-https://api.github.com}"

	if [ "${TC_AGENT_FETCH:-true}" != "true" ]; then
		echo "PC 프로그램 받기 꺼짐(TC_AGENT_FETCH=${TC_AGENT_FETCH:-})"
		return 0
	fi
	install -d -m 755 -o "$OWNER" -g "$OWNER" "$DIR"
	tmp="$(mktemp -d)" # 전역: 끝날 때(EXIT) 지우려고
	trap 'rm -rf "$tmp"' EXIT

	curl -fsSL --max-time 30 -H "Accept: application/vnd.github+json" \
		-o "$tmp/releases.json" "$API/repos/$REPO/releases?per_page=10"
	# 가장 새 agent-b* 릴리스의 latest.json과 exe 주소(초안·시험판 제외)
	local picked
	picked="$(python3 - "$tmp/releases.json" <<'PY'
import json, sys
for rel in json.load(open(sys.argv[1], encoding="utf-8")):
    if rel.get("draft") or rel.get("prerelease") or not str(rel.get("tag_name", "")).startswith("agent-b"):
        continue
    urls = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    if "latest.json" in urls and "CatchTeacher.exe" in urls:
        print(urls["latest.json"], urls["CatchTeacher.exe"])
        break
PY
)"
	if [ -z "$picked" ]; then
		echo "받을 PC 프로그램 릴리스가 아직 없습니다."
		return 0
	fi
	local meta_url="${picked%% *}" exe_url="${picked##* }"
	curl -fsSL --max-time 30 -o "$tmp/latest.json" "$meta_url"

	local fields new_build sha size version
	fields="$(python3 - "$tmp/latest.json" <<'PY'
import json, re, sys
m = json.load(open(sys.argv[1], encoding="utf-8-sig"))
sha = str(m["sha256"]).lower()
assert re.fullmatch(r"[0-9a-f]{64}", sha), "sha256 형식"
assert int(m["build"]) > 0 and int(m["size"]) > 0
print(int(m["build"]), sha, int(m["size"]), str(m.get("version", "")).replace(" ", ""))
PY
)"
	read -r new_build sha size version <<<"$fields"

	local cur_build=0
	if [ -f "$DIR/latest.json" ]; then
		cur_build="$(python3 -c 'import json,sys; print(int(json.load(open(sys.argv[1], encoding="utf-8-sig")).get("build", 0)))' "$DIR/latest.json" 2>/dev/null || echo 0)"
	fi
	if [ "$new_build" -le "$cur_build" ]; then
		echo "최신 상태: 빌드 $cur_build"
		return 0
	fi

	echo "받는 중: 빌드 $cur_build → $new_build ($version)"
	curl -fsSL --max-time 600 -o "$tmp/CatchTeacher.exe" "$exe_url"
	[ "$(stat -c %s "$tmp/CatchTeacher.exe")" = "$size" ] || { echo "크기가 latest.json과 다릅니다." >&2; return 1; }
	[ "$(sha256sum "$tmp/CatchTeacher.exe" | cut -d' ' -f1)" = "$sha" ] || { echo "SHA-256이 latest.json과 다릅니다." >&2; return 1; }

	install -m 644 -o "$OWNER" -g "$OWNER" "$tmp/CatchTeacher.exe" "$DIR/CatchTeacher.exe.new"
	mv -f "$DIR/CatchTeacher.exe.new" "$DIR/CatchTeacher.exe"
	install -m 644 -o "$OWNER" -g "$OWNER" "$tmp/latest.json" "$DIR/latest.json.new"
	mv -f "$DIR/latest.json.new" "$DIR/latest.json"
	echo "PC 프로그램 빌드 $new_build 를 두었습니다."
}

main "$@"
