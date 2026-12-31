"""Safety tests using real, private SQLite files."""

import hashlib
import json
import os
import runpy
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

CLI = Path(__file__).resolve().parents[1] / "bin" / "sqliteduet"
PAIR = "inventory"


class Snapshot(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.source = self.root / "active ? #.db"
        self.out = self.root / "B.sqlite"
        self.dest = self.root / "recovered.db"
        self.receipt = self.root / "B.sqlite.duet.json"
        self.db = sqlite3.connect(self.source)
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA application_id=456")
        self.db.execute("PRAGMA user_version=7")
        self.db.execute("CREATE TABLE ledger(id INTEGER PRIMARY KEY, name TEXT)")
        self.db.execute("INSERT INTO ledger VALUES(1, 'committed')")
        self.db.commit()

    def cmd(self, *args, pair=PAIR, rc=0, data=b"", timeout=8):
        call = subprocess.run(
            [str(CLI), *map(str, args), "--pair", pair], input=data, capture_output=True, timeout=timeout
        )
        self.assertEqual(call.returncode, rc, call.stderr[:500])
        self.assertNotIn(b"Traceback", call.stderr)
        self.assertNotIn(b"committed", call.stderr)
        return call.stdout

    def save(self, *opts):
        self.cmd("snapshot", self.source, "--out", self.out, *opts)
        return json.loads(self.receipt.read_bytes())

    def test_online_backup_includes_committed_wal_only(self):
        self.db.execute("INSERT INTO ledger VALUES(2, 'uncommitted')")
        rec = self.save()
        self.assertEqual(rec["application_id"], 456)
        self.assertEqual(rec["user_version"], 7)
        self.assertEqual(rec["sha256"], hashlib.sha256(self.out.read_bytes()).hexdigest())
        self.assertEqual(rec["bytes"], self.out.stat().st_size)
        self.assertEqual(rec["pair"], PAIR)
        for path in (self.out, self.receipt):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertNotIn(str(self.source), self.receipt.read_text())
        self.assertFalse(Path(str(self.out) + "-wal").exists())
        self.cmd("verify", self.out)
        self.cmd("restore", self.out, "--out", self.dest, "--expect-sha256", rec["sha256"])
        self.assertFalse(Path(str(self.dest) + ".duet.json").exists())
        with sqlite3.connect(self.dest) as copy:
            self.assertEqual(copy.execute("SELECT name FROM ledger").fetchall(), [("committed",)])
            self.assertEqual(copy.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        self.assertTrue(self.db.in_transaction)

    def snapshot_options(self):
        return SimpleNamespace(
            cmd="snapshot",
            source=self.source,
            out=self.out,
            pair=PAIR,
            deadline=time.monotonic() + 6,
            max_bytes=512 << 20,
            expect_application_id=456,
            expect_user_version=7,
            key_file=None,
            challenge=None,
        )

    def test_expired_backup_does_not_publish_a_snapshot_or_receipt(self):
        cli = runpy.run_path(str(CLI))
        args = self.snapshot_options()
        args.deadline = time.monotonic() - 1
        with self.assertRaises(cli["Expired"]):
            cli["perform"](args)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.receipt.exists())
        self.assertEqual(list(self.root.glob(".sqliteduet-*")), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM ledger").fetchone(), (1,))

    def stop(self, args, signum, data=None, tmp=None):
        """Send a signal while the command holds its private copy and waits on a pipe."""
        out = args[args.index("--out") + 1]
        place = tmp if out == "-" else Path(out).parent
        with subprocess.Popen(
            [str(CLI), *map(str, args), "--pair", PAIR],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=dict(os.environ, TMPDIR=str(tmp or self.root)),
        ) as p:
            if data:
                p.stdin.write(data)
                p.stdin.flush()
            else:
                p.stdout.readline()
            limit = time.monotonic() + 8
            while not list(place.glob(".sqliteduet-*/image")):
                self.assertLess(time.monotonic(), limit, "no private copy appeared")
                time.sleep(0.01)
            p.send_signal(signum)
            p.send_signal(signal.SIGTERM)  # a second signal must not interrupt the cleanup
            # Nobody reads standard output here. The command must still end.
            self.assertIn(p.wait(timeout=8), (-signum, -signal.SIGTERM))
            errors = p.stderr.read()
        self.assertIn(b"stopped by a signal", errors)
        self.assertNotIn(b"Traceback", errors)
        self.assertEqual(list(place.glob(".sqliteduet-*")), [])

    def test_stop_signals_remove_the_private_copy(self):
        self.db.execute("INSERT INTO ledger VALUES(2, zeroblob(2000000))")
        self.db.commit()
        stream = self.cmd("snapshot", self.source, "--out", "-")
        tmp = self.root / "tmp"
        tmp.mkdir()
        for signum in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=signum):
                self.stop(["receive", "--out", self.out], signum, data=stream[:-1])
                self.assertFalse(self.out.exists() or self.receipt.exists())
                self.stop(["snapshot", self.source, "--out", "-"], signum, tmp=tmp)
        self.save()

    def test_stop_before_and_after_the_receipt_becomes_visible(self):
        # Stop a real child after each directory sync. No race with the test clock.
        script = """
import os, runpy, signal, sys
number = int(sys.argv.pop(1))
sys.argv = sys.argv[1:]
cli = runpy.run_path(sys.argv[0])
def synced(directory):
    global number
    cli["syncdir"](directory)
    number -= 1
    if number == 0:
        os.kill(os.getpid(), signal.SIGTERM)
cli["main"].__globals__["syncdir"] = synced
sys.exit(cli["main"]())
"""
        self.db.executescript("CREATE TABLE orders(id INTEGER PRIMARY KEY); INSERT INTO orders VALUES(42),(43);")
        for number in (1, 2):
            with self.subTest(sync=number):
                path = self.root / ("copy%d.db" % number)
                record = Path(str(path) + ".duet.json")
                args = [str(CLI), "snapshot", str(self.source), "--out", str(path), "--pair", PAIR]
                p = subprocess.run(
                    [sys.executable, "-c", script, str(number), *args], capture_output=True, timeout=8
                )
                self.assertEqual(p.returncode, -signal.SIGTERM, p.stderr)
                self.assertIn(b"stopped by a signal", p.stderr)
                self.assertEqual(list(self.root.glob(".sqliteduet-*")), [])
                self.assertTrue(path.is_file())
                self.assertEqual(record.is_file(), number == 2)
                db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
                try:
                    self.assertEqual(db.execute("PRAGMA integrity_check(1)").fetchone(), ("ok",))
                    self.assertEqual(db.execute("SELECT id FROM orders ORDER BY id").fetchall(), [(42,), (43,)])
                finally:
                    db.close()
                rc = int(number == 1)
                result = json.loads(self.cmd("check", path, "--json", rc=rc))
                self.assertEqual(result["reasons"], ["receipt_invalid"] if rc else [])
                self.cmd("verify", path, rc=rc)

    def test_a_signal_ignored_by_the_caller_stays_ignored(self):
        code = (
            "import os, runpy, signal, sys\n"
            "m = runpy.run_path(sys.argv[1])\n"
            "g = m['main'].__globals__\n"
            "g['perform'] = lambda args: [os.kill(os.getpid(), x) for x in m['STOP_SIGNALS']] and None\n"
            "sys.argv = sys.argv[1:]\n"
            "sys.exit(m['main']())\n"
        )
        call = [sys.executable, "-c", code, str(CLI), "snapshot", "x", "--pair", PAIR, "--out", str(self.out)]

        def ignore():
            for name in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(name, signal.SIG_IGN)

        p = subprocess.run(call, capture_output=True, preexec_fn=ignore, timeout=8)
        self.assertEqual((p.returncode, p.stderr), (0, b""))

    def test_a_stalled_stream_ends_at_the_deadline_without_a_private_copy(self):
        stream = self.cmd("snapshot", self.source, "--out", "-")
        call = [str(CLI), "receive", "--out", str(self.out), "--pair", PAIR, "--timeout", "2"]
        with subprocess.Popen(call, stdin=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            p.stdin.write(stream[:-1])
            p.stdin.flush()
            self.assertEqual(p.wait(timeout=8), 1)
            self.assertIn(b"operation deadline exceeded", p.stderr.read())
        self.assertEqual(list(self.root.glob(".sqliteduet-*")), [])
        self.assertFalse(self.out.exists())

    def test_a_copy_left_by_a_killed_run_is_reported_and_kept(self):
        old = self.root / ".sqliteduet-old"
        old.mkdir()
        (old / "image").write_bytes(b"partial")
        (self.root / ".sqliteduet-running").mkdir()
        os.utime(old, (time.time() - 90000,) * 2)
        call = [str(CLI), "snapshot", str(self.source), "--out", str(self.out), "--pair", PAIR]
        p = subprocess.run(call, capture_output=True, text=True, timeout=8)
        self.assertEqual(p.returncode, 0)
        self.assertIn("unfinished copies older than one day beside --out: 1,", p.stderr)
        self.assertIn(".sqliteduet-old", p.stderr)
        self.assertNotIn("running", p.stderr)
        self.assertEqual((old / "image").read_bytes(), b"partial")

    def test_wal_snapshot_finishes_while_another_connection_keeps_committing(self):
        # Leave more than ten full backup steps. Size the rows to the actual
        # page size rather than racing a background thread against an 80 MB copy.
        page = self.db.execute("PRAGMA page_size").fetchone()[0]
        self.db.execute("CREATE TABLE filler(body BLOB)")
        self.db.executemany("INSERT INTO filler VALUES(zeroblob(?))", [(page - 128,)] * 1536)
        self.db.commit()
        remaining_pages = []
        writer = self.db

        class Interleaved(sqlite3.Connection):
            def backup(self, target, *, progress, **options):
                def after_step(status, remaining, total):
                    progress(status, remaining, total)
                    if status != sqlite3.SQLITE_OK or remaining == 0:
                        return
                    # A restart repeats the first step. Fail at that point rather
                    # than waiting for the operation budget to run out.
                    if remaining_pages and remaining >= remaining_pages[-1]:
                        raise AssertionError(f"backup stopped advancing with {remaining} pages left")
                    writer.execute("INSERT INTO ledger(name) VALUES('later')")
                    writer.commit()
                    remaining_pages.append(remaining)

                return super().backup(target, progress=after_step, **options)

        # Only the progress callback is wrapped. SQLite does the actual copying
        # and a second connection commits after every unfinished backup step.
        perform = runpy.run_path(str(CLI))["perform"]
        args = self.snapshot_options()
        with patch.object(sqlite3, "connect", partial(sqlite3.connect, factory=Interleaved)):
            rec = perform(args)

        self.assertEqual(json.loads(self.receipt.read_bytes()), rec)
        self.assertGreater(len(remaining_pages), 10)
        live = self.db.execute("SELECT count(*) FROM ledger WHERE name='later'").fetchone()[0]
        self.assertEqual(live, len(remaining_pages))
        # Reopen the published files through the production restore path.
        # Separate tests cover CLI startup and a real two-process WAL transfer.
        restore = self.snapshot_options()
        restore.cmd = "restore"
        restore.file = self.out
        restore.out = self.dest
        restore.expect_sha256 = rec["sha256"]
        self.assertEqual(perform(restore), rec)
        copy = sqlite3.connect(self.dest)
        self.addCleanup(copy.close)
        self.assertEqual(copy.execute("SELECT id, name FROM ledger").fetchall(), [(1, "committed")])
        self.assertEqual(copy.execute("SELECT count(*) FROM filler").fetchone()[0], 1536)

    def test_rollback_journal_source_is_copied(self):
        self.assertEqual(self.db.execute("PRAGMA journal_mode=DELETE").fetchone(), ("delete",))
        self.save()
        self.cmd("verify", self.out)

    def test_restore_needs_reviewed_digest_and_unused_path(self):
        rec = self.save()
        self.cmd("restore", self.out, "--out", self.dest, rc=2)
        self.cmd("restore", self.out, "--out", self.dest, "--expect-sha256", "a" * 64, rc=1)
        self.assertFalse(self.dest.exists())
        for suffix in ("-wal", "-shm", "-journal", ""):
            path = Path(str(self.dest) + suffix)
            path.write_bytes(b"preserve")
            self.cmd("restore", self.out, "--out", self.dest, "--expect-sha256", rec["sha256"], rc=1)
            self.assertEqual(path.read_bytes(), b"preserve")
            path.unlink()

    def test_do_not_clobber_existing_receipt_or_source(self):
        self.receipt.write_text("saved")
        self.cmd("snapshot", self.source, "--out", self.out, rc=1)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.receipt.read_text(), "saved")
        self.cmd("snapshot", self.source, "--out", self.source, rc=1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM ledger").fetchone()[0], 1)

    def test_symlink_and_special_file_rejection(self):
        self.out.symlink_to(self.source)
        self.cmd("snapshot", self.source, "--out", self.out, rc=1)
        self.assertTrue(self.out.is_symlink())
        self.out.unlink()
        self.out.symlink_to(self.source)
        self.cmd("snapshot", self.out, "--out", self.dest, rc=1)
        self.out.unlink()
        os.mkfifo(self.out)
        self.cmd("snapshot", self.out, "--out", self.dest, rc=1, timeout=3)
        self.assertFalse(self.dest.exists())

    def test_corruption_blocks_restore(self):
        rec = self.save()
        with self.out.open("r+b") as fp:
            fp.seek(-1, 2)
            fp.write(bytes([self.out.read_bytes()[-1] ^ 1]))
        self.cmd("verify", self.out, rc=1)
        self.cmd("restore", self.out, "--expect-sha256", rec["sha256"], "--out", self.dest, rc=1)
        self.assertFalse(self.dest.exists())
        data = json.loads(self.cmd("check", self.out, "--json", rc=1))
        self.assertFalse(data["healthy"])
        self.assertIn("snapshot_invalid", data["reasons"])

    def test_bounded_stream_rejects_truncation_trailing_data_wrong_pair_and_duplicates(self):
        stream = self.cmd("snapshot", self.source, "--out", "-")
        header, body = stream.split(b"\n", 1)
        self.assertTrue(body.startswith(b"SQLite format 3\0"))
        for invalid in (
            stream[:-1],
            stream + b"x",
            b"{",
            b" " * 20000 + b"\n" + body,
            b'{"schema":1,' + header[1:] + b"\n" + body,
        ):
            self.cmd("receive", "--out", self.out, data=invalid, rc=1)
            self.assertFalse(self.out.exists())
            self.assertFalse(self.receipt.exists())
        self.cmd("receive", "--out", self.out, pair="other", data=stream, rc=1)
        self.cmd("receive", "--out", self.out, "--max-bytes", "128", data=stream, rc=1)
        self.cmd("receive", "--out", self.out, data=stream)
        self.assertEqual(body, self.out.read_bytes())
        self.cmd("receive", "--out", self.out, data=stream, rc=1)
        self.cmd("verify", self.out, pair="other", rc=1)

    def test_invalid_database_with_matching_digest_cannot_be_received(self):
        header, body = self.cmd("snapshot", self.source, "--out", "-").split(b"\n", 1)
        rec = json.loads(header)
        corrupt = b"!" * len(body)
        rec["sha256"] = hashlib.sha256(corrupt).hexdigest()
        self.cmd("receive", "--out", self.out, data=json.dumps(rec).encode() + b"\n" + corrupt, rc=1)
        self.assertFalse(self.out.exists())

    def test_check_freshness_and_future_clock(self):
        rec = self.save()
        data = json.loads(self.cmd("check", self.out, "--json"))
        self.assertTrue(data["healthy"])
        self.assertEqual(data["nodes"], {"receipt": True, "snapshot": True})
        self.assertEqual(data["metrics"]["snapshot_bytes"], self.out.stat().st_size)
        prom = self.cmd("check", self.out, "--prometheus")
        self.assertIn(b"sqliteduet_healthy 1", prom)
        for offset, reason in ((-3600, "snapshot_stale"), (3600, "clock_skew")):
            rec["started_at"] = int(time.time()) + offset
            self.receipt.write_text(json.dumps(rec))
            data = json.loads(self.cmd("check", self.out, "--json", "--max-age-seconds", "120", rc=1))
            self.assertIn(reason, data["reasons"])

    def test_a_missing_snapshot_returns_stable_health_contract(self):
        data = json.loads(self.cmd("check", self.out, "--json", rc=1))
        self.assertEqual(data["schema"], 1)
        self.assertEqual(data["tool"], "sqliteduet")
        self.assertFalse(data["healthy"])
        self.assertFalse(data["nodes"]["receipt"])
        self.assertNotIn(str(self.root), json.dumps(data))

    def test_signed_receipts_have_no_unsigned_fallback(self):
        key = self.root / "sign"
        key.write_bytes(os.urandom(32))
        key.chmod(0o600)
        signed = self.save("--key-file", key)
        self.assertEqual(len(signed["hmac_sha256"]), 64)
        self.cmd("verify", self.out, rc=1)
        self.cmd("verify", self.out, "--key-file", key)
        self.cmd("check", self.out, "--json", "--key-file", key)
        signed["started_at"] -= 1
        self.receipt.write_text(json.dumps(signed))
        self.cmd("verify", self.out, "--key-file", key, rc=1)
        del signed["hmac_sha256"]
        self.receipt.write_text(json.dumps(signed))
        self.cmd("verify", self.out, "--key-file", key, rc=1)

    def test_reject_weak_or_public_key(self):
        key = self.root / "key"
        for size, mode in [(16, 0o600), (32, 0o644)]:
            key.write_bytes(os.urandom(size))
            key.chmod(mode)
            self.cmd("snapshot", self.source, "--out", self.out, "--key-file", key, rc=1)
            self.assertFalse(self.out.exists())

    def test_foreign_key_violation_stops_publication(self):
        self.db.execute("CREATE TABLE child(pid INTEGER REFERENCES ledger(id))")
        self.db.execute("INSERT INTO child VALUES(99)")
        self.db.commit()
        self.cmd("snapshot", self.source, "--out", self.out, rc=1)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.receipt.exists())

    def test_missing_source_never_creates_database(self):
        missing = self.root / "missing.db"
        self.cmd("snapshot", missing, "--out", self.out, rc=1)
        self.assertFalse(missing.exists())
        self.assertFalse(self.out.exists())

    def test_reading_oversized_input_is_refused(self):
        self.cmd("snapshot", self.source, "--out", self.out, "--max-bytes", "1024", rc=1)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.receipt.exists())

    def test_invalid_labels_fail_before_db_access(self):
        self.cmd("snapshot", self.source, "--out", self.out, pair="../bad\nlabel", rc=2)
        self.assertFalse(self.out.exists())

    def test_deadline_also_covers_a_stalled_transport(self):
        with subprocess.Popen(
            [str(CLI), "receive", "--out", str(self.out), "--pair", PAIR, "--timeout", "1"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as p:
            self.assertEqual(p.wait(timeout=4), 1)
            self.assertIn(b"deadline", p.stderr.read())
        self.assertFalse(self.out.exists())
        self.assertFalse(self.receipt.exists())

    def test_sidecar_on_archive_prevents_stale_restore(self):
        rec = self.save()
        Path(str(self.out) + "-wal").write_bytes(b"unexpected")
        self.cmd("restore", self.out, "--out", self.dest, "--expect-sha256", rec["sha256"], rc=1)
        self.assertFalse(self.dest.exists())

    def test_signed_stream_requires_correct_key(self):
        key = self.root / "key"
        key.write_bytes(os.urandom(32))
        key.chmod(0o600)
        stream = self.cmd("snapshot", self.source, "--out", "-", "--key-file", key)
        self.cmd("receive", "--out", self.out, data=stream, rc=1)
        key.write_bytes(os.urandom(32))
        self.cmd("receive", "--out", self.out, "--key-file", key, data=stream, rc=1)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.receipt.exists())

    def signing(self):
        key = self.root / "secret"
        key.write_bytes(os.urandom(32))
        key.chmod(0o600)
        return ["--key-file", key]

    def test_output_must_never_be_another_databases_sidecar_or_receipt(self):
        saved = self.save()
        stream = self.cmd("snapshot", self.source, "--out", "-")
        for suffix in ("-wal", "-shm", "-journal", "-WAL", ".duet.json"):
            out = self.root / ("other.sqlite" + suffix)
            with self.subTest(suffix=suffix):
                for operation, payload in (
                    (["snapshot", self.source], b""),
                    (["receive"], stream),
                    (["restore", self.out, "--expect-sha256", saved["sha256"]], b""),
                ):
                    self.cmd(*operation, "--out", out, data=payload, rc=1)
                    self.assertFalse(out.exists())
                    self.assertFalse(Path(str(out) + ".duet.json").exists())
        self.cmd(
            "restore", self.out, "--expect-sha256", saved["sha256"], "--out", str(self.out) + "-wal", rc=1
        )
        self.cmd("verify", self.out)

    def test_challenge_is_bound_to_the_receipt_and_cannot_be_omitted(self):
        key = self.signing()
        first = [*key, "--challenge", "8a" * 32]
        second = [*key, "--challenge", "8b" * 32]
        packet = self.cmd("snapshot", self.source, "--out", "-", *first)
        old = self.cmd("snapshot", self.source, "--out", "-", *key)
        header, image = packet.split(b"\n", 1)
        record = json.loads(header)
        self.assertEqual(record["schema"], 2)
        self.assertEqual(record["challenge"], first[-1])
        record["challenge"] = second[-1]
        edited = json.dumps(record).encode() + b"\n" + image
        for sent, opts in ((packet, second), (old, first), (packet, key), (edited, second)):
            self.cmd("receive", "--out", self.out, *opts, data=sent, rc=1)
            self.assertFalse(self.out.exists())
            self.assertFalse(self.receipt.exists())
        self.cmd("receive", "--out", self.out, *first, data=packet)
        self.cmd("verify", self.out, *first)
        self.cmd("verify", self.out, *key, rc=1)
        for opts in (second, key):
            status = json.loads(self.cmd("check", self.out, *opts, "--json", rc=1))
            self.assertEqual(status["reasons"], ["receipt_invalid"])
            self.assertNotIn(first[-1], json.dumps(status))
            self.cmd(
                "restore", self.out, "--out", self.dest, "--expect-sha256", record["sha256"], *opts, rc=1
            )
            self.assertFalse(self.dest.exists())
        self.cmd("restore", self.out, "--out", self.dest, "--expect-sha256", record["sha256"], *first)
        self.assertEqual(self.dest.read_bytes(), image)

    def test_challenge_requires_a_key_and_exact_syntax(self):
        key = self.signing()
        for value in ("", "0" * 63, "1" * 65, "A" * 64, "x" * 64):
            self.cmd("snapshot", self.source, "--out", self.out, *key, "--challenge", value, rc=2)
        self.cmd("snapshot", self.source, "--out", self.out, "--challenge", "a" * 64, rc=2)
        self.assertFalse(self.out.exists())

    def test_identity_and_freshness_limits_can_stop_before_publication(self):
        matches = ["--expect-application-id", "456", "--expect-user-version", "7"]
        for flag in ("--expect-application-id", "--expect-user-version"):
            self.cmd("snapshot", self.source, "--out", self.out, flag, "0", rc=1)
            self.cmd("snapshot", self.source, "--out", self.out, flag, str(2**31), rc=2)
            self.cmd("snapshot", self.source, "--out", self.out, flag, str(-(2**31) - 1), rc=2)
            self.assertFalse(self.out.exists())
        stream = self.cmd("snapshot", self.source, "--out", "-", *matches)
        header, image = stream.split(b"\n", 1)
        record = json.loads(header)
        self.assertEqual(record["schema"], 1)
        for start in (int(time.time()) - 3600, int(time.time()) + 3600):
            stale = json.dumps(dict(record, started_at=start)).encode() + b"\n" + image
            self.cmd("receive", "--out", self.out, "--max-age-seconds", "300", data=stale, rc=1)
            self.assertFalse(self.out.exists())
        for flag in ("--expect-application-id", "--expect-user-version"):
            self.cmd("receive", "--out", self.out, flag, "0", data=stream, rc=1)
            self.assertFalse(self.out.exists())
        self.cmd("receive", "--out", self.out, *matches, "--max-age-seconds", "300", data=stream)
        self.cmd("verify", self.out, *matches, "--max-age-seconds", "300")
        self.cmd("check", self.out, *matches, "--json")
        for flag in ("--expect-application-id", "--expect-user-version"):
            self.cmd("verify", self.out, flag, "0", rc=1)
            self.cmd("check", self.out, flag, "0", "--json", rc=1)
            self.cmd(
                "restore",
                self.out,
                flag,
                "0",
                "--out",
                self.dest,
                "--expect-sha256",
                record["sha256"],
                rc=1,
            )
            self.assertFalse(self.dest.exists())
        self.receipt.write_text(json.dumps(dict(record, started_at=int(time.time()) - 3600)))
        self.cmd("verify", self.out, "--max-age-seconds", "120", rc=1)
        self.cmd(
            "restore",
            self.out,
            *matches,
            "--max-age-seconds",
            "120",
            "--out",
            self.dest,
            "--expect-sha256",
            record["sha256"],
            rc=1,
        )
        self.assertFalse(self.dest.exists())
        self.cmd("restore", self.out, *matches, "--out", self.dest, "--expect-sha256", record["sha256"])
        self.assertEqual(image, self.dest.read_bytes())
