#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""variants.py GOOD.dll OUTDIR: writes copies of a DLL that mkdll.py made in which an export is something else, each as
OUTDIR/VARIANT/image_test.dll. The link reads each as a valid DLL.
no-code: `.text` is a section of data, so `image_add` is data. What counts is that the section holds code, not its name.
no-address: the address of `image_add` is 0, so the DLL doesn't have it.
overlap: `.edata`, which holds no code, reaches over `.data`, which here holds code, so `image_version` lies in both and is a function.
overlap-code-first: the same with `.text`, which comes before `.data` in the table, as the section with code.
Windows itself loads no DLL whose sections overlap."""
import os, struct, sys

good = open(sys.argv[1], 'rb').read()
CODE = 0x60000020
pe, = struct.unpack_from('<I', good, 0x3c)
text, edata, data = (pe + 24 + 240 + 40 * i for i in range(3))
assert [good[s:s + 8].rstrip(b'\0') for s in (text, edata, data)] == [b'.text', b'.edata', b'.data']
text_va, = struct.unpack_from('<I', good, text + 12)
edata_va, _, edata_ptr = struct.unpack_from('<III', good, edata + 12)
data_size, data_va = struct.unpack_from('<II', good, data + 8)
in_file = lambda address: address - edata_va + edata_ptr
count, functions, names, ordinals = struct.unpack_from('<IIII', good, edata_ptr + 24)

def name(i):
    at = in_file(struct.unpack_from('<I', good, in_file(names) + 4 * i)[0])
    return good[at:good.index(b'\0', at)].decode()

ordinal, = struct.unpack_from('<H', good, in_file(ordinals) + 2 * [name(i) for i in range(count)].index('image_add'))

def write(variant, *fields):  # FIELD: an offset in the file and the 32-bit number to write there
    changed = bytearray(good)
    for at, value in fields:
        struct.pack_into('<I', changed, at, value)
    os.makedirs(os.path.join(sys.argv[2], variant), exist_ok=True)
    open(os.path.join(sys.argv[2], variant, 'image_test.dll'), 'wb').write(changed)

write('no-code', (text + 36, 0x40000040))
write('no-address', (in_file(functions) + 4 * ordinal, 0))
write('overlap', (edata + 8, data_va + data_size - edata_va), (data + 36, CODE))
write('overlap-code-first', (text + 8, data_va + data_size - text_va))
