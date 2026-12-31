# sqliteduet

[한국어](README.ko.md) · [Illustrated drill](#order-43-arrived-after-the-snapshot) · [Try locally](#find-a-missing-order) · [Interactive drill](https://fjvbn2003.github.io/duet-lab/tools.html?tool=sqliteduet) · [Wiki](https://github.com/fjvbn2003/sqliteduet/wiki) · [Contribute](CONTRIBUTING.md) · [Security](SECURITY.md) · [CI](https://github.com/fjvbn2003/sqliteduet/actions/workflows/ci.yml)

**Keep writing to a SQLite database on A. Restore a verified snapshot to a new file on B.**

One executable, Python 3.9+ with SQLite 3.31+ on Linux or macOS. No external
packages. The database file is an ordinary SQLite database. A small receipt
beside it records its digest, byte count, pair, application ID, user version
and the start time of the backup. Use a shared secret for authenticated receipts.

## Find a missing order

On `main`, choose **Code → Download ZIP** and open the extracted `sqliteduet-main` directory. From a clone, use the root of the same branch.

Use two temporary SQLite backups. The demo generates its own key, signs the receipts and removes the files on exit.

```sh
python3 -B tests/demo.py
```

Expected output

```text
Orders committed in SQLite [42, 43]
First backup passed. Restored [42]. Missing 43.
The new request rejected the first backup.
Restored from the second backup [42, 43]
```

A valid backup can predate a successful order. Compare the restored rows with an independent record of accepted requests before reopening writes.

[See the experiment and alternatives](https://fjvbn2003.github.io/duet-lab/cases/sqliteduet.html) · [Two-VM drill](tests/two-guest.json)

### Order 43 arrived after the snapshot

[![The file passes integrity_check. A contains orders 42 and 43, but only 42 is readable from the first restore.](docs/recovery.svg)](https://fjvbn2003.github.io/duet-lab/flow.html?tool=sqliteduet&lang=en&step=1)

A and B are files on the same machine. The first restore passes its integrity check, but `SELECT id FROM orders ORDER BY id` returns only 42. We requested a fresh snapshot and restored it to a separate path. This time 43 was present too.

[Interactive walkthrough](https://fjvbn2003.github.io/duet-lab/flow.html?tool=sqliteduet&lang=en&step=1) · [Watch the GIF](https://fjvbn2003.github.io/duet-lab/animations/sqliteduet.gif) · [Recovery checklist](https://github.com/fjvbn2003/duet-lab/wiki/Recovery-decisions)

## Try it in a minute

For a closer look, run these blocks from a checkout in the same shell.
Stop if any step fails. Start with order 42 in a new database.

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

Review the `sha256` in the result. The following demonstration reads the
digest from the local receipt. In recovery use a digest retained independently
by the operator. A modified database and an unsigned replacement receipt can
agree with each other.

```sh
digest=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sha256"])' "${demo:?Run the snapshot step first}/B.db.duet.json")
bin/sqliteduet restore "${demo:?}/B.db" --pair shop --out "$demo/recovered.db" --expect-sha256 "$digest"
python3 -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("SELECT * FROM orders").fetchall())' "${demo:?}/recovered.db"
```

The last query should return `[(42,)]`. Inspect the temporary `$demo` folder
and remove it when done. Use a new path for each generation. Existing
files, SQLite sidecars and symlink targets are refused. There is no overwrite
flag, automated deletion, traffic routing or automatic promotion.

## Two hosts

Install the same reviewed executable on both hosts. Provision the same
random 32-byte key in an account-owned 0600 file on each through a secure
channel. The tool accepts 32 to 4096 raw bytes. Use separate keys per pair.
Use an authenticated SSH host alias and private directories. In Bash,

```bash
set -o pipefail
bin/sqliteduet snapshot /srv/app/orders.db --pair shop --key-file /etc/shop/receipt.key --out - |
  ssh -T standby 'sqliteduet receive --pair shop --key-file /etc/shop/receipt.key --out /srv/snapshots/order-001.db'
```

The sender uses the [SQLite online backup API](https://sqlite.org/backup.html).
It stages a complete local copy before streaming one bounded JSON line, a
newline and the exact database bytes. The receiver rejects truncated or extra
bytes, mismatched pairs, invalid HMACs and invalid databases before publication.
Run these checks locally on B.

```sh
sqliteduet verify /srv/snapshots/order-001.db --pair shop --key-file /etc/shop/receipt.key
sqliteduet check /srv/snapshots/order-001.db --pair shop --key-file /etc/shop/receipt.key --prometheus
```

Use the key on **every** command for authenticated copies. A keyed receiver
refuses unsigned input. The HMAC covers the canonical receipt, including the
SHA-256 of the database. An older signed receipt is still authentic. To
reject a replay from another transfer, request a fresh snapshot as below.
Protect the original and backup, encrypt the transport and track generations
in an independent inventory.

## Request a fresh snapshot

Use this when an old but genuine image would violate your recovery policy.
B generates a random 32-byte challenge, stores it in a new directory and
sends its hex value to A. A signs it alongside the snapshot's metadata.
B checks its own challenge before receiving the body. A missing challenge,
a changed value and a valid receipt from an earlier request all fail.

Install version 0.2 or later on both hosts. The example uses Bash, SSH and
OpenSSL. Grant the receiving account a private `/srv/snapshots` directory.
Replace the example [application ID and user version](https://sqlite.org/pragma.html#pragma_application_id)
with the values your application expects. Keep each request file with its
generation. Create a new directory and challenge for every retry.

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

On B, validate the receipt and read the database again. For the final
command, supply an independently reviewed digest and an unused destination.
A five-minute budget here is an example. For a historical restore choose
the age limit according to the approved recovery point.

```bash
cd /srv/snapshots/order-002
policy=(--pair shop --key-file /etc/shop/receipt.key --challenge "$(cat request.hex)"
        --expect-application-id 993 --expect-user-version 27)
sqliteduet check B.db "${policy[@]}" --max-age-seconds 300 --json
sqliteduet verify B.db "${policy[@]}"
sqliteduet restore B.db "${policy[@]}" --out candidate.db \
  --expect-sha256 "$REVIEWED_SHA256" --max-age-seconds 300
```

- `--challenge` requires a key file and exactly 64 lowercase hexadecimal
  characters. It selects receipt schema 2. Every command on that snapshot
  must use the same challenge. Without it, signed and unsigned schema 1
  snapshots remain compatible with version 0.1.
- The challenge is public. Never reuse it or take the expected value from
  an incoming receipt. Reusing it permits replay of that generation. It
  cannot prove that the sender chose the right live database or stopped
  writing. Keep the shared key separate.
- The two expectation flags compare signed 32-bit SQLite header fields.
  They work independently, including when the expected value is zero.
  Review application invariants separately. A matching version does not
  establish schema compatibility by itself.
- `check` defaults to 24 hours. `receive`, `verify` and `restore` apply the
  age check only when requested. It uses snapshot start time, rejects a
  clock over 60 seconds ahead and is checked again after verification.
  Synchronize both clocks and authenticate receipts before trusting times.

## Failure behavior

| Condition | Outcome |
| --- | --- |
| Output name ends in `-wal`, `-shm`, `-journal` or `.duet.json` | Refuse even if the file is absent. These names could become another database’s [SQLite sidecar](https://sqlite.org/tempfiles.html) or receipt |
| Snapshot in WAL mode | Copy committed data, switch only the staged file to a single-file journal format, then check integrity and foreign keys |
| Interrupted stream or an invalid digest | Refuse the copy. A receipt is published only after the image is durable |
| `SIGTERM` or `SIGHUP`, for example from `timeout` or `systemctl stop` | `snapshot`, `receive` and `restore` remove their private copy, then end with that signal. Check whether the output exists before retrying |
| `SIGKILL` or power loss during a copy | A directory named `.sqliteduet-*` stays beside `--out`. It can hold a readable copy of the database. The next run with an output in that directory names one that is older than a day and deletes nothing. Inspect and remove it |
| Power loss after publishing the image | A complete image can lack a receipt. Quarantine it and take a fresh snapshot |
| No receipt, wrong pair or clock over 60 s ahead | `check` returns degraded |
| More than 24 hours since snapshot start | Degraded by default. Set `--max-age-seconds` to your budget |
| Other processes keep writing in WAL mode | The snapshot holds one read transaction and copies the state at its start. Writers continue. The WAL cannot be reset until the copy ends, so allow disk space for it to grow |
| Other processes keep writing with a rollback journal | Each commit restarts the copy, which can use the whole `--timeout` and fail. Pause writers for the copy or use [WAL mode](https://sqlite.org/wal.html) |
| Low space or an expired budget | Free space or raise `--timeout`, then retry using a new path. The default operation budget is 300 s and the file limit is 64 GiB |

`check` returns 0 for healthy, 1 for degraded and 2 for usage errors.
It validates **the stored snapshot**. The two component flags are
`receipt` and `snapshot`. It has no way to tell whether A is reachable or
how many later writes exist. Each check reads the entire image. Allow
enough I/O budget and configure a separate alert for a stopped check.
Adjust `--timeout` and `--max-bytes` explicitly for large databases.

## The backup stopped, but I can see the file

`snapshot` and `receive` publish the database before the receipt. We stopped the process
between those writes. Both orders, 42 and 43, were readable. `PRAGMA integrity_check(1)`
returned `ok`, but `check` reported `receipt_invalid`.

![Restore was refused before publication and with only the database. Both orders could be restored after the receipt was saved.](docs/interrupted.svg)

In the [test that stops after each directory sync](tests/test_snapshot.py), the process
also exited on `SIGTERM` after both files appeared. This time `verify` passed.

- **Database only.** Preserve the file. Never make a receipt for it or borrow one from
  another backup. Check the source and take a fresh snapshot at a new path.
- **Both files.** Verify them with the key and challenge used for this request. Check
  the independently approved digest. Restore to a fresh path and compare the orders
  with the application's acknowledgements.

This sequence applies to backups saved as files. `restore` does not create a new
receipt beside the recovered database.

## Operator recovery

1. Stop writes and verify independent isolation of A. Preserve both copies.
2. Check the pair name, signed receipt, backup time and recorded digest.
   Review acknowledged writes after the backup and agree on any loss.
3. Restore to a **new** path on B using `--expect-sha256`. Keep the archive immutable.
4. Verify application invariants, schema version and pending requests. Obtain
   operator approval before routing clients to B. Rebuild A separately.

Only the main database is copied. Attached databases, external blobs and
application state require a coordinated procedure. Use trusted SQLite
databases with standard collations. A check can refuse custom extensions.
Use local filesystems with atomic hard links and directory fsync. Never
share a live [WAL database across hosts](https://sqlite.org/wal.html).
Restrict access to parent directories and keep enough space for a full copy.

## Evidence

[`make check`](CONTRIBUTING.md) tests a local copy while another connection commits.
It also runs a sender and receiver on the same host and checks the restored
orders against the trigger count.

In the [two-guest trial](tests/two-guest.json), a signed stream traversed SSH
between two Rocky Linux VMs on different workers. A continued writing. B
restored 1,524 contiguous rows and the matching trigger count. A had 2,007
rows when stopped. B also rejected a replay with a fresh challenge,
a missing challenge, the wrong user version, a sidecar destination,
a truncated snapshot and an existing target. The difference in rows
measures how far A advanced before we stopped the writer in this trial.
Measure your own workload against a defined loss budget.

In a [second run on Ubuntu](tests/ubuntu/two-guest.json), B restored 1,505 rows.
The largest ID and the trigger count both came to 1,505. We kept A writing
during the transfer and checks. It had 1,834 rows when we stopped it.
To see which writes need attention, compare the IDs of the 329 later rows
with the application’s receipts. [Compare the two counts in the Ubuntu run](https://fjvbn2003.github.io/duet-lab/cases/sqliteduet.html#ubuntu).

[Duet Lab](https://github.com/fjvbn2003/duet-lab) · [See a partition in six other engines](https://fjvbn2003.github.io/duet-lab/) · [MIT-0](LICENSE)

Use `main` for the local example. The [v0.1.0-rc.2 offline kit](https://github.com/fjvbn2003/duet-lab/releases/tag/v0.1.0-rc.2) contains an earlier build of `sqliteduet`. Use the instructions inside that kit.

Two-node tools in the same series: [pgduet](https://github.com/fjvbn2003/pgduet) (PostgreSQL) · [mariaduet](https://github.com/fjvbn2003/mariaduet) (MariaDB) · [valkeyduet](https://github.com/fjvbn2003/valkeyduet) (Valkey) · [clickduet](https://github.com/fjvbn2003/clickduet) (ClickHouse) · [etcdduet](https://github.com/fjvbn2003/etcdduet) (etcd) · [weedduet](https://github.com/fjvbn2003/weedduet) (SeaweedFS) · [couchduet](https://github.com/fjvbn2003/couchduet) (CouchDB) · [natsduet](https://github.com/fjvbn2003/natsduet) (NATS JetStream) · [s3duet](https://github.com/fjvbn2003/s3duet) (S3) · [ociduet](https://github.com/fjvbn2003/ociduet) (OCI images) · [gitduet](https://github.com/fjvbn2003/gitduet) (Git). [Duet Lab](https://github.com/fjvbn2003/duet-lab) compares them and ships the offline kit.

[Install and roll back](https://github.com/fjvbn2003/duet-lab/blob/main/docs/deployment.md) · [Report a problem or share a trial](https://github.com/fjvbn2003/sqliteduet/issues/new/choose) · [Branches](BRANCHING.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)
