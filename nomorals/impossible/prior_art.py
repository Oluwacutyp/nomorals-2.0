"""Stage 4 — PRIOR ART. The missing organ, built as real plumbing.

Verified endpoints (no key needed unless noted):
- OpenAlex: GET https://api.openalex.org/works?search=...&per-page=N&sort=cited_by_count:desc — free, no key.
- arXiv: GET https://export.arxiv.org/api/query?search_query=all:...&max_results=N — Atom XML, ~4 req/s.
- Semantic Scholar: GET https://api.semanticscholar.org/graph/v1/paper/search?query=...&fields=title,abstract,year,citationCount,externalIds,url
- PubMed (E-utilities): esearch + esummary at eutils.ncbi.nlm.nih.gov — free, no key.
- Crossref: GET https://api.crossref.org/works?query=...&rows=N — free, no key.
- PubChem PUG REST: GET https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/<name>/property/.../JSON — free, no key.
- USPTO PatentsView: GET https://api.patentsview.gov/patents/query?q=... — free, no key for basic queries.
- EPO OPS / WIPO PATENTSCOPE / Google Patents: no free public API without a key
  (EPO OPS needs OAuth client credentials; PATENTSCOPE needs a key for API).
  These return honest "unavailable without key" entries — never fake results.
- Failed-attempt query: every source is also queried with failure terms
  (abandoned / failed / negative results / discontinued), because knowing
  where people stopped is worth more than a literature review of successes.
"""

from __future__ import annotations

__all__ = [
    "UA",
    "TIMEOUT",
    "search_openalex",
    "search_arxiv",
    "search_semantic_scholar",
    "search_pubmed",
    "search_crossref",
    "search_pubchem",
    "search_patentsview",
    "key_gated_sources",
    "FREE_SEARCHERS",
    "prior_art",
]

import json
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = "nomorals-impossible/1.0 (prior-art; contact: owner)"
TIMEOUT = 15


def _get_json(url: str) -> dict | list | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def _get_text(url: str) -> str | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


def search_openalex(query: str, limit: int = 5) -> list[dict]:
    """Prior-art works from OpenAlex, most-cited first; honest unavailable row on failure."""
    url = "https://api.openalex.org/works?" + urllib.parse.urlencode(
        {"search": query, "per_page": max(1, min(limit, 25)), "sort": "cited_by_count:desc"})
    data = _get_json(url)
    if not isinstance(data, dict):
        return [{"source": "OpenAlex", "status": "unavailable",
                 "reason": "No response from OpenAlex (network down or rate-limited). No results invented."}]
    out = []
    for w in (data.get("results") or [])[:limit]:
        out.append({"source": "OpenAlex", "status": "found", "title": w.get("title"),
                    "year": w.get("publication_year"), "citations": w.get("cited_by_count"),
                    "doi": w.get("doi"), "url": w.get("doi") or w.get("id")})
    return out or [{"source": "OpenAlex", "status": "none", "reason": f"No OpenAlex works found for '{query}'."}]


def search_arxiv(query: str, limit: int = 5) -> list[dict]:
    """Prior-art preprints from arXiv; honest unavailable row on failure."""
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
        {"search_query": f"all:{query}", "start": 0, "max_results": max(1, min(limit, 25))})
    text = _get_text(url)
    if text is None:
        return [{"source": "arXiv", "status": "unavailable",
                 "reason": "No response from arXiv export API. No results invented."}]
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return [{"source": "arXiv", "status": "unavailable", "reason": "arXiv returned unparseable XML."}]
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    out = []
    for entry in root.findall("atom:entry", ns):
        title = entry.find("atom:title", ns)
        link = entry.find("atom:id", ns)
        summary = entry.find("atom:summary", ns)
        out.append({"source": "arXiv", "status": "found",
                    "title": (title.text or "").strip().replace("\n", " ") if title is not None else "",
                    "url": link.text if link is not None else "",
                    "abstract": ((summary.text or "").strip()[:300] if summary is not None else "")})
    return out or [{"source": "arXiv", "status": "none", "reason": f"No arXiv papers found for '{query}'."}]


def search_semantic_scholar(query: str, limit: int = 5) -> list[dict]:
    """Prior-art papers from Semantic Scholar; honest unavailable row on failure."""
    url = "https://api.semanticscholar.org/graph/v1/paper/search?" + urllib.parse.urlencode(
        {"query": query, "limit": max(1, min(limit, 25)),
         "fields": "title,abstract,year,citationCount,externalIds,url"})
    data = _get_json(url)
    if not isinstance(data, dict):
        return [{"source": "Semantic Scholar", "status": "unavailable",
                 "reason": "No response from Semantic Scholar (rate limit 100 req/5min unauthenticated). No results invented."}]
    out = []
    for p in (data.get("data") or [])[:limit]:
        out.append({"source": "Semantic Scholar", "status": "found", "title": p.get("title"),
                    "year": p.get("year"), "citations": p.get("citationCount"), "url": p.get("url"),
                    "abstract": (p.get("abstract") or "")[:300]})
    return out or [{"source": "Semantic Scholar", "status": "none", "reason": f"No Semantic Scholar papers for '{query}'."}]


