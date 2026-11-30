#!/bin/bash
# 교사 호출 서버 설치·업데이트 (PLAN 11). Ubuntu 24.04 이상, EC2 Session Manager에서 실행한다.
# 서버용 Python 3.12는 배포판과 상관없이 uv가 따로 받아 /opt/teachercall/python에 둔다.
#
#   curl -fsSL https://raw.githubusercontent.com/ddagebi07/catchteacher/main/deploy/install.sh \
#     | sudo bash -s -- callt.gcflarchive.co.kr
#
# 다시 실행하면 최신 코드로 업데이트한다(설정 파일 /etc/teachercall/env와 DB는 그대로 둔다).
# 다른 브랜치·태그: sudo TC_REF=브랜치이름 bash install.sh 도메인
# AWS 자원은 만들거나 바꾸지 않는다.
set -euo pipefail

DOMAIN="${1:-${TC_DOMAIN:-}}"
REPO="${TC_REPO:-https://github.com/ddagebi07/catchteacher.git}"
REF="${TC_REF:-main}"
NODE_VERSION="22.23.5"
UV_VERSION="0.11.32"

BASE=/opt/teachercall
SRC=$BASE/src
STATE=/var/lib/teachercall
ETC=/etc/teachercall
APP_USER=teachercall

say() { printf '\n\033[1m▶ %s\033[0m\n' "$*"; }
die() { printf '\n\033[31m✖ %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "sudo로 실행하세요."
[[ "$DOMAIN" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] \
	|| die "도메인을 첫 인자로 주세요. 예) sudo bash install.sh callt.gcflarchive.co.kr"
. /etc/os-release
[ "${ID:-}" = "ubuntu" ] || echo "주의: Ubuntu가 아닙니다(${PRETTY_NAME:-?}). 계속합니다."
echo "OS: ${PRETTY_NAME:-?}"

case "$(uname -m)" in
	aarch64) NODE_ARCH=arm64 ;;
	x86_64) NODE_ARCH=x64 ;;
	*) die "지원하지 않는 CPU: $(uname -m)" ;;
esac

say "1/9 패키지 설치"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q --no-install-recommends \
	ca-certificates curl git xz-utils sqlite3 tzdata python3 python3-venv caddy unattended-upgrades
# 보안 업데이트 자동 적용
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'APT'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT
# 시스템 시간대는 바꾸지 않는다. 앱과 백업 타이머는 Asia/Seoul을 직접 쓴다(PLAN 11).

say "2/9 메모리 여유(스왑)"
if ! swapon --show --noheadings | grep -q .; then
	if [ ! -f /swapfile ]; then
		fallocate -l 2G /swapfile
		chmod 600 /swapfile
		mkswap /swapfile >/dev/null
	fi
	swapon /swapfile 2>/dev/null || echo "스왑을 켜지 못했습니다(컨테이너 등). 계속합니다."
	grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
free -h | head -2

say "3/9 서버 사용자와 폴더"
id "$APP_USER" >/dev/null 2>&1 || useradd --system --home-dir "$STATE" --no-create-home --shell /usr/sbin/nologin "$APP_USER"
install -d -m 755 -o root -g root "$BASE"
install -d -m 700 -o "$APP_USER" -g "$APP_USER" "$STATE" "$STATE/backups" "$STATE/import"
install -d -m 700 -o root -g root "$ETC"

say "4/9 코드 받기 ($REF)"
if [ -d "$SRC/.git" ]; then
	git -C "$SRC" fetch --depth 1 origin "$REF"
	git -C "$SRC" -c advice.detachedHead=false checkout -f FETCH_HEAD
	git -C "$SRC" clean -fdq -e web/node_modules
else
	git clone --depth 1 --branch "$REF" "$REPO" "$SRC"
fi
echo "커밋: $(git -C "$SRC" log -1 --format='%h %s')"

say "5/9 Node.js $NODE_VERSION (웹 빌드용)"
NODE_DIR="$BASE/node-v$NODE_VERSION-linux-$NODE_ARCH"
if [ ! -x "$NODE_DIR/bin/node" ]; then
	tmp="$(mktemp -d)"
	tarball="node-v$NODE_VERSION-linux-$NODE_ARCH.tar.xz"
	curl -fsSL -o "$tmp/$tarball" "https://nodejs.org/dist/v$NODE_VERSION/$tarball"
	curl -fsSL -o "$tmp/SHASUMS256.txt" "https://nodejs.org/dist/v$NODE_VERSION/SHASUMS256.txt"
	(cd "$tmp" && grep " $tarball\$" SHASUMS256.txt | sha256sum -c -) || die "Node.js 파일 검증 실패"
	tar -xJf "$tmp/$tarball" -C "$BASE"
	rm -rf "$tmp"
