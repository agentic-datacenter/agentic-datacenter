// SPDX-License-Identifier: MIT
//
// The command gate starter in Rust, one file and no crates (Rust 1.63 or later).
//
// It reads one request envelope on standard input and prints one decision, as
// examples/command-gate/adapter.py does, and answers as it does on every
// request that carries no signatures: the limits, the premises, an interlock
// locked out (with ADC_GATE_CONTEXT=1) and the approval a contract asks for.
//
// With ADC_VERIFY_READINGS=1 it fails to answer any step with interlocks in its
// context: checking a reading's Ed25519 signature needs a crate, and a reading it
// cannot check is neither believed nor ignored by guess.
//
// It checks no other signatures. A request that asks the gate to work out a
// mandate or an exact step's authorization from signed statements (sent with
// ADC_GATE_VERIFIES_MANDATES=1 or ADC_GATE_VERIFIES_ACTIONS=1) is refused, not
// guessed. It writes no receipts.
//
// The small JSON reader and writer below keep it to one file with nothing to
// download. In a gate of your own, use serde_json instead.
//
//     rustc -O -o adc-gate-rust main.rs && ADC_GATE_COMMAND=./adc-gate-rust \
//       uv run agentic-datacenter gate check command_gate
//
// This is a starter, for learning the interface: not a governance system.

use std::io::Read;

const SCHEMA: &str = "agentic_datacenter.gate.http/1";

#[derive(Clone, Debug)]
enum Json {
    Null,
    Bool(bool),
    Num(f64),
    Str(String),
    Arr(Vec<Json>),
    Obj(Vec<(String, Json)>),
}

impl Json {
    fn get(&self, key: &str) -> &Json {
        static NULL: Json = Json::Null;
        match self {
            Json::Obj(pairs) => pairs.iter().rev().find(|(k, _)| k == key).map(|(_, v)| v).unwrap_or(&NULL),
            _ => &NULL,
        }
    }
    fn str(&self) -> Option<&str> {
        match self {
            Json::Str(s) => Some(s),
            _ => None,
        }
    }
    fn items(&self) -> &[Json] {
        match self {
            Json::Arr(items) => items,
            _ => &[],
        }
    }
    fn is_obj(&self) -> bool {
        matches!(self, Json::Obj(_))
    }
    /// Whether a field was sent with something in it, as Python reads a truthy value.
    fn given(&self) -> bool {
        match self {
            Json::Null => false,
            Json::Bool(b) => *b,
            Json::Num(n) => *n != 0.0,
            Json::Str(s) => !s.is_empty(),
            Json::Arr(items) => !items.is_empty(),
            Json::Obj(pairs) => !pairs.is_empty(),
        }
    }
}

struct Reader<'a> {
    text: &'a [u8],
    at: usize,
}

