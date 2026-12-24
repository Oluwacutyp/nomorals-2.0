"""Flat-file skillbook — Devon's ``.md`` skill library (L4).

One topic per Markdown file — or per directory bundle
(``<name>/SKILL.md`` with ``scripts/``, ``examples/`` and
``resources/`` beside it, the Antigravity convention) — with a
small frontmatter header the brain routes by.  Two roots:

* the **seed library** shipped in the repo (``nomorals/skills/library/``)
  — distilled organ knowledge, versioned with the code;
* the **user library** at ``$NM_HOME/skills/`` — distilled drafts land in
  ``drafts/`` and promote into the user root, which *shadows* the seed by
  id (a promoted revision of a seed skill never edits the repo file).

Routing is deterministic token scoring over topics / triggers / title /
summary — no model call, so the seam that assembles task context
(``nomorals.context.engine``) can consult it on every mission cheaply.
Every load is recorded in a JSONL usage log; outcomes are settled when
the mission terminates, and a draft is auto-promoted after it has been
loaded and the mission succeeded in
:data:`PROMOTE_AFTER_SUCCESSES` **distinct** missions (an explicit
``promote`` verb on ``/skills`` also promotes immediately).

This is the *knowledge* half of the skills system.  The executable
package registry in this same package (``registry.py``) is unchanged —
it runs tool chains; this one teaches the brain how.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "PROMOTE_AFTER_SUCCESSES",
    "promote_after_successes",
    "route_limit",
    "SkillDoc",
    "FileSkillLibrary",
    "parse_skill_text",
    "render_index",
    "seed_library_dir",
    "user_skills_dir",
    "default_library",
]

log = logging.getLogger(__name__)

#: A distilled draft promotes automatically once it has been loaded in
#: this many distinct missions that went on to succeed.  Below that it
#: stays a draft: routable, but labelled unproven wherever it surfaces.
PROMOTE_AFTER_SUCCESSES = 2


def promote_after_successes() -> int:
    """Draft auto-promote threshold: ``NM_SKILL_PROMOTE_AFTER``
    (default :data:`PROMOTE_AFTER_SUCCESSES`; ``0`` = promote on the
    first successful settle — no waiting period)."""
    from .manifest import env_cap
    cap = env_cap("NM_SKILL_PROMOTE_AFTER", PROMOTE_AFTER_SUCCESSES)
    return 0 if cap is None else cap


def route_limit(limit: int | None = None) -> int | None:
    """Route result cap: explicit ``limit`` wins; otherwise
    ``NM_SKILL_ROUTE_LIMIT`` (default 5; ``0`` = unlimited → None)."""
    if limit is not None:
        return None if int(limit) <= 0 else int(limit)
    from .manifest import env_cap
    return env_cap("NM_SKILL_ROUTE_LIMIT", 5)


#: Subdirectories of a library root that are machinery, not bundles.
_RESERVED_DIRS = frozenset({"drafts", "disabled", "compiled"})

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with",
    "is", "are", "be", "do", "does", "how", "what", "when", "it", "this",
    "that", "from", "by", "at", "as", "into", "her", "his", "she",
})


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(str(text or "").lower())
            if t not in _STOPWORDS and len(t) > 1]


def seed_library_dir() -> Path:
    return Path(__file__).resolve().parent / "library"


def user_skills_dir() -> Path:
    home = os.environ.get("NM_HOME") or "~/.nomorals"
    return Path(os.path.expanduser(home)) / "skills"


@dataclass(frozen=True)
class SkillDoc:
    """One parsed skill file."""

    id: str
    title: str
    summary: str
    topics: tuple[str, ...] = ()
    triggers: tuple[str, ...] = ()
    layer: str = ""
    version: int = 1
    body: str = ""
    path: str = ""
    origin: str = "seed"          # seed | user | draft
    revises: str = ""             # drafts: the live skill id they amend
    # Craft packs (docs 22+23 Stage A P3): a pack is a skill doc whose
    # frontmatter declares ``kind: pack``; its body carries the pack
    # sections and its fixtures name the executable checks its
    # evaluators run.  Plain skills leave all three empty — the pack
    # schema lives in skills/packs.py, the lifecycle below is shared.
    kind: str = ""                # "" = plain skill | "pack"
    domain: str = ""              # packs: the domain the pack serves
    fixtures: tuple[str, ...] = ()  # packs: executable fixture paths
    # Directory bundles (Antigravity convention): the folder holding
    # this skill's ``SKILL.md`` — "" for flat ``<id>.md`` skills.
    # Companion files (scripts/, examples/, resources/, references/,
    # loose engine files) live under it; see ``bundle_files``.
    bundle_dir: str = ""

    @property
    def is_draft(self) -> bool:
        return self.origin == "draft"

    def bundle_files(self, *, limit: int | None = None) -> tuple[str, ...]:
        """Companion files in this skill's bundle directory, as
        paths relative to the bundle root, sorted.  Every file
        counts — ``scripts/``, ``examples/``, ``resources/``,
        ``references/``, and loose engine files at the root —
        except ``SKILL.md`` itself.  Flat skills have none."""
        if not self.bundle_dir:
            return ()
        root = Path(self.bundle_dir)
        if not root.is_dir():
            return ()
        out = []
        for path in sorted(root.rglob("*")):
            # Only the bundle's own SKILL.md is the doc itself; nested
            # SKILL.md files are companion content and must list.
            if (path.is_file() and path != root / "SKILL.md"
                    and "__pycache__" not in path.parts
                    and path.suffix not in (".pyc", ".pyo")):
                # Generated bytecode is not companion content:
                # importing a bundle script must not change the
                # companion count or the rendered INDEX (wave-47
                # queue: 162 -> 164 after two .pyc landed).
                out.append(path.relative_to(root).as_posix())
        # NM_SKILL_BUNDLE_FILES caps the listing (default 200, 0 = all)
        if limit is None:
            from .manifest import env_cap
            limit = env_cap("NM_SKILL_BUNDLE_FILES", 200)
        return tuple(out if limit is None or limit <= 0 else out[:limit])

    def header(self) -> str:
        label = " (draft skill — unproven)" if self.is_draft else ""
        return f"Skill: {self.title} [{self.id}]{label}"


def _split_list(raw: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in str(raw or "").split(",") if p.strip())


def parse_skill_text(text: str, *, path: str = "",
                     origin: str = "seed") -> SkillDoc | None:
    """Parse one ``.md`` skill file.  ``None`` when it has no usable
    frontmatter (an id is mandatory — the router keys on it).

    Accepts the open Agent Skills frontmatter too: ``name`` falls
    back to ``id`` and ``description`` falls back to ``summary``,
    so a vendored ``SKILL.md`` written to that standard parses.
    Devon fields win when both are present.  The naive line parser
    also picks up indented keys from a nested ``metadata:`` block
    (e.g. its ``triggers:``), because keys are stripped before
    matching."""
    lines = str(text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    meta: dict[str, str] = {}
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
        if ":" in lines[i]:
            key, _, value = lines[i].partition(":")
            meta[key.strip().lower()] = value.strip()
    if end is None:
        return None
    skill_id = (meta.get("id") or meta.get("name") or "").strip()
    if not skill_id:
        return None
    body = "\n".join(lines[end + 1:]).strip()
    try:
        version = int(meta.get("version") or 1)
    except ValueError:
        version = 1
    return SkillDoc(
        id=skill_id,
        title=meta.get("title") or skill_id,
        summary=meta.get("summary") or meta.get("description") or "",
        topics=_split_list(meta.get("topics", "")),
        triggers=_split_list(meta.get("triggers", "")),
        layer=meta.get("layer") or "",
        version=version,
        body=body,
        path=path,
        origin=origin,
        revises=meta.get("revises") or "",
        kind=meta.get("kind") or "",
        domain=meta.get("domain") or "",
        fixtures=_split_list(meta.get("fixtures", "")),
    )


def render_skill_text(doc: SkillDoc) -> str:
    lines = ["---", f"id: {doc.id}", f"title: {doc.title}"]
    if doc.summary:
        lines.append(f"summary: {doc.summary}")
    if doc.topics:
        lines.append("topics: " + ", ".join(doc.topics))
    if doc.triggers:
        lines.append("triggers: " + ", ".join(doc.triggers))
    if doc.layer:
        lines.append(f"layer: {doc.layer}")
    lines.append(f"version: {doc.version}")
    if doc.revises:
        lines.append(f"revises: {doc.revises}")
    if doc.kind:
        lines.append(f"kind: {doc.kind}")
    if doc.domain:
        lines.append(f"domain: {doc.domain}")
    if doc.fixtures:
        lines.append("fixtures: " + ", ".join(doc.fixtures))
    lines.append("---")
    lines.append("")
    lines.append(doc.body.strip())
    lines.append("")
    return "\n".join(lines)


def render_index(docs: Iterable[SkillDoc]) -> str:
    """The root INDEX/map: one line per skill, grouped by layer.

    This exact text is what ``library/INDEX.md`` (seed) and
    ``$NM_HOME/skills/INDEX.md`` (user) contain — a consistency test
    regenerates it and pins the checked-in file to the render.
    """
    rows = sorted(docs, key=lambda d: (d.layer or "zzz", d.id))
    out = ["# Skill index — routed by the brain, loaded on demand", ""]
    current_layer = None
    for doc in rows:
        layer = doc.layer or "general"
        if layer != current_layer:
            current_layer = layer
            out.append(f"## {layer}")
            out.append("")
        topics = ", ".join(doc.topics)
        out.append(f"- `{doc.id}` — {doc.title}: {doc.summary} "
                   f"(topics: {topics})")
    out.append("")
    return "\n".join(out)


class FileSkillLibrary:
    """The routed, loadable skill library over the seed + user roots."""

    def __init__(self, *, seed_dir: Path | None = None,
                 user_dir: Path | None = None) -> None:
        self.seed_dir = Path(seed_dir) if seed_dir else seed_library_dir()
        self.user_dir = Path(user_dir) if user_dir else user_skills_dir()
        self._cache: list[SkillDoc] | None = None
        self._cache_sig: tuple | None = None

    # -- scanning -----------------------------------------------------

    def _scan_root(self, root: Path, origin: str) -> list[SkillDoc]:
        """One root's docs: flat ``*.md`` files plus directory
        bundles, one level only — a nested skill pack
        (``<pack>/skills/<name>/SKILL.md``) stays unrouted, one skill,
        as its flat twin already says.

        At most one doc per id: a flat file wins the doc when both
        carry the same id (the flat text is the routed, Devon-adapted
        copy), and the bundle directory then attaches to it as its
        companion store — including bundles with **no** ``SKILL.md``
        at all (vendored trees like ``anatomy/`` whose flat twin
        ``anatomy.md`` is the doc; ~740 companion files were
        unreachable before this attach existed).  A bundle with
        neither ``SKILL.md`` nor a flat twin gets a synthesized doc
        from its README/INDEX (or a generated listing) so it is
        routable instead of invisible."""
        flat: dict[str, SkillDoc] = {}
        bundles: dict[str, SkillDoc] = {}
        if not root.is_dir():
            return []
        for path in sorted(root.glob("*.md")):
            if path.name.upper() == "INDEX.MD":
                continue
            doc = self._read(path, origin)
            if doc is not None:
                flat[doc.id] = doc
        for sub in sorted(p for p in root.iterdir() if p.is_dir()):
            if sub.name in _RESERVED_DIRS or sub.name.startswith("."):
                continue
            skill_path = sub / "SKILL.md"
            if skill_path.is_file():
                doc = self._read(skill_path, origin)
                if doc is not None:
                    bundles[doc.id] = SkillDoc(
                        **{**doc.__dict__, "bundle_dir": str(sub)})
                    continue
            # No (usable) SKILL.md: attach to the flat twin named
            # after the directory, else synthesize a doc for it.
            if sub.name in flat and not flat[sub.name].bundle_dir:
                flat[sub.name] = SkillDoc(
                    **{**flat[sub.name].__dict__,
                       "bundle_dir": str(sub)})
            elif sub.name not in flat and sub.name not in bundles:
                synth = self._synthesize_bundle_doc(sub, origin)
                if synth is not None:
                    bundles[synth.id] = synth
        for doc_id, bundle in bundles.items():
            if doc_id in flat:
                if not flat[doc_id].bundle_dir:
                    flat[doc_id] = SkillDoc(
                        **{**flat[doc_id].__dict__,
                           "bundle_dir": bundle.bundle_dir})
            else:
                flat[doc_id] = bundle
        return list(flat.values())

    @staticmethod
    def _synthesize_bundle_doc(sub: Path, origin: str) -> SkillDoc | None:
        """A routable doc for a bundle dir with no SKILL.md/flat twin.

        Title/summary/body come from README.md or INDEX.md when the
        bundle ships one; otherwise a generated listing of its
        top-level entries.  Topics/triggers derive from the directory
        name and its immediate subdirectories so routing can find it.
        The seed tree is only ever read, never written."""
        try:
            entries = sorted(sub.iterdir())
        except OSError:
            return None
        if not entries:
            return None
        # A lone README in an otherwise empty directory is not a
        # skill bundle, and a pure nested pack (only skills/<name>/
        # SKILL.md inside) stays unrouted as one skill — synthesize
        # only for dirs carrying companion content: a README/INDEX,
        # or companion subdirectories (commands/, scripts/, ...).
        file_total = sum(1 for p in sub.rglob("*") if p.is_file())
        if file_total < 3:
            return None
        companion_dirs = {"commands", "scripts", "references",
                          "examples", "resources", "guides", "kit",
                          "template", "disclosed-reports"}
        has_readme = any((sub / name).is_file() for name in
                         ("README.md", "INDEX.md", "readme.md"))
        if not has_readme and not any(
                e.is_dir() and e.name in companion_dirs
                for e in entries):
            return None
        readme = next((sub / name for name in
                       ("README.md", "INDEX.md", "readme.md")
                       if (sub / name).is_file()), None)
        title = sub.name.replace("-", " ").replace("_", " ").title()
        summary = ""
        body = ""
        if readme is not None:
            try:
                text = readme.read_text(encoding="utf-8",
                                        errors="replace")
            except OSError:
                text = ""
            body = text.strip()
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith("# ") and len(stripped) > 2:
                    title = stripped[2:].strip()
                    break
            for para in re.split(r"\n\s*\n", text):
                cleaned = " ".join(
                    ln.strip().lstrip("#").strip()
                    for ln in para.splitlines() if ln.strip())
                if cleaned and not cleaned.startswith(("[", "!", "<")):
                    summary = cleaned[:300]
                    break
        file_count = sum(
            1 for p in sub.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
            and p.suffix not in (".pyc", ".pyo"))
        if not summary:
            summary = (f"Vendored skill bundle '{sub.name}' — "
                       f"{file_count} companion files (scripts, "
                       f"references, examples) under {sub.name}/.")
        if not body:
            listing = "\n".join(
                f"- {e.name}{'/' if e.is_dir() else ''}" for e in entries)
            body = (f"# {title}\n\n{summary}\n\n"
                    f"Bundle contents:\n{listing}\n")
        sub_names = [e.name for e in entries if e.is_dir()]
        topics = tuple(dict.fromkeys(
            [sub.name, *sub_names]))
        triggers = tuple(dict.fromkeys(
            [sub.name.replace("-", " "), sub.name, *sub_names]))
        return SkillDoc(
            id=sub.name, title=title, summary=summary, topics=topics,
            triggers=triggers, body=body,
            path=str(readme) if readme else str(sub),
            origin=origin, bundle_dir=str(sub))

    def _signature(self) -> tuple:
        """Cheap mtime signature of everything the scan reads: root
        dirs, flat ``*.md`` files, bundle dirs and their SKILL.md /
        README.  Lets route/list notice on-disk edits without a
        manual invalidate() (the cache previously never expired)."""
        sig: list[tuple[str, int, int]] = []
        roots = [self.seed_dir, self.user_dir, self.user_dir / "drafts"]
        for root in roots:
            try:
                st = root.stat()
                sig.append((str(root), st.st_mtime_ns, 0))
            except OSError:
                sig.append((str(root), -1, 0))
                continue
            try:
                children = sorted(root.iterdir())
            except OSError:
                continue
            for child in children:
                try:
                    st = child.stat()
                except OSError:
                    continue
                if child.is_file() and child.suffix == ".md":
                    sig.append((str(child), st.st_mtime_ns, st.st_size))
                elif child.is_dir():
                    sig.append((str(child), st.st_mtime_ns, 0))
                    for name in ("SKILL.md", "README.md", "INDEX.md"):
                        probe = child / name
                        try:
                            pst = probe.stat()
                            sig.append((str(probe), pst.st_mtime_ns,
                                        pst.st_size))
                        except OSError:
                            pass
        return tuple(sig)

    def _scan(self) -> list[SkillDoc]:
        signature = self._signature()
        if self._cache is not None and signature == self._cache_sig:
            return self._cache
        docs: list[SkillDoc] = []
        for root, origin in ((self.seed_dir, "seed"), (self.user_dir, "user")):
            if root.is_dir():
                docs.extend(self._scan_root(root, origin))
        drafts = self.user_dir / "drafts"
        if drafts.is_dir():
            docs.extend(self._scan_root(drafts, "draft"))
        self._cache = docs
        self._cache_sig = signature
        return docs

    @staticmethod
    def _read(path: Path, origin: str) -> SkillDoc | None:
        try:
            return parse_skill_text(path.read_text(encoding="utf-8"),
                                    path=str(path), origin=origin)
        except OSError:
            return None

    def invalidate(self) -> None:
        self._cache = None
        self._cache_sig = None

    def docs(self, *, include_drafts: bool = True) -> list[SkillDoc]:
        all_docs = self._scan()
        if include_drafts:
            return list(all_docs)
        return [d for d in all_docs if not d.is_draft]

    def get(self, skill_id: str) -> SkillDoc | None:
        """The live doc for an id — a user copy shadows the seed copy."""
        best: SkillDoc | None = None
        for doc in self._scan():
            if doc.id == skill_id and not doc.is_draft \
                    and (best is None or doc.origin == "user"):
                best = doc
        return best

    def get_draft(self, skill_id: str) -> SkillDoc | None:
        for doc in self._scan():
            if doc.id == skill_id and doc.is_draft:
                return doc
        return None

    def drafts(self) -> list[SkillDoc]:
        return [d for d in self._scan() if d.is_draft]

    # -- routing ------------------------------------------------------

    def _score(self, doc: SkillDoc, query: str,
               qtokens: list[str]) -> float:
        qset = set(qtokens)
        score = 0.0
        lowered = query.lower()
        for trigger in doc.triggers:
            trig = trigger.strip().lower()
            if not trig:
                continue
            if " " in trig and trig in lowered:
                score += 5.0
            score += 2.0 * len(qset & set(_tokens(trig)))
        for topic in doc.topics:
            score += 3.0 * len(qset & set(_tokens(topic)))
        score += 2.0 * len(qset & set(_tokens(doc.title)))
        # Description-as-trigger: the summary IS the description,
        # so its words score at trigger-token weight, not below
        # the topics that merely list a subject.
        score += 2.0 * len(qset & set(_tokens(doc.summary)))
        score += 0.25 * min(8, len(qset & set(_tokens(doc.body))))
        if doc.is_draft:
            score *= 0.8
        return score

    def route(self, query: str, *, limit: int | None = None,
              include_drafts: bool = True) -> list[tuple[SkillDoc, float]]:
        """Rank skills for a task text.  Deterministic: score desc,
        then id asc.  Zero-score docs are noise and never returned."""
        qtokens = _tokens(query)
        if not qtokens:
            return []
        scored = []
        for doc in self.docs(include_drafts=include_drafts):
            value = self._score(doc, query, qtokens)
            if value > 0:
                scored.append((doc, value))
        scored.sort(key=lambda pair: (-pair[1], pair[0].id))
        cap = route_limit(limit)
        return scored if cap is None else scored[:cap]

    def search(self, text: str) -> list[SkillDoc]:
        needle = str(text or "").lower()
        if not needle:
            return []
        hits = [d for d in self.docs()
                if needle in d.id.lower() or needle in d.title.lower()
                or needle in d.summary.lower()
                or any(needle in t.lower() for t in d.topics)]
        return sorted(hits, key=lambda d: d.id)

    def load(self, skill_id: str) -> SkillDoc | None:
        return self.get(skill_id) or self.get_draft(skill_id)

    # -- usage log + promotion ----------------------------------------

    @property
    def usage_path(self) -> Path:
        return self.user_dir / "usage.jsonl"

    def _append_usage(self, entry: dict[str, Any]) -> None:
        try:
            self.user_dir.mkdir(parents=True, exist_ok=True)
            with self.usage_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
        except OSError as exc:
            log.warning("skill usage log write failed: %s", exc)

    def usage_entries(self) -> list[dict[str, Any]]:
        try:
            lines = self.usage_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def record_load(self, skill_ids: Iterable[str], *,
                    mission_id: str = "") -> None:
        """Journal that skills were loaded into a mission's context."""
        for skill_id in skill_ids:
            doc = self.load(skill_id)
            self._append_usage({
                "kind": "load", "skill_id": skill_id,
                "origin": doc.origin if doc else "",
                "mission_id": mission_id, "success": None,
                "ts": time.time(),
            })

    def settle_mission(self, mission_id: str, *, success: bool) -> dict:
        """Settle a finished mission's loads and run promotion checks.

        Returns ``{"settled": n, "promoted": [draft ids]}``.  A draft is
        promoted when the set of *distinct* missions that loaded it and
        settled successfully reaches :data:`PROMOTE_AFTER_SUCCESSES`.
        """
        if not mission_id:
            return {"settled": 0, "promoted": []}
        loaded: dict[str, str] = {}
        for entry in self.usage_entries():
            if entry.get("kind") == "load" \
                    and entry.get("mission_id") == mission_id:
                loaded[str(entry.get("skill_id"))] = str(
                    entry.get("origin") or "")
        for skill_id, origin in loaded.items():
            self._append_usage({
                "kind": "settle", "skill_id": skill_id, "origin": origin,
                "mission_id": mission_id, "success": bool(success),
                "ts": time.time(),
            })
        promoted: list[str] = []
        if success:
            for skill_id, origin in loaded.items():
                if origin != "draft":
                    continue
                if len(self._successful_missions(skill_id)) \
                        >= promote_after_successes():
                    result = self.promote(skill_id)
                    if result.get("ok"):
                        promoted.append(skill_id)
        return {"settled": len(loaded), "promoted": promoted}

    def _successful_missions(self, skill_id: str) -> set[str]:
        missions: set[str] = set()
        for entry in self.usage_entries():
            if entry.get("kind") == "settle" \
                    and entry.get("skill_id") == skill_id \
                    and entry.get("success") is True \
                    and entry.get("mission_id"):
                missions.add(str(entry["mission_id"]))
        return missions

    def draft_progress(self, skill_id: str) -> dict[str, Any]:
        """Promotion progress for a draft: successful missions so far."""
        return {"skill_id": skill_id,
                "successful_missions": len(
                    self._successful_missions(skill_id)),
                "needed": promote_after_successes()}

    # -- writes ---------------------------------------------------------

    def write_draft(self, doc: SkillDoc, *, bundle: bool = False) -> Path:
        """Write a distilled draft into the drafts area (journaled by
        the usage log as a ``distill`` entry).  ``bundle=True`` lands
        it as a directory bundle — ``drafts/<id>/SKILL.md`` with
        ``scripts/``, ``examples/`` and ``resources/`` beside it —
        instead of a flat file.  The bundle ``SKILL.md`` carries
        Devon frontmatter, so it round-trips through the parser."""
        drafts = self.user_dir / "drafts"
        drafts.mkdir(parents=True, exist_ok=True)
        if bundle:
            bundle_dir = drafts / doc.id
            for sub in ("scripts", "examples", "resources"):
                (bundle_dir / sub).mkdir(parents=True, exist_ok=True)
            path = bundle_dir / "SKILL.md"
            draft = SkillDoc(**{**doc.__dict__, "origin": "draft",
                                "path": str(path),
                                "bundle_dir": str(bundle_dir)})
        else:
            path = drafts / f"{doc.id}.md"
            draft = SkillDoc(**{**doc.__dict__, "origin": "draft",
                                "path": str(path)})
        path.write_text(render_skill_text(draft), encoding="utf-8")
        self._append_usage({"kind": "distill", "skill_id": doc.id,
                            "origin": "draft", "mission_id": "",
                            "success": None, "ts": time.time()})
        self.invalidate()
        return path

    def promote(self, skill_id: str) -> dict[str, Any]:
        """Promote a draft into the live user library.

        The promoted file lands in the user root, shadowing any seed doc
        with the same id; a draft that revises a live skill bumps its
        version past the live one.  The seed tree is never written.
        """
        draft = self.get_draft(skill_id)
        if draft is None:
            return {"ok": False, "reason": f"no draft named {skill_id!r}"}
        target_id = draft.revises or draft.id
        live = self.get(target_id)
        version = draft.version
        if live is not None and draft.revises:
            version = max(version, live.version + 1)
        promoted = SkillDoc(
            id=target_id, title=draft.title, summary=draft.summary,
            topics=draft.topics, triggers=draft.triggers,
            layer=draft.layer, version=version, body=draft.body,
            origin="user", kind=draft.kind, domain=draft.domain,
            fixtures=draft.fixtures)
        self.user_dir.mkdir(parents=True, exist_ok=True)
        if draft.bundle_dir:
            # A bundle draft promotes as a bundle: its companions
            # move with it.  A flat user file of the same id would
            # shadow the bundle as the doc, so it goes — one doc
            # per (origin, id).  The seed tree is never touched.
            target_dir = self.user_dir / target_id
            target_dir.mkdir(parents=True, exist_ok=True)
            source_dir = Path(draft.bundle_dir)
            if source_dir.is_dir():
                for item in sorted(source_dir.iterdir()):
                    if item.name == "SKILL.md":
                        continue
                    dest = target_dir / item.name
                    if item.is_dir():
                        shutil.copytree(item, dest, dirs_exist_ok=True)
                    else:
                        shutil.copy2(item, dest)
            path = target_dir / "SKILL.md"
            promoted = SkillDoc(**{**promoted.__dict__, "path": str(path),
                                   "bundle_dir": str(target_dir)})
            path.write_text(render_skill_text(promoted), encoding="utf-8")
            with contextlib.suppress(OSError):
                (self.user_dir / f"{target_id}.md").unlink()
            with contextlib.suppress(OSError):
                shutil.rmtree(source_dir)
        else:
            path = self.user_dir / f"{target_id}.md"
            promoted = SkillDoc(**{**promoted.__dict__, "path": str(path)})
            path.write_text(render_skill_text(promoted), encoding="utf-8")
            with contextlib.suppress(OSError):
                Path(draft.path).unlink()
        self._append_usage({"kind": "promote", "skill_id": target_id,
                            "origin": "user", "mission_id": "",
                            "success": True, "ts": time.time()})
        self.invalidate()
        self.write_user_index()
        return {"ok": True, "skill_id": target_id, "path": str(path),
                "version": version}

    # -- delete / disable (user library only; seed is read-only) ------

    def _user_doc(self, skill_id: str) -> SkillDoc | None:
        """The user/draft doc for an id (never the seed copy)."""
        draft = self.get_draft(skill_id)
        if draft is not None:
            return draft
        for doc in self._scan():
            if doc.id == skill_id and doc.origin == "user":
                return doc
        return None

    def delete_doc(self, skill_id: str) -> dict[str, Any]:
        """Delete a user-library (or draft) doc: flat file or whole
        bundle directory.  Seed docs are read-only and refused
        honestly — shadow one with a user copy, or disable the user
        copy; the repo tree is never written.  Deleting a user copy
        that shadows a seed doc un-shadows the seed (reported)."""
        doc = self._user_doc(skill_id)
        if doc is None:
            seed = self.get(skill_id)
            if seed is not None and seed.origin == "seed":
                return {"ok": False, "skill_id": skill_id,
                        "reason": "seed skill is read-only (shipped in "
                                  "the repo); write a user copy to "
                                  "shadow it instead"}
            return {"ok": False, "skill_id": skill_id,
                    "reason": f"no user skill doc {skill_id!r}"}
        removed: list[str] = []
        if doc.bundle_dir:
            shutil.rmtree(doc.bundle_dir, ignore_errors=True)
            removed.append(doc.bundle_dir)
        if doc.path and Path(doc.path).is_file() and \
                not doc.bundle_dir:
            with contextlib.suppress(OSError):
                Path(doc.path).unlink()
                removed.append(doc.path)
        # A flat twin may also exist beside a deleted bundle.
        flat = (self.user_dir / "drafts" / f"{skill_id}.md"
                if doc.origin == "draft"
                else self.user_dir / f"{skill_id}.md")
        if flat.is_file():
            with contextlib.suppress(OSError):
                flat.unlink()
                removed.append(str(flat))
        self.invalidate()
        seed_back = self.get(skill_id)
        return {"ok": True, "skill_id": skill_id, "origin": doc.origin,
                "removed": removed,
                "seed_unshadowed": bool(seed_back
                                        and seed_back.origin == "seed")}

    def disable_doc(self, skill_id: str) -> dict[str, Any]:
        """Disable a user doc by moving it under ``disabled/`` (not
        scanned, not routed); :meth:`enable_doc` moves it back.
        Seed docs cannot be disabled — they are read-only; a user
        copy shadowing one can be."""
        doc = self._user_doc(skill_id)
        if doc is None:
            seed = self.get(skill_id)
            if seed is not None and seed.origin == "seed":
                return {"ok": False, "skill_id": skill_id,
                        "reason": "seed skill is read-only and cannot "
                                  "be disabled; shadow it with a user "
                                  "copy first"}
            return {"ok": False, "skill_id": skill_id,
                    "reason": f"no user skill doc {skill_id!r}"}
        disabled_dir = self.user_dir / "disabled"
        disabled_dir.mkdir(parents=True, exist_ok=True)
        moved: list[str] = []
        try:
            if doc.bundle_dir and Path(doc.bundle_dir).is_dir():
                dest = disabled_dir / Path(doc.bundle_dir).name
                if dest.exists():
                    shutil.rmtree(dest)
                shutil.move(doc.bundle_dir, str(dest))
                moved.append(str(dest))
            elif doc.path and Path(doc.path).is_file():
                dest = disabled_dir / Path(doc.path).name
                shutil.move(doc.path, str(dest))
                moved.append(str(dest))
        except OSError as exc:
            return {"ok": False, "skill_id": skill_id,
                    "reason": f"disable failed: {exc}"}
        self.invalidate()
        return {"ok": True, "skill_id": skill_id, "origin": doc.origin,
                "disabled": True, "moved_to": moved}

    def enable_doc(self, skill_id: str) -> dict[str, Any]:
        """Move a disabled user doc back into the live user library."""
        disabled_dir = self.user_dir / "disabled"
        bundle = disabled_dir / skill_id
        flat = disabled_dir / f"{skill_id}.md"
        try:
            if bundle.is_dir():
                dest = self.user_dir / skill_id
                if dest.exists():
                    return {"ok": False, "skill_id": skill_id,
                            "reason": f"{dest} already exists"}
                shutil.move(str(bundle), str(dest))
                moved = str(dest)
            elif flat.is_file():
                dest = self.user_dir / f"{skill_id}.md"
                if dest.exists():
                    return {"ok": False, "skill_id": skill_id,
                            "reason": f"{dest} already exists"}
                shutil.move(str(flat), str(dest))
                moved = str(dest)
            else:
                return {"ok": False, "skill_id": skill_id,
                        "reason": f"no disabled skill doc {skill_id!r}"}
        except OSError as exc:
            return {"ok": False, "skill_id": skill_id,
                    "reason": f"enable failed: {exc}"}
        self.invalidate()
        return {"ok": True, "skill_id": skill_id, "disabled": False,
                "moved_to": moved}

    def disabled_docs(self) -> list[str]:
        """Ids currently parked under ``disabled/``."""
        disabled_dir = self.user_dir / "disabled"
        if not disabled_dir.is_dir():
            return []
        out = []
        for entry in sorted(disabled_dir.iterdir()):
            out.append(entry.stem if entry.suffix == ".md" else entry.name)
        return out

    def write_user_index(self) -> Path:
        self.user_dir.mkdir(parents=True, exist_ok=True)
        path = self.user_dir / "INDEX.md"
        live = [d for d in self.docs(include_drafts=False)]
        path.write_text(render_index(live), encoding="utf-8")
        return path


def default_library() -> FileSkillLibrary:
    """The process library: repo seed root + ``$NM_HOME/skills``."""
    return FileSkillLibrary()
