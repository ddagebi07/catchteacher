# deploy: EC2 설치 (PLAN 11)

도메인 `callt.gcflarchive.co.kr`, Ubuntu 24.04 이상 arm64(t4g.micro), Session Manager로 접속하는 기준이다. 서버용 Python 3.12는 스크립트가 따로 받는다. 스크립트는 AWS 자원을 만들거나 바꾸지 않는다.

## 설치 전에 AWS에서 직접 할 것

1. 인스턴스: Ubuntu 24.04 또는 26.04 arm64, gp3 20GB 암호화, IMDSv2 필수.
2. Session Manager: 인스턴스 역할에 `AmazonSSMManagedInstanceCore` 정책.
3. 보안 그룹: 인바운드 80, 443만 전체 허용. 22는 열지 않는다.
4. Elastic IP를 붙이고, DNS에 `callt.gcflarchive.co.kr` A 레코드 → 그 Elastic IP.
   확인: 개발 PC에서 `nslookup callt.gcflarchive.co.kr`이 Elastic IP를 보여야 한다. 그래야 인증서가 발급된다.

## 설치 (Session Manager에 붙여 넣기)

PR이 main에 합쳐지기 전:

```
curl -fsSL https://raw.githubusercontent.com/ddagebi07/catchteacher/claude/project-thread-76s4g7/deploy/install.sh \
  | sudo TC_REF=claude/project-thread-76s4g7 bash -s -- callt.gcflarchive.co.kr
```

합쳐진 뒤:

```
curl -fsSL https://raw.githubusercontent.com/ddagebi07/catchteacher/main/deploy/install.sh \
  | sudo bash -s -- callt.gcflarchive.co.kr
```

10~15분 걸린다(웹 빌드 포함). 마지막에 `서버 정상.`과 `설치 완료`가 나오면 끝이다. 업데이트도 같은 명령을 다시 실행한다. 설정 파일과 DB는 그대로 둔다.

스크립트가 하는 일:
- 패키지: Caddy, Python 3.12, sqlite3, 자동 보안 업데이트
- 메모리 1GB라서 2GB 스왑 파일
- 웹 빌드용 Node.js(체크섬 확인)
- 코드 `/opt/teachercall/src`, 웹 `/opt/teachercall/web`, DB `/var/lib/teachercall`, 설정 `/etc/teachercall/env`(권한 600)
- 서비스: `teachercall`(127.0.0.1:8000, 워커 1개, 전용 사용자), `caddy`(HTTPS, 인증서 자동), `teachercall-backup.timer`(매일 03:30), `teachercall-update.timer`(10분마다 자동 업데이트)

## 설치 뒤

브라우저에서 `https://callt.gcflarchive.co.kr` 이 열리면 인증서까지 된 것이다.

1. 명단 올리기. 실제 명단은 git에 넣지 않고 서버에서 직접 만든다. Session Manager에서 붙여 넣는다.
   ```
   sudo tee /var/lib/teachercall/import/offices.csv >/dev/null <<'CSV'
   교무실
   교무실A
   CSV
   sudo tee /var/lib/teachercall/import/teachers.csv >/dev/null <<'CSV'
   선생님,교무실
   홍길동,교무실A
   CSV
   sudo chown teachercall /var/lib/teachercall/import/*.csv
   sudo teachercall import offices /var/lib/teachercall/import/offices.csv --dry-run
   sudo teachercall import offices /var/lib/teachercall/import/offices.csv
   sudo teachercall import teachers /var/lib/teachercall/import/teachers.csv
   ```
2. 기기 등록 코드. 첫 관리자 코드만 서버에서 받고, 나머지는 관리자 화면 `/admin/devices`(기기 등록)에서 만들어도 된다. 코드를 각 기기의 화면에 넣는다.
   ```
   sudo teachercall pair-code admin             # 관리자 → /admin
   sudo teachercall pair-code kiosk 교무실A      # 복도 토스프론트 → /kiosk
   sudo teachercall pair-code board 교무실A      # 스탠바이미 → /board
   sudo teachercall pair-code teacher 홍길동     # 교사 PC → /teacher
   ```
3. `/admin`에서 자리 배치를 저장한다.

명단은 위 CSV 대신 관리자 화면 `/admin/roster`에서도 추가·수정할 수 있다(화면에는 이름 뒤에 T가 붙음). 같은 화면에서 특정 선생님에게 관리자 권한을 주면, 그 선생님의 교사 화면에 '관리' 버튼이 생긴다.