impl<'a> Reader<'a> {
    fn space(&mut self) {
        while self.at < self.text.len() && b" \t\r\n".contains(&self.text[self.at]) {
            self.at += 1;
        }
    }
    fn eat(&mut self, byte: u8) -> Result<(), String> {
        self.space();
        if self.text.get(self.at) == Some(&byte) {
            self.at += 1;
            Ok(())
        } else {
            Err(format!("expected '{}' at {}", byte as char, self.at))
        }
    }
    fn value(&mut self, depth: usize) -> Result<Json, String> {
        if depth > 64 {
            return Err("nested too deep".into());
        }
        self.space();
        match self.text.get(self.at) {
            Some(b'{') => {
                self.at += 1;
                let mut pairs = Vec::new();
                self.space();
                if self.text.get(self.at) == Some(&b'}') {
                    self.at += 1;
                    return Ok(Json::Obj(pairs));
                }
                loop {
                    self.space();
                    let key = match self.value(depth + 1)? {
                        Json::Str(s) => s,
                        _ => return Err("a key is not a string".into()),
                    };
                    self.eat(b':')?;
                    pairs.push((key, self.value(depth + 1)?));
                    self.space();
                    match self.text.get(self.at) {
                        Some(b',') => self.at += 1,
                        Some(b'}') => {
                            self.at += 1;
                            return Ok(Json::Obj(pairs));
                        }
                        _ => return Err("expected ',' or '}'".into()),
                    }
                }
            }
            Some(b'[') => {
                self.at += 1;
                let mut items = Vec::new();
                self.space();
                if self.text.get(self.at) == Some(&b']') {
                    self.at += 1;
                    return Ok(Json::Arr(items));
                }
                loop {
                    items.push(self.value(depth + 1)?);
                    self.space();
                    match self.text.get(self.at) {
                        Some(b',') => self.at += 1,
                        Some(b']') => {
                            self.at += 1;
                            return Ok(Json::Arr(items));
                        }
                        _ => return Err("expected ',' or ']'".into()),
                    }
                }
            }
            Some(b'"') => self.string().map(Json::Str),
            Some(b't') => self.word("true", Json::Bool(true)),
            Some(b'f') => self.word("false", Json::Bool(false)),
            Some(b'n') => self.word("null", Json::Null),
            Some(_) => self.number(),
            None => Err("unexpected end".into()),
        }
    }
    fn word(&mut self, word: &str, value: Json) -> Result<Json, String> {
        if self.text[self.at..].starts_with(word.as_bytes()) {
            self.at += word.len();
            Ok(value)
        } else {
            Err(format!("unexpected text at {}", self.at))
        }
    }
    fn number(&mut self) -> Result<Json, String> {
        let start = self.at;
        while self.at < self.text.len() && b"+-0123456789.eE".contains(&self.text[self.at]) {
            self.at += 1;
        }
        let text = std::str::from_utf8(&self.text[start..self.at]).map_err(|e| e.to_string())?;
        text.parse::<f64>().map(Json::Num).map_err(|_| format!("not a number at {}", start))
    }
    fn hex4(&mut self) -> Result<u32, String> {
        let digits = self.text.get(self.at..self.at + 4).ok_or("short \\u escape")?;
        self.at += 4;
        let text = std::str::from_utf8(digits).map_err(|e| e.to_string())?;
        u32::from_str_radix(text, 16).map_err(|_| "bad \\u escape".to_string())
    }
    fn string(&mut self) -> Result<String, String> {
        self.at += 1; // the opening quote
        let mut out = String::new();
        loop {
            let byte = *self.text.get(self.at).ok_or("unterminated string")?;
            self.at += 1;
            match byte {
                b'"' => return Ok(out),
                b'\\' => {
                    let escape = *self.text.get(self.at).ok_or("unterminated escape")?;
                    self.at += 1;
                    match escape {
                        b'"' => out.push('"'),
                        b'\\' => out.push('\\'),
                        b'/' => out.push('/'),
                        b'b' => out.push('\u{8}'),
                        b'f' => out.push('\u{c}'),
                        b'n' => out.push('\n'),
                        b'r' => out.push('\r'),
                        b't' => out.push('\t'),
                        b'u' => {
                            let mut code = self.hex4()?;
                            if (0xD800..0xDC00).contains(&code) {
                                if self.text.get(self.at..self.at + 2) != Some(b"\\u") {
                                    return Err("a lone surrogate".into());
                                }
                                self.at += 2;
                                let low = self.hex4()?;
                                if !(0xDC00..0xE000).contains(&low) {
                                    return Err("a lone surrogate".into());
                                }
                                code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00);
                            }
                            out.push(char::from_u32(code).ok_or("not a character")?);
                        }
                        _ => return Err("unknown escape".into()),
                    }
                }
                _ => {
                    // Copy one UTF-8 character whole.
                    let start = self.at - 1;
                    let width = match byte {
                        0x00..=0x7F => 1,
                        0xC0..=0xDF => 2,
                        0xE0..=0xEF => 3,
                        _ => 4,
                    };
                    let bytes = self.text.get(start..start + width).ok_or("cut character")?;
                    out.push_str(std::str::from_utf8(bytes).map_err(|e| e.to_string())?);
                    self.at = start + width;
                }
            }
        }
    }
}

