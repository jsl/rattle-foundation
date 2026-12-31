# Contracts as data

`cargo rattle contracts --message-format json` prints each function of a package with its signature and its contract, one JSON object on each line, for a tool that reads contracts. Without the option it prints them for a person. `rattle contract-list ROOT --crate-name NAME --output FILE`, with the options of the `interface` step, writes the list of one crate.

The list comes after macros are expanded, names are resolved and headers are checked. It reads no body and no file of `proofs/` or `specs/`, so it needs no proof kit, and it is the same whether the proofs pass, fail or aren't there. It says what a contract is, and never that it is proved: `cargo rattle status` says that.

Every line has `reason` and `version`. `version` is `1`. A reader skips a `reason` and a key that it doesn't know, and refuses a `version` that it doesn't know. The number changes when a key goes away or means something else, and not when one is added.

| `reason` | One line for |
|---|---|
| `crate` | each crate, before its other lines |
| `selection` | each crate, after its first line: what a proof step with the same options would name as read. See below |
| `looked-at` | each crate: what the compiler looked at and `selection` leaves out |
| `source` | each file of the crate, and each that these include: its bytes, as a SHA-256. See below |
| `type` | each struct and enum that a signature names, or that a field of such a type names |
| `function` | each function |
| `error` | what the compiler refuses, as in [`prove`'s lines](../../stack/cargo-rattle/PROVE-JSON.md). Only `cargo rattle` writes it |
| `contracts-finished` | the end, with the number of `types`, `functions` and `clauses`. Without it, the list was cut off. `cargo rattle` adds `crates`, `errors`, `exit_status` and `message` |

A **place** is `{"file", "line", "column", "end_line", "end_column", "byte_start", "byte_end"}`. Lines and columns count from 1, and columns are characters. The bytes count from 0 in the file as it is on disk, so they cut the text out exactly. The end is always the first position after. What a macro wrote has the place of the macro's call.

A **type** is `{"written", "resolved"}`. `written` is the source's text, or `null` where nothing is written, as for `&self` or a missing `->`. `resolved` is what the compiler works with: aliases and imports are followed, a struct, an enum or a trait has its whole path, and lifetimes are left out. So `type u8 = u64;` gives `{"written":"u8","resolved":"u64"}`.

## `crate`

| Key | Holds |
|---|---|
| `crate`, `target`, `tests` | Its name, the target that it was read for, and whether the list has its tests |
| `cfg` | The conditions that hold in the crate's `.rs` files, as this run used them: a list of strings such as `unix` or `target_os="linux"`, which `rattle --print cfg` prints one to a line for the same `--target`, `--crate-name`, `--feature`, `--no-debug-assertions` and `--tests`. See below |
| `marks`, `unconfined` | The marks of the whole crate, such as `never_panics` or `total(derives)`, and whether its functions may do any IO unless they say otherwise |
| `files` | Each source file that the compiler read, with its `path` and `module`, those of a `#[path]` too |
| `included_files` | The files that `include_str!` and `include_bytes!` read |
| `built_in_reads` | Each call of `include_str!`, `include_bytes!`, `include!`, `file!`, `line!`, `column!`, `module_path!`, `env!` or `option_env!`, with `macro`, `text` and `at`. Such a call can give something else in a copy of the crate. One in the rules of a `macro_rules!` is there once, and `in_rules_of` names that macro. A call that another crate's macro writes isn't there |
| `package`, `package_version`, `kind`, `settings` | Only from `cargo rattle`: `kind` is `lib` or `bin`, and `settings` are the crate's other keys in `Rattle.json`. There, not in a mark, a crate says that it or a module of it is left unproved: `"proved": false` or `"unproved": ["io-error"]` |

What a reader of `cfg` has to know:

- It is about `.rs` files, and it is there for a crate that has none too. A `.rt` file can only ask for `test`, on an item, and its debug assertions are always on.
- It is a list to show, or to compare with another. Don't decide a condition from it: `cfg(true)` holds, and `true` isn't in the list. Don't take an entry apart either, since the name of a feature stands in it as it was given, quotes, `=` and line breaks too.
- With `--tests` it has `test`, and it and `files` are those of the build with tests. What the build without tests has is in the list without `--tests`.
- `cfg` and `target` are two facts. Read each as it is, and don't work out one from the other.
- Two crates with the same line can still be different programs. The line doesn't have the options that `cfg` can't ask for, such as `--edition`, `--env`, `--checks`, `--lossy-casts` and `--max-type-depth`, and it says nothing about what is in the files or in the interfaces of other crates. Nor does it say what a proof read: the list is made in a run of its own.

## `selection` and `looked-at`

`rattle theorem` writes the same line as `selection` into its theorem, beside what AnTT checks, and `typing` passes it on. `rattle verdict` writes `OUTPUT.selections`: a line of its own with `reason` `verdict`, then the line of each theorem as it is, in the order of its inputs. No proof covers these lines. They name things and don't identify a program: two equal lines can be of two programs.

| Key of `selection` | Holds |
|---|---|
| `crate`, `target`, `tests`, `cfg`, `files` | As on the line `crate` |
| `left_out` | Those of `files` that leave themselves out with a false `#![cfg(..)]` |
| `options` | `edition`, as the year in effect; `env`, only the names, not the values; `max_type_depth`, which can differ from one crate to the next, since a theorem holds for every larger one too; `max_implied_bounds`; `checks`; `lossy_casts`; and `library`, whether the crate is one of `--library-crates` |
| `interfaces`, `codegen_interfaces` | For each that was given, in order, the `crate` that it is of, the `target`, `over`, the `tests` and the `cfg` that the file says it was made with. `over` is another target than `target` that an interface below this one was made for, however far below, or `null`; of several it is the first that `rattle --print target-list` has. Then the `checksum` that it ends with, which finds damage and is no digest. The checksum doesn't cover the others, so two files with one checksum can be for two targets. A step that proves refuses a file whose first line names another `target` than its own, or any `over`, so in a theorem each `target` is the theorem's and each `over` is `null`. These are names and no more: a first line that was written by hand passes, and one that was made over an interface of the same `target` with other features, tests or sources has no word of it. It refuses contracts of another target too, whose file names the target on its first line and isn't listed here |

It lacks what is in the files, the values of `--env`, the files of `specs/` and `proofs/`, the parts of a crate that `--only` or `--unproved-module` leave unproved, the axioms of the logic that `--axiom` accepts, `--processor`, the limits on work other than the two in `options` (`--search-depth`, `--max-macro-depth` and the like), and the files that are in `included_files`. An edit that changes no result can change the last, as can a comment that names an `include_str!`, so they are on the other lines: `looked-at` has `other_files`, those that were loaded and are no part of the crate, such as that of a `mod name;` in a macro that nobody calls, and `absent`, the paths that had no file. A file that was read and could not be used is on no line.

An interface doesn't say which files it was made over, but for `over`. The `interface` and `codegen-interface` steps of `rattle` write that beside it, to `OUTPUT.made-over`: a line `made-over` for each interface that the step read and then for each codegen interface, sorted by crate, and a line `made` last. Without that line, the file was cut off.

| Key | Value |
| --- | --- |
| `reason`, `version` | `made-over`, `1` |
| `kind` | `interface` or `codegen-interface` |
| `crate`, `target`, `over`, `tests`, `cfg`, `checksum` | As for the entries of `interfaces` above |

| Key | Value |
| --- | --- |
| `reason`, `version` | `made`, `1` |
| `crate`, `target`, `over`, `tests`, `cfg` | Of the interface that the step made |
| `interface`, `codegen_interface` | The checksum of each that it wrote, or `null` |
| `lines` | How many lines come before this one |
| `compiler` | The hash of the compiler's sources |

No step reads that file. It is what still tells two interfaces apart that were made over other features, tests or sources of one target and have the same contents: these are then the same bytes. An interface that held the list would change with each file below it, and a build that compares files would make again what reads it. The order of the options changes neither the list nor, for the features, the interface. A checksum has 64 bits: it finds accidents and is no digest.

| Key of `verdict` | Holds |
|---|---|
| `crate`, `written_for`, `max_type_depth`, `compiler` | The program, the target that the verdict writes for, its limit, and the hash of the compiler's sources |
| `theorems` | How many lines follow |
| `one_target` | Whether the theorems name one target. It is `true`, since a verdict refuses a theorem that names another `target` than its statement is about. That is `x86_64-linux` for each verdict that writes a program, whatever `written_for` is. For `wasm64-unknown-unknown`, whose verdict is about MIR alone, it is that target |
| `dependents_agree` | Whether the theorems that read an interface of one crate read the same one. It doesn't say that this interface is of the source that the crate's own theorem is about |
| `owners_agree` | Whether each interface that a theorem read is the one that its crate's own theorem gives: `false` if one differs, and `null` if none differs and a theorem doesn't say what it gives |
| `gives` | The line `gives` of each theorem, in the same order: the `crate`, and the checksums of the `interface` and the `codegen_interface` that this theorem's own source gives, made again by the `theorem` step with its own options. They are the values that a dependent's `interfaces` and `codegen_interfaces` have, or `null` if the step could not make them. The `codegen_interface` is `null` too if the step was not given a `--codegen-interface` for each `--interface`, as for some crates of the library. A checksum finds damage and accidents. It is no digest, and it doesn't cover the interface file's first line |

But for the `target` of each `selection`, a verdict passes or fails whatever these lines say. It does fail if it can't write `OUTPUT.selections`, as it does for the list of its axioms when it has any, so that this compiler leaves no executable without the file.

Every step, whichever it is, first removes `OUTPUT.selections` beside the output that it is about to write, as it removes `OUTPUT.axioms`. So no list of an earlier verdict stays beside a newer file of this compiler. A compiler from before these lines doesn't know the file and leaves an old one where it is: `compiler` in the line `verdict` says which compiler wrote the list.

## `source`, and what the proof steps can write of their files

`path` is as on the line `crate`, `kind` is `module` or `included`, and `bytes` and `sha256` are the length and the SHA-256 of the file as the step read it, its byte order mark too. `selection` names files and not what is in them, so two lists can have one `selection` and other lines `source`.

`theorem`, `typing` and `verdict` write such lines only on request, to `--hash-output FILE`, and never into a theorem: a comment changes them, and a proof's file changes only when its result does. A verdict with an `--image`, one about MIR alone and a `--trial` refuse the option, and remove an older list and an older output at the paths that they were given. A step with nothing to prove, such as `theorem --tests` of a crate without tests, writes an empty file, and a list that has only its last line.

| Step | Its lines |
|---|---|
| `theorem` | `source`, for its files of `specs/` and `proofs/` too, as `kind` `antt`; then a line `mir-item` for each item of the crate's MIR, and `mir-items` with `items`, how many, and `hash`, as the line `mir` below has them; then `left-out`, below |
| `typing` | `read`, for the theorem that it was given, with `path`, `bytes` and `sha256` |
| `verdict` | the same two for the items that the verdict holds, which are a part of each crate's, and of an `asm fn` hold a stub; then `read` for each theorem that it was given, in order |

A `theorem` step passes with parts of its crate unproved, and `left-out` says which: `functions` and `declarations` are the paths of those items of the lines `mir-item` that the theorem is not about, and `only` and `unproved_modules` are the options `--only` and `--unproved-module` of the step. An honest crate can have some in both lists, such as a tuple's drop, which has no contract, and a private constant that nothing uses. A verdict refuses a program that needs an item that is left out. A list without this line is of an older compiler and says nothing of it.

The last line has the step's name as its `reason`, and `crate`, `lines` (how many came before), `output` (`bytes` and `sha256` of the file that the step wrote) and `compiler`. Without it, the file was cut off. A step that fails leaves no such file, and removes an earlier one. A verdict with an `--image` refuses the option.

So a reader can follow a file's text to the executable: the lines `source` of a theorem's list, the theorem that this list names as its `output`, the lines `read` of the steps after it, and the item that the first and the last list both have. A SHA-256 says which bytes a step read or wrote. It doesn't say that they are right, that nobody else wrote the list, that the same item came from the same source (`100` and `0x64` give one item), or that two programs with other bytes behave otherwise. No proof covers these lines, and nothing signs them.

## `mir-item` and `mir`

These are not in the list of contracts. `rattle mir ROOT --hash-output FILE`, with the other options of the `mir` step, writes them beside the crate's MIR: a line `mir-item` for each item, in the order of their ids, and a line `mir` last. Without that line, the file was cut off. A step that fails, or that has no answer because a source changed while it ran, leaves no such file, and removes an earlier one.

| Key of `mir-item` | Holds |
|---|---|
| `id`, `path`, `kind` | The compiler's number for the item, in hexadecimal, its own path, and `function` or `declaration`. A constant is a function here, and a type, an impl or a static is a declaration |
| `hash` | The SHA-256 of `rattle mir item`, a line end, the kind, a line end, and the item's bytes in the file of MIR: its id, its name and its body |

| Key of `mir` | Holds |
|---|---|
| `crate`, `items` | Its name, and how many lines `mir-item` there are |
| `hash` | The SHA-256 of `rattle mir items`, a line end, `items` as 8 little-endian bytes, and the 32 bytes of each item's hash in the order of the lines. So the order of the source makes no difference |
| `entry` | The id of `main` in the crate's root, or `null` |
| `asm_functions` | The paths of each `asm fn`. MIR has the body that is written, and not the machine code that a proved program runs |
| `under` | The `target`, and the `max_type_depth`, that this MIR was made for |
| `compiler` | The hash of the compiler's sources |

No proof covers these lines. Equal hashes mean the same bytes of MIR, and nothing about the source: `100` and `0x64` give one hash, and so do two bodies with other contracts. Two crates have the same checked MIR only if the other keys of `mir` agree too. MIR of a crate that prints where it panics has line numbers, so a comment can change its hash.

## `function`

| Key | Holds |
|---|---|
| `name`, `path` | `add`, and the compiler's own path, which no other function has. A method's names its `impl` |
| `at`, `body` | The place of the whole function with its attributes, and of its body with the braces. `body` is `null` if there is none or a macro wrote it |
| `header` | The text from its first word to its first clause or its body |
| `from_macro` | Whether a macro wrote it |
| `owner` | `null`, or the `impl` or trait that it is in: `kind`, `type` (the type that the `impl` is for) and `trait` |
| `visibility` | As written: `pub`, `pub(crate)`, `pub(super)`, `pub(in ..)`, or `private` for nothing. It is `null` for a method of a trait or of a trait's `impl`, which has none of its own |
| `exported` | Whether other crates can reach it. A `pub` function in a private module isn't exported |
| `test_only` | Whether only the test build has it |
| `async`, `unsafe`, `const`, `asm`, `extern` | The first four are `true` or `false`, and `extern` is an ABI or `null`. The body of an `asm fn` is the reference for its machine code, and a proved program runs that code in its place, unless the code needs a processor that the verdict wasn't given. A build without a proof runs the reference. A list without `asm` is of an older compiler, and the word is then only in `header` |
| `implementation` | `written`, `required` (by each `impl` of its trait), `foreign` (its contract is an axiom), `linked`, `intrinsic` or `system_call` |
| `marks` | Those written on it: `total`, `partial`, `never_panics`, `unconfined`. The crate's marks hold for it too, but `partial` takes back the crate's `total` |
| `generics` | Each type and const parameter with `name` and `kind`, and a const's `type`. Those of the `impl` or the trait come first |
| `bounds` | What the compiler assumes of them, wherever it is written, resolved: `T: core::clone::Clone` |
| `parameters` | Each with `name` (what a clause calls it, or `null` for a pattern), `pattern` as written, `mode` and `type`. `mode` is `value`, `shared` (a clause says `x.now`), `mutable` (`x.old` and `x.new`), `pinned` or `variadic` |
| `result` | A type. An `async` function's is what `.await` gives |
| `clauses` | Its contract, below |
| `contract_from` | `null`, or for a method of a trait's `impl` the path of the trait's method, whose clauses are its contract |
| `clauses_complete` | `false` if `clauses` lacks those of `contract_from`, since that trait is in a crate whose source wasn't read. `cargo rattle` knows the traits of the package's other crates and of the standard library |
| `antt` | Where its contract is in AnTT: `NAME-requires` and `NAME-ensures` in `module`, where `NAME` is `name` |

A **clause** has `kind` (`requires`, `ensures`, `ghost`, `total_if`, `panics_only_if`, `always`, `canceled`, `spec` or `for`), `name` or `null`, `text`, `values`, `starred`, `inherited` and `at`, from its keyword to its closing brace.

- `name` is `io` for `requires io`, `always io` and `ensures io`, which are about the function's system calls.
- `text` is what is between the braces, without the blanks at both ends. In a clause that a macro wrote, a `$name` stays, and `values` says what it stands for: `{"$most": "10"}`.
- `starred` is `true` for `requires*` and `ensures*`. Those say which raw memory the function takes and gives back. They are no fact about its arguments, so a tool that reads `text` as a plain condition has to leave them out.
- `inherited` is `true` for a clause of `contract_from`. Its `at` is in the trait, or `null` for the standard library's, and its names are the trait's: the `name` of each parameter is the trait's too.

## `type`

`name`, `path`, `kind` (`struct` or `enum`), `crate`, `at` (`null` in another crate), `visibility`, `exported` (`null` in another crate), `generics`, and `fields`, or for an enum `variants`, each with `name` and `fields`. A field has `name`, `visibility` and `type`. `hidden_fields` says that another crate's type has private fields, which aren't listed.

The others say what a clause sees of it. `has_ghost_fields` is `true`, `false`, or `null` for another crate's type with a `Model`, where it isn't known. `ghost_fields` has the `name`, `text` and `values` of each in this crate. `has_model` says whether there is an `impl Model`, and `model` is the text of its `ghost Value`, if that is in this crate. `owns` says that there is an `impl Owns`.

## What isn't in the list

- Closures, methods that an `impl` takes over from its trait unchanged, and functions that a derive makes with no text, such as `clone`. A derive that writes text, as `Debug` does, has `"from_macro": true`.
- What a `cfg` leaves out, since the list is of one build. `--tests` adds what only the test build has, with `"test_only": true`. `rattle contract-list` takes `--target x86_64-windows`.
- The rest of a type whose text has more than 65,536 bytes. It ends in `..`.

## Example

```rattle
type u8 = u64;

/// The number halfway between `a` and `b`, and how far it is from `a`.
#[total]
pub fn midpoint(a: u8, b: u8) -> (u8, u8)
    requires { a ≤ b }
    ensures lower { a ≤ result.0 }
{
    (a + (b - a) / 2, (b - a) / 2)
}
```

Its line, broken here so that it can be read:

```json
{"reason":"function","version":1,"name":"midpoint","path":"mid::midpoint",
 "at":{"file":"src/lib.rt","line":4,"column":1,"end_line":10,"end_column":2,"byte_start":88,"byte_end":239},
 "body":{"file":"src/lib.rt","line":8,"column":1,"end_line":10,"end_column":2,"byte_start":201,"byte_end":239},
 "header":"pub fn midpoint(a: u8, b: u8) -> (u8, u8)","from_macro":false,"owner":null,
 "visibility":"pub","exported":true,"test_only":false,
 "async":false,"unsafe":false,"const":false,"asm":false,"implementation":"written","extern":null,
 "marks":["total"],"generics":[],"bounds":[],
 "parameters":[
  {"name":"a","pattern":"a","mode":"value","type":{"written":"u8","resolved":"u64"}},
  {"name":"b","pattern":"b","mode":"value","type":{"written":"u8","resolved":"u64"}}],
 "result":{"written":"(u8, u8)","resolved":"(u64, u64)"},
 "clauses":[
  {"kind":"requires","name":null,"starred":false,"text":"a ≤ b","values":{},"inherited":false,
   "at":{"file":"src/lib.rt","line":6,"column":5,"end_line":6,"end_column":23,"byte_start":143,"byte_end":163}},
  {"kind":"ensures","name":"lower","starred":false,"text":"a ≤ result.0","values":{},"inherited":false,
   "at":{"file":"src/lib.rt","line":7,"column":5,"end_line":7,"end_column":35,"byte_start":168,"byte_end":200}}],
 "contract_from":null,"clauses_complete":true,"antt":{"module":"Rattle.mid.contracts","name":"midpoint"}}
```

[This list](../tests/unproved/contract_list/expected.jsonl) is the one of [a crate that has a function of every shape](../tests/unproved/contract_list/src/lib.rt). A test compares the two.
