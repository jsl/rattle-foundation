// SPDX-License-Identifier: Apache-2.0
use http::{
    chunked::{Decoder, Limits},
    request::{parse, Framing, Parsed, Refused},
};
const BODY: &[u8] = b"hello from a regular HTTP client";
const NEXT: &[u8] = b"GET /next HTTP/1.1\r\nHost: demo.test\r\n\r\n";

fn rand(seed: &mut u64) -> usize {
    *seed ^= *seed << 13;
    *seed ^= *seed >> 7;
    *seed ^= *seed << 17;
    *seed as usize
}
fn check_head(b: &[u8], end: usize, method: &str, expected: Framing) {
    let Parsed::Done(req, n) = parse(b).expect("valid head") else {
        panic!("incomplete")
    };
    assert_eq!(n, end);
    assert_eq!(req.method, method);
    assert_eq!(req.path, "/demo");
    assert_eq!(req.query.as_deref(), Some("q=hello"));
    assert_eq!(req.header("host"), Some("demo.test"));
    assert_eq!(req.framing(), Ok(expected));
}
fn chunk_splits(wire: &[u8], expected: &[u8]) -> usize {
    let bytes = [wire, NEXT].concat();
    for i in 0..=wire.len() {
        let mut d = Decoder::new(Limits::new(expected.len()));
        assert_eq!(d.feed(&bytes[..i]), Ok(i));
        let end = i + d.feed(&bytes[i..]).unwrap();
        assert_eq!(&bytes[end..], NEXT);
        assert!(d.is_done());
        assert_eq!(d.body(), expected);
        assert_eq!(d.feed(NEXT), Ok(0));
    }
    wire.len() + 1
}
fn boundaries() {
    for size in [16383, 16384, 16385] {
        let mut h = b"GET /demo?q=hello HTTP/1.1\r\nHost: demo.test\r\nX-Pad: ".to_vec();
        h.resize(size - 4, b'a');
        h.extend(b"\r\n\r\n");
        if size <= 16384 {
            assert!(matches!(parse(&h[..size - 1]), Ok(Parsed::Incomplete)));
            h.extend(NEXT);
            check_head(&h, size, "GET", Framing::Length(0));
        } else {
            assert!(matches!(parse(&h[..size - 1]), Err(Refused::TooLarge)));
            assert!(matches!(parse(&h), Err(Refused::TooLarge)));
        }
    }
}
// Test the public method separately from the head reader that calls it.
fn framing_cases() -> usize {
    use Framing::{Chunked, Length};
    use Refused::{Malformed, Unsupported};
    let length = "Content-Length";
    let coding = "Transfer-Encoding";
    let cases: &[(&[(&str, &str)], Result<Framing, Refused>)] = &[
        (&[], Ok(Length(0))),
        (&[(length, "04"), (length, "4")], Ok(Length(4))),
        (&[(length, "5"), (length, "4")], Err(Malformed)),
        (&[(length, "")], Err(Malformed)),
        (&[(length, "18446744073709551616")], Err(Malformed)),
        (&[(coding, "Chunked")], Ok(Chunked)),
        (&[(coding, "gzip")], Err(Unsupported)),
        (&[(coding, "gzip, chunked")], Err(Unsupported)),
        (&[(coding, "chunked, gzip")], Err(Malformed)),
        (&[(coding, "gzip"), (length, "0")], Err(Malformed)),
    ];
    let Parsed::Done(mut request, _) = parse(NEXT).unwrap() else {
        panic!()
    };
    for (fields, expected) in cases {
        request.headers = fields
            .iter()
            .map(|&(k, v)| (k.to_owned(), v.to_owned()))
            .collect();
        assert_eq!(request.framing(), *expected, "{fields:?}");
    }
    cases.len()
}

