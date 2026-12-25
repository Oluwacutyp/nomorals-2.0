"""decoder — the Universal Decoder as a tool.

One tool, three modes:
* ``analyze`` (default) — full forensic report: best decode chain, every
  successful decoder, entropy/charset/magic, hash identification +
  known-secret match, token-pattern detection, cookie parsing, JWT decode.
* ``decode`` — just the winning chain's output (for piping).
* ``decoders`` — list the engine's registered decoders.

Accepts a raw string or a workspace file path (text or binary — gzip,
zlib, images and other binary formats are handled).  Fully offline:
nothing is transmitted, ever.

    decoder(data="cGFzc3dvcmQ=")                    → password
    decoder(path="downloads/blob", mode="analyze")   → forensics report
    decoder(mode="decoders")                         → engine inventory
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.decoder import (DECODERS, MATERIALIZE_LIMIT, StagedOutput,
                                materialize_limit,
                            analyze, analyze_path, decode_any,
                            identify_hash, identify_magic,
                            known_hash_lookup, known_hash_lookup_chained,
                            learn_hash, min_free_disk_bytes,
                            owner_ceiling_bytes, quarantine_budget_bytes,
                            save_report)
from ..core.errors import ToolError
from ..core.policy import Capability


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in (
        "1", "true", "yes", "on")


def auto_crack_default() -> bool:
    """The owner's standing auto-crack setting (D1).

    ``analyze`` used to attack every identified unknown hash on its
    own — bounded, but uninvited, and nothing in the decoder was
    owner-gated.  The attack is now opt-in: the explicit
    ``mode="crack"`` path and an explicit ``auto_crack=True`` keep
    exactly their old power and bounds; the DEFAULT comes from the
    owner's ``NM_DECODER_AUTO_CRACK`` env setting and is OFF when
    unset.
    """
    return _env_flag("NM_DECODER_AUTO_CRACK")


#: The decoder's limits, stated on every surface (D1).  Every clause
#: is a property of the code, pinned by
#: tests/test_d1921d1_decoder_quarantine.py — if a property changes,
#: a pin fails and this text must change with it.  No clause claims
#: a scan: quarantine means inert + provenance-recorded +
#: unverified, never "safe".
_DECODER_LIMITS_TEXT = (
    "decoder limits: decoded content is never executed or opened "
    "— handled as inert data only · binary decodes are quarantined "
    "in the artifact store (provenance-recorded, unscanned, "
    "unverified — quarantine is not a safety certification) and "
    "leave it only through an explicit owner action · file inputs "
    "are streamed whole — no byte cap, no truncation · pasted text "
    f"is materialized in memory up to {MATERIALIZE_LIMIT:,} bytes "
    "(past that it is refused with the numbers — a file input does "
    "the same job streamed) · decode chains capped at depth 6 · "
    "hash auto-attack is off unless explicitly requested (bounded "
    "at 800,000 candidates when on); mode=crack is the explicit "
    "attack path"
)


def decoder_limits() -> dict[str, Any]:
    """The limits record every decoder surface carries (D1)."""
    ceiling = owner_ceiling_bytes()
    floor = min_free_disk_bytes()
    if ceiling is not None:
        decompression_clause = (
            f" · decompressed output is capped at {ceiling:,} bytes "
            "in total per decode by the owner's "
            "NM_DECODER_MAX_DECOMPRESSED_BYTES setting — a "
            "compressed stream that crosses it is refused whole and "
            "named on the report, never silently truncated")
    else:
        decompression_clause = (
            " · decompressed output streams to disk staging with "
            "no fixed byte ceiling — it stops only at the owner's "
            "NM_DECODER_MAX_DECOMPRESSED_BYTES ceiling when set, "
            f"or when free disk would fall below the {floor:,}-byte "
            "reserve; a stop is refused whole and named on the "
            "report with its numbers, never silently truncated")
    return {
        "text": _DECODER_LIMITS_TEXT + decompression_clause + (
            f" · quarantined decodes are reclaimed oldest-first "
            f"beyond a {quarantine_budget_bytes():,}-byte budget "
            "(owner-kept and referenced artifacts exempt; every "
            "eviction is recorded on the artifact record)"),
        "executes_decoded_content": False,
        "binary_storage": "artifact-quarantine",
        "scanned": False,
        "verification_state": "unverified",
        "max_materialized_input_bytes": materialize_limit(),
        "file_input_bytes": None,
        "max_chain_depth": 6,
        "max_decompressed_bytes": ceiling,
        "min_free_disk_bytes": floor,
        "quarantine_budget_bytes": quarantine_budget_bytes(),
        "auto_crack_default": auto_crack_default(),
        "auto_crack_max_candidates": 800_000,
        "caller_gating": (
            "the tool registry cannot identify the chat caller; "
            "gating lives at the chat layer (/decode file: reads, "
            "the decode archive and binary saves are owner-only) "
            "and in capability grants"),
    }


def _summarize(report: Any) -> str:
    """One-paragraph human summary of a report (for chat replies)."""
    bits: list[str] = []
    if report.best:
        chain = " → ".join(str(c) for c in report.best["chain"])
        out = report.best["output"]
        if isinstance(out, StagedOutput):
            bits.append(f"decodes as {chain} "
                        f"({'text' if out.is_text else 'file'}: "
                        f"{out.magic or 'binary'}, {out.size} bytes, "
                        "staged to disk)")
            out = None
        if isinstance(out, (bytes, bytearray)):
            bits.append(f"decodes as {' → '.join(str(c) for c in report.best['chain'])} "
                        f"(file: {identify_magic(bytes(out)) or 'binary'}, "
                        f"{len(out)} bytes)")
            out = None
        if out is not None and isinstance(out, str):
            shown = out if len(out) <= 120 else out[:120] + " …"
            bits.append(f"decodes as {chain}: {shown!r}")
        elif isinstance(out, dict):
            if "magic" in out:
                bits.append(f"decodes as {chain} (file: {out['magic']}, "
                            f"{out.get('bytes')} bytes)")
            elif "label" in out:
                bits.append(f"decodes as {chain} ({out['label']})")
            elif "columns" in out:
                bits.append(f"table: {out['row_count']} rows × "
                            f"{len(out['columns'])} cols "
                            f"({', '.join(out['columns'][:6])})")
            elif "parts" in out:
                names = [p.get("filename") for p in out["parts"]
                         if p.get("filename")]
                bits.append(f"MIME message with parts: {names or 'body'}")
            elif "header" in out:
                bits.append(f"JWT: alg={out['header'].get('alg')} "
                            f"signed={out['signed']} "
                            f"claims={list(out['payload'])[:6]}")
            else:
                bits.append(f"structured decode via {chain}")
        elif out is not None:
            bits.append(f"decodes as {chain}")
    if report.hash:
        if report.hash.get("known"):
            k = report.hash["known"]
            bits.append(f"hash match: {k['algorithm']} of {k['plaintext']!r}")
        else:
            bits.append("hash: " + "/".join(report.hash["candidates"]))
    for t in report.tokens[:4]:
        bits.append(f"token: {t['label']} ({t['sample']})")
    if report.cookies:
        names = [c["name"] for c in report.cookies if "name" in c]
        flags = [c["flag"] for c in report.cookies if "flag" in c]
        bits.append("cookies: " + ", ".join(names[:6])
                    + (f" [flags: {', '.join(flags[:5])}]" if flags else ""))
    if report.jwt and report.jwt.get("warnings"):
        bits.append("JWT warnings: " + "; ".join(report.jwt["warnings"]))
    for refusal in getattr(report, "refusals", None) or []:
        bits.append("refused: " + str(
            refusal.get("detail") or refusal.get("reason", "")))
    f = report.forensics
    bits.append(f"({f['bytes']} bytes, entropy {f['entropy']}, "
                f"charset {f['charset']}"
                + (f", magic {f['magic']}" if f.get("magic") else "") + ")")
    return " ".join(bits) if bits else "nothing decodable found"


#: algorithms the auto-attack will attempt on its own (bounded, quiet)
_AUTO_CRACKABLE = ("md5", "sha1", "sha256", "sha512", "crc32", "ntlm")


#: bounded pass plan for the auto-attack: (label, charset, min_len, max_len,
#: candidates, markov).  Each pass runs hybrid (corpus + rules + the
#: charset's brute force) but charset passes SKIP Markov: a digits pass
#: spending its budget on Markov word-shapes never reaches the PIN space,
#: yet its wordlist phase still catches corpus+rule words (hunter2+1).
#: The final bare hybrid pass owns the full Markov budget.  First hit wins.
_AUTO_PASSES: tuple[tuple[str, str, int, int, int, bool], ...] = (
    ("digits", "0123456789", 3, 8, 120_000, False),
    ("lowercase", "abcdefghijklmnopqrstuvwxyz", 3, 4, 480_000, False),
    ("hybrid", "", 1, 6, 200_000, True),
)


def auto_attack(
    digest: str,
    *,
    algo: str = "",
    charset: str = "",
    min_len: int = 1,
    max_len: int = 6,
    max_candidates: int = 800_000,
    db: Any = None,
) -> dict[str, Any]:
    """Identify → known-secrets → (if unknown) bounded multi-pass crack.

    This is the "auto attack": a digest is never left sitting at
    "candidates: md5/sha1" when a few hundred thousand candidates can settle
    it.  Passes run digits-only, then lowercase, then the hybrid wordlist/
    markov engine — each bounded, first hit wins, whole thing capped at
    ``max_candidates`` total so an interactive call stays fast.  The full
    ``hashcrack`` engine is one flag away for bigger jobs.
    """
    from .hashcrack import crack_hash

    digest = (digest or "").strip()
    candidates = identify_hash(digest)
    out: dict[str, Any] = {"digest": digest, "candidates": candidates}
    if not candidates:
        out["cracked"] = False
        out["note"] = "does not look like a crackable digest"
        return out
    builtin = known_hash_lookup(digest)
    known = builtin if builtin is not None else \
        known_hash_lookup_chained(db, digest)
    if known:
        out["cracked"] = True
        out["plaintext"] = known["plaintext"]
        out["algorithm"] = known["algorithm"]
        out["via"] = "known-secrets"
        out["known_source"] = "built-in" if builtin is not None else "learned"
        return out
    algo = algo or next((c for c in candidates if c in _AUTO_CRACKABLE), "")
    if not algo:
        out["cracked"] = False
        out["note"] = (f"algorithm {candidates[0]} is not auto-crackable "
                       "here — use the hashcrack engine directly")
        return out

    # explicit charset/length → single pass exactly as asked
    if charset:
        passes = (("custom", charset, min_len, max_len,
                   min(int(max_candidates), 2_000_000), False),)
    else:
        passes = _AUTO_PASSES

    total_tested = 0
    total_secs = 0.0
    for label, pcharset, pmin, pmax, pcap, pmarkov in passes:
        if total_tested >= max_candidates:
            break
        room = max_candidates - total_tested
        try:
            result = crack_hash(digest, algo=algo, charset=pcharset,
                                min_len=pmin, max_len=pmax,
                                max_candidates=min(pcap, room),
                                use_markov=pmarkov)
        except Exception as exc:  # noqa: BLE001
            out.setdefault("pass_errors", []).append(f"{label}: {exc}")
            continue
        d = result.as_dict()
        total_tested += d["tested"]
        total_secs += d["elapsed"]
        found = result.found.get(digest)
        out["passes"] = out.get("passes", [])
        out["passes"].append({"pass": label, "tested": d["tested"],
                              "seconds": d["elapsed"], "found": bool(found),
                              "backend": d["backend"]})
        if found:
            out.update({
                "cracked": True,
                "algorithm": algo,
                "plaintext": found,
                "via": f"live-crack:{label}",
                "tested": total_tested,
                "seconds": round(total_secs, 3),
            })
            # chain: persist this solve so the next sighting is instant
            if db is not None:
                out["learned"] = learn_hash(
                    db, digest, found, algorithm=algo,
                    source=f"auto-attack:{label}")
            return out
    out.update({
        "cracked": False,
        "algorithm": algo,
        "plaintext": None,
        "via": "not-found",
        "tested": total_tested,
        "seconds": round(total_secs, 3),
        "note": (f"no match in {total_tested:,} candidates across "
                 f"{len(out.get('passes', []))} passes "
                 f"({round(total_secs, 1)}s) — widen with the hashcrack tool "
                 "(--max-len / --charset / --mode wordlist)"),
    })
    return out


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "decoder",
        description=(
            "Universal decoder: identify + decode almost anything — base64/"
            "hex/base32/base58/binary/rot13/atbash/url/entities/escapes/"
            "morse/leet (incl. nested chains), JSON/YAML/CSV/INI/key-value/"
            "MIME/PEM/JWT/gzip, hash identification with known-secret match, "
            "cookie parsing, API-token detection, entropy + file-magic "
            "forensics. Pass data= (string) or path= (workspace file, text "
            "or binary). mode: analyze (default) | decode | decoders | "
            "crack (digest → identify → known secrets → bounded live "
            "crack). analyze never auto-attacks a hash unless "
            "auto_crack=True is passed explicitly (owner default: "
            "NM_DECODER_AUTO_CRACK, off when unset)."
        ),
        capability=Capability.FS_READ,
    )
    def decoder(data: str = "", *, path: str = "",
                mode: str = "analyze", max_depth: int = 3,
                auto_crack: bool | None = None, algo: str = "",
                charset: str = "", min_len: int = 1, max_len: int = 6,
                max_candidates: int = 800_000) -> dict[str, Any]:
        if mode == "decoders":
            return {
                "decoders": [
                    {"name": d.name, "description": d.description}
                    for d in DECODERS
                ],
                "count": len(DECODERS),
                "limits": decoder_limits(),
            }
        if not data and not path:
            raise ToolError("decoder needs data= (string) or path= (file)")
        max_depth = max(1, min(int(max_depth or 3), 6))
        want_auto_crack = (auto_crack_default() if auto_crack is None
                           else bool(auto_crack))

        db = getattr(context, "db", None)
        if mode == "crack":
            if not data:
                raise ToolError("decoder crack needs the digest in data=")
            cracked = auto_attack(data, algo=algo, charset=charset,
                                  db=db,
                                  min_len=min_len, max_len=max_len,
                                  max_candidates=max_candidates)
            cracked["limits"] = decoder_limits()
            return cracked

        if path:
            from .filesystem import safe_path

            target = safe_path(context, path, must_exist=True)
            # files stream whole (analyze_path): no byte cap, no
            # truncation — the archive keeps a bounded head sample
            # of the input text, as it always has.
            report = analyze_path(target, max_depth=max_depth)
            with open(target, "rb") as fh:
                input_text = fh.read(2_000_000).decode("utf-8", "ignore")
        else:
            if isinstance(data, str) and materialize_limit() > 0 and len(data) > materialize_limit():
                raise ToolError(
                    f"decoder data= input is {len(data):,} bytes — "
                    f"pasted text is materialized in memory up to "
                    f"{materialize_limit():,} bytes; pass the content "
                    "as a file via path= instead (files stream "
                    "without a byte cap)")
            report = analyze(data, max_depth=max_depth)
            input_text = data

        # report archive: every decode is queryable later (nm decoder history)
        report_id = save_report(db, report, source=f"decoder:{mode}",
                                kind=mode, input_text=input_text)

        out: dict[str, Any] = {"report": report.to_dict(),
                               "summary": _summarize(report),
                               "limits": decoder_limits()}
        if report_id:
            out["report_id"] = report_id
        if mode == "decode":
            out["decoded"] = (report.best or {}).get("output")
        elif path:
            out["path"] = str(target)
            out["truncated"] = False
            if report.forensics.get("input_mode"):
                out["input_mode"] = report.forensics["input_mode"]

        # OSINT feed: successful decodes map cookies/JWTs into the
        # identity graph as person + domain entities (fail-soft —
        # enrichment, never a failure; crack mode never gets here).
        try:
            from ..agents.osint_graph import IdentityGraph

            best_name = getattr(report.best, "name", None) or "analyze"
            osint = IdentityGraph(context).ingest_decoder_findings(
                report, source=f"decoder:{best_name}")
            if osint["persons_found"] or osint["domains_found"]:
                out["osint"] = osint
        except Exception:  # noqa: BLE001
            pass

        # auto-attack: an identified, unknown digest gets a bounded
        # live-crack attempt before the report is returned — only
        # when explicitly requested (auto_crack=True) or the owner's
        # NM_DECODER_AUTO_CRACK setting enables it (D1: default OFF)
        hinfo = report.hash
        if want_auto_crack and hinfo and not hinfo.get("known"):
            digest = (input_text or "").strip()
            if identify_hash(digest):
                try:
                    out["auto_crack"] = auto_attack(
                        digest, algo=algo, charset=charset, db=db,
                        min_len=min_len, max_len=max_len,
                        max_candidates=max_candidates)
                except Exception as exc:  # noqa: BLE001
                    out["auto_crack"] = {"cracked": False,
                                         "note": f"auto-attack failed: {exc}"}
        return out

    @registry.register(
        "identify_hash",
        description=(
            "Identify a hash/digest by shape (md5/sha1/sha256/sha512/bcrypt/"
            "argon2/NTLM/CRC32/…) and match it against the built-in "
            "common-secrets table."
        ),
        capability=Capability.FS_READ,
    )
    def identify_hash_tool(digest: str) -> dict[str, Any]:
        digest = (digest or "").strip()
        if not digest:
            raise ToolError("identify_hash needs the digest string")
        candidates = identify_hash(digest)
        if not candidates:
            return {"digest": digest, "candidates": [], "known": None,
                    "note": "does not look like a hash digest"}
        return {"digest": digest, "candidates": candidates,
                "known": known_hash_lookup_chained(
                    getattr(context, "db", None), digest)}

# --- Wave 137: composed parity query ---
DECODER_QUERY_ACTIONS = ("status", "home", "decoders", "limits",
                         "identify", "analyze", "decode", "crack")
_DQ_SOURCE = "local universal decoder organ (offline; decoded content handled as inert data, never executed)"

def _dq_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _DQ_SOURCE}

def decoder_query(action="status", *, data="", path="", context=None,
                  limit=20, offset=0, max_depth=3, auto_crack=None,
                  algo="", charset="", min_len=1, max_len=6,
                  max_candidates=800_000):
    """Composed surface over the decoder organ exactly (analyze /
    analyze_path / identify_hash / auto_attack); validation before
    any file or engine touch, no second decoder, no archive or
    OSINT side effects — those stay with the brain tool."""
    action = str(action or "status").strip().lower()
    if action not in DECODER_QUERY_ACTIONS:
        return _dq_err(f"unknown decoder action {action!r} — one of "
                       f"{', '.join(DECODER_QUERY_ACTIONS)}", action=action)
    for n, v in (("limit", limit), ("offset", offset),
                 ("max_depth", max_depth), ("min_len", min_len),
                 ("max_len", max_len), ("max_candidates", max_candidates)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _dq_err(f"{n} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _dq_err("limit must be >= 1 and offset >= 0", action=action)
    if not 1 <= max_depth <= 6:
        return _dq_err("max_depth must be 1..6 (the organ's chain cap)",
                       action=action)
    if min_len < 1 or max_len < min_len or max_candidates < 1:
        return _dq_err("need 1 <= min_len <= max_len and max_candidates >= 1",
                       action=action)
    if auto_crack is not None and not isinstance(auto_crack, bool):
        return _dq_err("auto_crack must be true or false", action=action)
    for n, v in (("data", data), ("path", path), ("algo", algo),
                 ("charset", charset)):
        if v is not None and not isinstance(v, str):
            return _dq_err(f"{n} must be a string", action=action)
    data, path = data or "", (path or "").strip()
    base = {"ok": True, "action": action,
            "actions": list(DECODER_QUERY_ACTIONS), "source": _DQ_SOURCE,
            "limits": decoder_limits()}
    if action in ("status", "home"):
        return {**base, "decoder_count": len(DECODERS),
                "decoders": [d.name for d in DECODERS],
                "note": "paste anything encoded, or give a workspace file; "
                        "analyze explains, decode returns the winning chain, "
                        "identify names a hash, crack attacks it explicitly"}
    if action == "limits":
        return base
    if action == "decoders":
        rows = [{"name": d.name, "description": d.description}
                for d in DECODERS]
        page = rows[offset:offset + limit]
        return {**base, "decoders": page, "count": len(page),
                "total": len(rows), "has_more": offset + len(page) < len(rows)}
    if action == "identify":
        digest = data.strip()
        if not digest:
            return _dq_err("identify needs the digest in data", action=action)
        candidates = identify_hash(digest)
        db = getattr(context, "db", None) if context is not None else None
        return {**base, "digest": digest, "candidates": candidates,
                "known": (known_hash_lookup_chained(db, digest)
                          if candidates else None),
                "note": None if candidates else "does not look like a hash digest"}
    if action == "crack":
        if not data.strip():
            return _dq_err("crack needs the digest in data", action=action)
        db = getattr(context, "db", None) if context is not None else None
        out = auto_attack(data, algo=algo or "", charset=charset or "",
                          min_len=min_len, max_len=max_len,
                          max_candidates=max_candidates, db=db)
        return {**base, **out}
    # analyze / decode
    if bool(data) == bool(path):
        return _dq_err("give exactly one of data or path", action=action)
    if path:
        from pathlib import Path as _P
        p = _P(path)
        ws = None
        try:
            ws = context.settings.workspace_dir
        except Exception:  # noqa: BLE001
            ws = None
        if ws:
            root = _P(ws).resolve()
            cand = (p if p.is_absolute() else root / p).resolve()
            if root != cand and root not in cand.parents:
                return _dq_err("path escapes the workspace", action=action)
            p = cand
        if not p.exists() or not p.is_file():
            return _dq_err(f"no such file: {path}", kind="not_found",
                           action=action)
        report = analyze_path(p, max_depth=max_depth)
        input_text = ""
    else:
        cap = materialize_limit()
        if cap > 0 and len(data) > cap:
            return _dq_err(
                f"data is {len(data):,} bytes — pasted text materializes "
                f"up to {cap:,} bytes; pass it as a workspace file via "
                "path instead (files stream with no byte cap)",
                action=action)
        report = analyze(data, max_depth=max_depth)
        input_text = data
    out = {**base, "report": report.to_dict(),
           "summary": _summarize(report)}
    if path:
        out["path"] = str(p)
    if action == "decode":
        best = report.best or {}
        out["decoded"] = best.get("output")
        out["chain"] = best.get("chain") or []
        if not best:
            out["note"] = "nothing decodable found"
    want_auto = (auto_crack_default() if auto_crack is None
                 else auto_crack)
    hinfo = report.hash
    if want_auto and hinfo and not hinfo.get("known") and input_text:
        digest = input_text.strip()
        if identify_hash(digest):
            db = getattr(context, "db", None) if context is not None else None
            try:
                out["auto_crack"] = auto_attack(
                    digest, algo=algo or "", charset=charset or "",
                    min_len=min_len, max_len=max_len,
                    max_candidates=max_candidates, db=db)
            except Exception as exc:  # noqa: BLE001
                out["auto_crack"] = {"cracked": False,
                                     "note": f"auto-attack failed: {exc}"}
    return out

def format_decoder_query(out):
    if not out.get("ok"):
        return f"Decoder: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("status", "home"):
        return (f"Decoder: {out['decoder_count']} decoders offline — "
                + ", ".join(out["decoders"][:8]) + ", …")
    if a == "limits":
        return out["limits"]["text"]
    if a == "decoders":
        return "\n".join(f"{r['name']}: {r['description']}"
                         for r in out["decoders"])
    if a == "identify":
        if not out["candidates"]:
            return f"{out['digest']}: not a hash digest"
        known = out.get("known")
        tail = (f" — known: {known['algorithm']} of "
                f"{known['plaintext']!r}") if known else ""
        return f"{out['digest']}: {'/'.join(out['candidates'])}{tail}"
    if a == "crack":
        if out.get("cracked"):
            return (f"Cracked ({out.get('algorithm')} via "
                    f"{out.get('via')}): {out.get('plaintext')!r}")
        return out.get("note") or "not cracked"
    if a == "decode" and out.get("decoded") is not None:
        return f"{' → '.join(out.get('chain') or [])}: {out['decoded']!r}"
    return out.get("summary") or "nothing decodable found"
