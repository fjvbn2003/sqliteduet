"""Run a two-process drill while the writer advances a WAL database."""

import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
import threading
from contextlib import closing
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin" / "sqliteduet"


def run():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source, archive, target = (root / f for f in ("live.db", "B.db", "restored.db"))
        key = root / "auth"
        key.write_bytes(os.urandom(32))
        key.chmod(0o600)
        settings = [
            "--pair",
            "shop",
            "--key-file",
            str(key),
            "--timeout",
            "20",
            "--challenge",
            os.urandom(32).hex(),
            "--expect-application-id",
            "0",
            "--expect-user-version",
            "0",
        ]
        with closing(sqlite3.connect(source)) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE orders (id INTEGER PRIMARY KEY, memo BLOB NOT NULL);
                CREATE TABLE inventory (id INTEGER PRIMARY KEY, value INTEGER);
                INSERT INTO inventory VALUES(1,0);
                CREATE TRIGGER count_order AFTER INSERT ON orders BEGIN
                    UPDATE inventory SET value=value+1 WHERE id=1;
                END;
                """)
            db.executemany("INSERT INTO orders VALUES (?,zeroblob(8192))", [(i,) for i in range(1, 513)])
            db.commit()

        stop = threading.Event()
        ready = threading.Event()
        errors = []

        def writer():
            try:
                with closing(sqlite3.connect(source)) as db:
                    while not stop.is_set():
                        db.execute("INSERT INTO orders(memo) VALUES (zeroblob(128))")
                        db.commit()
                        ready.set()
                        stop.wait(0.02)
            except Exception as exc:
                errors.append(exc)

        background = threading.Thread(target=writer, daemon=True)
        background.start()
        try:
            if not ready.wait(5):
                raise RuntimeError("writer did not start")
            with subprocess.Popen(
                [str(BIN), "snapshot", str(source), "--out", "-", *settings],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as sender:
                result = subprocess.run(
                    [str(BIN), "receive", "--out", str(archive), *settings],
                    stdin=sender.stdout,
                    capture_output=True,
                    timeout=25,
                )
                sender.stdout.close()
                if sender.wait(timeout=25) != 0 or result.returncode != 0:
                    raise RuntimeError((sender.stderr.read(), result.stderr))
            record = json.loads(result.stdout)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            if record["sha256"] != digest:
                raise RuntimeError("the standby copy differs")
            for cmd in [
                ["verify", str(archive)],
                ["check", str(archive), "--max-age-seconds", "120", "--json"],
                ["restore", str(archive), "--out", str(target), "--expect-sha256", digest],
            ]:
                subprocess.run(
                    [str(BIN), *cmd, *settings], check=True, stdout=subprocess.PIPE, timeout=25
                )
            with (
                closing(sqlite3.connect(target)) as restored,
                closing(sqlite3.connect(source)) as upstream,
            ):
                n, maximum = restored.execute("SELECT count(*), max(id) FROM orders").fetchone()
                balance = restored.execute("SELECT value FROM inventory").fetchone()[0]
                if not (n == maximum == balance and n > 512):
                    raise RuntimeError("partial transaction in restored snapshot")
                live = upstream.execute("SELECT count(*) FROM orders").fetchone()[0]
                if live <= n:
                    raise RuntimeError("live writer did not advance")
                restored.execute("INSERT INTO orders(memo) VALUES ('offline check')")
                restored.commit()
                if restored.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise RuntimeError("integrity check failed")
                if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
                    raise RuntimeError("restore changed the standby snapshot")
                print(
                    f"Committed prefix restored with {n} rows while A advanced to {live}. "
                    f"Counts, trigger state, integrity and SHA-256 passed on SQLite {sqlite3.sqlite_version}."
                )
        finally:
            stop.set()
            background.join(timeout=5)
        if errors or background.is_alive():
            raise RuntimeError("background writer stopped unexpectedly")


if __name__ == "__main__":
    run()
