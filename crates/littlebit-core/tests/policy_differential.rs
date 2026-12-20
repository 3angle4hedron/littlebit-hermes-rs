//! Deterministic differential sweep: a pseudo-random stream of `LB1` requests
//! (ASCII only) answered by the in-process Rust twin, the twin binary and the
//! Rattle binary; every answer must be byte-identical.

use littlebit_core::policy;
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

const PROMPTS: &[&str] = &[
    "",
    "refund my order",
    "Refund my order now",
    "the of and",
    "x y zz",
    "apply the discount code",
    "check this ticket now please",
    "what is this",
    "open the file?",
    "rm -rf /",
    "rm -r /tmp",
    "DROP   TABLE users",
    "mkfs /dev/sda",
    "shutdown now",
    "ok ok ok ok ok ok ok ok",
    "one two three four five six seven eight",
    "a b c d e f g h",
    "snake_case token_1",
    "a1!",
    "a-refund-b",
    "prefunded refunded",
    "<tool_call>{}",
];
const TRIGGERS: &[&str] = &["", "refund", "refund,order", "ticket", "apply,discount", "rm,reboot", "a,,b"];
const WORDS: &[&str] =
    &["", "refund", "Refund", "order", "ticket", "shop", "apply", "discount", "rm", "-rf", "table", "x", "ok", "a1"];
const TEXTS: &[&str] = &[
    "",
    " ",
    "abc",
    "ok",
    "Refund my order now",
    "the of and",
    "what is this",
    "open: the file",
    "rm -rf /",
    "echo rm  -rf x",
    "ok ok ok ok ok ok ok ok",
    "aaaa bbbb cccc dddd eeee ffff gggg hhhh",
    "<tool_call>{}",
    "x y zz",
    "a-refund-b",
    "prefunded",
    "snake_case token_1",
];
const INTS: &[&str] = &["0", "1", "5", "799", "800", "1000", "720", "-1000", "2", "-1", "42"];

struct Lcg(u64);

impl Lcg {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        self.0 >> 33
    }

    fn below(&mut self, n: usize) -> usize {
        (self.next() as usize) % n
    }

    fn pick<'a>(&mut self, xs: &[&'a str]) -> &'a str {
        xs[self.below(xs.len())]
    }
}

fn gate_line(flags: &[&str; 11], conf: &str, floor: &str) -> String {
    let mut parts = vec!["LB1", "gate"];
    parts.extend_from_slice(flags);
    parts.push(conf);
    parts.push(floor);
    parts.join("\t")
}

