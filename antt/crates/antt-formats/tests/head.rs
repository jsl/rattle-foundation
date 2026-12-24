// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! A header states each key that may stand once once: a second `module` line, or a second
//! `content` line, is refused as `two <key> lines`, as `antt-core`'s own reader of the format
//! refuses such a file (`antt-core/src/files.rs`, `fn head`), and the keys that may repeat there
//! repeat here.

use antt_formats::envelope::{FORMAT, LINE_KEYS};
use antt_formats::head::Stated;

/// The keys that a header may state again: the ones it holds a list of rows for, and the ones
/// that `antt-core`'s reader lets stand again. Every other key of `LINE_KEYS` stands once.
const REPEATED: [&str; 9] = [
    "import", "saw", "stands", "written", "passes", "applies", "covers", "asked", "limits",
];

/// One line of the key `key`, with the least value that the reader takes: the lines that
/// `Stated::lines` writes, for a module with one of everything.
fn line(key: &str) -> String {
    let val = match key {
        "antt-checked" | "antt-source-only" => FORMAT.to_string(),
        "seal" | "source" | "content" => "sha256:00".into(),
        "kernel" => "k".into(),
        "module" => "M".into(),
        "library" => "L".into(),
        "why" => "words".into(),
        "part" => "0".into(),
        "exports" => "sha256:00 sha256:00".into(),
        "shows" | "declarations" | "items" | "directory" | "body" => "0".into(),
        "import" | "saw" => "M - -".into(),
        "stands" => "1 0".into(),
        "written" => "M =".into(),
        "passes" => "pub item s n".into(),
        "applies" => "pub item s n g".into(),
        "covers" => "pub x".into(),
        "reaches" => "Prim lib".into(),
        "imports-written" | "not-had" => "X".into(),
        "asked" => "written x".into(),
        "limits" => "steps 1 bytes 1 nodes 1".into(),
        "natives" | "walked" | "paths" | "unused" | "handles" | "warnings" | "tactics" => "".into(),
        "holes" | "axioms" | "notes" | "rests-on" => "[]".into(),
        "skipped" => "[1]".into(),
        "refused" => "[\"x\"]".into(),
        "reads" => "incomplete".into(),
        "head" | "digest" => "sha256:ff".into(),
        "interface" => "{\"globals\":[]}".into(),
        // (the flags, which stand without a value)
        _ => return format!("--@ {key}\n"),
    };
    format!("--@ {key} {val}\n")
}

/// A header that parses, with one line of every key of [`LINE_KEYS`] but `antt-source-only`
/// (a file states that line or the `antt-checked` one, not both), in the order that the writer
/// writes them.
fn header() -> String {
    LINE_KEYS
        .iter()
        .filter(|&&(key, _)| key != "antt-source-only")
        .map(|&(key, _)| line(key))
        .collect()
}

/// The header with the line of `key` stated a second time, right after the first.
fn twice(head: &str, key: &str) -> String {
    let one = line(key);
    assert_eq!(
        head.matches(&one).count(),
        1,
        "{key} stands once in the header"
    );
    head.replacen(&one, &format!("{one}{one}"), 1)
}

#[test]
fn the_header_of_one_of_everything_parses() {
    let head = header();
    assert!(Stated::parse(head.as_bytes()).is_ok(), "{head}");
}

/// A file that states a key that may stand once twice is damaged, hand-edited or foreign:
/// refused in the words that `natives`, `holes` and the rest were refused in already.
#[test]
fn a_second_line_of_a_key_that_stands_once_is_refused() {
    let head = header();
    // (a `head` line seals the rest: no other line may stand behind it, and `body` ends the
    // header, so its second line is never read. Both are refused, in other words: below. A
    // file states `antt-source-only` or `antt-checked`, not both: that one has its own test.)
    let elsewhere = ["head", "interface", "body", "antt-source-only"];
    let mut refused = 0;
    for &(key, _) in &LINE_KEYS {
        if REPEATED.contains(&key) || elsewhere.contains(&key) {
            continue;
        }
        assert_eq!(
            Stated::parse(twice(&head, key).as_bytes()).unwrap_err(),
            format!("two {key} lines"),
            "{key}"
        );
        refused += 1;
    }
    assert_eq!(refused, LINE_KEYS.len() - REPEATED.len() - elsewhere.len());
}

/// The two lines a file may state twice that the check above leaves out: a `head` line may not
/// stand behind a `head` line, and a `body` line ends the header.
#[test]
fn a_line_behind_the_head_line_is_refused() {
    let head = header();
    let head_line = line("head");
    let two = head.replacen(&head_line, &format!("{head_line}{head_line}"), 1);
    assert_eq!(
        Stated::parse(two.as_bytes()).unwrap_err(),
        "a head line after the head line, which does not seal it"
    );
    let body_line = line("body");
    let two = head.replacen(&body_line, &format!("{body_line}{body_line}"), 1);
    assert!(
        Stated::parse(two.as_bytes())
            .unwrap_err()
            .contains("damaged"),
        "a second body line is not read: the first ends the header"
    );
}

#[test]
fn a_second_interface_line_is_refused() {
    let head = header();
    let interface = line("interface");
    let two = head.replacen(&interface, &format!("{interface}{interface}"), 1);
    assert_eq!(
        Stated::parse(two.as_bytes()).unwrap_err(),
        "an interface line before the head line, or a second one"
    );
}

#[test]
fn a_second_antt_source_only_line_is_refused() {
    let one = line("antt-source-only");
    let mark = format!("{one}{one}");
    assert_eq!(
        Stated::parse(mark.as_bytes()).unwrap_err(),
        "two antt-source-only lines"
    );
}

/// The keys that the two readers let stand again: a second line of one of them is no damage,
/// and the header still parses.
#[test]
fn a_key_that_may_repeat_may_repeat() {
    let head = header();
    for key in REPEATED {
        let two = twice(&head, key);
        assert!(Stated::parse(two.as_bytes()).is_ok(), "{key}");
    }
}

/// A reader may stop at the `head` line and go on from there with `parsed_on`: a `digest` line
/// that it read before the stop still counts.
#[test]
fn a_second_digest_line_behind_the_head_line_is_refused() {
    let (head, digest) = (header(), line("digest"));
    let at = head.find(&line("head")).expect("a head line");
    let first = format!("{}{digest}{}", &head[..at], line("head"));
    let stated = Stated::default()
        .parsed_on(None, first.as_bytes(), 0, (true, true), &mut ())
        .expect("a head");
    let whole = format!("{first}{digest}{}", line("body"));
    let (version, how) = (Some(FORMAT.to_string()), (false, true));
    assert_eq!(
        stated
            .parsed_on(version, whole.as_bytes(), first.len(), how, &mut ())
            .unwrap_err(),
        "two digest lines"
    );
}

/// The header of the report: two `module` lines and two `content` lines, which parsed as the
/// second module and the second content hash.
#[test]
fn the_header_of_the_report_is_refused() {
    let head = header();
    let module = line("module");
    let two_modules = head.replacen(&module, &format!("{module}--@ module Second\n"), 1);
    assert_eq!(
        Stated::parse(two_modules.as_bytes()).unwrap_err(),
        "two module lines"
    );
    let content = line("content");
    let two_contents = head.replacen(&content, &format!("{content}--@ content sha256:bbb\n"), 1);
    assert_eq!(
        Stated::parse(two_contents.as_bytes()).unwrap_err(),
        "two content lines"
    );
}
