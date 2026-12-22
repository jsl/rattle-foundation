// SPDX-License-Identifier: Apache-2.0
use http::{chunked::*, request::*};
use std::{hint::black_box as bb, time::Instant};
fn time<T>(name: &str, n: usize, mut f: impl FnMut() -> T) {
    for _ in 0..20 {
        bb(f());
    }
    let t = Instant::now();
    for _ in 0..n {
        bb(f());
    }
    println!("{} {:.3}", name, t.elapsed().as_nanos() as f64 / n as f64);
}
fn req(extra: &str) -> Vec<u8> {
    format!("GET /demo HTTP/1.1\r\nHost: a\r\n{extra}\r\n").into_bytes()
}
fn main() {
    {
        for (name, x, n) in [
            ("small", "".into(), 30000),
            ("fixed", "Content-Length: 1234\r\n".into(), 18000),
            ("chunked", "Transfer-Encoding: chunked\r\n".into(), 15000),
            ("many", "X-A: 1\r\n".repeat(75), 1200),
            ("large", format!("X: {}\r\n", "a".repeat(16330)), 400),
        ] {
            let b = req(&x);
            let Parsed::Done(r, _) = parse(&b).unwrap() else {
                panic!()
            };
            time(&format!("parse_{name}"), n, || parse(bb(&b)).unwrap());
            {
                time(&format!("frame_{name}"), n * 8, || {
                    bb(&r).framing().unwrap()
                });
            }
        }
    }
    {
        for (name, b, n) in [
            (
                "bulk",
                format!("10000\r\n{}\r\n0\r\n\r\n", "x".repeat(65536)),
                2500,
            ),
            ("tiny", "1\r\na\r\n0\r\n\r\n".to_string(), 60000),
            (
                "trailers",
                format!(
                    "1\r\na\r\n0\r\n{}\r\n",
                    "X-Example: 123456789\r\n".repeat(12)
                ),
                10000,
            ),
            (
                "chunks",
                format!("{}0\r\n\r\n", "10\r\nabcdefghijklmnop\r\n".repeat(64)),
                5000,
            ),
        ] {
            time(name, n, || {
                let mut d = Decoder::new(Limits::new(65536));
                let used = d.feed(bb(b.as_bytes())).unwrap();
                assert!(d.is_done() && used == b.len());
                bb(d.body());
            });
        }
    }
}
