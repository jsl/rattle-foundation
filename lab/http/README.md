# HTTP correctness and performance lab

This side branch compares the public Rust HTTP APIs at two local Git revisions. A run checks both revisions against the same expected outcomes before timing them. It never starts a server. It does not run AnTT or establish proof coverage.

Use a full checkout with the revisions available locally, Python 3.12 or newer, Rust 2021 support and Git. Only run revisions you trust. The runner compiles and executes code from each revision. Keep the harness checked out and pass the revisions as arguments.

```sh
# From the repository root on the http-lab branch
python3 lab/http/run.py
git fetch https://github.com/rattle-foundation/rattle.git refs/pull/164/head
candidate=$(git rev-parse FETCH_HEAD)
base=$(git merge-base HEAD "$candidate")
python3 lab/http/run.py "$candidate" --base "$base" --full > "$HOME/http-lab-run.json"
```

Replace the output path with a writable path outside the checkout. Set TMPDIR to a disk-backed directory. No downloads are made by the runner. For later changes, choose an explicit base that isolates the change being measured. The runner reads committed `stack/http/src` files, ignoring uncommitted edits there. It expects the standalone, dependency-free layout at the time of these experiments.

## Checks

Seven synthetic HTTP/1.1 requests reconstruct the method, headers and payload shape seen behind a local nginx 1.24 reverse proxy with request buffering disabled. All hosts and bodies are examples. GET, HEAD, empty POST, fixed and chunked POST and PUT exercise three body representations.

- Check ten direct framing decisions, including agreeing lengths with different spellings, conflicting lengths, and precedence between malformed and unsupported inputs.
- Check each partial request head, the exact head length, method, path, query, Host and framing. Check the 16 KiB boundary separately.
- Split each chunked seed at every byte, including both ends. Check the decoded bytes and that a following request stays untouched.
- Vary field order, case, optional whitespace, coding capitalization and Accept with a deterministic generator. Sample a partial head and, for chunked bodies, a split on every variation. Each seed gets 1,000 variations by default or 300,000 with `--full` (2.1 million total). This is a bounded set of legal examples. No claim of exhaustive protocol coverage or testing nginx itself.

## Timings

With `--base`, the runner measures 12 pairs by default. Change this with `--pairs` and a positive even count. The order reverses within each two pairs. The harness uses optimized rustc builds, one codegen unit and the same inputs on both sides. Each process warms up before timing and checks successful completion. Startup and compilation are excluded.

JSON includes commit IDs, compiler, CPU affinity where available, executable hashes and the raw samples. Each summary gives median nanoseconds per call and the median of paired candidate/base ratios. Below 1 favors the candidate. `parse_*` times complete head parsing including framing, `frame_*` times the separate framing call on an existing request. The remaining cases time decoder creation and a whole feed for 64 KiB, one byte, trailers or 64 small chunks.

Use an idle machine and fixed CPU affinity. Repeat across compiler settings and machines before attributing small differences to a change. Code layout, CPU frequency and allocator behavior matter. These numbers do not measure network throughput, proof checking or a Rattle-compiled server.
