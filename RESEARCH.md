# Which program did the compiler check?

Research snapshot for [RFC 0672](rfcs/0672-target-identity.md) and [#720](https://github.com/rattle-foundation/rattle/issues/720), 31 December 2026. This is a reading copy on a personal fork. No upstream review is requested. **Built without proof.**

## Where to start

- [Small first change](https://github.com/jsl/rattle-foundation/compare/ff9c38df6b0514c201d21f03f76e1115f7d62ad2...research/672-step1) adds the effective `cfg` from the compiler session to the crate line of `contract-list`. Its test compares that field with `--print cfg`. A listing describes its own invocation. It cannot establish what a later proof read.
- [Incremental history](https://github.com/jsl/rattle-foundation/commits/research/672-series/) starts at `495752712`. It follows the selected inputs into theorem and verdict records, experiments with attributing checked MIR to source, then checks which targets were used to build dependency interfaces. The final commit groups the experimental Web target, transitive checks and integration fixes. Intermediate commits have not been validated individually.
- This checkpoint contains the same compiler, tests and documentation as the series tip, plus this guide. The small change stands alone on `ff9c38df6b` and has not been rebuilt on current main. The branches overlap work since done upstream and should be read separately.

## A case worth keeping

Suppose a library chooses a constant by target. A middle crate copies that constant, and the program imports it from the middle crate. A Linux label on the middle crate alone cannot tell us whether it read the Windows library interface. See the [target tests](rattle/tests/prover/targets.sh#L126) and [interface reader](rattle/compiler/cli/src/header.rt).

In local Linux tests the prototype rejected mixed-target dependency chains while matching chains passed. A stale interface from the **same** target can still slip through untracked steps. The observed mismatch concerned attribution. We found no executable contradicting its verdict. A matching target or digest alone establishes neither proof coverage nor equivalence of programs.

## What the experiments cover

The Web experiment adapts front-end work from [the Foundation wasm64 branch](https://github.com/rattle-foundation/rattle/commit/8c215c24dc6dcbc1943dffa1de09d39678fb572c). The draft host model and target are experimental. A verdict here concerns checked MIR under those assumptions. It says nothing about emitted WebAssembly bytes, a browser or a runtime. The choice of which target to report when several appear and the file alongside each interface are experiments. The Mac branch uses a different rule.

The underlying source tree was exercised locally on x86-64 Linux with focused compiler proofs and regression cases. No complete suite run finished cleanly in one invocation. Some Web results varied across runs and the cause remains open. The exported compiler and test files match that tree byte for byte. The export clarifies a test description in FORK-CHANGES.yaml. It was not rebuilt. Any upstream patch needs fresh checks on its actual base, including the requested full proof run.

Prepared by Justin Leitgeb with Claude Code and Codex.
