"""A small, real HTTP reverse proxy used by ``AppBuilder.deploy``.

It is launched as a **detached subprocess** (``python -m
nomorals.builders_proxy``) so the public URL keeps living after the CLI
turn exits.  It forwards every request to the app's own server, optionally
under a path prefix and behind a domain name — the same behaviour a
reverse proxy (nginx/Caddy) would give you, in pure stdlib.

    python -m nomorals.builders_proxy --backend 127.0.0.1:8002 \
        --listen 0.0.0.0:9000 [--prefix /myapp] [--domain example.com] \
        [--tls [--cert C --key K]]

``--tls`` serves HTTPS.  With no ``--cert/--key`` a self-signed
certificate is generated on the fly (``cryptography`` when installed,
else the ``openssl`` binary) and cached next to the app so restarts
reuse the same identity — the honest way to give a deployment a TLS
terminator without a public CA.

The corporation around these verbs — route table / multi-backend
dispatch, circuit breaker + backend pool, supervisor with restart
backoff, deployment state store (schema/migration/quarantine),
parallel health/TLS probes on profile-aware lanes, metrics,
department learning (success AND failure) and the standalone
proof — lives in ``nomorals.builders_proxy.department``
(``python -m nomorals.builders_proxy demo|doctor|health|json``;
the ``--listen/--backend`` proxy launch above is unchanged).
This package ``__init__`` keeps the original module surface
exactly, so ``import nomorals.builders_proxy`` and the detached
subprocess contract are unchanged.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import http.client
import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

__all__ = ["ReverseProxyHandler", "run", "main", "ensure_self_signed_cert"]

#: response headers we never forward verbatim (hop-by-hop / recomputed)
_HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate",
    "proxy-authorization", "te", "trailers", "upgrade",
    "transfer-encoding", "content-length",
}


def _record(action: str, success: bool, *, detail: str = "",
            latency_ms: float | None = None) -> None:
    """Department-learning hook: success AND failure, true labels.

    Lazy + fail-open — learning/metrics never break proxying.  The
    corporation organ (``.department``) owns the local ledger, the
    shared ``core.department_learning.record_outcome`` call, and
    per-action rate limiting so a hot proxy lane cannot flood it.
    """
    try:
        from .department import record_outcome

        record_outcome(action, success, detail=detail,
                       latency_ms=latency_ms)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


def _split(spec: str, default_port: int) -> tuple[str, int]:
    host, _, port = spec.rpartition(":")
    if not host:
        host, port = spec, default_port
    try:
        return host, int(port or default_port)
    except ValueError:
        return host, default_port


# ── TLS (wave 77) ───────────────────────────────────────────────────────────
def _ensure_self_signed_cert_impl(cert_path: str, key_path: str,
                            common_name: str = "localhost",
                            days: int = 825) -> tuple[str, str]:
    """Make sure ``cert_path``/``key_path`` hold a usable self-signed pair.

    Reuses an existing pair when the files are present; otherwise
    generates one — preferring the ``cryptography`` package (pure Python,
    no external binary) and falling back to the ``openssl`` CLI.  The
    certificate carries the domain as CN + SAN so browsers name-check it
    (they will still flag it self-signed — that is the honest state of a
    locally-issued identity, and clients verify with ``verify_tls=False``).

    Returns ``(cert_path, key_path)``.  Raises RuntimeError when neither
    generator is available — no fake TLS, no silent downgrade.
    """
    if os.path.exists(cert_path) and os.path.exists(key_path):
        return cert_path, key_path
    os.makedirs(os.path.dirname(os.path.abspath(cert_path)), exist_ok=True)
    _cn = common_name or "localhost"
    crypto_err = ""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, _cn),
        ])
        now = _dt.datetime.now(_dt.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - _dt.timedelta(days=1))
            .not_valid_after(now + _dt.timedelta(days=days))
            .add_extension(
                x509.SubjectAlternativeName(
                    [x509.DNSName(_cn), x509.DNSName("localhost")]),
                critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None),
                           critical=True)
            .sign(key, hashes.SHA256())
        )
        with open(key_path, "wb") as fh:
            fh.write(key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption()))
        with open(cert_path, "wb") as fh:
            fh.write(cert.public_bytes(serialization.Encoding.PEM))
        return cert_path, key_path
    except ImportError:  # noqa: E103 - cryptography optional, openssl fallback follows
        pass
    except Exception as exc:  # noqa: BLE001 — fall through to openssl
        crypto_err = str(exc)
    # openssl fallback
    try:
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048",
             "-keyout", key_path, "-out", cert_path, "-days", str(days),
             "-nodes", "-subj", f"/CN={_cn}",
             "-addext", f"subjectAltName=DNS:{_cn},DNS:localhost"],
            check=True, capture_output=True, timeout=60)
        return cert_path, key_path
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        detail = f"; cryptography: {crypto_err}" if crypto_err else ""
        raise RuntimeError(
            "could not generate a self-signed certificate: neither the "
            f"'cryptography' package nor the 'openssl' binary is usable "
            f"({exc}{detail}). Install one (pip install cryptography) or "
            "pass --cert/--key to the proxy.")



def ensure_self_signed_cert(cert_path: str, key_path: str,
                            common_name: str = "localhost",
                            days: int = 825) -> tuple[str, str]:
    """``_ensure_self_signed_cert_impl`` + department learning.

    Success AND failure record under true labels; the generation
    contract (reuse / cryptography / openssl / loud RuntimeError)
    is unchanged.
    """
    started = time.perf_counter()
    try:
        out = _ensure_self_signed_cert_impl(
            cert_path, key_path, common_name=common_name, days=days)
    except Exception as exc:
        _record("ensure_self_signed_cert", False,
                detail=f"errored: {type(exc).__name__}: {exc}",
                latency_ms=(time.perf_counter() - started) * 1000)
        raise
    _record("ensure_self_signed_cert", True, detail=f"cn={common_name}",
            latency_ms=(time.perf_counter() - started) * 1000)
    return out


class ReverseProxyHandler(BaseHTTPRequestHandler):
    """Per-connection reverse-proxy handler (threaded server).

    Forwards to the configured backend with prefix stripping,
    Host/Location rewriting, hop-by-hop header removal and
    idempotent retry with backoff; records every outcome.
    """

    protocol_version = "HTTP/1.1"
    server_version = "NoMoralsProxy/1.0"

    # configured on the server instance
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    prefix: str = ""          # e.g. "/myapp" — stripped before forwarding
    domain: str = ""          # when set, the public domain (Host rewrite)
    backend_timeout: float = 120.0
    # Idempotent-method retry with backoff (recovery specialist).
    # Default 0 preserves the historic single-attempt behaviour
    # exactly; a deployment opts in via run(retries=)/--retries.
    retries: int = 0
    retry_backoff_s: float = 0.25

    # ── plumbing ─────────────────────────────────────────────────────────
    def _target_path(self) -> str:
        path = self.path
        if self.prefix and (path == self.prefix or
                            path.startswith(self.prefix + "/")):
            path = path[len(self.prefix):] or "/"
        return path

    def _forward_headers(self) -> dict[str, str]:
        fwd: dict[str, str] = {}
        for key, val in self.headers.items():
            lk = key.lower()
            if lk in _HOP_HEADERS:
                continue
            if lk == "host":
                continue
            fwd[key] = val
        # rewrite Host so the backend sees the domain it is "behind"
        if self.domain:
            fwd["Host"] = self.domain
        return fwd

    def _read_body(self) -> bytes:
        length = self.headers.get("Content-Length")
        try:
            n = int(length) if length else 0
        except ValueError:
            n = 0
        if n <= 0:
            return b""
        return self.rfile.read(n)

    @staticmethod
    def _rewrite_location(val: str, public_base: str) -> str:
        """Point backend redirects at the public origin when we know it."""
        if not public_base or not val:
            return val
        v = val.strip()
        if v.startswith("/"):            # relative → public base + path
            return public_base + (v if v.startswith("/") else "/" + v)
        if v.startswith(("http://", "https://")):
            host = v.split("://", 1)[1].split("/", 1)[0]
            if host in ("127.0.0.1", "localhost") or ":" in host and \
                    host.rsplit(":", 1)[1].isdigit():
                return public_base + ("/" + v.split("/", 3)[3]
                                      if len(v.split("/", 3)) > 3 else "")
        return val

    _IDEMPOTENT = frozenset(
        {"GET", "HEAD", "OPTIONS", "PUT", "DELETE", "TRACE"})

    def _do(self) -> None:
        method = self.command
        target_path = self._target_path()
        body = self._read_body()
        headers = self._forward_headers()
        started = time.perf_counter()
        attempts = 1 + (max(0, int(self.retries))
                        if method in self._IDEMPOTENT else 0)
        for attempt in range(attempts):
            conn = None
            try:
                conn = http.client.HTTPConnection(
                    self.backend_host, self.backend_port,
                    timeout=self.backend_timeout)
                conn.request(method, target_path, body=body,
                             headers=headers)
                resp = conn.getresponse()
                payload = resp.read()  # http.client decodes chunked for us
                self._proxy_status = resp.status
                self.send_response(resp.status, resp.reason)
                public_base = ""
                if self.domain:
                    public_base = ("https" if self.headers.get(
                        "X-Forwarded-Proto") == "https" else "http") \
                        + "://" + self.domain + self.prefix
                for key, val in resp.getheaders():
                    lk = key.lower()
                    if lk in _HOP_HEADERS:
                        continue
                    if lk == "location" and resp.status in (301, 302, 303,
                                                             307, 308):
                        val = self._rewrite_location(val, public_base)
                    self.send_header(key, val)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if method != "HEAD" and payload:
                    self.wfile.write(payload)
            except (ConnectionRefusedError, OSError) as exc:
                self._proxy_ok = False
                if attempt + 1 < attempts:
                    # Recovery: idempotent retry with backoff; the
                    # client sees one request, never a starved lane.
                    _record("proxy_retry", False,
                            detail=f"{method} attempt={attempt + 1} "
                                   f"errored: {exc}")
                    time.sleep(self.retry_backoff_s * (2 ** attempt))
                    continue
                self._proxy_status = 502
                _record("proxy_request", False,
                        detail=f"{method} {target_path} "
                               f"backend unavailable: {exc}",
                        latency_ms=(time.perf_counter() - started) * 1000)
                self.send_error(502, f"backend unavailable: {exc}")
            except Exception as exc:  # noqa: BLE001 — never kill the thread
                self._proxy_ok = False
                _record("proxy_request", False,
                        detail=f"{method} {target_path} "
                               f"errored: {type(exc).__name__}: {exc}",
                        latency_ms=(time.perf_counter() - started) * 1000)
                try:
                    self.send_error(502, f"proxy error: {exc}")
                except Exception:  # noqa: BLE001
                    pass
            else:
                self._proxy_ok = True
                _record("proxy_request", True,
                        detail=f"{method} {target_path} -> {resp.status}",
                        latency_ms=(time.perf_counter() - started) * 1000)
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001
                        pass
            return

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = \
        _do

    def log_message(self, fmt, *args):  # noqa: N802 — keep it quiet
        pass


def _make_handler(backend_host: str, backend_port: int, prefix: str,
                  domain: str, *, backend_timeout: float = 120.0,
                  retries: int = 0, retry_backoff_s: float = 0.25):
    # (a class body can't see the enclosing function's locals, so the
    # configured values are assigned on the subclass afterwards)
    class _Handler(ReverseProxyHandler):
        pass

    _Handler.backend_host = backend_host
    _Handler.backend_port = backend_port
    _Handler.prefix = prefix
    _Handler.domain = domain
    _Handler.backend_timeout = backend_timeout
    _Handler.retries = retries
    _Handler.retry_backoff_s = retry_backoff_s
    return _Handler


def run(listen_host: str, listen_port: int, backend_host: str,
        backend_port: int, prefix: str = "", domain: str = "",
        tls: bool = False, cert: str = "", key: str = "",
        backend_timeout: float = 120.0, retries: int = 0,
        retry_backoff_s: float = 0.25):
    """Blocking proxy serve (used by the detached subprocess).

    With ``tls`` the listener terminates TLS: the supplied (or a
    generated self-signed) certificate/key are loaded into an
    ``ssl.SSLContext`` and wrapped over the server socket, so every
    connection is HTTPS to the backend's plain HTTP.
    """
    import ssl as _ssl

    prefix = "/" + prefix.strip("/") if prefix.strip("/") else ""
    handler = _make_handler(backend_host, backend_port, prefix, domain,
                            backend_timeout=backend_timeout,
                            retries=retries,
                            retry_backoff_s=retry_backoff_s)
    httpd = ThreadingHTTPServer((listen_host, listen_port), handler)
    httpd.daemon_threads = True
    scheme = "http"
    cert_used = ""
    if tls:
        # resolve the cert/key (generating a self-signed pair when missing)
        if not cert or not key:
            cert_dir = os.path.join(
                os.path.expanduser("~"), ".nomorals", "tls")
            tag = (domain or listen_host or "localhost").strip("/.") \
                .replace(":", "_") or "localhost"
            cert = cert or os.path.join(cert_dir, f"{tag}.crt")
            key = key or os.path.join(cert_dir, f"{tag}.key")
        cert, key = ensure_self_signed_cert(cert, key,
                                            common_name=domain or "localhost")
        ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=cert, keyfile=key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"
        cert_used = cert
    # announce for the supervisor to health-check
    print(json.dumps({"proxy": "ready", "listen": listen_host,
                      "port": listen_port, "backend":
                      f"{backend_host}:{backend_port}",
                      "prefix": prefix, "domain": domain,
                      "scheme": scheme, "cert": cert_used}),
          flush=True)
    _record("proxy_serve", True,
            detail=f"ready {scheme}://{listen_host}:{listen_port} "
                   f"-> {backend_host}:{backend_port}{prefix}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:  # pragma: no cover  # noqa: E103, E106 - deliberate top-level shutdown hook
        pass
    except Exception as exc:
        _record("proxy_serve", False,
                detail=f"errored: {type(exc).__name__}: {exc}")
        raise
    finally:
        httpd.server_close()


def main(argv: list[str] | None = None) -> int:
    """Proxy-launch CLI: --listen/--backend [--prefix --domain --tls]."""
    ap = argparse.ArgumentParser(prog="nomorals.builders_proxy")
    ap.add_argument("--listen", required=True,
                    help="host:port to bind (e.g. 0.0.0.0:9000)")
    ap.add_argument("--backend", required=True,
                    help="host:port of the app server (e.g. 127.0.0.1:8002)")
    ap.add_argument("--prefix", default="", help="public path prefix")
    ap.add_argument("--domain", default="", help="domain the app is behind")
    ap.add_argument("--tls", action="store_true",
                    help="terminate TLS on the listener (HTTPS)")
    ap.add_argument("--cert", default="",
                    help="TLS cert (PEM); with --tls and no cert a "
                         "self-signed one is generated + cached")
    ap.add_argument("--key", default="", help="TLS key (PEM)")
    ap.add_argument("--timeout", type=float, default=120.0,
                    help="backend timeout seconds (owner-set, unlimited)")
    ap.add_argument("--retries", type=int, default=0,
                    help="idempotent-method retries with backoff")
    a = ap.parse_args(argv)
    lh, lp = _split(a.listen, 9000)
    bh, bp = _split(a.backend, 8000)
    run(lh, lp, bh, bp, prefix=a.prefix, domain=a.domain,
        tls=a.tls, cert=a.cert, key=a.key,
        backend_timeout=a.timeout, retries=a.retries)
    return 0


if __name__ == "__main__":
    sys.exit(main())


# ── Tier 3: TLS verification + routing + deploy story (additive) ───────────
# New functions only; the proxy's behaviour is unchanged.  These give
# callers a way to VERIFY a deployment (is the cert real? does it
# expire soon? where does this path route?) and to narrate the deploy
# (the exact command + checks) instead of trusting the proxy blindly.


def _verify_tls_cert_impl(cert_path: str, *, key_path: str = "") -> dict:
    """Verify a TLS certificate file: exists, parses, dates, identity.

    Returns ``{"ok", "exists", "key_exists", "subject", "issuer",
    "not_before", "not_after", "days_left", "self_signed", "error"}``.
    Prefers ``cryptography``; falls back to the ``openssl`` CLI.
    ``ok`` is False when the cert is missing, unparseable, expired, or
    not-yet-valid — never silently True.  An expired cert is a fact in
    the report, not an exception.
    """
    import datetime as _dt

    out: dict = {"cert": cert_path, "exists": os.path.exists(cert_path),
                 "key_exists": bool(key_path) and os.path.exists(key_path),
                 "ok": False, "subject": "", "issuer": "",
                 "not_before": "", "not_after": "", "days_left": None,
                 "self_signed": False, "error": ""}
    if not out["exists"]:
        out["error"] = f"certificate not found: {cert_path}"
        return out
    try:
        from cryptography import x509 as _x509

        with open(cert_path, "rb") as fh:
            cert = _x509.load_pem_x509_certificate(fh.read())
        out["subject"] = cert.subject.rfc4514_string()
        out["issuer"] = cert.issuer.rfc4514_string()
        out["not_before"] = cert.not_valid_before_utc.isoformat()
        out["not_after"] = cert.not_valid_after_utc.isoformat()
        out["self_signed"] = cert.subject == cert.issuer
        now = _dt.datetime.now(_dt.timezone.utc)
        out["days_left"] = (cert.not_valid_after_utc - now).days
        if now < cert.not_valid_before_utc:
            out["error"] = "certificate is not yet valid"
        elif now > cert.not_valid_after_utc:
            out["error"] = "certificate is expired"
        else:
            out["ok"] = True
        return out
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001 — fall through to openssl
        out["error"] = f"cryptography parse failed: {exc}"
    try:
        proc = subprocess.run(
            ["openssl", "x509", "-in", cert_path, "-noout",
             "-subject", "-issuer", "-dates"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        if proc.returncode != 0:
            out["error"] = out["error"] or (
                f"openssl could not parse cert: {proc.stderr.strip()[:200]}")
            return out
        fields: dict[str, str] = {}
        for line in proc.stdout.splitlines():
            if "=" in line:
                key, _, val = line.partition("=")
                fields[key.strip()] = val.strip()
        out["subject"] = fields.get("subject", "")
        out["issuer"] = fields.get("issuer", "")
        out["not_before"] = fields.get("notBefore", "")
        out["not_after"] = fields.get("notAfter", "")
        out["self_signed"] = bool(out["subject"] and
                                  out["subject"] == out["issuer"])
        try:
            exp = _dt.datetime.strptime(
                out["not_after"], "%b %d %H:%M:%S %Y %Z").replace(
                    tzinfo=_dt.timezone.utc)
            now = _dt.datetime.now(_dt.timezone.utc)
            out["days_left"] = (exp - now).days
            out["ok"] = now <= exp
            if not out["ok"]:
                out["error"] = "certificate is expired"
        except ValueError:
            out["error"] = "could not parse certificate expiry"
        return out
    except (FileNotFoundError, subprocess.SubprocessError) as exc:
        out["error"] = out["error"] or f"openssl unavailable: {exc}"
        return out



def verify_tls_cert(cert_path: str, *, key_path: str = "") -> dict:
    """Verify + record: ok and not-ok both teach, true labels."""
    started = time.perf_counter()
    out = _verify_tls_cert_impl(cert_path, key_path=key_path)
    _record("verify_tls_cert", bool(out.get("ok")),
            detail=(f"cert={cert_path} days_left={out.get('days_left')} "
                    f"{out.get('error', '')}").strip(),
            latency_ms=(time.perf_counter() - started) * 1000)
    return out


def route_request(path: str, *, prefix: str = "", domain: str = "",
                  backend_host: str = "127.0.0.1",
                  backend_port: int = 8000) -> dict:
    """Pure routing decision for one request path: strip the prefix,
    rewrite Host, build the backend URL.  Mirrors
    :class:`ReverseProxyHandler`'s ``_target_path`` / ``_forward_headers``
    logic without touching the network — testable, auditable."""
    norm_prefix = "/" + prefix.strip("/") if prefix.strip("/") else ""
    target = path
    if norm_prefix and (path == norm_prefix
                        or path.startswith(norm_prefix + "/")):
        target = path[len(norm_prefix):] or "/"
    headers = {}
    if domain:
        headers["Host"] = domain
    return {
        "path": path,
        "prefix": norm_prefix,
        "target_path": target,
        "host_header": headers.get("Host", ""),
        "backend": f"{backend_host}:{backend_port}",
        "backend_url": f"http://{backend_host}:{backend_port}{target}",
    }


def build_proxy_command(*, backend: str, listen: str, prefix: str = "",
                        domain: str = "", tls: bool = False,
                        cert: str = "", key: str = "",
                        timeout: float | None = None,
                        retries: int = 0) -> list[str]:
    """The exact detached-proxy command for a deploy (argv list)."""
    cmd = [sys.executable, "-m", "nomorals.builders_proxy",
           "--backend", backend, "--listen", listen]
    if prefix:
        cmd += ["--prefix", prefix]
    if domain:
        cmd += ["--domain", domain]
    if tls:
        cmd += ["--tls"]
        if cert:
            cmd += ["--cert", cert]
        if key:
            cmd += ["--key", key]
    if timeout is not None:
        cmd += ["--timeout", str(timeout)]
    if retries:
        cmd += ["--retries", str(retries)]
    return cmd


def deploy_story(*, backend: str, listen: str, prefix: str = "",
                 domain: str = "", tls: bool = False,
                 cert: str = "", key: str = "") -> dict:
    """The deploy story: command + verification steps + honest notes.

    Functions only — this does not launch anything.  The caller runs
    ``command`` (detached, as ``AppBuilder.deploy`` does) and then the
    ``checks`` in order.  TLS notes say plainly when the cert is
    self-signed (browsers will flag it) instead of implying CA trust.
    """
    command = build_proxy_command(backend=backend, listen=listen,
                                  prefix=prefix, domain=domain, tls=tls,
                                  cert=cert, key=key)
    scheme = "https" if tls else "http"
    public = f"{scheme}://{domain or listen}{prefix}"
    checks = [
        f"proxy announces ready on {listen} (backend {backend})",
        f"GET {public}/ returns the app (not a 502)",
        "a 302 from the backend rewrites Location to the public origin",
    ]
    notes = []
    if tls:
        if cert and key:
            notes.append(f"TLS terminates with the supplied cert {cert}.")
            notes.append("Verify it first: verify_tls_cert(cert).")
        else:
            notes.append("TLS uses a generated self-signed cert cached "
                         "under ~/.nomorals/tls — browsers will flag it; "
                         "it is NOT CA-trusted.")
        checks.append("TLS handshake succeeds; cert expiry checked "
                      "via verify_tls_cert().")
    else:
        notes.append("No TLS: traffic between client and proxy is plain "
                     "HTTP — put a real terminator (Caddy/nginx) in "
                     "front for anything public.")
    return {
        "command": command,
        "command_str": " ".join(command),
        "public_url": public,
        "scheme": scheme,
        "checks": checks,
        "notes": notes,
    }


__all__ += ["verify_tls_cert", "route_request", "build_proxy_command",
            "deploy_story"]


# ── Corporation surface (department organ, additive) ─────────────────────
try:
    from .department import (  # noqa: E402,F401
        SPECIALISTS as BUILDERS_PROXY_SPECIALISTS,
    )
    from .department import (
        CircuitBreaker,
        DeploymentStore,
        ProxySupervisor,
        RouteTable,
        builders_proxy_health,
        parallel_probes,
        probe_backend,
    )
    from .department import (
        learning_stats as builders_proxy_learning_stats,
    )
    from .department import (
        metrics as builders_proxy_metrics,
    )
    from .department import (
        qa_self_check as builders_proxy_qa_self_check,
    )
    from .department import (
        register as register_builders_proxy_tools,
    )
    from .department import (
        resolve_workers as builders_proxy_resolve_workers,
    )
    from .department import (
        self_proof as builders_proxy_self_proof,
    )
    __all__ += ["BUILDERS_PROXY_SPECIALISTS", "CircuitBreaker",
                "DeploymentStore", "ProxySupervisor", "RouteTable",
                "builders_proxy_health",
                "builders_proxy_learning_stats",
                "builders_proxy_metrics", "parallel_probes",
                "probe_backend", "builders_proxy_qa_self_check",
                "register_builders_proxy_tools",
                "builders_proxy_resolve_workers",
                "builders_proxy_self_proof"]
except Exception:  # noqa: BLE001 — proxy verbs stand alone
    pass
