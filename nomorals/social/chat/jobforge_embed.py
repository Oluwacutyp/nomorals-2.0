"""JobForge embedded rung — in-process port of the JobForge
search/digest core (jobforge/jobsearch: sources, ranking, dedupe,
digest, profiles, drafts, bridge intents) so /jobforge works in
Devon with NO external JobForge host.

Routing lives in jobforge_bridge.call_bridge: an external
JOBFORGE_URL host is preferred when set; this rung answers when no
URL is set, and as labelled fallback when the host is down /
refusing / speaking the wrong shape. JOBFORGE_EMBED=off disables
this rung (honest unavailable card instead). Never fake jobs,
never submit an application, never contact an employer — drafts
queue for the human, who applies at the posting link themselves.

Bounded, stdlib only, no new deps: per-source limit 40, response
cap 2MB, fetch cache 12 entries / 15min, store pruned to 300 jobs
/ 100 drafts, descriptions capped 4000 chars, Jobberman detail
enrichment top 5, sources fetched in parallel with per-source
failure named (partial failure is the normal case; all-down is an
honest error, never an empty success). State is SQLite at
JOBFORGE_EMBED_DB or ~/.nomorals/jobforge_embed.db, same js_*
schema as JobForge itself, so pointing both at one file shares
jobs/profiles/drafts. Tests inject a fake opener (url -> bytes)
and a tmp store — no network.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

USER_AGENT = "Devon-JobForge/1.0 (+personal job search; polite crawler)"
DEFAULT_SOURCES = ["remoteok", "remotive", "arbeitnow", "jobicy",
                   "hackernews", "jobberman"]
PER_SOURCE_LIMIT = 40
MAX_JOBS = 300
MAX_DRAFTS = 100
JOB_STATUSES = ("new", "saved", "dismissed", "drafted", "applied")


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ── textutil ────────────────────────────────────────────────────

def strip_html(text: str, limit: int = 4000) -> str:
    if not text:
        return ""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", str(text))
    t = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</div>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in t.splitlines()]
    return "\n".join(ln for ln in lines if ln)[:limit]


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


_STOP = {"the", "and", "for", "with", "you", "will", "our", "are",
         "job", "work", "team", "role", "years", "experience",
         "required", "skills"}


def tokens(s: str) -> set:
    return {t for t in norm(s).split() if len(t) > 2 and t not in _STOP}


_CCY = {"$": "USD", "₦": "NGN", "£": "GBP", "€": "EUR",
        "usd": "USD", "ngn": "NGN", "naira": "NGN", "gbp": "GBP",
        "eur": "EUR"}
_NUM_RE = re.compile(r"(\d[\d,]*\.?\d*)\s*([km])?", re.I)


def parse_salary(text: str):
    """'₦500,000/month' / '$80k-$120k' -> (min_annual, max_annual,
    ccy). Unknown stays (None, None, '') — never invented as zero."""
    if not text:
        return None, None, ""
    low = text.lower()
    ccy = ""
    for mark, code in _CCY.items():
        if mark in low:
            ccy = code
            break
    nums = []
    for m in _NUM_RE.finditer(text.replace(",", "")):
        try:
            v = float(m.group(1))
        except ValueError:
            continue
        if m.group(2):
            v *= 1000 if m.group(2).lower() == "k" else 1_000_000
        if v >= 100:
            nums.append(v)
    if not nums:
        return None, None, ccy
    mult = 1.0
    if any(w in low for w in ("/month", "per month", "monthly", "/mo")):
        mult = 12.0
    elif any(w in low for w in ("/hour", "per hour", "hourly", "/hr")):
        mult = 2080.0
    elif any(w in low for w in ("/week", "per week", "weekly")):
        mult = 52.0
    elif any(w in low for w in ("/day", "per day", "daily")):
        mult = 260.0
    vals = sorted(v * mult for v in nums[:2])
    return vals[0], (vals[-1] if len(vals) > 1 else vals[0]), ccy


def parse_date(value) -> str:
    """Epoch / ISO / RFC822 -> ISO date string, '' when unparseable."""
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)) or (
            isinstance(value, str) and value.isdigit()):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(
                ts, UTC).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return ""
    s = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d",
                "%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z"):
        try:
            return datetime.strptime(
                s.replace("Z", "+0000"), fmt).date().isoformat()
        except ValueError:
            continue
    m = re.search(r"\d{4}-\d{2}-\d{2}", s)
    return m.group(0) if m else ""


def days_old(iso_date: str, today=None):
    if not iso_date:
        return None
    try:
        d = datetime.strptime(iso_date[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    return ((today or datetime.now(UTC).date()) - d).days


# ── models ──────────────────────────────────────────────────────

@dataclass
class JobPosting:
    title: str
    company: str = ""
    location: str = ""
    url: str = ""
    apply_url: str = ""
    source: str = ""
    sources: list = field(default_factory=list)
    description: str = ""
    tags: list = field(default_factory=list)
    job_type: str = ""
    remote: bool = False
    salary_text: str = ""
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str = ""
    posted_at: str = ""
    deadline: str = ""
    external_id: str = ""
    fetched_at: str = field(default_factory=_utcnow_iso)
    id: int | None = None
    status: str = "new"
    score: float = 0.0
    score_reasons: list = field(default_factory=list)

    def fingerprint(self) -> str:
        loc = norm(self.location)
        loc = ("remote" if self.remote or "remote" in loc
               else loc.split(" ")[0] if loc else "")
        raw = "|".join((norm(self.company), norm(self.title), loc))
        return hashlib.sha1(raw.encode()).hexdigest()[:20]


@dataclass
class SeekerProfile:
    """Only facts the human supplied — drafts quote these, never
    invent experience."""
    name: str = ""
    headline: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    skills: list = field(default_factory=list)
    target_titles: list = field(default_factory=list)
    years_experience: float | None = None
    education: str = ""
    summary: str = ""
    achievements: list = field(default_factory=list)
    links: list = field(default_factory=list)
    remote_only: bool = False
    locations: list = field(default_factory=list)
    job_types: list = field(default_factory=list)
    salary_floor: float | None = None
    salary_currency: str = "NGN"
    exclude_keywords: list = field(default_factory=list)
    exclude_companies: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> SeekerProfile:
        known = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in (d or {}).items() if k in known})


@dataclass
class ApplicationDraft:
    job_id: int
    cover_letter: str = ""
    answers: dict = field(default_factory=dict)
    checklist: list = field(default_factory=list)
    matched_skills: list = field(default_factory=list)
    missing_info: list = field(default_factory=list)
    status: str = "draft"
    id: int | None = None
    created_at: str = field(default_factory=_utcnow_iso)
    updated_at: str = field(default_factory=_utcnow_iso)
    submitted_at: str = ""  # only when the HUMAN marks it submitted


# ── fetcher + sources ───────────────────────────────────────────

class SourceError(Exception):
    """A source failed in a named way. Never swallow into empty."""


@dataclass
class Fetcher:
    """Polite bounded HTTP: timeout, size cap, TTL cache.
    opener injectable for tests: callable(url) -> bytes."""
    timeout: float = 12.0
    cache_ttl: int = 900
    max_bytes: int = 2_000_000
    opener: object = None
    _cache: dict = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(
        default_factory=threading.Lock, repr=False)

    def get(self, url: str) -> bytes:
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(url)
            if hit and now - hit[0] < self.cache_ttl:
                return hit[1]
        if self.opener is not None:
            data = self.opener(url)
        else:
            req = urllib.request.Request(url, headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json,text/html,*/*"})
            host = urllib.parse.urlparse(url).netloc
            try:
                with urllib.request.urlopen(
                        req, timeout=self.timeout) as r:
                    data = r.read(self.max_bytes + 1)
            except urllib.error.HTTPError as e:
                raise SourceError(f"HTTP {e.code} from {host}") from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                raise SourceError(
                    f"network error from {host}: {e}") from e
        if len(data) > self.max_bytes:
            raise SourceError(
                f"response exceeds {self.max_bytes} bytes: {url[:80]}")
        with self._lock:
            if len(self._cache) >= 12:
                self._cache.pop(next(iter(self._cache)), None)
            self._cache[url] = (time.monotonic(), data)
        return data

    def get_json(self, url: str):
        raw = self.get(url)
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except (ValueError, UnicodeDecodeError) as e:
            raise SourceError(
                f"non-JSON response from {url[:80]}") from e

    def get_text(self, url: str) -> str:
        return self.get(url).decode("utf-8", "replace")


def _salary(job: JobPosting, text: str) -> JobPosting:
    job.salary_text = (text or "").strip()
    (job.salary_min, job.salary_max,
     job.salary_currency) = parse_salary(job.salary_text)
    return job


def _filter(jobs, query, limit):
    if query:
        words = [w for w in re.split(r"[^a-z0-9+#.]+", query.lower())
                 if len(w) > 1]

        def hit(j):
            hay = (j.title + " " + j.company + " " +
                   " ".join(j.tags) + " " +
                   j.description[:800]).lower()
            return any(w in hay for w in words)
        jobs = [j for j in jobs if hit(j)]
    return jobs[:limit]


def _src_remoteok(fetcher, query, limit):
    data = fetcher.get_json("https://remoteok.com/api")
    if not isinstance(data, list):
        raise SourceError("remoteok: unexpected shape (not a list)")
    jobs = []
    for row in data:
        if not isinstance(row, dict) or not row.get("position"):
            continue  # first element is the legal notice
        j = JobPosting(
            title=row["position"], company=row.get("company", ""),
            location=row.get("location", "") or "Remote", remote=True,
            url=row.get("url", ""),
            apply_url=row.get("apply_url", "") or row.get("url", ""),
            source="remoteok", tags=list(row.get("tags") or []),
            description=strip_html(row.get("description", "")),
            posted_at=parse_date(row.get("date") or row.get("epoch")),
            external_id=str(row.get("id", "")))
        if row.get("salary_min") or row.get("salary_max"):
            j.salary_min = row.get("salary_min")
            j.salary_max = row.get("salary_max")
            j.salary_currency = "USD"
            j.salary_text = f"${j.salary_min or '?'}–${j.salary_max or '?'}"
        jobs.append(j)
    return _filter(jobs, query, limit)


def _src_arbeitnow(fetcher, query, limit):
    data = fetcher.get_json("https://www.arbeitnow.com/api/job-board-api")
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise SourceError("arbeitnow: unexpected shape (no data list)")
    jobs = []
    for row in rows:
        j = JobPosting(
            title=row.get("title", ""),
            company=row.get("company_name", ""),
            location=row.get("location", ""),
            remote=bool(row.get("remote")), url=row.get("url", ""),
            apply_url=row.get("url", ""), source="arbeitnow",
            tags=list(row.get("tags") or []),
            job_type=", ".join(row.get("job_types") or []),
            description=strip_html(row.get("description", "")),
            posted_at=parse_date(row.get("created_at")),
            external_id=str(row.get("slug", "")))
        if j.title:
            jobs.append(j)
    return _filter(jobs, query, limit)


def _src_remotive(fetcher, query, limit):
    url = "https://remotive.com/api/remote-jobs?limit=" + str(
        max(limit, 50))
    if query:
        url += "&search=" + urllib.parse.quote(query)
    data = fetcher.get_json(url)
    rows = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise SourceError("remotive: unexpected shape (no jobs list)")
    jobs = []
    for row in rows:
        j = JobPosting(
            title=row.get("title", ""),
            company=row.get("company_name", ""),
            location=row.get("candidate_required_location", "")
            or "Remote",
            remote=True, url=row.get("url", ""),
            apply_url=row.get("url", ""), source="remotive",
            tags=list(row.get("tags") or []),
            job_type=row.get("job_type", ""),
            description=strip_html(row.get("description", "")),
            posted_at=parse_date(row.get("publication_date")),
            external_id=str(row.get("id", "")))
        _salary(j, row.get("salary", ""))
        if j.title:
            jobs.append(j)
    return jobs[:limit]


def _src_jobicy(fetcher, query, limit):
    url = ("https://jobicy.com/api/v2/remote-jobs?count="
           f"{min(max(limit, 10), 100)}")
    data = fetcher.get_json(url)
    rows = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise SourceError("jobicy: unexpected shape (no jobs list)")
    jobs = []
    for row in rows:
        j = JobPosting(
            title=row.get("jobTitle", ""),
            company=row.get("companyName", ""),
            location=row.get("jobGeo", "") or "Remote", remote=True,
            url=row.get("url", ""), apply_url=row.get("url", ""),
            source="jobicy",
            tags=([t for t in (row.get("jobIndustry") or [])]
                  if isinstance(row.get("jobIndustry"), list) else []),
            job_type=(", ".join(row.get("jobType") or [])
                      if isinstance(row.get("jobType"), list)
                      else str(row.get("jobType", ""))),
            description=strip_html(
                row.get("jobDescription") or row.get("jobExcerpt", "")),
            posted_at=parse_date(row.get("pubDate")),
            external_id=str(row.get("id", "")))
        if row.get("annualSalaryMin") or row.get("annualSalaryMax"):
            j.salary_min = row.get("annualSalaryMin")
            j.salary_max = row.get("annualSalaryMax")
            j.salary_currency = row.get("salaryCurrency", "")
            j.salary_text = (f"{j.salary_currency} "
                             f"{j.salary_min or '?'}–{j.salary_max or '?'}")
        if j.title:
            jobs.append(j)
    return _filter(jobs, query, limit)


def _src_hackernews(fetcher, query, limit):
    q = urllib.parse.quote(query or "hiring")
    since = int(time.time()) - 90 * 86400
    url = ("https://hn.algolia.com/api/v1/search_by_date?tags=job"
           f"&query={q}&numericFilters="
           + urllib.parse.quote(f"created_at_i>{since}")
           + f"&hitsPerPage={min(limit, 100)}")
    data = fetcher.get_json(url)
    rows = data.get("hits") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise SourceError("hackernews: unexpected shape (no hits list)")
    jobs = []
    for row in rows:
        title = row.get("title", "")
        company = ""
        m = re.match(r"(.+?)\s+is hiring", title, re.I)
        if m:
            company = m.group(1).strip()
        j = JobPosting(
            title=title, company=company,
            remote="remote" in title.lower(),
            url=row.get("url") or (
                "https://news.ycombinator.com/item?id="
                f"{row.get('objectID', '')}"),
            apply_url=row.get("url", ""), source="hackernews",
            description=strip_html(row.get("story_text", "")),
            posted_at=parse_date(row.get("created_at")),
            external_id=str(row.get("objectID", "")))
        if j.title:
            jobs.append(j)
    return jobs[:limit]


_LD_RE = re.compile(
    r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',
    re.S | re.I)


def parse_jsonld_jobs(html_text: str, page_url: str,
                      source_name: str) -> list:
    """schema.org JobPosting extraction (Google-for-Jobs shape)."""
    jobs = []
    for block in _LD_RE.findall(html_text or ""):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        by_id, stack = {}, [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                if node.get("@id"):
                    by_id[node["@id"]] = node
                stack.extend(v for v in node.values()
                             if isinstance(v, (dict, list)))
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
                continue
            if not isinstance(node, dict):
                continue
            stack.extend(v for v in node.values()
                         if isinstance(v, (dict, list)))
            if node.get("@type") != "JobPosting":
                continue
            org = node.get("hiringOrganization") or {}
            if isinstance(org, dict) and not org.get("name") \
                    and org.get("@id"):
                org = by_id.get(org["@id"], org)
            loc = node.get("jobLocation") or {}
            if isinstance(loc, list):
                loc = loc[0] if loc else {}
            addr = (loc.get("address") or {}) if isinstance(loc, dict) \
                else {}
            if isinstance(addr, str):
                location = addr
            else:
                location = ", ".join(
                    str(addr.get(k, "")) for k in
                    ("addressLocality", "addressRegion",
                     "addressCountry") if addr.get(k))
            sal = node.get("baseSalary") or {}
            sal_val = sal.get("value") or {} if isinstance(sal, dict) \
                else {}
            j = JobPosting(
                title=strip_html(str(node.get("title", "")), 300),
                company=(org.get("name", "") if isinstance(org, dict)
                         else str(org)),
                location=location or (
                    "Remote" if node.get("jobLocationType")
                    == "TELECOMMUTE" else ""),
                remote=node.get("jobLocationType") == "TELECOMMUTE",
                url=node.get("url") or page_url,
                apply_url=node.get("url") or page_url,
                source=source_name,
                job_type=str(node.get("employmentType", "")).replace(
                    "_", "-").title(),
                description=strip_html(str(node.get("description", ""))),
                posted_at=parse_date(node.get("datePosted")),
                deadline=parse_date(node.get("validThrough")),
                tags=[str(node[k]) for k in
                      ("industry", "occupationalCategory",
                       "qualifications") if node.get(k)],
                external_id=(
                    str(node.get("@id", "")).rsplit("-", 1)[-1]
                    if "listing-" in str(node.get("@id", "")) else ""))
            if isinstance(sal_val, dict) and (
                    sal_val.get("minValue") or sal_val.get("maxValue")
                    or sal_val.get("value")):
                j.salary_min = sal_val.get("minValue") \
                    or sal_val.get("value")
                j.salary_max = sal_val.get("maxValue") \
                    or sal_val.get("value")
                j.salary_currency = sal.get("currency", "")
                unit = str(sal_val.get("unitText", "")).lower()
                mult = {"month": 12, "hour": 2080, "week": 52,
                        "day": 260}.get(unit, 1)
                if j.salary_min:
                    j.salary_min = float(j.salary_min) * mult
                if j.salary_max:
                    j.salary_max = float(j.salary_max) * mult
                j.salary_text = (f"{j.salary_currency} "
                                 f"{j.salary_min or '?'}–"
                                 f"{j.salary_max or '?'}")
            if j.title:
                jobs.append(j)
    return jobs


_JB_EMBEDDED = {
    "company": r'"employer_name"\s*:\s*"([^"]+)"',
    "location": r'"location_name"\s*:\s*"([^"]+)"',
    "job_type": r'"work_type"\s*:\s*"([^"]+)"',
    "category": r'"category_name"\s*:\s*"([^"]+)"',
    "level": r'"experience_level"\s*:\s*"([^"]+)"',
}


def enrich_jobberman_detail(job: JobPosting,
                            html_text: str) -> JobPosting:
    """Merge a Jobberman detail page into a listing-card job.
    Detail fills blanks; never overwrites with emptier data."""
    if not html_text or "just a moment" in html_text.lower()[:4000]:
        return job
    detail = parse_jsonld_jobs(html_text, job.url, "jobberman")
    if detail:
        d = detail[0]
        job.company = job.company or d.company
        job.location = job.location or d.location
        job.job_type = job.job_type or d.job_type
        job.remote = job.remote or d.remote
        job.posted_at = job.posted_at or d.posted_at
        job.deadline = job.deadline or d.deadline
        job.external_id = job.external_id or d.external_id
        if len(d.description) > len(job.description):
            job.description = d.description
        if d.salary_min and not job.salary_min:
            job.salary_min, job.salary_max = d.salary_min, d.salary_max
            job.salary_currency = d.salary_currency
            job.salary_text = d.salary_text
        for tag in d.tags:
            if tag not in job.tags:
                job.tags.append(tag)
    for field_name, pattern in _JB_EMBEDDED.items():
        m = re.search(pattern, html_text)
        if not m:
            continue
        value = strip_html(
            m.group(1).replace("\\/", "/"), 200).strip()
        if not value:
            continue
        if field_name in ("category", "level"):
            if value not in job.tags:
                job.tags.append(value)
        elif not getattr(job, field_name) or (
                field_name == "location"
                and len(value) > len(job.location)):
            setattr(job, field_name, value)
    if "remote" in job.location.lower():
        job.remote = True
    if not job.description:
        m = re.search(
            r'<meta[^>]+property="og:description"[^>]+content="([^"]+)"',
            html_text, re.I)
        if m:
            job.description = strip_html(m.group(1), 2000)
    return job


def _src_jobberman(fetcher, query, limit, enrich_limit=5):
    """Listing cards + bounded detail enrichment (top 5 embedded;
    the standalone host enriches 20). A failed detail page leaves
    the card intact and is named in warnings."""
    url = "https://www.jobberman.com/jobs"
    if query:
        url += "?q=" + urllib.parse.quote(query)
    html_text = fetcher.get_text(url)
    if "just a moment" in html_text.lower()[:4000]:
        raise SourceError(
            "jobberman: bot-challenge page, not job data")
    jobs = parse_jsonld_jobs(html_text, url, "jobberman")
    if not jobs:
        seen = set()
        for m in re.finditer(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
                             html_text, re.S | re.I):
            href, inner = m.group(1), m.group(2)
            if not re.search(r"/listings/[^\"'#?]+", href):
                continue
            full = urllib.parse.urljoin(url, href.split("?")[0])
            if full in seen or full.rstrip("/") == url.rstrip("/"):
                continue
            seen.add(full)
            title = strip_html(inner, 200).split("\n")[0].strip()
            if len(title) < 4:
                slug = full.rstrip("/").rsplit("/", 1)[-1]
                slug = re.sub(r"-[a-z0-9]{5,8}$", "", slug)
                title = slug.replace("-", " ").strip().title()
            if len(title) < 4:
                continue
            jobs.append(JobPosting(
                title=title, url=full, apply_url=full,
                source="jobberman",
                remote="remote" in title.lower()))
        if not jobs:
            raise SourceError(
                "jobberman: no listing anchors matched — page shape "
                "may have changed")
    jobs = _filter(jobs, query, limit)
    warnings, enriched = [], 0
    for job in jobs[:enrich_limit]:
        if job.description and job.company and job.location:
            continue
        try:
            enrich_jobberman_detail(job, fetcher.get_text(job.url))
            enriched += 1
        except SourceError as e:
            warnings.append(f"detail {job.url}: {e}")
    if enriched:
        warnings.append(f"enriched {enriched} detail pages")
    return jobs, warnings


SOURCES = {
    "remoteok": _src_remoteok, "remotive": _src_remotive,
    "arbeitnow": _src_arbeitnow, "jobicy": _src_jobicy,
    "hackernews": _src_hackernews,
}


# ── dedupe ──────────────────────────────────────────────────────

def _url_key(url: str) -> str:
    u = (url or "").strip().lower()
    u = re.sub(r"^https?://(www\.)?", "", u).rstrip("/")
    return u.split("?")[0].split("#")[0]


def _richness(j: JobPosting) -> int:
    return (len(j.description) // 200 + (3 if j.salary_min else 0)
            + (2 if j.company else 0) + (2 if j.posted_at else 0)
            + len(j.tags) + (1 if j.apply_url else 0))


def _merge_into(keep: JobPosting, other: JobPosting) -> None:
    for s in [other.source] + list(other.sources):
        if s and s not in keep.sources and s != keep.source:
            keep.sources.append(s)
    for t in other.tags:
        if t not in keep.tags:
            keep.tags.append(t)
    for f in ("company", "location", "apply_url", "job_type",
              "salary_text", "salary_currency", "posted_at",
              "deadline", "external_id"):
        if not getattr(keep, f) and getattr(other, f):
            setattr(keep, f, getattr(other, f))
    if keep.salary_min is None and other.salary_min is not None:
        keep.salary_min, keep.salary_max = (
            other.salary_min, other.salary_max)
    if len(other.description) > len(keep.description):
        keep.description = other.description
    keep.remote = keep.remote or other.remote
    if other.posted_at and (not keep.posted_at
                            or other.posted_at > keep.posted_at):
        keep.posted_at = other.posted_at


def dedupe_jobs(jobs: list) -> tuple:
    """-> (unique jobs, merged_count). Same role on 4 boards = one
    record; nothing dropped silently — merged count is reported."""
    groups: dict = {}
    order: list = []
    merged = 0
    for job in jobs:
        if not job.title.strip():
            merged += 1
            continue
        fp = job.fingerprint()
        hit = groups.get(fp)
        if hit is None and (job.url or job.apply_url):
            ukey = _url_key(job.url or job.apply_url)
            for cand in order:
                if ukey and ukey == _url_key(cand.url or cand.apply_url):
                    hit = cand
                    break
        if hit is None:
            jt, jc = tokens(job.title), norm(job.company)
            if jc:
                for cand in order:
                    if norm(cand.company) != jc:
                        continue
                    ct = tokens(cand.title)
                    if jt and ct and len(jt & ct) / len(jt | ct) >= 0.85:
                        hit = cand
                        break
        if hit is None:
            job.sources = [s for s in job.sources
                           if s and s != job.source]
            groups[fp] = job
            order.append(job)
        else:
            merged += 1
            if _richness(job) > _richness(hit):
                _merge_into(job, hit)
                job.sources = [s for s in job.sources
                               if s != job.source]
                order[order.index(hit)] = job
                groups[fp] = job
                groups[hit.fingerprint()] = job
            else:
                _merge_into(hit, job)
    return order, merged


# ── ranking ─────────────────────────────────────────────────────

def matched_skills(job: JobPosting, profile: SeekerProfile) -> list:
    hay = norm(job.title + " " + " ".join(job.tags) + " "
               + job.description)
    return [s for s in profile.skills if norm(s) and norm(s) in hay]


def score_job(job: JobPosting, profile: SeekerProfile,
              today=None) -> tuple:
    """0-100, explainable — every point names why. Hard exclusions
    score 0 with the reason stated, never silently hidden."""
    reasons: list = []
    title_n, company_n = norm(job.title), norm(job.company)
    hay = norm(job.title + " " + job.company + " "
               + " ".join(job.tags) + " " + job.description[:2000])
    for bad in profile.exclude_companies:
        if norm(bad) and norm(bad) in company_n:
            return 0.0, [f"excluded company: {job.company}"]
    for bad in profile.exclude_keywords:
        if norm(bad) and norm(bad) in hay:
            return 0.0, [f"excluded keyword: {bad}"]
    if profile.remote_only and not job.remote:
        return 0.0, ["not remote (profile is remote-only)"]
    if profile.job_types and job.job_type and not any(
            norm(t) in norm(job.job_type)
            or norm(job.job_type) in norm(t)
            for t in profile.job_types):
        return 0.0, [f"job type {job.job_type} not in profile types"]
    score = 0.0
    best_title = 0.0
    for target in profile.target_titles:
        tn = norm(target)
        if tn and tn in title_n:
            best_title = max(best_title, 35.0)
        else:
            tt, jt = tokens(target), tokens(job.title)
            if tt and jt:
                best_title = max(
                    best_title, 35.0 * len(tt & jt) / len(tt))
    if best_title:
        score += best_title
        reasons.append(f"title fit +{best_title:.0f}")
    elif profile.target_titles:
        reasons.append("title outside targets")
    hits = matched_skills(job, profile)
    if profile.skills:
        pts = 35.0 * len(hits) / len(profile.skills)
        score += pts
        if hits:
            reasons.append(
                f"skills {len(hits)}/{len(profile.skills)}: "
                f"{', '.join(hits[:6])} +{pts:.0f}")
        else:
            reasons.append("no profile skills named in posting")
    loc_n = norm(job.location)
    if job.remote:
        score += 12
        reasons.append("remote +12")
    elif profile.locations and loc_n:
        if any(norm(p) in loc_n or loc_n in norm(p)
               for p in profile.locations):
            score += 12
            reasons.append(f"location match: {job.location} +12")
        else:
            reasons.append(f"location differs: {job.location}")
    elif loc_n:
        score += 6
        reasons.append(f"location stated: {job.location} +6")
    if profile.salary_floor and job.salary_min:
        if job.salary_currency and profile.salary_currency and \
                job.salary_currency != profile.salary_currency:
            reasons.append(
                f"salary {job.salary_text} (different currency, "
                "not compared)")
        elif (job.salary_max or job.salary_min) >= profile.salary_floor:
            score += 10
            reasons.append(f"pay meets floor: {job.salary_text} +10")
        else:
            reasons.append(f"pay below floor: {job.salary_text}")
    elif job.salary_min:
        score += 4
        reasons.append(f"pay stated: {job.salary_text} +4")
    age = days_old(job.posted_at, today)
    if age is not None:
        if age <= 3:
            score += 8
            reasons.append(f"fresh ({age}d old) +8")
        elif age <= 14:
            score += 5
            reasons.append(f"recent ({age}d old) +5")
        elif age <= 30:
            score += 2
            reasons.append(f"{age}d old +2")
        else:
            reasons.append(f"stale ({age}d old)")
    if job.deadline:
        left = days_old(job.deadline, today)
        if left is not None and left > 0:
            reasons.append(f"deadline passed {left}d ago")
            score = min(score, 5.0)
    return round(max(0.0, min(100.0, score)), 1), reasons


def rank_jobs(jobs: list, profile: SeekerProfile, today=None) -> list:
    for job in jobs:
        job.score, job.score_reasons = score_job(job, profile, today)
    return sorted(jobs, key=lambda j: (-j.score, j.title.lower()))


# ── profiles / onboarding ───────────────────────────────────────

QUESTIONS = [
    ("name", "Your full name (as it should appear on applications)",
     "text"),
    ("headline", "Headline, e.g. 'Customer support specialist, 3 yrs'",
     "text"),
    ("email", "Email employers should reply to", "text"),
    ("phone", "Phone / WhatsApp number", "text"),
    ("location", "Where you live (city, state)", "text"),
    ("target_titles", "Job titles you want (comma separated)", "list"),
    ("skills", "Skills, tools, languages (comma separated)", "list"),
    ("years_experience",
     "Years of experience (number, blank if unsure)", "number"),
    ("education",
     "Highest education, e.g. 'BSc Accounting, UNILAG 2022'", "text"),
    ("summary", "Two or three sentences about your work so far",
     "text"),
    ("achievements",
     "Achievements with numbers if you have them (comma separated)",
     "list"),
    ("links", "Links: LinkedIn, portfolio, GitHub (comma separated)",
     "list"),
    ("locations",
     "Places you can work (comma separated; blank = anywhere stated)",
     "list"),
    ("remote_only", "Remote only? (yes/no)", "bool"),
    ("job_types",
     "Job types: full-time, part-time, contract, internship "
     "(comma separated)", "list"),
    ("salary_floor",
     "Minimum monthly pay you would accept in NGN (blank = no floor)",
     "money"),
    ("exclude_keywords",
     "Words that kill a job for you, e.g. 'commission only' "
     "(comma separated)", "list"),
    ("exclude_companies", "Companies to never show (comma separated)",
     "list"),
]
FIELDS = [q[0] for q in QUESTIONS]
REQUIRED_FOR_RANKING = ("target_titles", "skills")


def profile_key(label: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "-", (label or "").lower()).strip("-")
    if not key:
        raise ValueError("profile label must contain letters or numbers")
    return key[:40]


def _split_list(value) -> list:
    items = (value if isinstance(value, list)
             else re.split(r"[,;\n]", str(value or "")))
    out, seen = [], set()
    for item in items:
        item = str(item).strip()
        if item and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item[:120])
    return out[:40]


def normalise_answers(answers: dict) -> tuple:
    clean, errors = {}, []
    for field_name, raw in (answers or {}).items():
        if field_name not in FIELDS and field_name != "salary_currency":
            errors.append(f"unknown profile field: {field_name}")
            continue
        kind = dict((q[0], q[2]) for q in QUESTIONS).get(
            field_name, "text")
        if raw in (None, "", []):
            continue
        if kind == "list":
            clean[field_name] = _split_list(raw)
        elif kind == "bool":
            if isinstance(raw, bool):
                clean[field_name] = raw
            elif str(raw).strip().lower() in (
                    "yes", "y", "true", "1", "remote"):
                clean[field_name] = True
            elif str(raw).strip().lower() in ("no", "n", "false", "0"):
                clean[field_name] = False
            else:
                errors.append(
                    f"{field_name}: answer yes or no, got {raw!r}")
        elif kind in ("number", "money"):
            text = re.sub(r"[₦$,\s]", "", str(raw)).lower()
            mult = 1.0
            if text.endswith("k"):
                mult, text = 1000.0, text[:-1]
            elif text.endswith("m"):
                mult, text = 1_000_000.0, text[:-1]
            try:
                value = float(text) * mult
            except ValueError:
                errors.append(f"{field_name}: not a number: {raw!r}")
                continue
            if value < 0 or (kind == "number" and value > 60):
                errors.append(f"{field_name}: out of range: {raw!r}")
                continue
            clean[field_name] = value * 12 if kind == "money" else value
            if kind == "money":
                clean["salary_currency"] = "NGN"
        else:
            clean[field_name] = str(raw).strip()[:2000]
    if clean.get("email") and "@" not in clean["email"]:
        errors.append("email: does not look like an email address")
    return clean, errors


def apply_answers(profile: SeekerProfile, answers: dict) -> tuple:
    clean, errors = normalise_answers(answers)
    data = profile.to_dict()
    data.update(clean)
    return SeekerProfile.from_dict(data), errors


def completeness(profile: SeekerProfile) -> dict:
    data = profile.to_dict()
    answered = [f for f in FIELDS
                if data.get(f) not in (None, "", [], False)]
    missing = [f for f in FIELDS if f not in answered]
    return {
        "percent": round(100 * len(answered) / len(FIELDS)),
        "answered": answered, "missing": missing,
        "ready_for_ranking": all(data.get(f)
                                 for f in REQUIRED_FOR_RANKING),
    }


def next_question(profile: SeekerProfile, skipped=()):
    data = profile.to_dict()
    for field_name, prompt, kind in QUESTIONS:
        if field_name in skipped:
            continue
        if data.get(field_name) in (None, "", []):
            return {"field": field_name, "prompt": prompt,
                    "kind": kind}
    return None


# ── drafts (facts only, placeholders named, never submitted) ────

def _placeholder(missing: list, label: str) -> str:
    tag = f"[{label}]"
    if tag not in missing:
        missing.append(tag)
    return tag


def draft_application(job: JobPosting,
                      profile: SeekerProfile) -> ApplicationDraft:
    missing: list = []
    hits = matched_skills(job, profile)
    name = profile.name or _placeholder(missing, "your full name")
    company = job.company or "your organisation"
    role = job.title or "the advertised role"
    lines = [f"Dear {company} Hiring Team,", ""]
    intro = f"I am writing to apply for the {role} position"
    if job.location:
        intro += f" ({job.location})"
    intro += "."
    if profile.headline:
        intro += f" I am a {profile.headline}"
        if profile.years_experience:
            intro += (f" with {profile.years_experience:g} years "
                      "of experience")
        intro += "."
    elif profile.years_experience:
        intro += (f" I bring {profile.years_experience:g} years of "
                  "relevant experience.")
    else:
        intro += " " + _placeholder(
            missing, "one line: your current role / headline")
    lines += [intro, ""]
    if hits:
        lines.append(
            "The posting calls for " + ", ".join(hits[:6])
            + " — these are core parts of my work"
            + (f" ({', '.join(profile.skills[:8])})"
               if profile.skills else "") + ".")
        lines.append("")
    elif profile.skills:
        lines.append(
            "My core skills include "
            + ", ".join(profile.skills[:8]) + ".")
        lines.append("")
    else:
        lines.append(_placeholder(
            missing, "your key skills relevant to this role"))
        lines.append("")
    if profile.summary:
        lines += [profile.summary.strip(), ""]
    if profile.achievements:
        lines.append("Relevant highlights:")
        lines += [f"- {a}" for a in profile.achievements[:5]]
        lines.append("")
    if profile.education:
        lines += [f"Education: {profile.education}.", ""]
    if profile.links:
        lines += ["Work samples / profiles: "
                  + " · ".join(profile.links), ""]
    lines.append(
        f"I would welcome the chance to discuss how I can contribute "
        f"to {company}. Thank you for your consideration.")
    lines += ["", "Kind regards,", name]
    contact = " · ".join(
        x for x in (profile.email, profile.phone, profile.location)
        if x)
    lines.append(contact or _placeholder(missing, "your email / phone"))
    checklist = [
        "Open the posting and re-read requirements: "
        + (job.apply_url or job.url or "[no link captured]"),
        "Fill every [bracketed placeholder] — none may remain",
        "Attach CV (PDF, named with your name + role)",
    ]
    if job.deadline:
        checklist.append(f"Deadline: {job.deadline}")
    if hits:
        checklist.append(
            "Mirror these posting keywords in your CV: "
            + ", ".join(hits[:6]))
    checklist.append(
        "Submit it yourself on the employer's page — JobForge "
        "never submits for you")
    return ApplicationDraft(
        job_id=job.id or 0, cover_letter="\n".join(lines),
        checklist=checklist, matched_skills=hits,
        missing_info=missing)


def tailor_notes(job: JobPosting, profile: SeekerProfile) -> dict:
    hits = matched_skills(job, profile)
    claimed = {norm(s) for s in profile.skills}
    posting_terms = [t for t in job.tags if norm(t) not in claimed]
    return {"matched_skills": hits,
            "posting_terms_not_claimed": posting_terms[:15]}


# ── store (SQLite, js_* schema shared with JobForge) ────────────

_SCHEMA = """
CREATE TABLE IF NOT EXISTS js_jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fingerprint TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL, company TEXT DEFAULT '', location TEXT DEFAULT '',
  url TEXT DEFAULT '', apply_url TEXT DEFAULT '', source TEXT DEFAULT '',
  sources TEXT DEFAULT '[]', description TEXT DEFAULT '',
  tags TEXT DEFAULT '[]', job_type TEXT DEFAULT '',
  remote INTEGER DEFAULT 0, salary_text TEXT DEFAULT '',
  salary_min REAL, salary_max REAL, salary_currency TEXT DEFAULT '',
  posted_at TEXT DEFAULT '', deadline TEXT DEFAULT '',
  external_id TEXT DEFAULT '', status TEXT DEFAULT 'new',
  score REAL DEFAULT 0, score_reasons TEXT DEFAULT '[]',
  first_seen TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS js_drafts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER NOT NULL, cover_letter TEXT DEFAULT '',
  answers TEXT DEFAULT '{}', checklist TEXT DEFAULT '[]',
  matched_skills TEXT DEFAULT '[]', missing_info TEXT DEFAULT '[]',
  status TEXT DEFAULT 'draft', created_at TEXT, updated_at TEXT,
  submitted_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS js_profiles (
  key TEXT PRIMARY KEY, label TEXT DEFAULT '', data TEXT DEFAULT '{}',
  created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS js_job_scores (
  profile_key TEXT NOT NULL, job_id INTEGER NOT NULL,
  score REAL DEFAULT 0, reasons TEXT DEFAULT '[]',
  PRIMARY KEY(profile_key, job_id));
CREATE TABLE IF NOT EXISTS js_digest_seen (
  profile_key TEXT NOT NULL, job_id INTEGER NOT NULL,
  digested_at TEXT, PRIMARY KEY(profile_key, job_id));
CREATE TABLE IF NOT EXISTS js_onboard_state (
  profile_key TEXT PRIMARY KEY, skipped TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS js_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT,
  query TEXT DEFAULT '', report TEXT DEFAULT '{}');
"""


def default_store_path(env=None) -> Path:
    env = os.environ if env is None else env
    raw = str(env.get("JOBFORGE_EMBED_DB") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".nomorals" / "jobforge_embed.db"


def _loads(raw, fallback):
    try:
        return json.loads(raw or "")
    except (ValueError, TypeError):
        return fallback


class EmbedStore:
    def __init__(self, path):
        path = Path(path)
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self.conn.executescript(_SCHEMA)
            self.conn.commit()

    def close(self):
        with self._lock:
            self.conn.close()

    def save_profile(self, profile, key="default", label=""):
        now = _utcnow_iso()
        with self._lock:
            self.conn.execute(
                "INSERT INTO js_profiles(key,label,data,created_at,"
                "updated_at) VALUES(?,?,?,?,?) ON CONFLICT(key) DO "
                "UPDATE SET label=CASE WHEN excluded.label='' THEN "
                "js_profiles.label ELSE excluded.label END, "
                "data=excluded.data, updated_at=excluded.updated_at",
                (key, label, json.dumps(profile.to_dict()), now, now))
            self.conn.commit()

    def load_profile(self, key="default") -> SeekerProfile:
        with self._lock:
            row = self.conn.execute(
                "SELECT data FROM js_profiles WHERE key=?",
                (key,)).fetchone()
        if not row:
            return SeekerProfile()
        try:
            return SeekerProfile.from_dict(
                json.loads(row["data"] or "{}"))
        except ValueError:
            return SeekerProfile()

    def save_job_score(self, key, job_id, score, reasons):
        with self._lock:
            self.conn.execute(
                "INSERT INTO js_job_scores(profile_key,job_id,score,"
                "reasons) VALUES(?,?,?,?) ON CONFLICT(profile_key,"
                "job_id) DO UPDATE SET score=excluded.score, "
                "reasons=excluded.reasons",
                (key, job_id, score, json.dumps(reasons)))
            self.conn.commit()

    def digested_job_ids(self, key) -> set:
        with self._lock:
            return {r[0] for r in self.conn.execute(
                "SELECT job_id FROM js_digest_seen WHERE profile_key=?",
                (key,))}

    def mark_digested(self, key, job_ids):
        now = _utcnow_iso()
        with self._lock:
            self.conn.executemany(
                "INSERT OR IGNORE INTO js_digest_seen(profile_key,"
                "job_id,digested_at) VALUES(?,?,?)",
                [(key, j, now) for j in job_ids])
            self.conn.commit()

    def onboard_skipped(self, key) -> list:
        with self._lock:
            row = self.conn.execute(
                "SELECT skipped FROM js_onboard_state "
                "WHERE profile_key=?", (key,)).fetchone()
        return _loads(row["skipped"], []) if row else []

    def set_onboard_skipped(self, key, skipped):
        with self._lock:
            self.conn.execute(
                "INSERT INTO js_onboard_state(profile_key,skipped) "
                "VALUES(?,?) ON CONFLICT(profile_key) DO UPDATE SET "
                "skipped=excluded.skipped",
                (key, json.dumps(skipped)))
            self.conn.commit()

    def upsert_job(self, job) -> tuple:
        """-> (id, is_new). Refresh keeps the human's status mark."""
        fp = job.fingerprint()
        now = _utcnow_iso()
        vals = (job.title, job.company, job.location, job.url,
                job.apply_url, job.source, json.dumps(job.sources),
                job.description[:4000], json.dumps(job.tags),
                job.job_type, 1 if job.remote else 0, job.salary_text,
                job.salary_min, job.salary_max, job.salary_currency,
                job.posted_at, job.deadline, job.external_id, job.score,
                json.dumps(job.score_reasons), now)
        with self._lock:
            row = self.conn.execute(
                "SELECT id FROM js_jobs WHERE fingerprint=?",
                (fp,)).fetchone()
            if row:
                self.conn.execute(
                    "UPDATE js_jobs SET title=?,company=?,location=?,"
                    "url=?,apply_url=?,source=?,sources=?,"
                    "description=?,tags=?,job_type=?,remote=?,"
                    "salary_text=?,salary_min=?,salary_max=?,"
                    "salary_currency=?,posted_at=?,deadline=?,"
                    "external_id=?,score=?,score_reasons=?,last_seen=? "
                    "WHERE id=?", (*vals, row["id"]))
                self.conn.commit()
                return row["id"], False
            cur = self.conn.execute(
                "INSERT INTO js_jobs(title,company,location,url,"
                "apply_url,source,sources,description,tags,job_type,"
                "remote,salary_text,salary_min,salary_max,"
                "salary_currency,posted_at,deadline,external_id,score,"
                "score_reasons,last_seen,fingerprint,status,first_seen) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (*vals, fp,
                 job.status if job.status in JOB_STATUSES else "new",
                 now))
            self.conn.commit()
            return cur.lastrowid, True

    def get_job(self, job_id):
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM js_jobs WHERE id=?",
                (job_id,)).fetchone()
        return _row_to_job(row) if row else None

    def list_jobs(self, limit=100, profile_key="") -> list:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM js_jobs ORDER BY score DESC, "
                "last_seen DESC LIMIT ?",
                (max(1, min(limit, 1000)),)).fetchall()
            jobs = [_row_to_job(r) for r in rows]
            if profile_key:
                scores = {r["job_id"]: r for r in self.conn.execute(
                    "SELECT job_id,score,reasons FROM js_job_scores "
                    "WHERE profile_key=?", (profile_key,))}
                for job in jobs:
                    if job.id in scores:
                        job.score = scores[job.id]["score"]
                        job.score_reasons = _loads(
                            scores[job.id]["reasons"], [])
                jobs.sort(key=lambda j: (-j.score, j.title.lower()))
        return jobs

    def set_job_status(self, job_id, status) -> bool:
        if status not in JOB_STATUSES:
            raise ValueError(f"status must be one of {JOB_STATUSES}")
        with self._lock:
            cur = self.conn.execute(
                "UPDATE js_jobs SET status=? WHERE id=?",
                (status, job_id))
            self.conn.commit()
            return cur.rowcount > 0

    def job_counts(self) -> dict:
        with self._lock:
            rows = self.conn.execute(
                "SELECT status, COUNT(*) c FROM js_jobs "
                "GROUP BY status").fetchall()
        out = {s: 0 for s in JOB_STATUSES}
        out.update({r["status"]: r["c"] for r in rows})
        out["total"] = sum(out[s] for s in JOB_STATUSES)
        return out

    def add_draft(self, draft) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO js_drafts(job_id,cover_letter,answers,"
                "checklist,matched_skills,missing_info,status,"
                "created_at,updated_at,submitted_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (draft.job_id, draft.cover_letter,
                 json.dumps(draft.answers), json.dumps(draft.checklist),
                 json.dumps(draft.matched_skills),
                 json.dumps(draft.missing_info), draft.status,
                 draft.created_at, draft.updated_at,
                 draft.submitted_at))
            self.conn.commit()
            draft.id = cur.lastrowid
            return draft.id

    def list_drafts(self, status="", limit=100) -> list:
        with self._lock:
            if status:
                rows = self.conn.execute(
                    "SELECT * FROM js_drafts WHERE status=? "
                    "ORDER BY id DESC LIMIT ?",
                    (status, limit)).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM js_drafts ORDER BY id DESC LIMIT ?",
                    (limit,)).fetchall()
        return [_row_to_draft(r) for r in rows]

    def log_run(self, query, report) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO js_runs(started_at,query,report) "
                "VALUES(?,?,?)",
                (_utcnow_iso(), query, json.dumps(report)))
            self.conn.commit()
            return cur.lastrowid

    def last_run(self):
        with self._lock:
            row = self.conn.execute(
                "SELECT query,report FROM js_runs ORDER BY id DESC "
                "LIMIT 1").fetchone()
        if not row:
            return None
        return {"query": row["query"],
                "report": _loads(row["report"], {})}

    def prune(self):
        """Bounded store: dismissed/oldest jobs and old drafts go
        first; saved/drafted jobs are never pruned ahead of them."""
        with self._lock:
            total = self.conn.execute(
                "SELECT COUNT(*) FROM js_jobs").fetchone()[0]
            if total > MAX_JOBS:
                self.conn.execute(
                    "DELETE FROM js_jobs WHERE id IN (SELECT id FROM "
                    "js_jobs ORDER BY CASE status WHEN 'dismissed' "
                    "THEN 0 WHEN 'new' THEN 1 ELSE 2 END, id ASC "
                    "LIMIT ?)", (total - MAX_JOBS,))
            drafts = self.conn.execute(
                "SELECT COUNT(*) FROM js_drafts").fetchone()[0]
            if drafts > MAX_DRAFTS:
                self.conn.execute(
                    "DELETE FROM js_drafts WHERE id IN (SELECT id "
                    "FROM js_drafts ORDER BY id ASC LIMIT ?)",
                    (drafts - MAX_DRAFTS,))
            self.conn.commit()


