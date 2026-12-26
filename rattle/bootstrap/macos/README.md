# Running Rattle on Apple Silicon

These commands run from the Foundation repository root in a native arm64 shell.
Use Python 3.11 or newer, Xcode command line tools, Rust with the toolchain
pinned in `antt`, and a trusted native xymoxy v0.1.3 compiler with its matching
`libantt_facade.dylib` beside it. Commands below write to this checkout's
ignored build directories. They do not install a system compiler.

## Build a compiler and run the repository's hello world

Set `SEED` to the absolute path of the existing native Rattle executable.
The seed is a trust assumption. The architecture and ad hoc signature checks
below cannot establish who built a binary.

```sh
mac=rattle/bootstrap/macos
(cd antt && cargo build --release --locked -p antt -p antt-core)
python3 -B "$mac/generate_mounts.py"
python3 -B "$mac/generate_sources.py"
python3 -IB "$mac/bootstrap_from_seed.py" --seed "$SEED" -j 4
build/stage1/hello
```

The old parser predates three language items and the Windows target name.
For the first compiler build only, the helper removes those annotations in
temporary copies. It dereferences source symlinks while copying them and
discards the copies before the smoke test. It keeps the seed installation
and the tracked sources unchanged. To repeat just the test, pass
`--smoke-only` in place of `--seed "$SEED"`.

Stage 1 compiles the seven original library crates and
[hello world](../../examples/hello-world-timing/rattle/src/main.rt) to MIR,
then emits and signs an ARM64 Mach-O. The test checks the file type, signature,
exit status, standard output and standard error. The use of `--unproved` for
the native link is explicit.

## Rebuild the full compiler and test it

```sh
python3 -B "$mac/build_rattle.py" self-host build/stage1/bootstrap -j 4
cmp build/stage2/rattle build/stage3/rattle
cmp build/stage3/rattle build/stage4/rattle
python3 -B "$mac/check_native.py" build/rattle
python3 -B "$mac/test_build_rattle.py"
```

Stage 1 builds the full compiler in stage 2. Stages 2 and 3 each build their
successor from the same sources. The latter two builds share the Rust AnTT
facade built for stage 2. The builder compares the compiler executables and
copies the result to `build/rattle` on a match. The comparison checks
reproducibility for that configuration. It cannot establish compiler correctness.
Use a fresh worktree for independent builds since the builder shares a Cargo
workspace and the generated logic tables within one checkout.

`check_native.py` checks that `--print compiler-path` resolves a symlink to
the compiler. To run the separate [refusal tests](../../tests/unproved/refusals.sh),
put GNU `realpath` on `PATH`. They use `realpath -s`, which macOS lacks.

The raw compiler retains the original target default. Pass `--target arm64-macos`
explicitly or use this wrapper, which selects it by default.

```sh
python3 -B "$mac/rattle-macos" build rattle/examples/hello-world-timing/rattle/src/main.rt -o build/hello
build/hello
```

Use the whole-program `build` command above for ARM64. The low-level
`object`, `imports` and `link` commands implement the x86-64 pipeline. In this
revision they can accept an ARM64 target and emit the wrong format. A separate
driver change rejects those requests and checks the target of `arm64-link`.

## Numbers that Linux and Darwin give differently

A program for this port is written for Linux: it calls `std::os::linux`, with Linux's numbers, structures and error
numbers. `rattle/compiler/backend/arm64/src/runtime.rt` turns each call into Darwin's, and `darwin.rt` lists which
call becomes which import of `libSystem`. Each row says the Linux value, the Darwin value and where the change is
made. "Not reachable" means that the call has no entry in `lookup_syscall`, so it answers ENOSYS and no number
passes. The rows were compared with `sys/` headers of both systems and with the code; they have not been run on a Mac
except where a test is named. On a Mac, `python3 rattle/bootstrap/macos/check_native.py rattle/build/rattle` runs
`tests/syscall_verify` with the others, and says which check a wrong value breaks.