fi

say "6/9 웹 화면 빌드"
(
	export PATH="$NODE_DIR/bin:$PATH" HOME=/root NODE_OPTIONS=--max-old-space-size=1024
	cd "$SRC/web"
	npm ci --no-audit --no-fund --loglevel=error
	npm run build
)
rm -rf "$BASE/web.new"
cp -a "$SRC/web/dist" "$BASE/web.new"
rm -rf "$BASE/web.old"
[ -d "$BASE/web" ] && mv "$BASE/web" "$BASE/web.old"
mv "$BASE/web.new" "$BASE/web"
rm -rf "$BASE/web.old"

say "7/9 서버(Python) 설치"
if [ ! -x "$BASE/uv/bin/uv" ] || [ "$("$BASE/uv/bin/uv" --version | cut -d' ' -f2)" != "$UV_VERSION" ]; then
	rm -rf "$BASE/uv"
	python3 -m venv "$BASE/uv"
	"$BASE/uv/bin/pip" install -q "uv==$UV_VERSION"
fi
# 서버는 Python 3.12 고정(pyproject). 배포판 Python과 상관없이 uv가 받은 3.12를 쓴다.
export UV_PYTHON_INSTALL_DIR="$BASE/python" UV_CACHE_DIR=/root/.cache/uv
"$BASE/uv/bin/uv" python install 3.12 --quiet
chmod -R a+rX "$BASE/python"
UV_PROJECT_ENVIRONMENT="$BASE/venv" "$BASE/uv/bin/uv" sync --frozen --no-dev --managed-python --python 3.12 \
	--project "$SRC/server" --quiet
"$BASE/venv/bin/python" --version

say "8/9 설정 파일과 서비스"
if [ ! -f "$ETC/env" ]; then
	sed "s|^TC_DOMAIN=.*|TC_DOMAIN=$DOMAIN|" "$SRC/deploy/env.example" > "$ETC/env"
	echo "새 설정 파일: $ETC/env"
else
	cur="$(sed -n 's/^TC_DOMAIN=//p' "$ETC/env")"
	[ "$cur" = "$DOMAIN" ] || echo "주의: $ETC/env의 TC_DOMAIN($cur)이 $DOMAIN과 다릅니다. 직접 확인하세요."
fi
chown root:root "$ETC/env"
chmod 600 "$ETC/env"

install -m 644 "$SRC/deploy/teachercall.service" /etc/systemd/system/teachercall.service
install -m 644 "$SRC/deploy/teachercall-backup.service" /etc/systemd/system/teachercall-backup.service
install -m 644 "$SRC/deploy/teachercall-backup.timer" /etc/systemd/system/teachercall-backup.timer
install -m 755 "$SRC/deploy/teachercall-cli" /usr/local/bin/teachercall
sed "s|__DOMAIN__|$DOMAIN|" "$SRC/deploy/Caddyfile" > /etc/caddy/Caddyfile.new
caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile.new >/dev/null 2>&1 \
	|| { caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile.new; die "Caddyfile 오류"; }
mv /etc/caddy/Caddyfile.new /etc/caddy/Caddyfile

systemctl daemon-reload
systemctl enable --quiet teachercall teachercall-backup.timer caddy
systemctl restart teachercall
systemctl start teachercall-backup.timer
systemctl reload caddy 2>/dev/null || systemctl restart caddy

say "9/9 확인"
for _ in $(seq 30); do
	curl -fsS http://127.0.0.1:8000/api/healthz >/dev/null 2>&1 && break
	sleep 1
done
if curl -fsS http://127.0.0.1:8000/api/healthz; then
	echo
	echo "서버 정상."
else
	journalctl -u teachercall -n 30 --no-pager
	die "서버가 응답하지 않습니다. 위 로그를 확인하세요."
fi

cat <<DONE

설치 완료: https://$DOMAIN
  · 인증서는 처음 접속 때 Caddy가 자동 발급합니다(도메인 A 레코드가 이 서버의 Elastic IP여야 함).
  · 다음 단계는 deploy/README.md의 "설치 뒤" 순서를 따르세요.
    sudo teachercall import offices /var/lib/teachercall/import/offices.csv --dry-run
    sudo teachercall pair-code admin
DONE