def _row_to_job(r) -> JobPosting:
    return JobPosting(
        id=r["id"], title=r["title"], company=r["company"],
        location=r["location"], url=r["url"],
        apply_url=r["apply_url"], source=r["source"],
        sources=_loads(r["sources"], []), description=r["description"],
        tags=_loads(r["tags"], []), job_type=r["job_type"],
        remote=bool(r["remote"]), salary_text=r["salary_text"],
        salary_min=r["salary_min"], salary_max=r["salary_max"],
        salary_currency=r["salary_currency"],
        posted_at=r["posted_at"], deadline=r["deadline"],
        external_id=r["external_id"], status=r["status"],
        score=r["score"], score_reasons=_loads(r["score_reasons"], []),
        fetched_at=r["last_seen"] or "")


def _row_to_draft(r) -> ApplicationDraft:
    return ApplicationDraft(
        id=r["id"], job_id=r["job_id"], cover_letter=r["cover_letter"],
        answers=_loads(r["answers"], {}),
        checklist=_loads(r["checklist"], []),
        matched_skills=_loads(r["matched_skills"], []),
        missing_info=_loads(r["missing_info"], []),
        status=r["status"], created_at=r["created_at"] or "",
        updated_at=r["updated_at"] or "",
        submitted_at=r["submitted_at"] or "")