| Number | Linux | Darwin | Where it changes |
|---|---|---|---|
| `lseek` origin SET, CUR, END | 0, 1, 2 | 0, 1, 2 | none needed |
| `lseek` origin DATA, HOLE | 3, 4 | 4, 3 | `CallKind::Lseek`, from `darwin_value(Whence)`. Test `seek_data_and_seek_hole_change_places`, and `tests/syscall_verify` on a Mac |
| Signal number of `kill` | BUS 7, USR1 10, USR2 12, STKFLT 16, CHLD 17, CONT 18, STOP 19, TSTP 20, URG 23, IO 29, PWR 30, SYS 31 | BUS 10, USR1 30, USR2 31, (none), CHLD 20, CONT 19, STOP 17, TSTP 18, URG 16, IO 23, (none), SYS 12 | `CallKind::Kill`, from `darwin_value(Signal)`. STKFLT and PWR give EINVAL. 1 to 6, 8, 9, 11, 13 to 15, 21, 22, 24 to 28 are the same |
| Signal number in the word of `wait4` | as above | as above | `CallKind::Wait4`, from `darwin_value(WaitSignal)`, the row above read backwards. Darwin's EMT 7 and INFO 29 become 64, which has no name. The rest of the word is the same. Test `a_signal_that_wait4_gives_keeps_its_name_too`, and `tests/process` on a Mac |
| `wait4` options | NOHANG 1, UNTRACED 2, CONTINUED 8 | 1, 2, 0x10 | 1 and 2 pass, and the word may be null. Any other option, and a buffer for what the child used, give ENOSYS |
| `rt_sigaction` | the default action is 32 zero bytes | | Only what `Command` uses: the default action. With no new one and no old one it answers as Linux does. Anything else gives ENOSYS |
| `rt_sigprocmask` | BLOCK 0, UNBLOCK 1, SETMASK 2, a mask of 64 signals | BLOCK 1, UNBLOCK 2, SETMASK 3, a mask of 32 | `CallKind::Sigprocmask`, each bit moved by `translate_mask`, from `darwin_value(Signal)` on the way in and `darwin_value(WaitSignal)` for the old mask. A signal that the other system lacks is dropped: STKFLT, PWR and the real-time signals, EMT and INFO. The mask is the thread's, through `pthread_sigmask`. Test `a_signal_mask_is_translated_on_the_way_in_and_on_the_way_out`, and `tests/process/src/calls.rt` on a Mac |
| `close_range` | CLOEXEC 4 | (no such call) | `CallKind::CloseRange` sets FD_CLOEXEC on each open descriptor in the range, from the kernel's list (`proc_pidinfo`). Other flags give ENOSYS. Where a sandbox refuses the list (EPERM), `Command` marks 3 to 4095 |
| Clock of `clock_gettime` | REALTIME 0, MONOTONIC 1, PROCESS_CPUTIME_ID 2, THREAD_CPUTIME_ID 3, MONOTONIC_RAW 4, REALTIME_COARSE 5, MONOTONIC_COARSE 6, BOOTTIME 7 | 0, 6, 12, 16, 4, 0, 6, 6 | `CallKind::Clock`, from `darwin_value(Clock)`. A Linux clock of 8 or more gives EINVAL, since Darwin's 8 is another clock |
| Error numbers | Linux's | Darwin's 1 to 107 | `map_errno` and `LINUX_ERRORS`, in `runtime.rt`. All 107 were compared by name; 18 Darwin errors have no Linux name and become the nearest (EPROCLIM to EAGAIN, EFTYPE to EINVAL, ENOATTR to ENODATA, ENOPOLICY to ENOSYS, and so on). Only this direction exists: no call takes an error number as an argument. SO_ERROR is mapped the same way |
| `open` flags | CREAT 0x40, EXCL 0x80, NOCTTY 0x100, TRUNC 0x200, APPEND 0x400, NONBLOCK 0x800, DSYNC 0x1000, DIRECTORY 0x10000, NOFOLLOW 0x20000, CLOEXEC 0x80000, SYNC 0x101000 | CREAT 0x200, EXCL 0x800, NOCTTY 0x20000, TRUNC 0x400, APPEND 0x8, NONBLOCK 0x4, DSYNC 0x400000, DIRECTORY 0x100000, NOFOLLOW 0x100, CLOEXEC 0x1000000, SYNC 0x80 | `emit_openat_body`. Access mode 0, 1, 2 is the same. A flag that Darwin has no use for (PATH, TMPFILE, NOATIME, DIRECT, ASYNC) is dropped without a word, and TMPFILE's directory bit then opens a directory |
| `fcntl` | DUPFD 0, GETFD 1, SETFD 2, GETFL 3, DUPFD_CLOEXEC 1030 | 0, 1, 2, 3, 67 | One name for each (`fcntl_dupfd_cloexec`, ...). The flags that GETFL gives are turned back to Linux's. SETFL and the locks have no name: not reachable |
| `AT_FDCWD`, `AT_REMOVEDIR`, `AT_SYMLINK_NOFOLLOW`, `AT_SYMLINK_FOLLOW` | -100, 0x200, 0x100, 0x400 | -2, 0x80, 0x20, 0x40 | `fix_dirfd`, `Unlinkat`, `Newfstatat`, `Linkat`, `Utimensat`. `AT_EMPTY_PATH` (0x1000) has no Darwin flag: 0x1000 is unassigned in Darwin's public `AT_` block, between `AT_SYMLINK_NOFOLLOW_ANY` 0x800 and `AT_RESOLVE_BENEATH` 0x2000. For `Utimensat` the flag alone does not decide where the call goes: the pathname does. A pathname with something in it is resolved, flag or no flag. An empty one with the flag reaches the descriptor's own file through `futimens`, or, beside `AT_FDCWD`, the working directory -- which Darwin's `namei` cannot be asked for by an empty name, so it is spelled `.`, as this tree's Windows port spells it in `library/std/src/os/windows/files/control.rt`. An empty one without the flag answers ENOENT, made here and before the descriptor is read, since Linux raises it in `do_getname` before the descriptor is looked at at all, while Darwin's `nameiat` reads the descriptor first and would say ENOTDIR or EBADF. `Utimensat` also refuses a flag that is neither of the two Linux allows, and refuses it before the path is resolved, where Darwin drops it without a word. Test `tests/syscall_verify` on a Mac |
| `rename` flags | NOREPLACE 1, EXCHANGE 2 | EXCL 4, SWAP 2 | `Renameat2`. Other flags give EINVAL |
| `UTIME_NOW`, `UTIME_OMIT` | 0x3FFFFFFF, 0x3FFFFFFE | -1, -2 | `copy_file_time`, and `refuse_wide_nsec` before it: a `tv_nsec` of a thousand million or more answers EINVAL, bar those two values, which is `nsec_valid` of Linux's `fs/utimes.c`. Darwin takes such a `tv_nsec` and writes a time of its own. Two `UTIME_OMIT`s answer 0 before the flags, the descriptor or the path are read at all. The refusal of the nanoseconds comes first of all, where Linux validates them last, in `vfs_utimes`: a bad `tv_nsec` answers EINVAL here where Linux answers ENOENT for a pathname that is not there, and EBADF for a descriptor that is not open. Test `tests/syscall_verify` on a Mac |
| `struct timeval` | 16 bytes: `tv_sec` 8, `tv_usec` 8 | 16 bytes: `tv_sec` 8, `tv_usec` 4, then 4 that the call leaves alone | `CallKind::Gettimeofday` reads the four bytes back and writes eight, which widens the field and clears those four. On the way in nothing is needed: Darwin reads its field from the low four bytes of Linux's eight, which hold the value. Measured on an M1 Pro and an M4 Pro: into a buffer of `0xaa`, the call gives `76 e8 00 00` and then leaves `aa aa aa aa`. One difference is not translated: a `tv_usec` of 2^32 or more is refused by Linux with EINVAL and read by Darwin as its low 32 bits. Test `each_call_of_the_time_group_has_a_routine`, and `tests/time_verify` on a Mac |
| Clock of `clock_settime` | REALTIME 0 alone; no other clock carries a `clock_set` | 0 | `CallKind::ClockSet` refuses every number but 0 outright, and Darwin numbers REALTIME 0 as Linux does, so clock 0 needs no translation. The table of `clock_gettime` must not stand in for that refusal: it sends Linux's REALTIME_COARSE (5) to Darwin's REALTIME, which is settable, where Linux has no way to set clock 5. Writing the table's no-such-number instead would be wrong in a quieter way, leaning on Darwin to reject clock 64 and answering EFAULT first when the timespec is null. The clock is judged before the pointer, as Linux judges it, or `clock_settime(5, NULL)` answers EFAULT where Linux answers EINVAL. A null timespec with clock 0 answers EFAULT rather than reaching libc, which reads it before it looks at the privilege and faults. Two ranges are refused as Linux refuses them, before the privilege: a `tv_nsec` of a billion or more, which libc divides by a thousand without looking so the kernel would carry a million microseconds into the seconds, and a `tv_sec` of 8277292036 or more, for which xnu has no upper bound. Test `each_call_of_the_time_group_has_a_routine`, and `tests/time_verify` on a Mac, which tries clocks 1, 5, 6, 7, 8 and 11, a null timespec with clock 0 and with clock 5, and both ends of each range |
| `futimesat` | a `timeval[2]` and a directory descriptor | (no such call: libSystem exports no symbol and the SDK declares none) | `CallKind::Futimesat` goes through `utimensat`, the microseconds becoming nanoseconds in `copy_timeval_pair` and the descriptor renumbered by `fix_dirfd`. `utimes` takes the same route rather than Darwin's own, whose narrower timeval would be a second conversion. `refuse_wide_fraction` turns away a count of a million or more, at either timeval, which Linux refuses with EINVAL and Darwin's `utimensat` instead carries into the seconds. Both entries are checked, and `tests/time_verify` tries both, since one bound can be taken out while the other still answers for it |
| `time` | the seconds, given and also written through the pointer | the same | `CallKind::DirectLong(IMP_TIME)`, no conversion. aarch64 Linux has no such call at all: glibc builds it there from `clock_gettime(CLOCK_REALTIME_COARSE)` |
| `times` | ticks since a point the kernel picks; since Linux 2.6 it is set so the count passes through -1 about 41 s after boot | ticks since the epoch (libc's own `gettimeofday` times CLK_TCK) | `CallKind::DirectLong(IMP_TIMES)`. POSIX calls the reference arbitrary and both are, so nothing is translated. CLK_TCK is 100 on both, measured by `sysconf(_SC_CLK_TCK)` and by a half-second delta on two Macs. Darwin's number is around 1.8e11, so a program that keeps it in 32 bits overflows where Linux's would not |
| `utime`, `settimeofday` | `struct utimbuf` is two `time_t`; `settimeofday` takes a `timeval` | the same `utimbuf`; `settimeofday` reads 12 of the 16 bytes | `utime` is `CallKind::DirectInt`, no conversion. `settimeofday` has its own routine for three ranges Linux holds and Darwin does not: a `tv_usec` of a million or more, a `tv_sec` of 8277292036 or more, and a `tz_minuteswest` outside -900 to 900. Linux checks the two number ranges before it looks at the privilege, and the zone after, in `do_sys_settimeofday64`; all three are refused here before the call, so an unprivileged caller gets EINVAL for a wide zone where Linux gives EPERM. Knowing the privilege is what it would take to match that, and the call is refused either way. Darwin refuses none of them; the kernel normalises what it is given, so a privileged program would set a time or a zone Linux refuses outright. The two number compares are unsigned, so a negative count, which Linux also refuses, is caught as a very large one, and a `tv_usec` of 2^32 or more, whose low 32 bits Darwin would read, is caught with it. The zone is widened with sign first, since both ends of its range matter. Linux also refuses a time earlier than the uptime, which is not translated |
| Socket family, level, options | AF_INET6 10, SOL_SOCKET 1, SO_* of Linux | 30, 0xFFFF, SO_* of Darwin | `Socket`, `map_sockaddr`, one name for each option (`setsockopt_reuseaddr`, ...) with Darwin's number written in `darwin.rt` |
| `MSG_` flags | DONTWAIT 0x40, EOR 0x80, WAITALL 0x100, TRUNC 0x20, CTRUNC 8, NOSIGNAL 0x4000 | 0x80, 8, 0x40, 0x10, 0x20, 0x80000 | `map_message_flags`, and the other way in `Recvmsg`. `tests/closed_sockets` on a Mac for NOSIGNAL, which macOS 15.0 has |
| `ioctl` requests | FIONBIO 0x5421, FIONREAD 0x541B, TIOCGWINSZ 0x5413, TIOCOUTQ 0x5411, TCGETS 0x5401 | 0x8004667E, 0x4004667F, 0x40087468, 0x40047473, TIOCGETA 0x40487413 | One name for each. TCGETS only says whether it is a terminal: the buffer of the program is not filled |
| `poll` events | IN 1, PRI 2, OUT 4, ERR 8, HUP 0x10, NVAL 0x20 | the same | none needed. WRNORM, RDBAND, WRBAND and RDHUP differ, and `std` uses none of them |
| Most bytes in one call | 0x7FFFF000, and a call that asks for more moves up to that many | 0x7FFFFFFF, and a call that asks for more gives EINVAL, also if a list of buffers has more in all | `cap_count` and `cap_buffers` cut at Linux's number. `tests/large_counts` on a Mac |
| `mmap`, `munmap` | | PROT 3, MAP_PRIVATE and MAP_ANON 0x1002 (Linux has 0x22) | Only the runtime's own page calls. A program has no `mmap`: not reachable |
| `uname`, `getrlimit`, `prlimit64`, `getrusage`, `statfs`, `getgroups`, `getresuid` | | | Not reachable. Darwin's `utsname` has 5 fields of 256 bytes, 1,280 in all, and Linux's 390 |
| Structures | `stat` 144 bytes, `dirent64`, `sockaddr_in6` 28 bytes | `stat` 144 bytes of another order, `dirent` with a 64-bit inode, `sockaddr_in6` with a length byte | `emit_translate_stat_buf`, `Getdents64`, `map_sockaddr`. `timespec` (16 bytes) and `pollfd` (8) are the same |

A call that returns an `int` returns it in the low half of `x0` when it is C code in `libSystem`, and a stub that is
assembly sets all of `x0` to -1. `check_int_error` reads only the low half, and `check_posix_error` the whole
register: use the first for a function of C (`clock_gettime`, `nanosleep`, `fork`, `fcntl`, `ioctl`).

## Prove whole packages

`prove_packages.py` runs the steps of [`proofs.bzl`](../../bazel/proofs.bzl) for library packages, with the compiler in
`build/rattle`. The first run also checks the logic.

```sh
python3 -B "$mac/prove_packages.py" library/core library/std examples/rounding
```

It ends with a line for each package, the modules that its `BUILD.bazel` lists as `unproved`, and the crates below it
whose contracts it relied on without proving them. It takes packages with one `rattle_library`, doesn't prove their
tests, and gives no verdict.

`-j` sets the threads, 4 by default. More threads take more memory. With 4 on an M5, the `theorem` steps of `core` and
`std` peaked at 5 to 9 GB and took about 3 minutes each. In a Linux VM with 8 GB, 4 threads ran out of memory, and 2
passed with some swap.

To compare two machines, run it on both from the same commit with `--records`, and `diff` the two files. They have a
hash for each module that AnTT wrote, without its build id and the seal and digests that follow from it.

```sh
python3 -B "$mac/prove_packages.py" library/arena --records records.txt
```

## How a program ends

Every program that the compiler builds here is linked with `libSystem`, so it ends as a [hosted one](../../compiler/backend/abi/ffi/README.md#building)
does on Linux. A return from `main` and `std::process::exit`, on any thread, call C's `exit`: it flushes C's streams
and runs the handlers of `atexit` and the destructors of the libraries, while other threads go on. A panic (`udf`,
status 132) and a program that is out of room (`brk`, 133) end at once, and none of that runs. `tests/exit` checks
each, but not the destructors.

A child of `fork` ends in the same way, with copies of the parent's streams and handlers. So the child of a `Command`
whose program can't start calls `exit_group_at_once`, which is `_exit` here. `tests/process` checks both.

## Proof boundary

The native build and smoke test use `--unproved`. An AnTT verdict for
ARM64 covers the program's MIR. The ARM64 emitter, Darwin runtime, Mach-O
writer and machine execution are outside that verdict.

## Source and credit

* [xy](https://github.com/xymoxy/rattle) developed the Apple Silicon port.
  Its history includes bthnmrgz's code generation optimizations and Daniel
  Morris's work on incremental builds, target support and Darwin system calls.
  The imported backend and bootstrap share files with revision
  `c31dc415a7a11cd810da9801f97f4546e52d647e` of that fork.
* noler-projects adapted the port in the two source snapshots recorded in
  the import commits, `f5b1ec59ccf4bdf346f729c8390dedcf26f7c04f` and
  `7527ef25f3069820cd50935c19c8e32686b2ed33`. ABOY-lm corrected the
  proof scope and Python compatibility. The corresponding commits preserve
  author and assistance credits.
* The Foundation integration reconciles the CLI, Windows handling, host
  identity and bootstrap sources. It adds the temporary seed compatibility
  step and the native hello-world check.
