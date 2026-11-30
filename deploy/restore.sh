#!/bin/bash
# 백업 복원: sudo /opt/teachercall/src/deploy/restore.sh /var/lib/teachercall/backups/teachercall-YYYYMMDD-HHMMSS.db.gz
# 서버를 멈추고, 지금 DB를 옆에 남긴 뒤, 백업으로 바꾸고 다시 켠다.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "sudo로 실행하세요" >&2; exit 1; }
src="${1:?복원할 백업 파일(.db.gz)을 지정하세요}"
DB=/var/lib/teachercall/teachercall.db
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
echo "복원 완료: $src"
