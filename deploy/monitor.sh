#!/bin/bash
# 장애 감시(사용자 승인 2026-12-29). teachercall-monitor.timer가 5분마다 실행한다.
#
# - 확인: 웹 주소(Caddy·인증서·서버·DB·스케줄러), 디스크, 서버 안 백업, 서버 밖 백업, 자동 업데이트 실패
# - 달라졌을 때와, 문제가 계속되면 하루에 한 번 TC_ALERT_WEBHOOK_URL(Slack·Discord 웹훅)로 알린다. 나아지면 한 번 더 알린다.
# - 서버가 통째로 꺼지면 이 스크립트도 못 돈다. 그래서 정상일 때마다 TC_HEARTBEAT_URL(healthchecks.io 같은 서비스)을
#   부른다. 부르는 것이 끊기면 그 서비스가 알린다.
# - 알림에는 도메인과 문제만 넣는다(학번·이름·비밀값 없음). 두 주소는 비밀값이라 로그에 남기지 않는다.
set -euo pipefail

main() {
	local DOMAIN="${TC_DOMAIN:?TC_DOMAIN이 설정 파일에 없습니다}"
	local STATE_DIR="${TC_STATE_DIR:-/var/lib/teachercall}"
	local BACKUPS="${TC_BACKUP_DIR:-$STATE_DIR/backups}"
	local STATE="$STATE_DIR/monitor-state"
	local TRIES="${TC_MONITOR_TRIES:-4}" WAIT="${TC_MONITOR_WAIT_S:-20}"
	local HEALTH="${TC_MONITOR_HEALTH_URL:-https://$DOMAIN/api/healthz}"
	# 장애(급함)와 주의(급하지 않음)
	local -a bad=() warn=()

	# 업데이트로 몇 초 다시 켜지는 것은 장애로 보지 않는다. 밖에서 오는 길과 같게 Caddy를 거친다.
	local ok="" i
	for ((i = 1; i <= TRIES; i++)); do
		if curl -fsS --max-time 10 --resolve "$DOMAIN:443:127.0.0.1" -o /dev/null "$HEALTH" 2>/dev/null; then
			ok=1
			break
		fi
		[ "$i" = "$TRIES" ] || sleep "$WAIT"
	done
	[ -n "$ok" ] || bad+=("서버가 응답하지 않습니다")

	local used
	used="$(df --output=pcent "$STATE_DIR" | tail -1 | tr -dc 0-9)"
	local limit="${TC_MONITOR_DISK_PCT:-90}"
	[ "$used" -lt "$limit" ] || bad+=("디스크를 ${limit}% 넘게 썼습니다")

	# 백업은 매일 03:30. 30시간 안에 새 것이 없으면 하루를 빠뜨린 것이다.
	[ -n "$(find "$BACKUPS" -name 'teachercall-*.db.gz' -mmin -1800 -print -quit 2>/dev/null)" ] \
		|| bad+=("30시간 동안 새 백업이 없습니다")
	if [ -z "${TC_BACKUP_S3_URI:-}" ]; then
		warn+=("서버 밖 백업이 꺼져 있습니다")
	elif [ -z "$(find "$BACKUPS" -name .offsite-ok -mmin -1800 -print -quit 2>/dev/null)" ]; then
		bad+=("30시간 동안 서버 밖 백업에 성공하지 못했습니다")
	fi
	[ ! -s "$STATE_DIR/update-failed" ] || warn+=("새 버전 설치에 실패해 이전 버전을 쓰고 있습니다")

	local now="" item
	for item in "${bad[@]+"${bad[@]}"}"; do now+="[장애] $item"$'\n'; done
	for item in "${warn[@]+"${warn[@]}"}"; do now+="[주의] $item"$'\n'; done

	local prev=""
	[ ! -f "$STATE" ] || prev="$(cat "$STATE")"$'\n'
	[ "$prev" != $'\n' ] || prev=""
	if [ -n "$now" ]; then printf '%s' "$now"; else echo "정상"; fi
	if [ "$now" != "$prev" ] || { [ -n "$now" ] && [ -n "$(find "$STATE" -mmin +1440 -print -quit 2>/dev/null)" ]; }; then
		local text="$DOMAIN"$'\n'
		if [ -n "$now" ]; then text+="$now"; else text+="모두 정상으로 돌아왔습니다."; fi
		# 알리지 못했으면 상태를 저장하지 않아 다음에 다시 알린다
		if notify "$text"; then printf '%s' "$now" > "$STATE"; fi
	fi

	if [ "${#bad[@]}" = 0 ] && [ -n "${TC_HEARTBEAT_URL:-}" ]; then
		curl -fsS --max-time 10 --retry 2 -o /dev/null "$TC_HEARTBEAT_URL" 2>/dev/null || echo "생존 신호를 보내지 못했습니다" >&2
	fi
}

notify() {
	local url="${TC_ALERT_WEBHOOK_URL:-}"
	if [ -z "$url" ]; then
		echo "알림 주소가 없어 기록만 남깁니다(TC_ALERT_WEBHOOK_URL)" >&2
		return 0
	fi
	local field=text # Slack
	case "$url" in https://discord.com/* | https://discordapp.com/*) field=content ;; esac
	local body
	body="$(python3 -c 'import json, sys; print(json.dumps({sys.argv[1]: sys.argv[2]}, ensure_ascii=False))' "$field" "$1")"
	curl -fsS --max-time 10 --retry 2 -o /dev/null -H 'Content-Type: application/json' --data-binary "$body" "$url" 2>/dev/null \
		|| { echo "알림을 보내지 못했습니다" >&2; return 1; }
}

main "$@"
