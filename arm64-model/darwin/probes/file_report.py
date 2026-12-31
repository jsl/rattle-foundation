# SPDX-License-Identifier: Apache-2.0
"""Compare a claimed stdout file with modeled Darwin writes on one input."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile


def snapshot(path, limit):
    with open(path, "rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"input exceeds {limit} bytes")
    return data


def main(args):
    if len(args) != 3:
        print("usage: python3 darwin/probes/file_report.py IMAGE INPUT EXPECTED", file=sys.stderr)
        return 2
    try:
        image = snapshot(args[0], 1024 * 1024)
        pair = snapshot(args[1], 2)
        claim = snapshot(args[2], 4)
        if len(pair) != 2:
            raise ValueError("expected a two-byte input")
        with tempfile.TemporaryDirectory() as tmp:
            files = [Path(tmp) / name for name in ("image", "pair.bin", "expected")]
            for path, data in zip(files, (image, pair, claim)):
                path.write_bytes(data)
            print(f"arm64-macos image SHA-256 {hashlib.sha256(image).hexdigest()} "
                  f"input {pair.hex()} expected stdout {claim.hex()}", flush=True)
            result = subprocess.run(
                ["lake", "env", "lean", "-DwarningAsError=true", "--run",
                 "darwin/probes/file_report.lean", *files],
                cwd=Path(__file__).resolve().parents[2],
            )
            return result.returncode if result.returncode >= 0 else 2
    except (OSError, ValueError) as exc:
        print(f"arm64-macos | NOT ESTABLISHED | {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
