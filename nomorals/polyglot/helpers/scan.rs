// nomorals.tool/1 helper (Rust): tool "scan_text", args {text}.
// STATUS: source-complete, NOT built/verified on hosts without rustc
// (see toolchain provision plan). No external crates: minimal JSON
// field extraction for this fixed contract shape; a production Rust
// helper should use serde_json. Build: rustc -O scan.rs -o polyglot-scan-rs
use std::collections::HashSet;
use std::io::Read;

fn field<'a>(s: &'a str, key: &str) -> Option<&'a str> {
    let pat = format!("\"{}\"", key);
    let i = s.find(&pat)? + pat.len();
    let rest = s[i..].trim_start_matches([':', ' ', '\t']);
    let rest = rest.strip_prefix('"')?;
    // contract ids/tools/text in tests contain no escaped quotes
    let end = rest.find('"')?;
    Some(&rest[..end])
}

fn main() {
    let mut input = String::new();
    std::io::stdin().read_to_string(&mut input).unwrap();
    let id = field(&input, "id").unwrap_or("");
    let tool = field(&input, "tool").unwrap_or("");
    if tool != "scan_text" {
        println!("{{\"contract\":\"nomorals.tool/1\",\"id\":\"{}\",\"ok\":false,\"error\":{{\"code\":\"unknown_tool\",\"message\":\"{}\"}},\"impl\":{{\"language\":\"rust\",\"name\":\"polyglot-scan\"}}}}", id, tool);
        return;
    }
    let text = field(&input, "text").unwrap_or("");
    let bytes = text.as_bytes();
    let (mut tokens, mut checksum, mut maxlen) = (0u64, 0u64, 0usize);
    let mut uniq: HashSet<u64> = HashSet::new();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_' {
            let start = i;
            let mut h: u64 = 1469598103934665603;
            while i < bytes.len() && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
                h = (h ^ bytes[i].to_ascii_lowercase() as u64).wrapping_mul(1099511628211);
                i += 1;
            }
            tokens += 1;
            checksum = checksum.wrapping_add(h);
            uniq.insert(if h == 0 { 1 } else { h });
            maxlen = maxlen.max(i - start);
        } else {
            i += 1;
        }
    }
    let mut lines = bytes.iter().filter(|&&b| b == b'\n').count();
    if !bytes.is_empty() && bytes[bytes.len() - 1] != b'\n' {
        lines += 1;
    }
    println!("{{\"contract\":\"nomorals.tool/1\",\"id\":\"{}\",\"ok\":true,\"result\":{{\"tokens\":{},\"unique_tokens\":{},\"checksum\":\"{}\",\"lines\":{},\"nbytes\":{},\"max_token_len\":{}}},\"impl\":{{\"language\":\"rust\",\"name\":\"polyglot-scan\"}}}}",
        id, tokens, uniq.len(), checksum, lines, bytes.len(), maxlen);
}