4. 시간표. 관리자 화면 `/admin/schedule`에서 선생님 시간표, 교시표, 학사일정 CSV를 올린다. 양식 예시는 화면에 표로 나온다(예: 시간표는 `선생님,월,화,수,목,금` 머리글에 칸마다 수업 교시 번호). 지금 내용을 내려받아 엑셀에서 고친 뒤 다시 올려도 된다(엑셀 CSV 그대로 됨). 반영하면 근무 시간(기본 08:00~17:00)의 수업 칸은 '수업 중', 그 밖은 '재실', 근무 시간 밖·주말·휴일은 '부재'로 자동으로 바뀐다. 선생님이 직접 바꾸면 다음 교시까지 그 값이 먼저다. 근무 시간은 `/etc/teachercall/env`의 `TC_WORK_START`, `TC_WORK_END`.

## 자동 업데이트

설치하면 `teachercall-update.timer`가 10분마다 GitHub의 `main`을 확인한다. 새 커밋이 있으면 스스로 업데이트한다. 그래서 **PR을 main에 합치면 10~25분 안에 서버에 반영된다**(웹 빌드 포함).

- 지금 설치된 커밋보다 앞선 커밋만 반영한다. 아직 합치지 않은 작업 브랜치를 설치해 둔 상태라면, 그 브랜치가 main에 합쳐질 때까지 기다린다.
- 업데이트 전에 DB를 백업한다. 설치가 실패하면 그 백업으로 DB를 되돌리고 이전 버전을 다시 설치한다. 실패한 커밋은 다시 시도하지 않고 다음 커밋을 기다린다.
- 업데이트하는 순간 서버가 몇 초 다시 켜진다. 화면은 저절로 다시 연결된다.

| 할 일 | 명령 |
| --- | --- |
| 기록 보기 | `sudo journalctl -u teachercall-update -n 50` |
| 다음 확인 시각 | `systemctl list-timers teachercall-update.timer` |
| 지금 바로 확인 | `sudo systemctl start teachercall-update` |
| 끄기 | `/etc/teachercall/env`에서 `TC_AUTO_UPDATE=false` |
| 다른 브랜치 따르기 | `/etc/teachercall/env`에서 `TC_AUTO_UPDATE_REF=브랜치이름` |

## 개발 서버 (dev 브랜치)

운영과 완전히 떨어진 시험용 서버다. 새 기능 PR은 먼저 `dev`에 합쳐 여기서 확인하고, 문제가 없으면 `dev`를 `main`에 합쳐 운영에 반영한다.

1. AWS에서 운영과 같은 방법으로 인스턴스를 하나 더 만든다(위 "설치 전에 AWS에서 직접 할 것" 1~4). t4g.micro면 충분하다.
2. DNS에 개발용 하위 도메인(예: `dev-callt.gcflarchive.co.kr`) A 레코드 → 새 Elastic IP.
3. 새 인스턴스의 Session Manager에서:

```
curl -fsSL https://raw.githubusercontent.com/ddagebi07/catchteacher/dev/deploy/install.sh \
  | sudo TC_REF=dev TC_AUTO_UPDATE_REF=dev bash -s -- 개발용도메인
```

- 이후 `dev`에 커밋이 합쳐지면 10~25분 안에 개발 서버에 반영된다. 운영 서버는 그대로다.
- DB·설정·페어링 코드는 운영과 따로다. 실제 명단 대신 시험용 명단을 넣는다.
- NEIS 키는 개발 서버의 `/etc/teachercall/env`에 따로 넣는다(`TC_NEIS_API_KEY=`).

## 여러 학교 (한 서버)

학교마다 명단·시간표·기기·설정이 따로다. 처음 설치하면 학교가 하나 있고, 지금까지의 자료는 그 학교의 것이다.

1. 학교를 추가할 관리자 기기를 서버 운영자로 정한다: `sudo teachercall devices list`로 관리자 기기 ID를 보고 `sudo teachercall operator grant ID`.
2. 그 기기의 관리 화면 '학교 추가(운영자)'에서 학교를 추가하면 새 학교의 관리자 기기 코드가 한 번 나온다. 그 학교 담당자가 그 코드로 관리자 기기를 등록해 명단·시간표를 넣는다.
3. CLI로도 된다: `sudo teachercall schools add "학교 이름"` 뒤 `sudo teachercall pair-code admin --school 학교ID`.

학교가 둘 이상이면 `import`, `pair-code`, `devices`, `student` 명령에 `--school 학교ID`를 붙인다.

## 서버 음성(AWS Polly) 켜기

