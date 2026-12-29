#!/bin/bash
# 백업 복원: sudo /opt/teachercall/src/deploy/restore.sh /var/lib/teachercall/backups/teachercall-YYYYMMDD-HHMMSS.db.gz
# S3에 있는 것도 된다: sudo .../restore.sh s3://버킷/teachercall/teachercall-YYYYMMDD-HHMMSS.db.gz
# 서버를 멈추고, 지금 DB를 옆에 남긴 뒤, 백업으로 바꾸고 다시 켠다.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "sudo로 실행하세요" >&2; exit 1; }
src="${1:?복원할 백업 파일(.db.gz)을 지정하세요}"
DB=/var/lib/teachercall/teachercall.db
case "$src" in
s3://*)
	# teachercall 명령은 서버 사용자로 돌므로 그 사용자가 쓸 수 있는 곳에 받는다
	got=/var/lib/teachercall/import/restore.db.gz
	trap 'rm -f "$got"' EXIT
	teachercall offsite download "$src" "$got"
	from="$src" src="$got"
	;;
esac
[ -f "$src" ] || { echo "파일 없음: $src" >&2; exit 1; }

tmp="$(mktemp /var/lib/teachercall/.restore-XXXXXX.db)"
gunzip -c "$src" > "$tmp"
[ "$(sqlite3 "$tmp" 'PRAGMA integrity_check;')" = "ok" ] || { rm -f "$tmp"; echo "백업 파일이 손상됨" >&2; exit 1; }

systemctl stop teachercall
if [ -f "$DB" ]; then
	keep="$DB.before-restore-$(TZ=Asia/Seoul date +%Y%m%d-%H%M%S)"
	mv "$DB" "$keep"
	rm -f "$DB-wal" "$DB-shm"
	echo "기존 DB 보관: $keep"
fi
mv "$tmp" "$DB"
chown teachercall:teachercall "$DB"
chmod 600 "$DB"
systemctl start teachercall
echo "복원 완료: ${from:-$src}"