# ── pipeline + digest ───────────────────────────────────────────

def run_search(store, query="", fetcher=None, profile_key="default",
               limit_per_source=PER_SOURCE_LIMIT) -> dict:
    """Fetch all boards in parallel -> dedupe -> rank -> persist.
    Partial failure named per source; all-down raises SourceError
    instead of reporting an empty success."""
    profile = store.load_profile(profile_key)
    fetcher = fetcher or Fetcher()
    q = query or (profile.target_titles[0]
                  if profile.target_titles else "")

    def one(name):
        if name == "jobberman":
            jobs, warnings = _src_jobberman(
                fetcher, q, limit_per_source)
            return name, jobs, warnings
        return name, SOURCES[name](fetcher, q, limit_per_source), []

    per_source, all_jobs = [], []
    with ThreadPoolExecutor(max_workers=len(DEFAULT_SOURCES)) as ex:
        futures = {ex.submit(one, n): n for n in DEFAULT_SOURCES}
        results = {}
        for fut, name in futures.items():
            try:
                results[name] = fut.result()
            except SourceError as e:
                results[name] = (name, None, str(e))
            except Exception as e:  # one board's parser != run dead
                results[name] = (
                    name, None, f"unexpected {type(e).__name__}: {e}")
    for name in DEFAULT_SOURCES:
        _n, jobs, extra = results[name]
        if jobs is None:
            per_source.append(
                {"source": name, "ok": False, "error": extra})
        else:
            entry = {"source": name, "ok": True,
                     "fetched": len(jobs)}
            if extra:
                entry["warnings"] = extra
            per_source.append(entry)
            all_jobs.extend(jobs)
    if not any(s["ok"] for s in per_source):
        report = {"query": q, "profile": profile_key,
                  "sources": per_source, "fetched": 0, "unique": 0,
                  "merged_duplicates": 0, "new": 0}
        store.log_run(q, report)
        raise SourceError(
            "all sources failed: " + "; ".join(
                f"{s['source']}: {s['error']}" for s in per_source))
    unique, merged = dedupe_jobs(all_jobs)
    ranked = rank_jobs(unique, profile)
    new = 0
    for job in ranked:
        job_id, is_new = store.upsert_job(job)
        job.id = job_id
        store.save_job_score(profile_key, job_id, job.score,
                             job.score_reasons)
        new += 1 if is_new else 0
    store.prune()
    report = {"query": q, "profile": profile_key,
              "sources": per_source, "fetched": len(all_jobs),
              "unique": len(unique), "merged_duplicates": merged,
              "new": new}
    store.log_run(q, report)
    return report


