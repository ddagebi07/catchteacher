#!/bin/bash
# DB 백업(PLAN 11). sqlite3 .backup은 서버가 켜진 채로도 일관된 사본을 만든다.
# - 서버 안: /var/lib/teachercall/backups, 14일
# - 서버 밖: TC_BACKUP_S3_URI가 있으면 S3에도 올린다(서버의 Python과 인스턴스 역할 사용, 키 없음).
#   올리지 못하면 이 스크립트는 실패로 끝나고, monitor.sh가 알린다. 서버 안 백업은 그대로 남는다.
set -euo pipefail
DB="${TC_DB_PATH:-/var/lib/teachercall/teachercall.db}"
DIR="${TC_BACKUP_DIR:-/var/lib/teachercall/backups}"
KEEP_DAYS="${TC_BACKUP_KEEP_DAYS:-14}"
CLI_DIR="${TC_CLI_DIR:-/opt/teachercall/src/server}"
PYTHON="${TC_PYTHON:-/opt/teachercall/venv/bin/python}"

[ -f "$DB" ] || { echo "DB 없음: $DB" >&2; exit 1; }
mkdir -p "$DIR"
chmod 700 "$DIR"
stamp="$(TZ=Asia/Seoul date +%Y%m%d-%H%M%S)"
tmp="$DIR/.teachercall-$stamp.db"
out="$DIR/teachercall-$stamp.db.gz"

sqlite3 "$DB" ".backup '$tmp'"
# 사본이 멀쩡한지 확인하고 압축
[ "$(sqlite3 "$tmp" 'PRAGMA integrity_check;')" = "ok" ] || { rm -f "$tmp"; echo "백업 검사 실패" >&2; exit 1; }
gzip -9 -c "$tmp" > "$out.part"
mv "$out.part" "$out"
rm -f "$tmp"
echo "백업: $out ($(du -h "$out" | cut -f1))"

find "$DIR" -name 'teachercall-*.db.gz' -mtime +"$KEEP_DAYS" -print -delete

if [ -n "${TC_BACKUP_S3_URI:-}" ]; then
	(cd "$CLI_DIR" && "$PYTHON" -m app.cli offsite upload "$out" "$TC_BACKUP_S3_URI")
	touch "$DIR/.offsite-ok"
else
	echo "주의: 서버 밖 백업이 꺼져 있습니다(TC_BACKUP_S3_URI). 서버 디스크가 고장 나면 백업도 함께 잃습니다." >&2
fi