fn gen(rng: &mut Lcg, i: usize) -> String {
    // Fixed templates every 8th case guarantee every command, flag and outcome.
    let line = if i % 8 == 0 {
        match (i / 8) % 8 {
            0 => format!("LB1\ttokenize\t{}", TEXTS[(i / 64) % TEXTS.len()]),
            1 => format!("LB1\tdegenerate\t{}", TEXTS[(i / 64) % TEXTS.len()]),
            2 => format!("LB1\tquestion\t{}", TEXTS[(i / 64) % TEXTS.len()]),
            3 => format!("LB1\tdangerous\t{}", TEXTS[(i / 64) % TEXTS.len()]),
            4 => format!(
                "LB1\tstatus\t{}\t{}\t{}\t{}",
                INTS[(i / 64) % INTS.len()],
                INTS[(i / 64) % INTS.len()],
                INTS[(i / 64) % INTS.len()],
                INTS[(i / 64) % INTS.len()]
            ),
            5 => format!(
                "LB1\tmatch\t{}\t{}\t{}\t{}\t{}",
                PROMPTS[(i / 64) % PROMPTS.len()],
                TRIGGERS[(i / 64) % TRIGGERS.len()],
                WORDS[(i / 64) % WORDS.len()],
                WORDS[(i / 64) % WORDS.len()],
                WORDS[(i / 64) % WORDS.len()]
            ),
            6 => {
                let mut flags = ["0"; 11];
                for (k, f) in flags.iter_mut().enumerate() {
                    *f = if ((i / 64) >> k) % 2 == 0 { "0" } else { "1" };
                }
                gate_line(&flags, INTS[(i / 64) % INTS.len()], "720")
            }
            _ => format!("LB1\thas_phrase\t{}\t{}", TEXTS[(i / 64) % TEXTS.len()], WORDS[(i / 64) % WORDS.len()]),
        }
    } else {
        match rng.below(10) {
            0 => format!("LB1\ttokenize\t{}", rng.pick(TEXTS)),
            1 => format!("LB1\thas_phrase\t{}\t{}", rng.pick(TEXTS), rng.pick(WORDS)),
            2 => format!("LB1\tdegenerate\t{}", rng.pick(TEXTS)),
            3 => format!("LB1\tquestion\t{}", rng.pick(TEXTS)),
            4 => format!("LB1\tdangerous\t{}", rng.pick(TEXTS)),
            5 => format!("LB1\tstatus\t{}\t{}\t{}\t{}", rng.pick(INTS), rng.pick(INTS), rng.pick(INTS), rng.pick(INTS)),
            6 => format!(
                "LB1\tmatch\t{}\t{}\t{}\t{}\t{}",
                rng.pick(PROMPTS),
                rng.pick(TRIGGERS),
                rng.pick(WORDS),
                rng.pick(WORDS),
                rng.pick(WORDS)
            ),
            7 => {
                let mut flags = ["0"; 11];
                for f in flags.iter_mut() {
                    *f = if rng.below(2) == 0 { "0" } else { "1" };
                }
                gate_line(&flags, rng.pick(INTS), rng.pick(INTS))
            }
            8 => format!("LB1\t{}\t{}", rng.pick(WORDS), rng.pick(WORDS)),
            _ => {
                // wrong arity / bad flag / bad int / bad header
                match rng.below(5) {
                    0 => "LB1\tgate\t1\t1".to_string(),
                    1 => format!("LB1\tstatus\t{}\t{}", rng.pick(INTS), rng.pick(INTS)),
                    2 => format!("LB1\tdegenerate\t{}", rng.pick(TEXTS)),
                    3 => "LB0\ttokenize\tabc".to_string(),
                    _ => format!("LB1\tmatch\t{}", rng.pick(PROMPTS)),
                }
            }
        }
    };
    format!("{line}\n")
}

fn rattle_bin() -> Option<String> {
    if let Ok(p) = std::env::var("LITTLEBIT_POLICY_RATTLE_BIN") {
        if !p.is_empty() {
            return Some(p);
        }
    }
    let default = concat!(env!("CARGO_MANIFEST_DIR"), "/../../rattle/build/littlebit-policy-rattle");
    if Path::new(default).exists() {
        Some(default.to_string())
    } else {
        None
    }
}

fn run_bin(path: &str, input: &[u8]) -> String {
    let mut child = Command::new(path)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap_or_else(|e| panic!("spawn {path}: {e}"));
    child.stdin.as_mut().expect("stdin").write_all(input).expect("write stdin");
    let out = child.wait_with_output().expect("wait");
    assert_eq!(out.status.code(), Some(0), "{path} exit status");
    String::from_utf8_lossy(&out.stdout).into_owned()
}

#[test]
fn randomized_sweep_agrees() {
    let required = std::env::var("LITTLEBIT_POLICY_REQUIRE_RATTLE").is_ok();
    let rattle = rattle_bin();
    if required {
        assert!(rattle.is_some(), "LITTLEBIT_POLICY_REQUIRE_RATTLE set but no Rattle binary found");
    }
    let twin_bin = std::env::var("LITTLEBIT_POLICY_TWIN_BIN").ok().filter(|p| !p.is_empty());
    let mut rng = Lcg(0x51_7c_c1_b7_27_22_0a_95);
    let mut cases = 0usize;
    for i in 0..1500usize {
        let line = gen(&mut rng, i);
        let want = policy::respond_bytes(line.as_bytes());
        if let Some(bin) = &twin_bin {
            let got = run_bin(bin, line.as_bytes());
            assert_eq!(got, want, "twin binary disagrees on case {i}: {line:?}");
        }
        if let Some(bin) = &rattle {
            let got = run_bin(bin, line.as_bytes());
            assert_eq!(got, want, "rattle disagrees on case {i}: {line:?}");
        }
        cases += 1;
    }
    assert_eq!(cases, 1500);
}