def search_pubmed(query: str, limit: int = 5) -> list[dict]:
    """Prior-art biomedical records from PubMed; honest unavailable row on failure."""
    search_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urllib.parse.urlencode(
        {"db": "pubmed", "term": query, "retmax": max(1, min(limit, 25)), "retmode": "json"})
    data = _get_json(search_url)
    if not isinstance(data, dict):
        return [{"source": "PubMed", "status": "unavailable", "reason": "No response from NCBI E-utilities."}]
    ids = ((data.get("esearchresult") or {}).get("idlist") or [])
    if not ids:
        return [{"source": "PubMed", "status": "none", "reason": f"No PubMed papers for '{query}'."}]
    summary_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + urllib.parse.urlencode(
        {"db": "pubmed", "id": ",".join(ids), "retmode": "json"})
    details = _get_json(summary_url)
    out = []
    if isinstance(details, dict):
        for uid in ids:
            paper = (details.get("result") or {}).get(uid) or {}
            out.append({"source": "PubMed", "status": "found", "title": paper.get("title"),
                        "year": (paper.get("pubdate") or "")[:4], "url": f"https://pubmed.ncbi.nlm.nih.gov/{uid}/"})
    return out


def search_crossref(query: str, limit: int = 5) -> list[dict]:
    """Prior-art works from Crossref; honest unavailable row on failure."""
    url = "https://api.crossref.org/works?" + urllib.parse.urlencode(
        {"query": query, "rows": max(1, min(limit, 25))})
    data = _get_json(url)
    if not isinstance(data, dict):
        return [{"source": "Crossref", "status": "unavailable", "reason": "No response from Crossref."}]
    out = []
    for item in ((data.get("message") or {}).get("items") or [])[:limit]:
        title = (item.get("title") or [""])[0]
        out.append({"source": "Crossref", "status": "found", "title": title,
                    "year": (item.get("published") or {}).get("date-parts", [[None]])[0][0],
                    "citations": item.get("is-referenced-by-count"), "doi": item.get("DOI"),
                    "url": item.get("URL")})
    return out or [{"source": "Crossref", "status": "none", "reason": f"No Crossref works for '{query}'."}]


def search_pubchem(name: str) -> list[dict]:
    """Compound record from PubChem by name; honest unavailable row on failure."""
    url = ("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/"
           + urllib.parse.quote(name)
           + "/property/MolecularFormula,MolecularWeight,CanonicalSMILES,IUPACName/JSON")
    data = _get_json(url)
    if not isinstance(data, dict):
        return [{"source": "PubChem", "status": "unavailable",
                 "reason": "No response from PubChem PUG REST (or compound not found)."}]
    props = (data.get("PropertyTable") or {}).get("Properties") or []
    if not props:
        return [{"source": "PubChem", "status": "none", "reason": f"No PubChem compound for '{name}'."}]
    p = props[0]
    return [{"source": "PubChem", "status": "found", "title": p.get("IUPACName") or name,
             "formula": p.get("MolecularFormula"), "molecular_weight": p.get("MolecularWeight"),
             "smiles": p.get("CanonicalSMILES"),
             "url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{p.get('CID')}"}]


def search_patentsview(query: str, limit: int = 5) -> list[dict]:
    """Prior-art patents from PatentsView; honest unavailable row on failure."""
    url = "https://api.patentsview.gov/patents/query?" + urllib.parse.urlencode(
        {"q": {"_text_any": {"patent_title": query}},
         "f": ["patent_number", "patent_title", "patent_date", "patent_abstract"],
         "o": {"per_page": max(1, min(limit, 25))}})
    data = _get_json(url)
    if not isinstance(data, dict):
        return [{"source": "USPTO PatentsView", "status": "unavailable",
                 "reason": "No response from PatentsView API. No results invented."}]
    out = []
    for p in (data.get("patents") or [])[:limit]:
        out.append({"source": "USPTO PatentsView", "status": "found", "title": p.get("patent_title"),
                    "year": (p.get("patent_date") or "")[:4], "patent_number": p.get("patent_number"),
                    "abstract": (p.get("patent_abstract") or "")[:300],
                    "url": f"https://patents.google.com/patent/US{p.get('patent_number')}/en" if p.get("patent_number") else ""})
    return out or [{"source": "USPTO PatentsView", "status": "none",
                    "reason": f"No PatentsView patents found for '{query}'."}]