def build_digest(store, profile_key="default", min_score=25.0,
                 limit=10) -> dict:
    """What's new for this profile (seen-ledger: a job is 'new' in
    exactly one digest), top matches, closing soon, drafts waiting."""
    profile = store.load_profile(profile_key)
    seen = store.digested_job_ids(profile_key)
    scored = []
    for job in store.list_jobs(limit=MAX_JOBS):
        job.score, job.score_reasons = score_job(job, profile)
        scored.append(job)
    fresh = [j for j in scored if j.id not in seen
             and j.status == "new" and j.score >= min_score]
    fresh.sort(key=lambda j: (-j.score, j.title.lower()))
    top = sorted((j for j in scored
                  if j.status in ("new", "saved")),
                 key=lambda j: (-j.score, j.title.lower()))[:limit]
    soon = []
    for job in scored:
        if job.deadline and job.status in ("new", "saved"):
            left = days_old(job.deadline)
            if left is not None and -7 <= left <= 0:
                soon.append(job)
    soon.sort(key=lambda j: j.deadline)
    digest = {
        "profile": profile_key,
        "completeness": completeness(profile),
        "new_jobs": fresh[:limit], "new_total": len(fresh),
        "top_matches": top, "closing_soon": soon[:limit],
        "drafts_waiting": len(store.list_drafts(status="draft")),
        "counts": store.job_counts(),
    }
    if fresh:
        store.mark_digested(profile_key, [j.id for j in fresh])
    return digest


