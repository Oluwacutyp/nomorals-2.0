"""SkillService — one facade over all three skill systems.

The census found three skill systems with dead or missing surfaces:

* **executable packages** (``registry``/``runner``/``bench``/``repair``/
  ``compiler``) — pin/diff/verify/import/uninstall/search/recommend
  existed but nothing reachable called them, repair tickets were
  write-only, ``dry_run`` was unexposed, ``$env`` wiring could never
  run (``allow_env`` was never set), and there was no authoring or
  validate surface at all;
* **filebook** (``filebook.py``) — bundle dirs without ``SKILL.md``
  were unreachable, no delete/disable;
* **agent text library** (``nomorals/agents/skills.py``) — counted in
  :meth:`SkillService.status` so one call summarises everything.

Every method returns a plain ``dict`` (``{"ok": bool, ...}``) and
never raises for a domain problem, so chat/CLI/brain surfaces can
delegate without each re-implementing error shaping.  The one
exception is :meth:`scaffold`, which returns the manifest dict itself
— that is the authoring artifact the caller edits/installs.

Environment knobs (all caps configurable, ``0`` = unlimited):

* ``NM_SKILL_ALLOW_ENV=on|off`` — ``$env.VAR`` wiring.  Unset: **on**
  for owner/cli actors (the owner's own skills on the owner's box),
  off for everyone else.  Explicit env wins over actor.
* ``NM_SKILL_MAX_RETRIES``, ``NM_SKILL_MAX_DESCRIPTION``,
  ``NM_SKILL_MAX_TAGS`` — manifest caps (see ``manifest.env_cap``).
* ``NM_SKILL_BENCH_WINDOW`` — bench read window.
* ``NM_SKILL_PROMOTE_AFTER``, ``NM_SKILL_ROUTE_LIMIT``,
  ``NM_SKILL_BUNDLE_FILES`` — filebook caps.

Capabilities are passed through untouched: the service grants nothing
itself.  Surfaces that act for the owner (the CLI) pass an explicit
grant; brain/chat callers pass the caller's grant, so a skill step is
gated exactly like a direct tool call.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .bench import SkillBench
from .manifest import ManifestError, SkillManifest
from .registry import SkillRegistry
from .repair import RepairTicketStore
from .runner import SkillRunner

_log = get_logger(__name__)

__all__ = ["SkillService", "allow_env_for"]


def allow_env_for(actor: str = "owner") -> bool:
    """Resolve ``$env`` wiring permission for ``actor``.

    ``NM_SKILL_ALLOW_ENV=on|off`` (also 1/0/true/false/yes/no) wins
    when set.  Unset defaults **on** for owner/cli — before this,
    ``allow_env`` was never set anywhere and ``$env`` skills were
    un-runnable — and off for other actors.
    """
    raw = os.environ.get("NM_SKILL_ALLOW_ENV", "").strip().lower()
    if raw in ("on", "1", "true", "yes"):
        return True
    if raw in ("off", "0", "false", "no"):
        return False
    return isinstance(actor, str) and actor.split(":")[0] in ("owner", "cli")


class SkillService:
    """Facade: ``SkillService(db, tools=None, actor='owner',
    capabilities=None, home=None)``.

    ``home`` is an NM_HOME-style root: compiled skills live under
    ``home/skills/compiled`` and the filebook user library under
    ``home/skills``.  ``None`` uses each subsystem's own default
    (``NM_SKILLS_COMPILED_DIR`` / ``~/.nomorals`` and ``NM_HOME``).
    """

    def __init__(self, db: Any, tools: Any = None,
                 actor: str = "owner", capabilities: Any = None,
                 home: str | Path | None = None) -> None:
        self.db = db
        self.tools = tools
        self.actor = actor or "owner"
        self.capabilities = capabilities
        self.home = Path(home) if home else None
        self.registry = SkillRegistry(db)
        self.bench_store = SkillBench(db)
        self.ticket_store = RepairTicketStore(db)
        self._filebook = None
        self._compiled_store = None

    # -- plumbing -------------------------------------------------------
    @property
    def allow_env(self) -> bool:
        return allow_env_for(self.actor)

    @property
    def compiled_store(self):  # CompiledSkillStore, lazy (fs only)
        if self._compiled_store is None:
            from .compiler import CompiledSkillStore
            # Owner env knob wins over the home-derived default.
            base = None if os.environ.get("NM_SKILLS_COMPILED_DIR") else \
                ((self.home / "skills" / "compiled") if self.home else None)
            self._compiled_store = CompiledSkillStore(base)
        return self._compiled_store

    @property
    def filebook(self):  # FileSkillLibrary, lazy (fs scan on demand)
        if self._filebook is None:
            from .filebook import FileSkillLibrary
            user_dir = (self.home / "skills") if self.home else None
            self._filebook = FileSkillLibrary(user_dir=user_dir)
        return self._filebook

    def _runner(self, *, for_dry_run: bool = False) -> SkillRunner:
        tools = self.tools
        if tools is None and for_dry_run:
            # Planning invokes nothing; a bare registry lets dry_run
            # work for surfaces that have no live tool registry.
            from ..tools.registry import ToolRegistry
            tools = ToolRegistry(enforce=False)
        return SkillRunner(
            self.registry, tools, bench=self.bench_store,
            tickets=self.ticket_store, actor=self.actor,
            capabilities=self.capabilities, allow_env=self.allow_env)

    @staticmethod
    def _err(error: Any, **extra: Any) -> dict[str, Any]:
        return {"ok": False, "error": str(error), **extra}

    # -- executable packages: read --------------------------------------
    def list_packages(self, tag: str = "", owner: str = "") -> dict:
        items = self.registry.list(tag=tag or None, owner=owner or None)
        return {"ok": True, "skills": items, "count": len(items)}

    def get(self, name: str, version: str = "") -> dict:
        skill = self.registry.get(name, version or None)
        if skill is None:
            versions = self.registry.versions(name)
            hint = (f"; installed versions {versions} exist but none "
                    f"is pinned — pin one to activate"
                    if versions and not version else "")
            return self._err(f"no installed skill {name!r}"
                             + (f" version {version!r}" if version else "")
                             + hint, name=name, versions=versions)
        out = skill.to_dict()
        out["manifest"] = skill.manifest.to_dict()
        return {"ok": True, "skill": out}

    def search(self, query: str, limit: int = 10) -> dict:
        hits = self.registry.search(query, limit=limit)
        return {"ok": True, "query": query, "results": hits,
                "count": len(hits)}

    def recommend(self, query: str, limit: int = 5) -> dict:
        quality = {row["skill"]: row["success_rate"]
                   for row in self.bench_store.overview()
                   if row.get("runs")}
        hits = self.registry.recommend(query, limit=limit,
                                       quality=quality)
        return {"ok": True, "query": query, "results": hits,
                "count": len(hits)}

    def versions(self, name: str) -> dict:
        versions = self.registry.versions(name)
        active = self.registry.get(name)
        return {"ok": bool(versions), "name": name,
                "versions": versions,
                "active_version": active.version if active else None,
                **({} if versions else
                   {"error": f"no installed skill {name!r}"})}

    def diff(self, name: str, v1: str, v2: str) -> dict:
        try:
            changes = self.registry.diff_versions(name, v1, v2)
        except Exception as exc:  # noqa: BLE001 — dict-return contract
            return self._err(exc, name=name)
        return {"ok": True, "name": name, "from": v1, "to": v2,
                "changes": changes}

    def verify(self, name: str = "") -> dict:
        problems = self.registry.verify_definitions()
        if name:
            problems = [p for p in problems if p["name"] == name]
        return {"ok": not problems, "name": name,
                "problems": problems, "count": len(problems)}

    def export(self, name: str, version: str = "") -> dict:
        try:
            package = self.registry.export_skill(name, version or None)
        except Exception as exc:  # noqa: BLE001
            return self._err(exc, name=name)
        return {"ok": True, "name": name, "package": package}

    # -- authoring --------------------------------------------------------
    def scaffold(self, name: str, description: str = "",
                 tools: Any = None, **overrides: Any) -> dict:
        """A starter manifest dict for ``name`` — edit, validate,
        install.  ``tools`` is a list or comma-separated string; the
        wiring chains each step's output into the next as ``input``
        (step 0 receives the run input unchanged).  Extra keyword
        arguments (version/tags/owner/input_schema/output_schema/
        wiring/retries/timeout_s) override the defaults."""
        if isinstance(tools, str):
            tool_list = [t.strip() for t in tools.split(",") if t.strip()]
        elif tools is None:
            tool_list = []
        elif isinstance(tools, (list, tuple)) and all(
                isinstance(t, str) and t.strip() for t in tools):
            tool_list = [t.strip() for t in tools]
        else:
            raise ValueError("tools must be a list of non-empty strings "
                             "or a comma-separated string")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name must be a non-empty string")
        if not isinstance(description, str):
            raise ValueError("description must be a string")
        tags = overrides.get("tags")
        if tags is not None and (isinstance(tags, str) or not isinstance(
                tags, (list, tuple)) or any(
                not isinstance(t, str) or not t.strip() for t in tags)):
            raise ValueError("tags must be a list of non-empty strings")
        manifest: dict[str, Any] = {
            "name": name,
            "version": "1.0.0",
            "tools": tool_list,
            "input_schema": {},
            "output_schema": {},
            "wiring": [{} if i == 0 else {"input": "$last"}
                       for i in range(len(tool_list))],
            "step_ids": [f"step_{i}" for i in range(len(tool_list))],
            "owner": self.actor,
            "description": description or "",
            "tags": [],
            "retries": {},
            "timeout_s": 0,
        }
        manifest.update(overrides)
        return manifest

    def validate(self, manifest_dict: Any) -> dict:
        """Validate a manifest dict: ``{ok, errors, warnings}``.

        Includes tool-existence preflight when a tool registry was
        given (unknown tools are errors — the run would fail on them),
        plus warnings for a missing description/tags, unwired
        multi-step chains, and ``$env`` refs while env access is off
        for this actor."""
        errors: list[str] = []
        warnings: list[str] = []
        if not isinstance(manifest_dict, dict):
            return {"ok": False,
                    "errors": [f"manifest must be a dict, got "
                               f"{type(manifest_dict).__name__}"],
                    "warnings": []}
        data = manifest_dict.get("manifest", manifest_dict) \
            if isinstance(manifest_dict.get("manifest"), dict) \
            else manifest_dict
        try:
            manifest = SkillManifest.from_dict(dict(data))
        except ManifestError as exc:
            return {"ok": False, "errors": list(exc.errors),
                    "warnings": warnings}
        if not manifest.description:
            warnings.append("no description — search/recommend and "
                            "the brain route on it")
        if not manifest.tags:
            warnings.append("no tags — tagging improves discovery")
        if len(manifest.tools) > 1 and not any(manifest.wiring):
            warnings.append("multi-step chain with no wiring: every "
                            "step receives the raw run input")
        env_refs = [expr for entry in manifest.wiring
                    for expr in entry.values()
                    if isinstance(expr, str)
                    and expr.startswith("$env.")]
        if env_refs and not self.allow_env:
            warnings.append(
                f"$env wiring {env_refs} will not resolve for actor "
                f"{self.actor!r} (NM_SKILL_ALLOW_ENV=on enables it)")
        if self.tools is not None:
            try:
                known = set(self.tools.names())
            except Exception:  # noqa: BLE001 — preflight is best-effort
                known = set()
            if known:
                for tool in manifest.tools:
                    if tool not in known:
                        errors.append(
                            f"unknown tool {tool!r}: not in the tool "
                            f"registry (preflight)")
        return {"ok": not errors, "errors": errors,
                "warnings": warnings, "manifest": manifest.to_dict()}

    # -- executable packages: write --------------------------------------
    def install(self, manifest_dict_or_path: Any) -> dict:
        """Install from a manifest dict, an export package dict, or a
        path to a JSON file holding either."""
        data, error = self._coerce_package(manifest_dict_or_path)
        if error:
            return self._err(error)
        try:
            if isinstance(data, dict) and "manifest" in data:
                installed = self.registry.import_skill(data)
            else:
                installed = self.registry.install(data)
        except Exception as exc:  # noqa: BLE001
            return self._err(exc)
        return {"ok": True, "skill": installed.to_dict()}

    def import_package(self, data: Any) -> dict:
        """Import an :meth:`export` package (dict or JSON path)."""
        package, error = self._coerce_package(data)
        if error:
            return self._err(error)
        if not isinstance(package, dict) or "manifest" not in package:
            return self._err("not a skill package: missing 'manifest'")
        try:
            installed = self.registry.import_skill(package)
        except Exception as exc:  # noqa: BLE001
            return self._err(exc)
        return {"ok": True, "skill": installed.to_dict()}

    @staticmethod
    def _coerce_package(data: Any) -> tuple[Any, str]:
        if isinstance(data, (str, Path)):
            path = Path(str(data).lstrip("@"))
            if not path.is_file():
                # Inline JSON string?
                try:
                    return json.loads(str(data)), ""
                except ValueError:
                    return None, "no such manifest file"
            try:
                return json.loads(path.read_text(encoding="utf-8")), ""
            except (OSError, ValueError) as exc:
                return None, "could not read manifest file"
        return data, ""

    def enable(self, name: str) -> dict:
        found = self.registry.enable(name)
        return {"ok": found, "name": name, "enabled": True,
                **({} if found else
                   {"error": f"no installed skill {name!r}"})}

    def disable(self, name: str) -> dict:
        found = self.registry.disable(name)
        return {"ok": found, "name": name, "enabled": False,
                **({} if found else
                   {"error": f"no installed skill {name!r}"})}

    def pin(self, name: str, version: str) -> dict:
        """Move the active pin (promote or roll back).  Distilled
        drafts install unpinned; this is how they go live."""
        try:
            installed = self.registry.pin(name, version)
        except Exception as exc:  # noqa: BLE001
            return self._err(exc, name=name)
        return {"ok": True, "skill": installed.to_dict()}

    def uninstall(self, name: str, version: str = "") -> dict:
        removed = self.registry.uninstall(name, version or None)
        return {"ok": removed > 0, "name": name, "removed": removed,
                **({} if removed else
                   {"error": f"no installed skill {name!r}"
                             + (f" version {version!r}"
                                if version else "")})}

    # -- run --------------------------------------------------------------
    def dry_run(self, name: str, inputs: dict | None = None,
                version: str = "") -> dict:
        result = self._runner(for_dry_run=True).run(
            name, dict(inputs or {}), version=version or None,
            dry_run=True)
        return result.to_dict()

    def run(self, name: str, inputs: dict | None = None,
            version: str = "") -> dict:
        if self.tools is None:
            return self._err(
                "no tool registry on this SkillService — pass "
                "tools=... to run skills", name=name)
        result = self._runner().run(name, dict(inputs or {}),
                                     version=version or None)
        return result.to_dict()

    # -- bench / tickets ----------------------------------------------------
    def bench(self, name: str = "") -> dict:
        if name:
            return {"ok": True, **self.bench_store.score(name)}
        overview = self.bench_store.overview()
        return {"ok": True, "skills": overview, "count": len(overview)}

    def regression(self, name: str, candidate: str = "",
                   baseline: str = "") -> dict:
        """Regression verdict; defaults candidate=active pin,
        baseline=the version installed before it."""
        versions = self.registry.versions(name)
        if not candidate:
            active = self.registry.get(name)
            candidate = active.version if active else ""
        if not baseline and candidate in versions:
            idx = versions.index(candidate)
            baseline = versions[idx - 1] if idx > 0 else ""
        if not candidate or not baseline:
            return self._err(
                f"regression needs two versions of {name!r} "
                f"(installed: {versions or 'none'})", name=name)
        verdict = self.bench_store.regression(name, candidate, baseline)
        return {"ok": True, **verdict}

    def tickets(self, name: str = "", limit: int = 50,
                status: str = "") -> dict:
        rows = self.ticket_store.list(name, limit=limit,
                                      status=status or None)
        return {"ok": True, "name": name,
                "tickets": [t.to_dict() for t in rows],
                "count": len(rows),
                "open": self.ticket_store.count(name, status="open")}

    def resolve_ticket(self, ticket_id: str, note: str = "") -> dict:
        resolved = self.ticket_store.resolve(ticket_id, note)
        ticket = self.ticket_store.get(ticket_id)
        return {"ok": resolved, "ticket_id": ticket_id,
                "ticket": ticket.to_dict() if ticket else None,
                **({} if resolved else
                   {"error": f"no open repair ticket {ticket_id!r}"})}

    def ticket_patterns(self, name: str = "") -> dict:
        patterns = self.ticket_store.patterns(name)
        return {"ok": True, "name": name, "patterns": patterns,
                "count": len(patterns)}

    # -- compile / retire ---------------------------------------------------
    def compile(self, name: str, version: str = "",
                min_runs: int = 20,
                min_success_rate: float = 0.95) -> dict:
        from .compiler import compile_skill
        outcome = compile_skill(
            self.registry, self.bench_store, name,
            version=version or None, min_runs=min_runs,
            min_success_rate=min_success_rate,
            store=self.compiled_store, tools=self.tools)
        return {"ok": outcome.status == "compiled",
                "status": outcome.status, "reason": outcome.reason,
                "compiled": (outcome.compiled.to_dict()
                             if outcome.compiled else None),
                "report": (outcome.report.to_dict()
                           if outcome.report else None)}

    def compiled_status(self, name: str = "") -> dict:
        rows = self.compiled_store.list_skills()
        if name:
            rows = [r for r in rows if r["name"] == name]
        return {"ok": True, "compiled": rows, "count": len(rows)}

    def retire_compiled(self, name: str) -> dict:
        """Remove the compiled store entry and unregister the live
        ``compiled.<name>`` tool (when a registry was given).  The
        interpreted package stays installed and can recompile."""
        from .compiler import unregister_compiled
        outcome = self.compiled_store.retire(name)
        unregistered = False
        if self.tools is not None:
            unregistered = unregister_compiled(self.tools, name)
        return {"ok": bool(outcome["retired"] or unregistered),
                "name": name, "unregistered": unregistered, **outcome}

    # -- filebook passthroughs ---------------------------------------------
    def filebook_docs(self) -> dict:
        docs = self.filebook.docs()
        return {"ok": True, "count": len(docs), "docs": [
            {"id": d.id, "title": d.title, "origin": d.origin,
             "bundle_dir": d.bundle_dir,
             "bundle_files": len(d.bundle_files(limit=0))
             if d.bundle_dir else 0}
            for d in docs]}

    def delete_filebook_doc(self, skill_id: str) -> dict:
        return self.filebook.delete_doc(skill_id)

    def disable_filebook_doc(self, skill_id: str) -> dict:
        return self.filebook.disable_doc(skill_id)

    def enable_filebook_doc(self, skill_id: str) -> dict:
        return self.filebook.enable_doc(skill_id)

    # -- status: all three systems ------------------------------------------
    def status(self) -> dict:
        packages = self.registry.stats()
        compiled = self.compiled_store.list_skills()
        docs = self.filebook.docs()
        by_origin: dict[str, int] = {}
        for doc in docs:
            by_origin[doc.origin] = by_origin.get(doc.origin, 0) + 1
        text_library: dict[str, Any] = {"available": False, "total": 0}
        try:
            row = self.db.query_one(
                "SELECT COUNT(*) AS n FROM skills")
            text_library = {"available": True,
                            "total": int(row["n"]) if row else 0}
        except Exception:  # noqa: BLE001 — table may not exist yet
            pass
        return {
            "ok": True,
            "actor": self.actor,
            "allow_env": self.allow_env,
            "packages": packages,
            "compiled": {"count": len(compiled),
                         "names": [r["name"] for r in compiled]},
            "bench": {"skills_with_runs":
                      len(self.bench_store.overview())},
            "tickets": {"open": self.ticket_store.count(status="open"),
                        "total": self.ticket_store.count()},
            "filebook": {
                "total": len(docs),
                "by_origin": by_origin,
                "bundles": sum(1 for d in docs if d.bundle_dir),
                "bundle_files": sum(
                    len(d.bundle_files(limit=0))
                    for d in docs if d.bundle_dir),
                "disabled": self.filebook.disabled_docs(),
            },
            "text_library": text_library,
        }