fn quote(text: &str) -> String {
    let mut out = String::from("\"");
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

struct Decision {
    verdict: &'static str,
    reasons: Vec<String>,
    code: &'static str,
    approvers: Option<u32>,
}

fn answer(verdict: &'static str, reasons: Vec<String>, code: &'static str) -> Decision {
    Decision { verdict, reasons, code, approvers: None }
}

fn has_premise(checks: &[Json], prefixes: &[&str]) -> bool {
    checks.iter().any(|p| {
        let expr = p.get("expr").str().unwrap_or("");
        prefixes.iter().any(|prefix| expr.starts_with(prefix))
    })
}

fn texts(value: &Json) -> Vec<String> {
    value
        .items()
        .iter()
        .map(|v| match v {
            Json::Str(s) => s.clone(),
            Json::Num(n) => n.to_string(),
            other => format!("{:?}", other),
        })
        .collect()
}

fn decide(request: &Json) -> Result<Decision, String> {
    let premises = request.get("premises");
    if !premises.is_obj() {
        return Err("no premises".into());
    }
    let checks = premises.get("premises").items();
    if checks.iter().any(|p| !p.is_obj()) {
        return Err("a premise is not an object".into());
    }
    // Signed statements this starter does not verify: refused, never guessed.
    if request.get("mandate_statements").given() && !has_premise(checks, &["authority("]) {
        return Ok(answer("DENY", vec!["the signed mandate statements are not verified by this starter".into()], "authority"));
    }
    if request.get("action_authorizations").given() && !has_premise(checks, &["action_authorized("]) {
        return Ok(answer("DENY", vec!["signed authorizations of exact steps are not verified by this starter".into()], "authority"));
    }
    let context = request.get("context");
    if std::env::var("ADC_VERIFY_READINGS").as_deref() == Ok("1")
        && !context.get("interlocks").items().is_empty()
    {
        // Ed25519 needs a crate; with none, a reading's signature cannot be checked.
        // The step is not answered, so the run counts it as a failure: never a guess.
        return Err("ADC_VERIFY_READINGS=1: this starter cannot check a reading's signature; \
                    use the Python or Go starter, or a crate such as ed25519-dalek"
            .to_string());
    }
    for point in context.get("interlocks").items() {
        let tag = point.get("tag").str().unwrap_or("");
        if matches!(point.get("value"), Json::Bool(true)) && tag.ends_with(".alarm_lockout") {
            return Ok(answer("DENY", vec![format!("interlock locked out: {}", tag)], "premise"));
        }
    }
    for &(field, code) in [("schema_errors", "malformed"), ("bound_errors", "limit"), ("limit_errors", "limit")].iter() {
        let errors = texts(premises.get(field));
        if !errors.is_empty() {
            return Ok(answer("DENY", errors, code));
        }
    }
    let known = matches!(premises.get("contract_known"), Json::Bool(true));
    if !known || premises.get("writes").items().is_empty() {
        return Ok(answer("DENY", vec!["no valid bounded write".into()], "malformed"));
    }
    let mut failed = Vec::new();
    let mut unknown = false;
    for check in checks {
        match check.get("holds") {
            Json::Bool(false) => failed.push(check.get("expr").str().unwrap_or("").to_string()),
            Json::Bool(true) => {}
            _ => unknown = true,
        }
    }
    if failed.iter().any(|e| e.starts_with("authority(") || e.starts_with("action_authorized(")) {
        return Ok(answer("DENY", vec!["the proposer holds no authority for this step".into()], "authority"));
    }
    if !failed.is_empty() {
        return Ok(answer("DENY", vec!["a required premise failed".into()], "premise"));
    }
    if unknown {
        return Ok(answer("ABSTAIN", vec!["a required premise is unavailable".into()], "evidence"));
    }
    let approval = premises.get("approval").str().unwrap_or("");
    let people = match approval {
        "one_operator" => Some(1),
        "two_person" => Some(2),
        _ => None,
    };
    if let Some(n) = people {
        let mut decided = answer("VERIFY", vec!["this contract requires human approval".into()], "approval");
        decided.approvers = Some(n);
        return Ok(decided);
    }
    if approval != "none" {
        return Ok(answer("ABSTAIN", vec!["approval requirement is unavailable".into()], "approval"));
    }
    Ok(answer("ALLOW", vec!["the example policy accepted the proposed writes".into()], "policy"))
}

fn run() -> Result<Option<String>, String> {
    let mut input = Vec::new();
    std::io::stdin().read_to_end(&mut input).map_err(|e| e.to_string())?;
    let mut reader = Reader { text: &input, at: 0 };
    let envelope = reader.value(0)?;
    reader.space();
    if reader.at != input.len() {
        return Err("text after the request".into());
    }
    let request = envelope.get("request");
    if request.get("schema").str() != Some(SCHEMA) {
        return Err("unsupported request schema".into());
    }
    match envelope.get("endpoint").str() {
        Some("/outcome") => return Ok(None),
        Some("/evaluate") => {}
        _ => return Err("unsupported endpoint".into()),
    }
    let decision = decide(request)?;
    // Keys in sorted order, as the Python starter writes them.
    let mut fields = Vec::new();
    if let Json::Obj(tie) = request.get("correlation") {
        if !tie.is_empty() {
            let reference = request.get("correlation").get("action_ref").str().unwrap_or("");
            let part = reference.get(7..19).ok_or("action_ref is too short")?;
            fields.push(format!("\"decision_id\": {}", quote(&format!("example-{}", part))));
        }
    }
    fields.push(format!("\"reason_codes\": [{}]", quote(decision.code)));
    let reasons: Vec<String> = decision.reasons.iter().map(|r| quote(r)).collect();
    fields.push(format!("\"reasons\": [{}]", reasons.join(", ")));
    if let Some(n) = decision.approvers {
        fields.push(format!("\"required_approvers\": {}", n));
    }
    fields.push(format!("\"schema\": {}", quote(SCHEMA)));
    fields.push(format!("\"verdict\": {}", quote(decision.verdict)));
    Ok(Some(format!("{{{}}}", fields.join(", "))))
}

fn main() {
    match run() {
        Ok(Some(line)) => println!("{}", line),
        Ok(None) => {}
        Err(error) => {
            eprintln!("adapter request error: {}", error);
            std::process::exit(1);
        }
    }
}