# ── bridge-shaped handler ───────────────────────────────────────

HELP = """🧭 JobForge — embedded in Devon (no external host needed)
Jobs found, ranked, drafted. You always send applications yourself.
search <words> — search every board now
list — your top matches
show <id> — full posting + why it scored
save <id> / dismiss <id>
draft <id> — cover-letter draft queued for your review
drafts — draft queue
digest — what's new for you
profile — your profile + completeness
onboard — answer questions so ranking/drafts know you
sources — boards + rung status
Boards: Jobberman · RemoteOK · Remotive · Arbeitnow · Jobicy · Hacker News
An external JOBFORGE_URL host, when set, is preferred; this embedded rung answers otherwise (and if that host is down)."""


def _reply(text, buttons=None, profile="default", intent=""):
    return {"text": text, "buttons": buttons or [],
            "profile": profile, "intent": intent, "rung": "embedded"}


def _btn(label, payload):
    return {"label": label, "payload": payload}


def _job_buttons(job):
    return [_btn("View posting", f"/jobs show {job.id}"),
            _btn("Save it", f"/jobs save {job.id}"),
            _btn("Draft application", f"/jobs draft {job.id}"),
            _btn("Not for me", f"/jobs dismiss {job.id}")]


def _job_text(job):
    bits = [f"[{job.score:.0f}] {job.title}"]
    if job.company:
        bits.append(f"@ {job.company}")
    if job.location:
        bits.append(f"({job.location})")
    if job.salary_text:
        bits.append(job.salary_text)
    via = job.source + (
        " +" + ", ".join(job.sources) if job.sources else "")
    bits.append(f"via {via}")
    return " ".join(bits) + f"\n#{job.id} {job.url}"


