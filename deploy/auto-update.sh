#!/bin/bash
# 자동 업데이트(사용자 지시 2026-12-01). teachercall-update.timer가 10분마다 root로 실행한다.
#
# - TC_AUTO_UPDATE_REF(기본 main)의 최신 커밋이 지금 설치된 커밋보다 "앞선" 경우에만 업데이트한다.
#   뒤에 있거나 갈라졌으면(예: 아직 합치지 않은 작업 브랜치를 설치해 둔 상태) 건너뛴다. 되돌아가는 일이 없다.
# - 업데이트 전에 DB를 백업하고, 그 커밋의 install.sh로 설치한다. 실패하면 그 백업으로 DB를 되돌리고 이전 커밋을 다시 설치한다.
#   실패한 커밋은 기록해 두고 다시 시도하지 않는다(새 커밋이 올라오면 그것을 시도).
# - 끄기: /etc/teachercall/env 에 TC_AUTO_UPDATE=false
# - 로그: journalctl -u teachercall-update
#
# 실행 중에 이 파일이 새 버전으로 바뀌어도 안전하도록 전체를 함수로 읽은 뒤 실행한다.
set -euo pipefail

main() {
	local SRC=/opt/teachercall/src
	local BACKUPS=/var/lib/teachercall/backups
	local FAILED=/var/lib/teachercall/update-failed
	local REF="${TC_AUTO_UPDATE_REF:-main}"
	local DOMAIN="${TC_DOMAIN:?TC_DOMAIN이 설정 파일에 없습니다}"

	if [ "${TC_AUTO_UPDATE:-true}" != "true" ]; then
		echo "자동 업데이트 꺼짐(TC_AUTO_UPDATE=${TC_AUTO_UPDATE:-})"
		return 0
	fi
	exec 9>/run/teachercall-update.lock
	flock -n 9 || { echo "다른 업데이트가 진행 중"; return 0; }

	[ -d "$SRC/.git" ] || { echo "코드 폴더가 없습니다: $SRC" >&2; return 1; }
	# 조상 관계를 알려면 전체 기록이 필요하다(예전 설치는 얕은 복제).
	if [ -f "$SRC/.git/shallow" ]; then
		git -C "$SRC" fetch -q --unshallow origin
	fi
	git -C "$SRC" fetch -q origin "$REF"
	local cur new
	cur="$(git -C "$SRC" rev-parse HEAD)"
	new="$(git -C "$SRC" rev-parse FETCH_HEAD)"
	if [ "$cur" = "$new" ]; then
		echo "최신 상태: $REF ${cur:0:7}"
		return 0
	fi
	if ! git -C "$SRC" merge-base --is-ancestor "$cur" "$new"; then
		echo "건너뜀: $REF(${new:0:7})이 설치된 버전(${cur:0:7})보다 앞서 있지 않습니다. 작업 브랜치가 아직 합쳐지지 않았으면 합친 뒤 반영됩니다."
		return 0
	fi

	if [ -f "$FAILED" ] && [ "$(cat "$FAILED")" = "$new" ]; then
		echo "건너뜀: ${new:0:7}은 설치에 실패했던 커밋입니다. 새 커밋이 올라오면 다시 시도합니다."
		return 0
	fi

	echo "업데이트 시작: ${cur:0:7} → ${new:0:7} ($(git -C "$SRC" log -1 --format=%s "$new"))"
	# 서버 밖(S3)에 올리지 못해도 서버 안 백업이 새로 생겼으면 계속한다. S3 장애로 업데이트가 막히지 않게.
	local before backup
	before="$(date +%s)"
	systemctl start teachercall-backup || echo "백업 서비스가 실패했습니다. 서버 안 백업이 있는지 확인합니다." >&2
	backup="$(find "$BACKUPS" -name 'teachercall-*.db.gz' -newermt "@$((before - 1))" -print | sort | tail -1)"
	[ -n "$backup" ] || { echo "백업을 만들지 못해 업데이트하지 않습니다." >&2; return 1; }
	echo "업데이트 전 백업: $backup"

	local script
	script="$(mktemp)"
	git -C "$SRC" show "$new:deploy/install.sh" > "$script"
	if TC_REF="$new" bash "$script" "$DOMAIN"; then
		rm -f "$script" "$FAILED"
		echo "업데이트 완료: ${new:0:7}"
		return 0
	fi

	echo "업데이트 실패: 이전 버전(${cur:0:7})으로 되돌립니다." >&2
	echo "$new" > "$FAILED"
	if [ -n "$backup" ]; then
		"$SRC/deploy/restore.sh" "$backup" || echo "DB 복원 실패: $backup" >&2
	fi
	git -C "$SRC" show "$cur:deploy/install.sh" > "$script"
	TC_REF="$cur" bash "$script" "$DOMAIN" || echo "이전 버전 재설치도 실패했습니다. 직접 확인하세요." >&2
	rm -f "$script"
	return 1
}

main "$@"
