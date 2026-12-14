# sqliteduet

[English](README.md) · [두 VM 기록](tests/two-guest.json) · [기여 안내](CONTRIBUTING.ko.md) · [브랜치 전략](BRANCHING.md#한국어) · [비공개 제보](SECURITY.md)

**A에서 계속 쓰는 SQLite 데이터베이스를 B의 새 파일로 복원합니다.**

Linux와 macOS에서 Python 3.9 이상, SQLite 3.31 이상이 필요합니다.
실행 파일 하나로 동작합니다. SQLite 온라인 백업 API로 커밋된 데이터를 복사하고
구조와 외래 키를 확인합니다. 결과는 일반 SQLite 파일과 그 옆의 `.duet.json`
검증 기록입니다. 임의의 두 파일을 동기화하거나 장애 시 자동 승격하지 않습니다.

## 로컬에서 확인하기

기존 테스트용 `app.db`를 준비하고 새 경로에 복사하세요.
[예제 데이터 만들기](README.md#try-it-in-a-minute)도 참고하세요.

```sh
bin/sqliteduet snapshot app.db --out B.db --pair shop
bin/sqliteduet verify B.db --pair shop
bin/sqliteduet check B.db --pair shop --max-age-seconds 300 --json
```

검증한 SHA-256을 별도 기록과 대조하고 새 파일에 복원하세요.
기존 파일이나 WAL, SHM, 저널이 남은 경로에는 복원하지 않습니다.

```sh
bin/sqliteduet restore B.db --pair shop --out recovered.db --expect-sha256 "$REVIEWED_SHA256"
```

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
검증 기록의 HMAC은 파일 digest와 메타데이터를 인증합니다. 파일 암호화와 이전
세대의 재전송 방지는 별도로 준비하세요. 게시 중 전원이 꺼져 검증 기록 없이 남은
파일은 격리하고 새 경로에 다시 백업하세요.

## 운영자가 확인할 항목

- `check`는 저장된 백업 전체와 검증 기록을 읽습니다. 원본 생존 여부나
  이후에 커밋된 쓰기 수를 계산하지 않습니다. 정상 0, 이상 1, 사용법 오류 2입니다.
- 기본값은 시작 후 24시간, 실행 제한 300초, 파일 크기 64 GiB입니다.
  `--max-age-seconds`, `--timeout`, `--max-bytes`를 환경에 맞게 지정하세요.
- 주 데이터베이스만 복사합니다. 연결된 다른 DB, 외부 파일, 사용자 정의 확장과
  정렬 규칙을 별도로 점검하세요. 파일 링크와 디렉터리 동기화를 지원하는 로컬
  파일시스템을 사용하고 활성 WAL 파일을 네트워크로 공유하지 마세요.
- 장애 시 A의 쓰기 차단을 독립된 경로에서 확인하고 양쪽 원본을 보존합니다.
  백업 이후 성공한 요청을 대조하고 새 경로에서 애플리케이션 검증을 마친 뒤
  운영자가 트래픽 재개를 승인합니다.

`make check`로 반복할 수 있습니다. [VM 실험](tests/two-guest.json)에서 B는
1,525행과 트리거 집계값을 복원했고, A를 멈췄을 때는 1,774행이었습니다.
이 차이가 백업 이후의 복구 공백입니다. 실측 한 번으로 손실 상한을 정할 수 없습니다.

[Duet Lab 데모](https://fjvbn2003.github.io/duet-lab/) · [MIT-0](LICENSE)
