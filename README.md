# sqliteduet

[한국어](README.ko.md) · [CI](https://github.com/fjvbn2003/sqliteduet/actions/workflows/ci.yml) · [Two-VM drill](tests/two-guest.json) · [Contribute](CONTRIBUTING.md) · [Branches](BRANCHING.md) · [Security](SECURITY.md)

**Keep writing to a SQLite database on A. Restore a verified snapshot to a new file on B.**

One executable, Python 3.9+ with SQLite 3.31+ on Linux or macOS. No external
packages. The database file is an ordinary SQLite database. A small receipt
beside it records its digest, byte count, pair, application ID, user version
and the start time of the backup. Use a shared secret for authenticated receipts.

## Try it in a minute

From a checkout, create an isolated scratch database and take the first copy.

```sh
demo=$(mktemp -d)
python3 - "$demo/app.db" <<'PY'
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.executescript("PRAGMA journal_mode=WAL; CREATE TABLE orders(id PRIMARY KEY); INSERT INTO orders VALUES (42);")
db.close()
PY
bin/sqliteduet snapshot "$demo/app.db" --out "$demo/B.db" --pair shop
bin/sqliteduet check "$demo/B.db" --pair shop --max-age-seconds 300 --json
bin/sqliteduet verify "$demo/B.db" --pair shop
```

Review the `sha256` in the result. The following demonstration reads the
digest from the local receipt. In recovery use a digest retained independently
by the operator. A modified database and an unsigned replacement receipt can
agree with each other.

```sh
digest=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sha256"])' "$demo/B.db.duet.json")
bin/sqliteduet restore "$demo/B.db" --pair shop --out "$demo/recovered.db" --expect-sha256 "$digest"
python3 -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("SELECT * FROM orders").fetchall())' "$demo/recovered.db"
```

The result should be `[(42,)]`. Use a new path for each generation. Existing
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
SHA-256 of the database. It provides no encryption, replay protection or
evidence of a remote writer being stopped. Protect snapshots like the original
database and compare the generation against an independent inventory.

## Failure behavior

| Condition | Outcome |
| --- | --- |
| Snapshot in WAL mode | Copy committed data, switch only the staged file to a single-file journal format, then check integrity and foreign keys |
| Interrupted stream or an invalid digest | Refuse the copy. A receipt is published only after the image is durable |
| Power loss after publishing the image | A complete image can lack a receipt. Quarantine it and take a fresh snapshot |
| No receipt, wrong pair or clock over 60 s ahead | `check` returns degraded |
| More than 24 hours since snapshot start | Degraded by default. Set `--max-age-seconds` to your budget |
| Low space or continuous writes | Retry using a new path. The default operation budget is 300 s and the file limit is 64 GiB |

`check` returns 0 for healthy, 1 for degraded and 2 for usage errors.
It validates **the stored snapshot**. The two component flags are
`receipt` and `snapshot`. It has no way to tell whether A is reachable or
how many later writes exist. Each check reads the entire image. Allow
enough I/O budget and configure a separate alert for a stopped check.
Adjust `--timeout` and `--max-bytes` explicitly for large databases.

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

`make check` runs offline tests then a concurrent writer and two CLI processes.
In the [two-guest trial](tests/two-guest.json), a signed stream traversed SSH
between two Rocky Linux VMs on different workers. A continued writing. B
restored 1,525 contiguous rows and the matching trigger count. A had 1,774
rows when stopped. This difference illustrates the recovery gap. These
counts describe one trial. Production workloads need their own loss budget.

[Duet Lab](https://github.com/fjvbn2003/duet-lab) · [See a partition in six other engines](https://fjvbn2003.github.io/duet-lab/) · [MIT-0](LICENSE)