def parse_command(text: str) -> tuple:
    t = re.sub(r"^[./!]jobs?\b", "", (text or "").strip(),
               flags=re.I).strip()
    # /jobforge door spelling reaches here via the bridge tail, but
    # accept it too so payloads round-trip from either door.
    t = re.sub(r"^[./!]jobforge\b", "", t, flags=re.I).strip()
    if not t or t.lower() in ("help", "menu", "?"):
        return "help", ""
    head, _, rest = t.partition(" ")
    head = head.lower()
    known = {"search", "list", "show", "save", "dismiss", "draft",
             "drafts", "digest", "profile", "onboard", "answer",
             "skip", "top", "new", "sources", "status"}
    if head in known:
        return ("list" if head in ("top", "new") else head), rest.strip()
    return "search", t


def handle_embedded(text: str, profile: str = "owner", *,
                    store=None, fetcher=None, env=None) -> dict:
    """Same reply shape as the external bridge: {text, buttons,
    profile, intent} (+ rung='embedded' for honest labelling)."""
    try:
        key = profile_key(profile or "owner")
    except ValueError:
        key = "owner"
    own_store = store is None
    if own_store:
        store = EmbedStore(default_store_path(env))
    try:
        return _handle(store, text, key, fetcher)
    finally:
        if own_store:
            store.close()


