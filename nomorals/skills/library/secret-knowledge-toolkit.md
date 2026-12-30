---
id: secret-knowledge-toolkit
title: Secret Knowledge toolkit — lookup, OSINT and terminal diagnostics
summary: Curated verified subset of the Book of Secret Knowledge: lookup/OSINT web organs, CLI diagnostics and shell one-liners, composed into sequenced chains with dead entries named.
topics: lookup, osint, terminal, diagnostics, dns, security headers, shell, one-liners, network
triggers: lookup domain, osint, check website, dns records, security headers, terminal diagnostic, shell one-liner, whois, subdomain
layer: research
version: 1
---

# Secret Knowledge Toolkit — curated for Devon

Source: trimstray/the-book-of-secret-knowledge (MIT, 270k stars,
last upstream commit 2024-11-19). Mined 2026-12-30: 901 catalog
entries + 274 shell one-liner headings. This file is the verified,
composed subset that earns a place in Devon — not a copy of the book.
Every URL below was checked live 2026-12-30 (HTTP 200, or 403 =
bot-wall on a live service). Dead entries are listed at the end so
nobody re-adds them.

## Lookup / OSINT organs (web, no key or free tier)

| Tool | URL | Devon use |
|---|---|---|
| crt.sh | https://crt.sh/ | Certificate-transparency subdomain discovery for any domain lookup |
| CERTSTREAM | https://certstream.calidog.io/ | Live CT log stream — watch new certs for house domains |
| urlscan.io | https://urlscan.io/ | Scan/screenshot/analyse a suspicious URL before opening |
| DNSdumpster | https://dnsdumpster.com/ | DNS recon + records map |
| BGPview | https://bgpview.io/ | ASN/IP/prefix lookup (flaky 2026-12-30, retry) |
| Security Headers | https://securityheaders.com/ | Grade a site's HTTP security headers |
| Mozilla Observatory | https://observatory.mozilla.org/ | Site security/config scan (book links old GitHub CLI) |
| have i been pwned? | https://haveibeenpwned.com/ | Breach check for an email (owner's own / consented) |
| VirusTotal | https://www.virustotal.com/ | File/URL malware verdicts |
| Shodan / Censys / GreyNoise | https://www.shodan.io/ | Internet-device exposure search (account for depth) |
| OSINT Framework | https://osintframework.com/ | Map of free OSINT sources by target type |
| searchcode | https://searchcode.com/ | Search public source code for examples/APIs |
| builtwith | https://builtwith.com/ | What stack a website runs |
| MX Toolbox | https://mxtoolbox.com/SuperTool.aspx | MX/SPF/DKIM/blacklist diagnostics |
| abuse.ch | https://abuse.ch/ | Malware/botnet IOC feeds |
| PageSpeed Insights | https://developers.google.com/speed/pagespeed/insights/ | Site speed audit |
| Can I use | https://caniuse.com/ | Browser support tables before shipping web UI |
| badssl.com | https://badssl.com/ | Test TLS client handling of bad certs |
| CyberChef | https://gchq.github.io/CyberChef/ | Encode/decode/crypto/compress Swiss-army in browser |
| Regex101 | https://regex101.com/ | Regex test/debug |
| ShellCheck | https://www.shellcheck.net/ | Lint shell scripts before running them |
| explainshell | https://explainshell.com/ | Explain any shell command line flag by flag |

## CLI diagnostics Devon terminal organ should reach for

- `mtr` — traceroute+ping in one, first move on network complaints
- `httpstat` — curl timing waterfall (DNS/connect/TLS/TTFB)
- `testssl.sh` — TLS config audit any port
- `Lynis` — host hardening audit
- `glances` / `htop` — live system monitor (Python, Termux-friendly)
- `lnav` / `GoAccess` / `angle-grinder` — log navigation/analysis
- `gron` — make JSON greppable
- `tldr` — practical man-page examples
- `fd` + `fzf` — fast find + fuzzy pick
- `aria2` — multi-source resumable downloads
- `mkcert` — locally-trusted dev certificates
- `trivy` — container/filesystem vuln scan in CI
- `subfinder` / `dnstwist` — subdomain discovery / typosquat watch
- `Hurl` — HTTP request tests as plain text files
- `osquery` — OS state as SQL tables
- `ncdu` — disk usage treemap (disk-full incidents)
- `aria2c`, `socat`, `tcpdump`/`tshark` — transfer/relay/capture

## Shell one-liners (terminal organ, safe subset)

```bash
# most-used commands
history | awk '{print $2}' | sort | uniq -c | sort -nr | head
# quick backup before edit
cp file{,.bak-$(date +%F)}
# truncate without deleting
: > file
# mkdir + cd
mkdir -p dir && cd dir
# who locks a file / port
fuser -v file ; ss -tlnp | grep :PORT
# biggest dirs here
du -sh .[!.]* * 2>/dev/null | sort -hr | head
# follow log with match highlight
tail -f app.log | grep --line-buffered -i error
# public IP + geo
curl -s ipinfo.io
# resolve via DoH (no local DNS trust)
curl -s 'https://dns.google/resolve?name=example.com&type=A' | jq
# ASN for an IP
curl -s https://api.bgpview.io/ip/1.1.1.1 | jq .data.prefixes
# cert expiry check
echo | openssl s_client -servername HOST -connect HOST:443 2>/dev/null | openssl x509 -noout -dates
# static server now
python3 -m http.server 8000
# JSON field without jq pain
python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['key'])" file.json
# find files changed last day, biggest first
find . -mtime -1 -type f -printf '%s %p\n' | sort -nr | head
# kill by port
fuser -k PORT/tcp
# watch a command diff
watch -d -n2 'ss -tn state established | wc -l'
```

## Compose rules

- Lookup chain: domain → crt.sh (subdomains) → DNSdumpster (records)
  → urlscan (what it serves) → Security Headers/Observatory (grade)
  → Shodan (exposure). One organ, sequenced, evidence per step.
- Suspicious link chain: urlscan + VirusTotal verdict before any open.
- Host incident chain: glances → lnav/GoAccess logs → ncdu disk →
  ss/fuser ports → mtr network. Numbers before opinions.
- Brand watch: dnstwist + CERTSTREAM on house domains, weekly.

## Rejected — dead or stale in the book (checked 2026-12-30)

- We Leak Info, Spyse, Vigilante.pw, darksearch, xip.io — dead/no response
- searX (searx.me) — dead; successor is SearXNG self-hosted
- ZoomEye, IntelligenceX — timeouts; treat unverified
- HTTPS Everywhere / uMatrix — obsolete (HTTPS default; uMatrix unmaintained)
- streisand, security_monkey — archived-era, shapes only
- GhostProject / breach-search engines — not wired; HIBP is the
  consented route, no leaked-data lookup organ
- Pentest arsenal / wordlists / backdoors chapters — not Devon organs;
  knowledge only, nothing installed or automated from them
