# Contributing to sqliteduet

[한국어](CONTRIBUTING.ko.md) · [Branches and releases](BRANCHING.md) · [Security](SECURITY.md)

A useful first contribution can be a failing test, clearer example,
translation or a brief account of a restore drill. Try a WAL database with an open reader.

## Start with a small reproduction

1. Check the [issues](https://github.com/fjvbn2003/sqliteduet/issues) for related work.
   Include the command, versions, expected behavior and the smallest
   synthetic fixture that demonstrates the problem.
2. Fork the project and create a short-lived branch from current `main`.
3. Run the offline checks below, add a failing regression and run them again
   after the fix. Exercise the changed behavior on a disposable host.
4. Open a focused pull request against `main`. Describe the risk to existing
   data, test output, compatibility and how an operator can roll back.
   Drafts are welcome for early feedback.

### Offline

```sh
make lint test
```

`tests/test_demo.py` runs the local example with an empty home directory and
checks what readers see in [English](README.md) and [Korean](README.ko.md).
If behavior changes, run `python3 -B tests/demo.py` and `python3 -B tests/demo.py --lang ko`.
Explain the new result in both guides. Keep real addresses and credentials out of examples.

### Which writes belong in the snapshot?

One connection copies a WAL database. Between backup steps a second connection
commits a row. Run the overlap check and the deadline check together.

```sh
python3 -B -m unittest discover -s tests -p test_snapshot.py -k test_wal_snapshot -k test_expired_backup
```

- In [the overlap test](tests/test_snapshot.py), later writes must stay on the
  source. The restored ledger must contain only row 1, the row present when
  copying started. If the remaining page count stops decreasing, look for a
  backup that restarts after each commit.
- An expired backup must publish neither the snapshot nor its receipt. A
  process killed by the test runner cannot demonstrate that the command
  handled its own deadline.

### Run the sender and receiver together

```sh
make integration
```

The [integration test](tests/integration.py) creates synthetic orders in a
temporary directory. It pipes one CLI process into another while the writer
keeps committing. It runs locally without a container or server and removes
the test files on exit.

The live and restored row counts can differ. On the restored side, the last
order ID, row count and trigger-maintained inventory count must agree.
When comparing with [the two-VM run](https://fjvbn2003.github.io/duet-lab/cases/sqliteduet.html#ubuntu),
record the elapsed time and SQLite version too.

## Safety and review

Keep exactly two service endpoints. A third host may observe a test.
A failed probe must never promote, replace, redirect or delete a writer.
Show both refused and successful operations when changing recovery behavior.
Cover a retry after interruption and preserve both originals on uncertainty.
Redact identifiers, secrets, local paths and private network details from
public output. Use [private reporting](SECURITY.md) for vulnerabilities.