def _handle(store, text, key, fetcher) -> dict:
    intent, arg = parse_command(text)

    if intent == "help":
        return _reply(HELP, [_btn("Search jobs", "/jobs search"),
                             _btn("My top matches", "/jobs list"),
                             _btn("Set up my profile", "/jobs onboard"),
                             _btn("Today's digest", "/jobs digest")],
                      key, intent)

    if intent in ("sources", "status"):
        counts = store.job_counts()
        last = store.last_run()
        lines = [
            "🧭 JobForge — embedded rung (in Devon, no external host)",
            "Boards: " + " · ".join(DEFAULT_SOURCES),
            f"Stored: {counts['total']} jobs ("
            + (", ".join(f"{s} {counts[s]}" for s in JOB_STATUSES
                         if counts[s]) or "none yet")
            + f") · {len(store.list_drafts(limit=MAX_DRAFTS))} drafts",
        ]
        if last:
            rep = last["report"]
            failed = [s["source"] for s in rep.get("sources", [])
                      if not s.get("ok")]
            lines.append(
                f"Last search: \"{last['query'] or 'all'}\" — "
                f"{rep.get('fetched', 0)} fetched, "
                f"{rep.get('new', 0)} new"
                + (f", down: {', '.join(failed)}" if failed else ""))
        else:
            lines.append("No search yet on this install.")
        lines.append(
            "External JOBFORGE_URL, when set, is preferred; this "
            "rung answers otherwise (and if that host is down). "
            "JOBFORGE_EMBED=off disables it.")
        return _reply("\n".join(lines),
                      [_btn("Search jobs", "/jobs search"),
                       _btn("My top matches", "/jobs list")],
                      key, intent)

    if intent == "search":
        try:
            report = run_search(store, query=arg, fetcher=fetcher,
                                profile_key=key)
        except SourceError as e:
            return _reply(
                f"🧭 JobForge (embedded) — every board failed: {e}\n"
                "Your stored matches are still here; nothing was "
                "faked.",
                [_btn("Show stored matches", "/jobs list"),
                 _btn("Try again", "/jobs search")], key, intent)
        failed = [s["source"] for s in report["sources"]
                  if not s["ok"]]
        profile = store.load_profile(key)
        jobs = [j for j in store.list_jobs(limit=50, profile_key=key)
                if j.status != "dismissed"][:5]
        lines = [
            f"🧭 JobForge (embedded) — found {report['fetched']} "
            f"postings ({report['new']} new, "
            f"{report['merged_duplicates']} duplicates merged)"
            + (f". Boards down: {', '.join(failed)}" if failed else "")
            + f" — ranked for profile '{key}'."]
        lines += [_job_text(j) for j in jobs]
        if not completeness(profile)["ready_for_ranking"]:
            lines.append(
                "Ranking is weak until your profile has target "
                "titles + skills: /jobforge onboard")
        buttons = [_btn("More matches", "/jobs list"),
                   _btn("Digest", "/jobs digest")]
        if jobs:
            buttons = _job_buttons(jobs[0])[:2] + buttons
        return _reply("\n\n".join(lines), buttons, key, intent)

    if intent == "list":
        jobs = [j for j in store.list_jobs(limit=50, profile_key=key)
                if j.status != "dismissed"][:10]
        if not jobs:
            return _reply(
                "No jobs stored yet. Search first — e.g. "
                "/jobforge search accountant",
                [_btn("Search now", "/jobs search")], key, intent)
        return _reply("\n\n".join(_job_text(j) for j in jobs),
                      _job_buttons(jobs[0]), key, intent)

    if intent in ("show", "save", "dismiss", "draft"):
        m = re.search(r"\d+", arg)
        job = store.get_job(int(m.group())) if m else None
        if not job:
            return _reply(
                f"Which job? Send /jobforge list, then "
                f"/jobforge {intent} <id>.",
                [_btn("My top matches", "/jobs list")], key, intent)
        profile = store.load_profile(key)
        job.score, job.score_reasons = score_job(job, profile)
        if intent == "show":
            tailor = tailor_notes(job, profile)
            body = (_job_text(job)
                    + f"\nStatus: {job.status} · posted "
                    f"{job.posted_at or '?'}"
                    + (f" · closes {job.deadline}"
                       if job.deadline else "")
                    + "\nWhy this score: "
                    + ("; ".join(job.score_reasons)
                       or "not ranked yet")
                    + (f"\nYour skills named: "
                       f"{', '.join(tailor['matched_skills'])}"
                       if tailor["matched_skills"] else "")
                    + f"\n\n{(job.description or '(no description captured)')[:1500]}")
            return _reply(body, _job_buttons(job)[1:], key, intent)
        if intent in ("save", "dismiss"):
            status = "saved" if intent == "save" else "dismissed"
            store.set_job_status(job.id, status)
            return _reply(
                f"{'Saved' if status == 'saved' else 'Dismissed'}: "
                f"{job.title} @ {job.company or '?'}",
                [_btn("More matches", "/jobs list")], key, intent)
        draft = draft_application(job, profile)
        store.add_draft(draft)
        store.set_job_status(job.id, "drafted")
        note = ("\nFill before sending: "
                + ", ".join(draft.missing_info)
                if draft.missing_info else "")
        return _reply(
            f"Draft #{draft.id} queued for {job.title} "
            f"@ {job.company or '?'}.{note}\n\n{draft.cover_letter}\n\n"
            "Review it, then apply yourself at the posting link — "
            "JobForge never submits for you.",
            [_btn("Draft queue", "/jobs drafts"),
             _btn("More matches", "/jobs list")], key, intent)

    if intent == "drafts":
        drafts = store.list_drafts(limit=10)
        if not drafts:
            return _reply("Draft queue is empty.",
                          [_btn("My top matches", "/jobs list")],
                          key, intent)
        lines = []
        for d in drafts:
            job = store.get_job(d.job_id)
            lines.append(
                f"Draft #{d.id} [{d.status}] "
                f"{job.title if job else '?'} @ "
                f"{job.company if job else '?'}"
                + (f" · missing {len(d.missing_info)}"
                   if d.missing_info else ""))
        return _reply("\n".join(lines),
                      [_btn("More matches", "/jobs list")],
                      key, intent)

    if intent == "digest":
        digest = build_digest(store, profile_key=key)
        comp = digest["completeness"]
        lines = [f"🧭 JobForge digest (embedded) — {key}"]
        if not comp["ready_for_ranking"]:
            lines.append(
                f"Profile {comp['percent']}% complete — ranking is "
                "weak until target titles + skills are set. Missing: "
                + ", ".join(comp["missing"][:6]))
        lines.append(f"New for you ({digest['new_total']})")
        lines += [_job_text(j) for j in digest["new_jobs"]] or [
            "Nothing new above your score bar."]
        if digest["closing_soon"]:
            lines.append("Closing within 7 days")
            lines += [_job_text(j) for j in digest["closing_soon"]]
        lines.append("Top matches overall")
        lines += [_job_text(j) for j in digest["top_matches"][:5]] \
            or ["No jobs stored yet — run a search."]
        if digest["drafts_waiting"]:
            lines.append(
                f"{digest['drafts_waiting']} draft(s) waiting for "
                "your review. Nothing is ever submitted for you.")
        return _reply("\n\n".join(lines),
                      [_btn("Search fresh jobs", "/jobs search"),
                       _btn("My top matches", "/jobs list")],
                      key, intent)

    if intent == "profile":
        prof = store.load_profile(key)
        comp = completeness(prof)
        who = prof.name or key
        return _reply(
            f"Profile '{key}' ({who}): {comp['percent']}% complete.\n"
            f"Targets: {', '.join(prof.target_titles) or 'not set'}\n"
            f"Skills: {', '.join(prof.skills) or 'not set'}\n"
            + (f"Still missing: {', '.join(comp['missing'][:8])}"
               if comp["missing"] else
               "Complete — ranking and drafts have everything."),
            [_btn("Continue setup", "/jobs onboard"),
             _btn("My top matches", "/jobs list")], key, intent)

    if intent in ("onboard", "answer", "skip"):
        prof = store.load_profile(key)
        skipped = store.onboard_skipped(key)
        if intent == "skip":
            question = next_question(prof, skipped)
            if question and question["field"] not in skipped:
                skipped.append(question["field"])
                store.set_onboard_skipped(key, skipped)
        elif intent == "answer" or (intent == "onboard" and arg):
            question = next_question(prof, skipped)
            if question:
                prof, errors = apply_answers(
                    prof, {question["field"]: arg})
                if errors:
                    return _reply(
                        "That didn't parse: " + "; ".join(errors)
                        + f"\n{question['prompt']}",
                        [_btn("Skip this one", "/jobs skip")],
                        key, intent)
                store.save_profile(prof, key, label=key)
        question = next_question(prof, skipped)
        comp = completeness(prof)
        if not question:
            return _reply(
                f"Profile '{key}' setup done ({comp['percent']}% "
                "answered"
                + (f", skipped: {', '.join(skipped)}" if skipped
                   else "")
                + "). Ranking and drafts use what you gave; "
                "skipped facts stay blank, never invented.",
                [_btn("Search jobs", "/jobs search"),
                 _btn("My top matches", "/jobs list")], key, intent)
        return _reply(
            f"Setting up profile '{key}' ({comp['percent']}% done). "
            f"{question['prompt']}\nReply: /jobforge answer "
            "<your answer> — or tap Skip. Blank facts are never "
            "invented.",
            [_btn("Skip this one", "/jobs skip")], key, intent)

    return _reply(HELP, [], key, "help")
