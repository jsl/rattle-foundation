# Check one file sum on arm64-macos

Does a particular linked image acknowledge exactly the expected bytes
when the modeled read supplies this pair? Run from `arm64-model` with
Lean 4.33.1, Python 3 and [the two example images](../FILE-SUM.md).

```bash
lake build
printf '\377\377' > pair.bin
printf '510\n' > expected
python3 darwin/probes/file_report.py good.bin pair.bin expected
python3 darwin/probes/test_file_report.py good.bin mutant.bin
```

The first command after setup checks one case. The second checks both
fixture digests and runs the controls. Neither executes a supplied image.
Use regular files. The driver reads at most one byte past the limits of
1 MiB for the image, two bytes for the input and four for the expectation.
It reports the image SHA-256 and both short files in hex. It passes the
same snapshots to Lean. Require a zero exit code and the model-only result.
A missing, unsupported or mismatching input cannot establish the claim.

## What a match covers

In [FileReport.lean](../Darwin/FileReport.lean), `bytes` recovers both
input bytes in order. `report_iff` identifies exactly the accepted pairs
and their decimal output including LF. The command walk and entry checks
run on the supplied bytes. The reported line comes from the acknowledged
write observer. By `all_splits`, every positive split covering that line
agrees and reaches an exit request with argument zero. `full_write` supplies
one such split. If the exit service completes normally the status is zero.
`reject_wrong` rules out a different line for that pair.

The [file-sum assumptions](../FILE-SUM.md#limits) apply, including the
initial state, raw import targets, instruction model and scripted host calls.
The adapter, hashing, file reads and Lean runtime are outside the theorem.
There is no proof of source correspondence, acceptance on other inputs,
native execution, termination or delivery of the output by the OS.

For ff ff the XOR program fails the sum check. For 01 02 it also produces
3 and LF. Agreement there is evidence about one input only. The command
does not change the compiler's verdict.
