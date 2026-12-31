# SPDX-License-Identifier: Apache-2.0
"""Run with the two external images documented in FILE-SUM.md, addition first."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile


def check(root, image, pair, claim, code, contains):
    source = root / "input"
    output = root / "output"
    source.write_bytes(pair)
    output.write_bytes(claim)
    actual = subprocess.run(
        [sys.executable, "-B", Path(__file__).with_name("file_report.py"), image, source, output],
        capture_output=True, text=True, timeout=220,
    )
    log = actual.stdout + actual.stderr
    print(log, end="", flush=True)
    if actual.returncode != code or contains not in log or ("MODEL ONLY" in log) != (code == 0):
        raise SystemExit(f"unexpected result for {image.name}, {pair.hex()}, {claim.hex()}")


def main(add, xor):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        good, other = root / "sum", root / "xor"
        for src, dest, digest in [
            (add, good, "a2418800b6c75c3bc1728bbab0edb35382a0efb817b25e79ba39bd6d7e861081"),
            (xor, other, "dc55255e0117fa4f7a8dbc01081f0e37fa5d39bbdda3dacb757319a6ce2d132c"),
        ]:
            with open(src, "rb") as stream:
                data = stream.read(215313)
            if hashlib.sha256(data).hexdigest() != digest:
                raise SystemExit(f"wrong {dest.name} image")
            dest.write_bytes(data)
        high = bytes([255, 255])
        check(root, good, high[:1], b"510\n", 2, "two-byte input")
        check(root, good, high + b"x", b"510\n", 2, "exceeds 2 bytes")
        check(root, good, high, b"510\n", 0, "normal")
        check(root, good, high, b"510", 1, "differs")
        check(root, other, high, b"510\n", 1, "sum check failed")
        # Both operations give 3 here. A single success cannot identify the program.
        check(root, other, bytes([1, 2]), b"3\n", 0, "normal")
        print("PASS two matches, two refusals and two input errors")


if __name__ == "__main__":
    main(*sys.argv[1:])
