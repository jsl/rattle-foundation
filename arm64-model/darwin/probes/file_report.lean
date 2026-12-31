-- SPDX-License-Identifier: Apache-2.0
import Darwin.FileReport

/-! Read only the snapshots made by file_report.py. This script never runs
    a supplied image. A positive answer applies to one two-byte input. -/

private def bytes (b : ByteArray) := b.data.toList.map UInt8.toBitVec

def main (args : List String) : IO UInt32 := do
  let [image, input, expected] := args | do
    IO.eprintln "Use python3 darwin/probes/file_report.py IMAGE INPUT EXPECTED"
    return 2
  let b ← IO.FS.readBinFile image
  let pair ← IO.FS.readBinFile input
  let claim ← IO.FS.readBinFile expected
  let some line := Darwin.FileReport.report b (bytes pair) | do
    IO.eprintln "arm64-macos | NOT ESTABLISHED | outside the model or the sum check failed"
    return 1
  unless line = bytes claim do
    IO.eprintln "arm64-macos | NOT ESTABLISHED | the claimed stdout differs from the modeled writes"
    return 1
  IO.println "arm64-macos | MODEL ONLY | for this input, the acknowledged bytes match the claimed decimal sum and LF"
  IO.println "All positive splits of this line reach an exit request. If exit completes normally, status is zero."
  IO.println "Assumes the A64 model, preferred mapping, initial state, bindings, scripted host calls and exit contract."
  IO.println "No claim about source, other inputs, native execution or delivery of the bytes."
  return 0
