#!/bin/bash
# DB 백업(PLAN 11). sqlite3 .backup은 서버가 켜진 채로도 일관된 사본을 만든다.
# 보관: /var/lib/teachercall/backups, 14일. TC_BACKUP_S3_URI가 있으면 S3에도 올린다(aws CLI와 인스턴스 역할 필요).
set -euo pipefail
DB="${TC_DB_PATH:-/var/lib/teachercall/teachercall.db}"
DIR="${TC_BACKUP_DIR:-/var/lib/teachercall/backups}"
KEEP_DAYS="${TC_BACKUP_KEEP_DAYS:-14}"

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
	if command -v aws >/dev/null 2>&1; then
		aws s3 cp --only-show-errors "$out" "${TC_BACKUP_S3_URI%/}/$(basename "$out")"
		echo "S3 업로드: ${TC_BACKUP_S3_URI%/}/$(basename "$out")"
	else
		echo "TC_BACKUP_S3_URI가 있지만 aws CLI가 없어 S3 업로드를 건너뜀" >&2
	fi
fi