def key_gated_sources() -> list[dict]:
    """Sources with no free public API — honest entries, never fake results."""
    return [
        {"source": "EPO OPS / Espacenet", "status": "needs_key",
         "reason": "EPO OPS requires OAuth client credentials. Set EPO_OPS_KEY to enable; until then, use Espacenet web search manually."},
        {"source": "WIPO PATENTSCOPE", "status": "needs_key",
         "reason": "PATENTSCOPE API requires a key. Until one is configured, use the PATENTSCOPE web search manually."},
        {"source": "Google Patents", "status": "no_public_api",
         "reason": "Google Patents has no official public API. Search manually at patents.google.com."},
        {"source": "Lens.org", "status": "needs_key",
         "reason": "Lens API requires a token. Until one is configured, use lens.org web search manually."},
        {"source": "Materials Project", "status": "needs_key",
         "reason": "Materials Project API requires a key. Until one is configured, the in-repo materials table (constants.py) is the property source."},
    ]


#: The free prior-art sources, in canonical report order.
FREE_SEARCHERS = {
    "openalex": search_openalex,
    "arxiv": search_arxiv,
    "semantic_scholar": search_semantic_scholar,
    "pubmed": search_pubmed,
    "crossref": search_crossref,
    "patentsview": search_patentsview,
}


def prior_art(query: str, limit_per_source: int = 3,
              include_failed: bool = True, *,
              searchers: dict | None = None,
              workers: int | None = None,
              owner: bool = False) -> dict:
    """Full prior-art pass across all free sources + failed-attempt
    query, IN PARALLEL on priority lanes.

    The old sweep queried six network sources (15 s timeout each)
    plus the failed-attempt query SERIALLY — worst case ~105 s of
    queueing behind dead endpoints for one dossier. Independent
    sources now sweep concurrently (per-source key FIFO: one
    endpoint never overlaps itself, respecting per-host rate
    posture); report order is canonical regardless of completion
    order. ``searchers`` injects fake backends for proof/tests —
    no network, honest labels. One source raising lands as its
    own unavailable slot, never a sunk sweep.
    """
    import time as _time

    started = _time.perf_counter()
    fns = dict(searchers) if searchers is not None else dict(FREE_SEARCHERS)
    jobs: list[tuple[str, object, str]] = [
        (name, fn, query) for name, fn in fns.items()]
    fail_query = (f"{query} abandoned OR failed OR negative "
                  "results OR discontinued")
    if include_failed and "openalex" in fns:
        jobs.append(("__failed__", fns["openalex"], fail_query))

    def _one(job):
        name, fn, q = job
        try:
            return name, list(fn(q, limit_per_source) or [])
        except Exception as exc:  # noqa: BLE001 - one dead source
            return name, [{"source": name, "status": "unavailable",
                           "reason": f"Searcher raised "
                                     f"{type(exc).__name__}: {exc}. "
                                     "No results invented."}]

    if len(jobs) <= 1:
        outcomes = [_one(job) for job in jobs]
    else:
        from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor

        with PriorityLaneExecutor(
                workers=workers,
                thread_name_prefix="nm-prior-art",
                work_kind="io") as lanes:  # network source waits
            futures = [lanes.submit(
                _one, job,
                priority=INTERACTIVE if owner else STANDARD,
                key=f"prior-art:{job[0]}") for job in jobs]
            outcomes = [future.result() for future in futures]
    by_name = dict(outcomes)
    results: dict[str, list[dict]] = {
        name: by_name.get(name, []) for name in fns}
    failed: list[dict] = []
    if include_failed:
        failed = [f for f in by_name.get("__failed__", [])
                  if f.get("status") == "found"]
    found = sum(1 for v in results.values() for r in v if r.get("status") == "found")
    unavailable = [k for k, v in results.items() if any(r.get("status") == "unavailable" for r in v)]
    from ._learning import record

    latency = (_time.perf_counter() - started) * 1000
    if found:
        record("prior_art", True,
               detail=f"found={found} unavailable={','.join(unavailable) or 'none'}",
               latency_ms=latency)
    elif unavailable and len(unavailable) == len(results):
        record("prior_art", False,
               detail=f"all sources unavailable: {','.join(unavailable)}",
               latency_ms=latency, status="errored")
    else:
        # Searched honestly, found nothing: a real outcome, not
        # success and not department failure.
        record("prior_art", False,
               detail=f"found=0 unavailable={','.join(unavailable) or 'none'}",
               latency_ms=latency, status="pending")
    return {"query": query, "results": results, "failed_attempts": failed,
            "key_gated": key_gated_sources(),
            "summary": f"{found} prior-art hits across free sources; "
                       f"{'unavailable: ' + ', '.join(unavailable) + '. ' if unavailable else ''}"
                       f"{len(failed)} failed-attempt leads.",
            "novelty_note": "Novelty is computed against these hits: if an exact match exists, the dossier says so with its source. No match here means 'not found in these sources', not 'never existed'."}