fn main() {
    let count: usize = std::env::args().nth(1).unwrap().parse().unwrap();
    assert!((1..=300000).contains(&count));
    let mut seed = 0x7a15ff031u64;
    let mut prefixes = 0;
    let mut split_checks = 0;
    boundaries();
    let classifications = framing_cases();
    // Synthetic reconstruction of the seven requests observed on the backend.
    for (method, mode) in [
        ("GET", "none"),
        ("HEAD", "none"),
        ("POST", "zero"),
        ("POST", "fixed"),
        ("PUT", "fixed"),
        ("POST", "stream"),
        ("PUT", "stream"),
    ] {
        let mut fields = vec![("Host", "demo.test"), ("Connection", "close")];
        let mut wire = vec![];
        let framing = match mode {
            "fixed" => {
                fields.push(("Content-Length", "32"));
                wire.extend(BODY);
                Framing::Length(BODY.len())
            }
            "stream" => {
                fields.push(("Transfer-Encoding", "chunked"));
                wire.extend(b"20\r\n");
                wire.extend(BODY);
                wire.extend(b"\r\n0\r\n\r\n");
                split_checks += chunk_splits(&wire, BODY);
                Framing::Chunked
            }
            "zero" => {
                fields.push(("Content-Length", "0"));
                Framing::Length(0)
            }
            _ => Framing::Length(0),
        };
        fields.extend([("Accept-Encoding", "identity"), ("Accept", "text/plain")]);
        let line = format!("{method} /demo?q=hello HTTP/1.1\r\n");
        let mut bytes = Vec::new();
        for i in 0..=count {
            if i > 0 {
                for j in (1..fields.len()).rev() {
                    fields.swap(j, rand(&mut seed) % (j + 1));
                }
            }
            let mut letters = 0;
            bytes.clear();
            bytes.extend(line.as_bytes());
            for &(name, value) in &fields {
                for b in name.bytes() {
                    if i > 0 && b.is_ascii_alphabetic() {
                        let upper = if letters < 19 {
                            (i >> letters) & 1 == 1
                        } else {
                            rand(&mut seed) & 1 == 1
                        };
                        bytes.push(if upper {
                            b.to_ascii_uppercase()
                        } else {
                            b.to_ascii_lowercase()
                        });
                        letters += 1;
                    } else {
                        bytes.push(b)
                    }
                }
                bytes.push(b':');
                let ws = ["", " ", "  ", "\t", " \t"];
                if i == 0 {
                    bytes.push(b' ');
                    bytes.extend(value.as_bytes());
                } else {
                    bytes.extend(ws[rand(&mut seed) % 5].as_bytes());
                    let v = match name {
                        "Accept" => ["text/plain", "application/json", "*/*"][rand(&mut seed) % 3],
                        "Transfer-Encoding" => {
                            ["chunked", "Chunked", "CHUNKED"][rand(&mut seed) % 3]
                        }
                        _ => value,
                    };
                    bytes.extend(v.as_bytes());
                    bytes.extend(ws[rand(&mut seed) % 5].as_bytes());
                }
                bytes.extend(b"\r\n");
            }
            bytes.extend(b"\r\n");
            let end = bytes.len();
            if i == 0 {
                for j in 0..end {
                    assert!(matches!(parse(&bytes[..j]), Ok(Parsed::Incomplete)));
                }
                prefixes += end;
            } else {
                assert!(letters >= 19);
                let split = rand(&mut seed) % end;
                assert!(matches!(parse(&bytes[..split]), Ok(Parsed::Incomplete)));
            }
            bytes.extend(&wire);
            bytes.extend(NEXT);
            check_head(&bytes, end, method, framing);
            if i > 0 && mode == "stream" {
                let offset = rand(&mut seed) % (wire.len() + 1);
                let mut d = Decoder::new(Limits::new(BODY.len()));
                assert_eq!(d.feed(&bytes[end..end + offset]), Ok(offset));
                assert_eq!(d.feed(&bytes[end + offset..]), Ok(wire.len() - offset));
                assert!(d.is_done());
                assert_eq!(d.body(), BODY);
            }
        }
    }
    println!("classifications={classifications} seeds=7 variants={} partial_prefixes={prefixes} exhaustive_body_splits={split_checks} sampled_body_splits={}",7*count,2*count);
}
