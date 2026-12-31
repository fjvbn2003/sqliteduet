# sqliteduet

[English](README.md) · [그림으로 보기](#첫-복원에-빠진-주문-43번) · [로컬 실습](#누락된-주문-찾기) · [실패·복구 데모](https://fjvbn2003.github.io/duet-lab/tools.html?tool=sqliteduet&lang=ko) · [Wiki](https://github.com/fjvbn2003/sqliteduet/wiki) · [기여 안내](CONTRIBUTING.ko.md) · [보안 제보](SECURITY.md) · [CI](https://github.com/fjvbn2003/sqliteduet/actions/workflows/ci.yml)

**A에서 계속 쓰는 SQLite 데이터베이스를 B의 새 파일로 복원합니다.**

Linux와 macOS에서 Python 3.9 이상, SQLite 3.31 이상이 필요합니다.
실행 파일 하나로 동작합니다. SQLite 온라인 백업 API로 커밋된 데이터를 복사하고
구조와 외래 키를 확인합니다. 결과는 일반 SQLite 파일과 그 옆의 `.duet.json`
검증 기록입니다. 임의의 두 파일을 동기화하거나 장애 시 자동 승격하지 않습니다.

## 누락된 주문 찾기

이 저장소의 `main`에서 **Code → Download ZIP**을 선택하세요. 압축을 풀고 `sqliteduet-main` 폴더에서 실행합니다. 이미 복제했다면 같은 브랜치의 최상위 폴더를 사용하세요.

임시 SQLite 파일로 백업 두 개를 만듭니다. 실습용 키로 검증 기록을 인증하고 끝나면 임시 파일을 정리합니다.

```sh
python3 -B tests/demo.py --lang ko
```

예상 출력

```text
SQLite에 커밋한 주문 [42, 43]
첫 백업 검사 통과. 복원된 주문 [42]. 누락 43.
새 요청에 첫 백업을 제시하자 거부했습니다.
두 번째 백업에서 복원한 주문 [42, 43]
```

정상 백업에도 나중에 들어온 주문은 없을 수 있습니다. 쓰기를 재개하기 전에 복원한 행을 별도로 보관한 주문 기록과 대조하세요.

[실험 결과와 다른 방식 비교](https://fjvbn2003.github.io/duet-lab/cases/ko/sqliteduet.html) · [두 VM 기록](tests/two-guest.json)

### 첫 복원에 빠진 주문 43번

[![파일 무결성 검사는 통과합니다. A에는 주문 42번과 43번이 있고 첫 복원 파일에는 42번만 있습니다.](docs/recovery.ko.svg)](https://fjvbn2003.github.io/duet-lab/flow.html?tool=sqliteduet&lang=ko&step=1)

A와 B는 한 컴퓨터에 둔 파일 두 개입니다. 첫 파일을 검사하면 `ok`가 나오지만 `SELECT id FROM orders ORDER BY id`를 실행하면 42번만 나옵니다. 새 요청으로 받은 백업을 다른 경로에 복원하자 43번도 확인됐습니다.

[직접 조작하기](https://fjvbn2003.github.io/duet-lab/flow.html?tool=sqliteduet&lang=ko&step=1) · [짧은 GIF 보기](https://fjvbn2003.github.io/duet-lab/animations/sqliteduet.ko.gif) · [복구 전 확인 순서](https://github.com/fjvbn2003/duet-lab/wiki/Recovery-decisions-KO)

## 로컬에서 확인하기

단계를 직접 살펴보려면 같은 셸에서 아래 두 블록을 차례로 실행하세요.
각 단계가 실패하면 중단하세요. 첫 블록은 주문 42를 새 데이터베이스에 기록합니다.

```sh
demo=$(mktemp -d "${TMPDIR:-/tmp}/sqliteduet.XXXXXXXX")
python3 - "${demo:?No temporary directory}/app.db" <<'PY'
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.executescript("PRAGMA journal_mode=WAL; CREATE TABLE orders(id PRIMARY KEY); INSERT INTO orders VALUES (42);")
db.close()
PY
bin/sqliteduet snapshot "${demo:?}/app.db" --out "${demo:?}/B.db" --pair shop
bin/sqliteduet check "${demo:?}/B.db" --pair shop --max-age-seconds 300 --json
bin/sqliteduet verify "${demo:?}/B.db" --pair shop
```

`sha256`을 확인하세요. 이 실습에서만 로컬 검증 기록의 값을 그대로 읽습니다.
실제 복구에서는 운영자가 독립적으로 보관한 해시를 사용하세요.
데이터베이스와 서명 없는 검증 기록을 함께 바꾸면 두 파일의 해시가 일치할 수 있습니다.

```sh
digest=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sha256"])' "${demo:?Run the snapshot step first}/B.db.duet.json")
bin/sqliteduet restore "${demo:?}/B.db" --pair shop --out "$demo/recovered.db" --expect-sha256 "$digest"
python3 -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("SELECT * FROM orders").fetchall())' "${demo:?}/recovered.db"
```

마지막 조회 결과는 `[(42,)]`입니다. 임시 폴더 `$demo`는 직접 확인한 뒤 정리하세요.
새 경로에만 복원합니다. 기존 파일이나 WAL, SHM, 저널, 심볼릭 링크가 있으면 중단합니다.

## 두 호스트로 전송하기

양쪽에 같은 버전을 설치하고 각 쌍마다 32바이트 난수 키를 안전하게 배포하세요.
실행 계정만 읽을 수 있는 0600 파일로 저장하세요. 신뢰한 SSH 호스트 별칭을
사용하고 Bash에서 다음 명령을 실행합니다.

```bash
set -o pipefail
bin/sqliteduet snapshot /srv/app/orders.db --pair shop --key-file /etc/shop/receipt.key --out - |
  ssh -T standby 'sqliteduet receive --pair shop --key-file /etc/shop/receipt.key --out /srv/snapshots/order-001.db'
```

키를 사용했다면 `check`, `verify`, `restore`에도 같은 `--key-file`을 지정합니다.
검증 기록의 HMAC은 파일 해시와 메타데이터를 인증합니다. 전송과 저장소를
암호화하고 세대별 기록을 따로 보관하세요. 게시 중 전원이 꺼져 검증 기록 없이
남은 파일은 격리하고 새 경로에 다시 백업하세요.

## 이번 전송에서 생성한 백업만 받기

이전 백업도 원본에 서명한 키로 검증하면 통과합니다. B에서 매번 새 32바이트
난수를 만들고 그 값을 보관한 뒤 16진수로 A에 보냅니다. A는 그 값까지 포함해
서명합니다. B는 본문을 받기 전에 직접 보관한 요청값과 대조합니다. 값이
빠지거나 다르면 거부하며, 이전 요청에 대한 유효한 서명도 통과할 수 없습니다.

두 호스트에 0.2 이상을 설치합니다. 이 예시는 Bash, SSH, OpenSSL을 사용합니다.
수신 계정 전용 `/srv/snapshots` 디렉터리를 미리 준비하고
[앱 ID와 사용자 버전](https://sqlite.org/pragma.html#pragma_application_id)은 실제 기대값으로 바꾸세요.
요청 파일은 해당 백업과 함께 보관합니다. 재시도할 때마다 새 디렉터리와 새 요청값을 사용합니다.

```bash
set -euo pipefail
request=$(ssh -T standby 'set -eu
  umask 077
  mkdir /srv/snapshots/order-002
  cd /srv/snapshots/order-002
  openssl rand -hex 32 > request.hex
  cat request.hex')
[[ $request =~ ^[a-f0-9]{64}$ ]] || exit 1

bin/sqliteduet snapshot /srv/app/orders.db --pair shop \
  --key-file /etc/shop/receipt.key --challenge "$request" --out - |
  ssh -T standby 'set -eu
    cd /srv/snapshots/order-002
    sqliteduet receive --pair shop --key-file /etc/shop/receipt.key \
      --challenge "$(cat request.hex)" --max-age-seconds 300 \
      --expect-application-id 993 --expect-user-version 27 --out B.db'
```

B에서 검증하고 새 파일에 복원합니다. 마지막 명령은 별도로 검토한 SHA-256을
지정해야 합니다. 예시의 5분 제한은 복구 시점에 맞게 조정하세요.

```bash
cd /srv/snapshots/order-002
policy=(--pair shop --key-file /etc/shop/receipt.key --challenge "$(cat request.hex)"
        --expect-application-id 993 --expect-user-version 27)
sqliteduet check B.db "${policy[@]}" --max-age-seconds 300 --json
sqliteduet verify B.db "${policy[@]}"
sqliteduet restore B.db "${policy[@]}" --out candidate.db \
  --expect-sha256 "$REVIEWED_SHA256" --max-age-seconds 300
```

- `--challenge`는 `--key-file`과 64자리 소문자 16진수 값을 함께 지정합니다.
  검증 기록 형식 2를 사용하며 이 백업을 처리하는 모든 명령에 같은 값을 넣습니다.
  이 옵션을 쓰지 않은 형식 1은 서명 유무와 관계없이 0.1과 호환됩니다.
- 요청값은 공개해도 되지만 재사용하면 같은 요청의 재전송을 구별할 수 없습니다.
  받은 검증 기록에서 기대값을 가져오지 마세요. 송신자가 올바른 DB를 선택했는지,
  쓰기를 중단했는지는 별도로 확인합니다. 공유 키는 분리해 보호하세요.
- 앱 ID와 사용자 버전은 각각 부호 있는 32비트 정수로 검사합니다. 0도 비교합니다.
  버전이 같아도 실제 스키마와 업무 데이터가 호환되는지는 별도로 확인합니다.
- `check`는 시작 시점부터 기본 24시간, `receive`, `verify`, `restore`는
  `--max-age-seconds`를 지정했을 때만 시각을 검사합니다. 60초 넘게 미래인
  기록은 거부하며 데이터 검증 후에도 시각을 다시 확인합니다. 양쪽 시계를
  동기화하고 서명을 확인하세요.
- 출력 이름이 `-wal`, `-shm`, `-journal`, `.duet.json`으로 끝나면 파일이 없어도
  다른 DB의 [보조 파일](https://sqlite.org/tempfiles.html)과 겹칠 수 있어 거부합니다.

## 운영자가 확인할 항목

- `check`는 저장된 백업 전체와 검증 기록을 읽습니다. 원본 생존 여부나
  이후에 커밋된 쓰기 수를 계산하지 않습니다. 정상 0, 이상 1, 사용법 오류 2입니다.
- 기본값은 시작 후 24시간, 실행 제한 300초, 파일 크기 64 GiB입니다.
  `--max-age-seconds`, `--timeout`, `--max-bytes`를 환경에 맞게 지정하세요.
- WAL 모드에서는 읽기 트랜잭션 하나로 백업을 시작한 시점의 데이터를 복사합니다. 다른 프로세스는
  계속 쓸 수 있습니다. 복사가 끝날 때까지 WAL 파일을 비울 수 없으므로 그만큼 디스크 여유를 두세요.
- 롤백 저널 모드에서는 다른 프로세스가 커밋할 때마다 복사를 처음부터 다시 시작합니다. 쓰기가 이어지면
  `--timeout`을 모두 쓰고 실패할 수 있습니다. 복사하는 동안 쓰기를 멈추거나
  [WAL 모드](https://sqlite.org/wal.html)를 사용하세요.
- `timeout`이나 `systemctl stop`이 보내는 `SIGTERM`, 그리고 `SIGHUP`을 받으면 `snapshot`, `receive`, `restore`는
  작업용 사본을 지우고 그 신호로 종료합니다. 다시 실행하기 전에 출력 파일이 생겼는지 확인하세요.
- 복사 중에 `SIGKILL`을 받거나 전원이 꺼지면 `--out` 옆에 `.sqliteduet-*` 디렉터리가 남습니다.
  읽을 수 있는 DB 사본이 들어 있을 수 있습니다. 같은 디렉터리에 출력하는 다음 실행에서 하루가 지난 것이 있으면
  이름을 알려 주고 지우지는 않습니다. 확인한 뒤 직접 지우세요.
- 주 데이터베이스만 복사합니다. 연결된 다른 DB, 외부 파일, 사용자 정의 확장과
  정렬 규칙을 별도로 점검하세요. 파일 링크와 디렉터리 동기화를 지원하는 로컬
  파일시스템을 사용하고 활성 WAL 파일을 네트워크로 공유하지 마세요.
- 장애 시 A의 쓰기 차단을 독립된 경로에서 확인하고 양쪽 원본을 보존합니다.
  백업 이후 성공한 요청을 대조하고 새 경로에서 애플리케이션 검증을 마친 뒤
  운영자가 트래픽 재개를 승인합니다.

## 백업 도중 멈췄는데 파일이 보입니다

`snapshot`과 `receive`는 DB 파일을 먼저 놓고 그 옆에 검증 기록을 놓습니다.
두 파일이 생기는 사이에 프로세스를 멈췄습니다. 주문 42번과 43번은 모두 보였고
`PRAGMA integrity_check(1)`도 `ok`였지만 `check`는 `receipt_invalid`를 반환했습니다.

![파일을 두기 전과 DB만 놓인 시점에는 복원이 거부됐다. 검증 기록까지 저장된 뒤에는 두 주문이 복원됐다.](docs/interrupted.ko.svg)

[저장 시점을 나눠 실행한 시험](tests/test_snapshot.py)에서 DB와 기록이 모두 생긴 뒤에도
프로세스는 같은 `SIGTERM`으로 종료됐습니다. 이때는 `verify`가 통과했습니다.

- **DB만 있으면** 그 파일을 따로 보존하세요. 검증 기록을 새로 만들거나 다른 백업에서 가져오지 마세요.
  원본을 확인한 뒤 새 경로로 다시 백업하세요.
- **두 파일이 있으면** 해당 요청의 키와 요청값을 사용해 검증하세요. 별도로 승인한 해시와 대조하고
  빈 경로에 복원한 뒤 앱의 성공 기록과 비교하세요.

이 순서는 파일로 저장한 백업에 해당합니다. `restore`가 만든 DB 옆에는 새 검증 기록이 생기지 않습니다.

## 백업과 복원을 확인하는 방법

[`make check`](CONTRIBUTING.ko.md)는 한 컴퓨터에서 시험용 파일로 실행합니다.
백업 중에 새 주문을 넣어도 복원한 주문 수와 트리거 집계가 맞는지 확인합니다.

[Rocky Linux VM 두 대를 쓴 시험](tests/two-guest.json)에서 B는
1,524행과 트리거 집계값을 복원했고, A를 멈췄을 때는 2,007행이었습니다.
새 요청에 대한 이전 백업 재사용, 요청값 누락, 사용자 버전 불일치, 보조 파일
경로 지정, 잘린 백업과 기존 경로 덮어쓰기를 모두 거부했습니다.
이 차이가 백업 이후의 복구 공백입니다. 실측 한 번으로 손실 상한을 정할 수 없습니다.

[Ubuntu VM 두 대에서 측정한 결과](tests/ubuntu/two-guest.json)도 [그림으로 비교](https://fjvbn2003.github.io/duet-lab/cases/ko/sqliteduet.html#ubuntu)할 수 있습니다. B는 1,505행을 복원했습니다.
마지막 ID와 트리거가 기록한 건수도 1,505로 일치했습니다. 전송하고 검사하는 동안에도
A에는 새 행이 들어왔습니다. 쓰기를 멈췄을 때 A에는 1,834행이 있었습니다. 복원본에서 빠진
329행 중 어떤 요청에 성공 응답이 나갔는지는 앱이 남긴 기록과 ID를 대조해야 알 수 있습니다.

[Duet Lab 데모](https://fjvbn2003.github.io/duet-lab/) · [MIT-0](LICENSE)

위 실습은 `main` 기준입니다. [오프라인 묶음 v0.1.0-rc.2](https://github.com/fjvbn2003/duet-lab/releases/tag/v0.1.0-rc.2)에는 이전 버전의 `sqliteduet`이 들어 있습니다. 그 묶음에서는 동봉한 안내를 따르세요.

같은 시리즈의 두 노드 도구: [pgduet](https://github.com/fjvbn2003/pgduet/blob/main/README.ko.md) (PostgreSQL) · [mariaduet](https://github.com/fjvbn2003/mariaduet/blob/main/README.ko.md) (MariaDB) · [valkeyduet](https://github.com/fjvbn2003/valkeyduet/blob/main/README.ko.md) (Valkey) · [clickduet](https://github.com/fjvbn2003/clickduet/blob/main/README.ko.md) (ClickHouse) · [etcdduet](https://github.com/fjvbn2003/etcdduet/blob/main/README.ko.md) (etcd) · [weedduet](https://github.com/fjvbn2003/weedduet/blob/main/README.ko.md) (SeaweedFS) · [couchduet](https://github.com/fjvbn2003/couchduet/blob/main/README.ko.md) (CouchDB) · [natsduet](https://github.com/fjvbn2003/natsduet/blob/main/README.ko.md) (NATS JetStream) · [s3duet](https://github.com/fjvbn2003/s3duet/blob/main/README.ko.md) (S3) · [ociduet](https://github.com/fjvbn2003/ociduet/blob/main/README.ko.md) (OCI 이미지) · [gitduet](https://github.com/fjvbn2003/gitduet/blob/main/README.ko.md) (Git). [Duet Lab](https://github.com/fjvbn2003/duet-lab/blob/main/README.ko.md)에서 전체 도구를 비교하고 오프라인 묶음을 받을 수 있습니다.

[설치와 롤백](https://github.com/fjvbn2003/duet-lab/blob/main/docs/deployment.ko.md) · [문제 제보와 시험 결과 공유](https://github.com/fjvbn2003/sqliteduet/issues/new/choose) · [브랜치 전략](BRANCHING.md#한국어) · [변경 기록](CHANGELOG.md) · [비공개 제보](SECURITY.md)
