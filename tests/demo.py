"""Compare two restores of synthetic orders using the checkout's real CLI."""

import argparse
import hashlib
import json
import secrets
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "bin/sqliteduet"


def exercise(work, sqlite3):
    key = work / "key"
    key.write_bytes(secrets.token_bytes(32))
    key.chmod(0o600)
    source = work / "orders.db"
    first = secrets.token_hex(32)

    def run(request, *args, expected=0):
        cmd = [
            sys.executable,
            "-B",
            TOOL,
            *args,
            "--pair",
            "shop",
            "--key-file",
            key,
            "--challenge",
            request,
        ]
        p = subprocess.run(cmd, capture_output=True, timeout=15)
        if p.returncode != expected:
            raise RuntimeError(f"{args[0]} returned {p.returncode}, expected {expected}")
        if expected == 0:
            return json.loads(p.stdout)
        if b"receipt identity, size or format is invalid" not in p.stderr:
            raise RuntimeError("Expected the old receipt to fail the new request ID check")

    def snapshot(name, request):
        path = work / name
        receipt = run(request, "snapshot", source, "--out", path)
        pin = hashlib.sha256(path.read_bytes()).hexdigest()
        if receipt["sha256"] != pin:
            raise RuntimeError("Snapshot and sender receipt disagree")
        return path, pin

    def restore(image, request):
        path, pin = image
        output = work / ("restore-" + path.name)
        run(request, "restore", path, "--out", output, "--expect-sha256", pin)
        with closing(sqlite3.connect(output.as_uri() + "?mode=ro", uri=True)) as restored:
            return [item[0] for item in restored.execute("SELECT id FROM orders ORDER BY id")]

    with closing(sqlite3.connect(source)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE orders(id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO orders VALUES (42)")
        db.commit()
        old = snapshot("first.db", first)
        db.execute("INSERT INTO orders VALUES (43)")
        db.commit()
        accepted = [row[0] for row in db.execute("SELECT id FROM orders ORDER BY id")]
        check = run(first, "check", old[0], "--json")
        before = restore(old, first)
        second = secrets.token_hex(32)
        run(second, "verify", old[0], expected=1)
        after = restore(snapshot("next.db", second), second)

    missing = sorted(set(accepted) - set(before))
    if not check["healthy"] or before != [42] or missing != [43] or accepted != after:
        raise RuntimeError("Unexpected check or restore result")
    return accepted, before, missing[0], after


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--lang", choices=("en", "ko"), default="en")
    args = parser.parse_args()
    try:
        import sqlite3
    except ImportError:
        sqlite3 = None
    if sqlite3 is None or sqlite3.sqlite_version_info < (3, 31):
        message = (
            "이 실습에는 SQLite 3.31+가 포함된 Python이 필요합니다."
            if args.lang == "ko"
            else "This demo requires Python with SQLite 3.31+."
        )
        parser.exit(2, message + "\n" + "python3 -c 'import sqlite3; print(sqlite3.sqlite_version)'\n")
    with tempfile.TemporaryDirectory() as tmp:
        accepted, before, missing, after = exercise(Path(tmp).resolve(), sqlite3)
    if args.lang == "ko":
        print(f"SQLite에 커밋한 주문 {accepted}")
        print(f"첫 백업 검사 통과. 복원된 주문 {before}. 누락 {missing}.")
        print("새 요청에 첫 백업을 제시하자 거부했습니다.")
        print(f"두 번째 백업에서 복원한 주문 {after}")
    else:
        print(f"Orders committed in SQLite {accepted}")
        print(f"First backup passed. Restored {before}. Missing {missing}.")
        print("The new request rejected the first backup.")
        print(f"Restored from the second backup {after}")


if __name__ == "__main__":
    main()
