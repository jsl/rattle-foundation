#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Whether each planted bug of stack/controls.py still fits stack/: the text that it changes is in its file exactly
once, and each test that it names is a function of its crate. Nothing is built and nothing is planted, so this takes
a second; test_stack_rows.py asks it with the tests of the scripts, where the run of the bugs takes its own job.
Standard library only.
"""
import re
from pathlib import Path


def stale(rows, stack):
    """What no longer fits, one line each. `rows` are CONTROLS of stack/controls.py."""
    stack = Path(stack)
    problems, texts, functions = [], {}, {}
    for crate, path, old, _new, named, *_ in rows:
        if path not in texts:
            file = stack / path
            texts[path] = file.read_text(encoding="utf-8") if file.is_file() else None
        if texts[path] is None:
            problems.append(f"stack/{path} is gone, and a planted bug changes it")
        elif texts[path].count(old) != 1:
            problems.append(f"stack/{path} has this text {texts[path].count(old)} times, not once: {old.strip()[:100]!r}")
        if crate not in functions:
            functions[crate] = {name for kind in ("*.rs", "*.rt") for file in (stack / crate).rglob(kind)
                                for name in re.findall(r"\bfn\s+(\w+)", file.read_text(encoding="utf-8"))}
        for name in (named,) if isinstance(named, str) else named:
            name = name.removeprefix("?")  # it may pass now and then, and has to exist all the same
            if "tests::" in name:
                problems.append(f"a planted bug of stack/{path} names {name}: a failure is told without its module of tests")
            elif name.split("::")[-1] not in functions[crate]:
                problems.append(f"stack/{crate} has no test {name}, which a planted bug of stack/{path} names")
    return problems