공용 화면 음성 안내를 AWS Polly 신경망 음성으로 바꾼다. 켜지 않거나 실패하면 화면의 브라우저 음성으로 읽는다.

1. AWS 콘솔 → IAM → 역할 → 이 EC2에 붙은 역할(`AmazonSSMManagedInstanceCore`를 넣은 그 역할) → 권한 추가 → 인라인 정책 생성 → JSON에 아래를 넣고 이름은 `teachercall-polly`로 저장.
   ```
   {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "polly:SynthesizeSpeech", "Resource": "*"}]}
   ```
2. Session Manager에서:
   ```
   sudo sed -i '/^TC_TTS_ENGINE=/d' /etc/teachercall/env
   echo 'TC_TTS_ENGINE=polly' | sudo tee -a /etc/teachercall/env
   sudo systemctl restart teachercall
   ```
3. 공용 화면을 새로 고치고, 시험 호출을 하나 걸어 목소리가 나는지 본다(음성 시험 버튼은 없앴다). 서버 음성이 안 되면 `sudo journalctl -u teachercall -n 50`을 본다. 리전을 바꾸려면 `TC_POLLY_REGION`.

비용: 신경망 음성은 100만 글자당 약 16달러이고, 안내 한 번이 40자쯤이라 한 달 수백 번이면 몇 센트다(첫 12개월은 매달 100만 글자 무료).

## 자주 쓰는 명령

| 할 일 | 명령 |
| --- | --- |
| 서버 상태 | `systemctl status teachercall caddy` |
| 서버 로그 | `sudo journalctl -u teachercall -n 100` |
| 설정 바꾸기 | `sudo nano /etc/teachercall/env` 후 `sudo systemctl restart teachercall` |
| 기기 목록·폐기 | `sudo teachercall devices list` / `sudo teachercall devices revoke 번호` |
| 지금 백업 | `sudo systemctl start teachercall-backup` |
| 백업 목록 | `sudo ls -l /var/lib/teachercall/backups` |
| 복원 | `sudo /opt/teachercall/src/deploy/restore.sh /var/lib/teachercall/backups/파일.db.gz` |

설정 파일 주의: JSON 값은 작은따옴표로 감싼다. 예) `TC_STUDENT_ALLOWED_CIDRS='["203.0.113.0/24"]'`

## 백업

- 매일 서울 03:30에 `sqlite3 .backup`을 하고, 손상 검사를 한 뒤 압축한다. 서버 안에 14일 보관한다.
- 같은 디스크 밖 보관(PLAN 11)은 둘 중 하나를 AWS에서 직접 설정한다.
  - 쉬운 방법: EC2 콘솔 → 수명 주기 관리자(Data Lifecycle Manager)에서 이 볼륨의 매일 스냅샷, 7~14개 보관.
  - S3: 버킷과 인스턴스 역할 권한(`s3:PutObject`)을 만들고, `aws` CLI를 설치한 뒤 `/etc/teachercall/env`에 `TC_BACKUP_S3_URI=s3://버킷/teachercall`을 넣는다.
- 복원은 처음 한 번 시험한다: `sudo systemctl start teachercall-backup` → 위 복원 명령 → 화면이 그대로인지 확인.

## 파일

| 파일 | 내용 |
| --- | --- |
| `install.sh` | 설치·업데이트 |
| `Caddyfile` | HTTPS, `/api/*` 프록시(`/api/stream`은 버퍼링 없음), 웹 정적 파일과 SPA |
| `teachercall.service` | 서버. 워커 1개, 전용 사용자, systemd 보안 옵션 |
| `teachercall-backup.service`, `.timer`, `backup.sh` | 매일 백업, 14일 보관, 선택적 S3 |
| `restore.sh` | 백업 복원(기존 DB는 옆에 남김) |
| `teachercall-agent.service`, `.timer`, `fetch-agent.sh` | 10분마다 GitHub Releases의 교사 PC 프로그램 최신판을 받아 `/var/lib/teachercall/agent`에 둠(`/usr/local/sbin/teachercall-fetch-agent`). 끄기: `TC_AGENT_FETCH=false`. PC는 `/api/agent/latest`로 가져간다 |
| `teachercall-update.service`, `.timer`, `auto-update.sh` | 10분마다 자동 업데이트(`/usr/local/sbin/teachercall-update`), 실패하면 되돌림 |
| `teachercall-cli` | `/usr/local/bin/teachercall`. 관리 CLI를 서버와 같은 사용자·설정으로 실행 |
| `env.example` | 설정 파일 원본 |
