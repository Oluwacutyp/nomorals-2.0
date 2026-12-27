"""GitHub connector — the reference implementation.

Auth: fine-grained personal access token (classic PATs also work). The token
is created by the owner in the GitHub web UI — the API cannot mint PATs —
so :meth:`connect` guides them there, then validates and vault-stores it.

Capabilities:
* repos: create, list, fetch, branch
* code push from a local checkout (token via GIT_ASKPASS, never argv/config)
* releases, webhooks, deploy keys (provisioning)
* repo backup: ``git clone --mirror`` + ``fsck`` verify + manifest
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import stat
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .auth import prompt_secret
from .base import (
    AuthMethod,
    Connector,
    ConnectorError,
    ConnectorRateLimitError,
    ConnectorStatus,
    ConnectResult,
    paginate,
)
from .registry import register_connector

__all__ = ["GitHubConnector", "GitHubError", "PR_FILES_CEILING"]

_log = get_logger(__name__)

API_BASE = "https://api.github.com"
#: Hard ceiling for one PR file-list fetch.  The files endpoint
#: paginates (100/page) far past the 300-file compare ceiling;
#: 3000 bounds one review fetch, and a PR past it stays
#: named-incomplete downstream, never silently complete.
PR_FILES_CEILING = 3000
API_VERSION = "2022-11-28"
TOKEN_URL = "https://github.com/settings/tokens?type=beta"

#: Suggested fine-grained PAT repository permissions for Devon's usual work
#: (write code, create repos, back them up). Metadata read is automatic.
SUGGESTED_PERMISSIONS = [
    "Contents: read and write",
    "Pull requests: read and write (optional)",
    "Webhooks: read and write (only if Devon manages webhooks)",
]


class GitHubError(ConnectorError):
    """A GitHub API call failed."""

    def __init__(self, message: str, *, status_code: int = 0) -> None:
        super().__init__(message)
        self.status_code = status_code


@register_connector
class GitHubConnector(Connector):
    """Devon's GitHub adapter: repos, code push, releases, backups."""

    id = "github"
    name = "GitHub"
    description = (
        "Create repos, push code, manage releases/webhooks/deploy keys, "
        "and back up repositories. Authenticates with a fine-grained "
        "personal access token. Public repos are readable without a "
        "token (get_public_repo, list_public_repos, "
        "get_public_compare, get_public_pull_request, "
        "list_public_pull_files)."
    )
    auth_methods = (AuthMethod.PAT,)
    #: Actions that work without any credential: public GitHub data is
    #: free to anyone, so these never touch the vault. The tool spine
    #: (service_call) and the CLI skip the connect gate for them.
    PUBLIC_ACTIONS = (
        "get_public_repo", "list_public_repos",
        "get_public_compare", "get_public_pull_request",
        "list_public_pull_files", "list_public_commits",
    )
    CATEGORY = "dev"
    PROVISIONABLE = (
        "repo",
        "branch",
        "release",
        "webhook",
        "deploy_key",
        "repo_backup",
        "github_account",
    )

    #: GitHub username rules: 1-39 chars, alphanumerics and hyphens,
    #: no leading/trailing hyphen.
    _USERNAME_RE = None  # compiled lazily to keep import light

    # ── lifecycle ────────────────────────────────────────────────

    def connect(self, *, token: str | None = None) -> ConnectResult:
        """Guide the owner through PAT creation, validate, vault-store."""
        pat = (token or "").strip()
        if not pat and not os.environ.get("GITHUB_TOKEN", "").strip():
            # Interactive path: show the human steps first, then prompt.
            print(self.connect_instructions())
        pat = pat or prompt_secret(
            "GitHub fine-grained PAT", env_var="GITHUB_TOKEN"
        )
        if not pat:
            raise ConnectorError("empty token: nothing to connect with")
        me = self._api("GET", "/user", token=pat)
        login = str(me.get("login", ""))
        if not login:
            raise GitHubError("GitHub did not return a login for this token")
        scopes = self._scopes_from_headers(me)
        cred = self._store_credential(
            login,
            pat,
            credential_type="pat",
            scopes=scopes,
            metadata={
                "user_id": me.get("id"),
                "auth": "fine-grained-pat",
            },
        )
        _log.info("github connected as %s", login)
        return ConnectResult(
            ok=True,
            account=login,
            scopes=scopes,
            message=(
                f"connected to GitHub as {login}. The token is in the "
                "encrypted vault; revoke it any time at "
                "https://github.com/settings/tokens."
            ),
            credential_id=cred.id,
        )

    def disconnect(self) -> None:
        self._clear_credential()

    def status(self) -> ConnectorStatus:
        cred = self._load_credential()
        if cred is None:
            return ConnectorStatus(
                connected=False,
                detail="not connected — `/connect github` in chat or "
                       "`nm connectors connect --name github`",
            )
        try:
            me = self._api("GET", "/user", token=cred.password)
        except GitHubError as exc:
            return ConnectorStatus(
                connected=False,
                account=cred.username,
                scopes=list((cred.metadata or {}).get("scopes", [])),
                last_checked=time.time(),
                detail=f"token rejected ({exc}): reconnect with a fresh token",
            )
        return ConnectorStatus(
            connected=True,
            account=str(me.get("login", cred.username)),
            scopes=list((cred.metadata or {}).get("scopes", [])),
            last_checked=time.time(),
            detail="token valid",
        )

    def test_connection(self) -> bool:
        cred = self._load_credential()
        if cred is None:
            return False
        try:
            self._api("GET", "/user", token=cred.password)
            return True
        except ConnectorError:
            return False

    # ── provisioning ───────────────────────────────────────────

    def provision(self, kind: str, **kwargs: Any) -> dict[str, Any]:
        db = kwargs.pop("db", None)
        context = kwargs.pop("context", None)
        if kind == "github_account":
            return self._provision_github_account(
                db=db, context=context, **kwargs
            )
        handlers = {
            "repo": self.create_repo,
            "branch": self.create_branch,
            "release": self.create_release,
            "webhook": self.create_webhook,
            "deploy_key": self.add_deploy_key,
            "repo_backup": self.backup_repo,
        }
        try:
            handler = handlers[kind]
        except KeyError:
            raise ConnectorError(
                f"github cannot provision {kind!r} "
                f"(provisionable: {', '.join(self.PROVISIONABLE)})"
            ) from None
        return handler(**kwargs)

    # ── guided account creation (human-in-the-loop) ──────────────

    @staticmethod
    def _valid_username(username: str) -> bool:
        import re

        return bool(
            re.fullmatch(r"[a-zA-Z0-9]([a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?",
                         username or "")
        )

    def _public_api(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Unauthenticated API call (public endpoints, e.g. username check).

        Host is pinned to ``API_BASE`` (api.github.com); ``path``
        must be a single-slash API path built from validated
        segments, never a caller-supplied URL.  No credential is
        read and no Authorization header is sent.
        """
        if not isinstance(path, str) or not path.startswith("/") \
                or path.startswith("//") or "://" in path:
            raise GitHubError("invalid public api path")
        url = f"{API_BASE}{path}"
        try:
            resp = self.http.get(url, headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
            }, params=params)
        except Exception as exc:  # noqa: BLE001 - network layer is opaque
            raise GitHubError(f"github request failed: {exc}") from exc
        if resp.status == 404:
            raise GitHubError("not found", status_code=404)
        if resp.status == 429 or (
                resp.status == 403
                and "rate limit" in resp.text.lower()):
            raise GitHubError(
                "github unauthenticated rate limit hit (60/hr) — wait for "
                "the window, or connect a token for 5,000/hr",
                status_code=resp.status,
            )
        if not resp.ok:
            raise GitHubError(
                f"github {method} {path} failed ({resp.status})",
                status_code=resp.status,
            )
        return resp.json()

    def _username_available(self, username: str) -> bool:
        try:
            self._public_api("GET", f"/users/{username}")
            return False
        except GitHubError as exc:
            if exc.status_code == 404:
                return True
            raise

    def _provision_github_account(
        self,
        username: str = "",
        *,
        db: Any = None,
        context: Any = None,
    ) -> dict[str, Any]:
        """Guide the owner through creating their own GitHub account.

        Devon prepares everything it can — validates the name, checks
        availability — then pauses at the human-only steps (signup form +
        CAPTCHA, email verification). The owner solves those personally;
        the checks are thereby satisfied, not bypassed. Additional accounts are welcome beside existing ones; only the
        owner's own connected-account cap can refuse.
        """
        from .checkpoints import CheckpointKind

        if db is None:
            raise ConnectorError(
                "github_account provisioning needs a database for "
                "checkpoints (pass db=)"
            )
        self._check_connect_allowed()
        username = (username or "").strip()
        if not self._valid_username(username):
            raise ConnectorError(
                f"{username!r} is not a valid GitHub username "
                "(1-39 chars, letters/digits/hyphens, no leading/trailing "
                "hyphen)"
            )
        if not self._username_available(username):
            raise ConnectorError(
                f"github username {username!r} is taken — pick another"
            )
        cp = self.request_human(
            CheckpointKind.MANUAL_STEP,
            f"Create your GitHub account @{username}",
            "\n".join([
                "Devon prepared everything it can — now the human part:",
                "1. Open https://github.com/signup",
                f"2. Choose username: {username}",
                "3. Use YOUR email and a strong password you save.",
                "4. Solve the CAPTCHA yourself (this proves a human is "
                "involved — Devon never touches it).",
                "5. Accept the Terms of Service.",
            ]),
            db=db,
            context=context,
            resume_state={"stage": "signup", "username": username},
        )
        # Interactive: the checkpoint resolved already — keep going.
        return self.resume_checkpoint(cp, db=db, context=context)

    def resume_checkpoint(
        self,
        checkpoint: Any,
        *,
        db: Any,
        context: Any = None,
    ) -> dict[str, Any]:
        """Continue the guided account flow after the owner acts."""
        from .checkpoints import CheckpointKind, CheckpointState

        if checkpoint.state != CheckpointState.RESOLVED:
            raise ConnectorError(
                f"checkpoint {checkpoint.id} is {checkpoint.state.value}, "
                "not resolved — the owner must complete the human step first"
            )
        stage = (checkpoint.resume_state or {}).get("stage", "")
        username = (checkpoint.resume_state or {}).get("username", "")
        if stage == "signup":
            if not username or self._username_available(username):
                raise ConnectorError(
                    f"@{username or '?'} does not exist on GitHub yet — "
                    "finish the signup first, then resolve the checkpoint "
                    "again"
                )
            cp = self.request_human(
                CheckpointKind.EMAIL_VERIFY,
                f"Verify the email for @{username}",
                "\n".join([
                    "GitHub sent a verification email to the address you "
                    "signed up with.",
                    "1. Open it and click the verification link yourself.",
                    "2. Come back here when done.",
                ]),
                db=db,
                context=context,
                resume_state={"stage": "verify_email", "username": username},
            )
            return self.resume_checkpoint(cp, db=db, context=context)
        if stage == "verify_email":
            # The owner's resolve IS the attestation: the click happened.
            return {
                "account": username,
                "done": True,
                "identity": "owner",
                "message": (
                    f"GitHub account @{username} is ready. Next step: "
                    "`nm connectors connect --name github` and paste a "
                    "fine-grained PAT — Devon will validate it, vault-store "
                    "it, and can then create repos, push code, and back "
                    "them up."
                ),
            }
        raise ConnectorError(
            f"github cannot resume checkpoint stage {stage!r}"
        )

    # ── repos ──────────────────────────────────────────────────

    def create_repo(
        self,
        name: str,
        *,
        private: bool = True,
        description: str = "",
        auto_init: bool = False,
    ) -> dict[str, Any]:
        """Create a repository under the connected account."""
        repo = self._api(
            "POST",
            "/user/repos",
            {
                "name": name,
                "private": private,
                "description": description,
                "auto_init": auto_init,
            },
        )
        _log.info("github repo created: %s", repo.get("full_name"))
        return repo

    def list_repos(self, *, limit: int = 30) -> list[dict[str, Any]]:
        """Repositories the token can see (newest first)."""
        repos = self._api(
            "GET",
            "/user/repos",
            params={"per_page": max(1, min(limit, 100)), "sort": "created",
                    "direction": "desc"},
        )
        return repos if isinstance(repos, list) else []

    def get_repo(self, full_name: str) -> dict[str, Any]:
        """One repository by ``owner/name``."""
        return self._api("GET", f"/repos/{full_name}")

    # ── public reads (no token) ──────────────────────────────────

    def get_public_repo(self, full_name: str) -> dict[str, Any]:
        """One PUBLIC repository by ``owner/name`` — no token needed.

        GitHub serves public repos to unauthenticated callers (60
        requests/hour). No vault credential is read and no
        Authorization header is sent. A private repo, or a name that
        does not exist, reads as 404 to an unauthenticated caller —
        the error says so rather than guessing which.
        """
        owner_repo = (full_name or "").strip()
        parts = owner_repo.split("/")
        if len(parts) != 2 or not all(p.strip() for p in parts):
            raise GitHubError(
                f"bad repo name {full_name!r} — want 'owner/name'"
            )
        try:
            return self._public_api("GET", f"/repos/{owner_repo}")
        except GitHubError as exc:
            if exc.status_code == 404:
                raise GitHubError(
                    f"repo {owner_repo!r} not found as a public repo "
                    "(it may be private, renamed, or not exist)",
                    status_code=404,
                ) from exc
            raise

    def list_public_repos(
        self, username: str, *, limit: int = 30
    ) -> list[dict[str, Any]]:
        """A user's PUBLIC repositories (newest-updated first).

        No token needed; one page, ``per_page`` clamped to 1..100.
        """
        user = (username or "").strip()
        if not self._valid_username(user):
            raise GitHubError(f"bad github username {username!r}")
        try:
            repos = self._public_api(
                "GET", f"/users/{user}/repos",
                params={
                    "per_page": max(1, min(int(limit), 100)),
                    "sort": "updated",
                    "direction": "desc",
                },
            )
        except GitHubError as exc:
            if exc.status_code == 404:
                raise GitHubError(
                    f"github user {user!r} not found",
                    status_code=404,
                ) from exc
            raise
        return repos if isinstance(repos, list) else []

    # ── public review reads (no token, public repos only) ─────

    @staticmethod
    def _valid_public_repo(full_name: Any) -> bool:
        import re

        return isinstance(full_name, str) and bool(re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/"
            r"[A-Za-z0-9._-]{1,100}", full_name)) \
            and ".." not in full_name \
            and not full_name.endswith(".git")

    @staticmethod
    def _valid_public_ref(ref: Any) -> bool:
        return isinstance(ref, str) and 0 < len(ref) <= 255 \
            and ref.strip() == ref \
            and not ref.startswith(("-", "/", ".")) \
            and not ref.endswith(("/", ".", ".lock")) \
            and ".." not in ref and "@{" not in ref \
            and "//" not in ref \
            and not any(c in ref for c in " \t\r\n\x00~^:?*[\\")

    @classmethod
    def _require_public_repo(cls, full_name: Any) -> str:
        if not cls._valid_public_repo(full_name):
            raise GitHubError("bad repo name — want 'owner/name'")
        return full_name

    @staticmethod
    def _shape_pull_files(items: Any) -> list[dict[str, Any]]:
        out = []
        for i in items if isinstance(items, list) else []:
            if not isinstance(i, dict):
                continue
            patch = i.get("patch") or ""
            if not isinstance(patch, str):
                patch = ""
            out.append({
                "filename": i.get("filename", ""),
                "previous_filename": i.get(
                    "previous_filename", ""),
                "status": i.get("status", ""),
                "additions": i.get("additions", 0),
                "deletions": i.get("deletions", 0),
                "changes": i.get("changes", 0),
                "patch": patch[:4000],
                # Truncation is named, never silent: a consumer
                # anchoring review comments past the cut must
                # know the patch it holds is incomplete.
                "patch_truncated": len(patch) > 4000,
                "patch_chars": len(patch),
            })
        return out

    @classmethod
    def _shape_compare(cls, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise GitHubError("github compare returned no object")
        files = cls._shape_pull_files(raw.get("files") or [])
        commits = [
            {"sha": c.get("sha", "")}
            for c in raw.get("commits") or []
            if isinstance(c, dict)]
        return {
            "status": raw.get("status", ""),
            "ahead_by": raw.get("ahead_by", 0),
            "behind_by": raw.get("behind_by", 0),
            "total_commits": raw.get("total_commits", 0),
            "base_commit": {
                "sha": (raw.get("base_commit") or {}).get(
                    "sha", "")},
            "merge_base_commit": {
                "sha": (raw.get("merge_base_commit") or {}).get(
                    "sha", "")},
            "commits": commits,
            "files": files,
            "files_at_ceiling": len(files) >= 300,
        }

    def get_public_compare(
            self, full_name: str, base: str,
            head: str) -> dict[str, Any]:
        """Compare two refs of a PUBLIC repo — no token needed.

        Same shaped payload as :meth:`get_compare` (the repo
        door's shape, truncation/ceiling named), fetched
        unauthenticated from api.github.com.  A private repo
        reads as 404, named by the caller as not-found-or-
        private; nothing here can reach private data.
        """
        repo = self._require_public_repo(full_name)
        for field, ref in (("base", base), ("head", head)):
            if not self._valid_public_ref(ref):
                raise GitHubError(f"invalid compare {field} ref")
        raw = self._public_api(
            "GET", f"/repos/{repo}/compare/{base}...{head}")
        return self._shape_compare(raw)

    def get_public_pull_request(
            self, full_name: str,
            number: int) -> dict[str, Any]:
        """One pull request of a PUBLIC repo — no token needed."""
        repo = self._require_public_repo(full_name)
        if not isinstance(number, int) \
                or isinstance(number, bool) or number <= 0:
            raise GitHubError(
                "pull_number must be a positive integer")
        raw = self._public_api(
            "GET", f"/repos/{repo}/pulls/{number}")
        return self._summarize_pr(
            raw if isinstance(raw, dict) else {})

    def list_public_pull_files(
            self, full_name: str, number: int, *,
            limit: int = 100) -> list[dict[str, Any]]:
        """Files changed in a PUBLIC repo PR — no token needed.

        Pages the unauthenticated files endpoint (100/page)
        up to ``limit`` (hard ceiling ``PR_FILES_CEILING``);
        a shorter-than-changed list stays named-incomplete
        downstream, never silently complete.  Garbage
        repo/number/limit is refused before any call, the
        offending value never echoed.
        """
        repo = self._require_public_repo(full_name)
        if not isinstance(number, int) \
                or isinstance(number, bool) or number <= 0:
            raise GitHubError(
                "pull_number must be a positive integer")
        if not isinstance(limit, int) or isinstance(limit, bool) \
                or limit <= 0:
            raise GitHubError(
                "limit must be a positive integer")
        cap = min(limit, PR_FILES_CEILING)
        items: list[dict[str, Any]] = []
        page = 1
        while len(items) < cap:
            batch = self._public_api(
                "GET", f"/repos/{repo}/pulls/{number}/files",
                params={"per_page": 100, "page": page})
            if not isinstance(batch, list) or not batch:
                break
            items.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        return self._shape_pull_files(items[:cap])


    @staticmethod
    def _shape_commits(items: Any) -> list[dict[str, Any]]:
        """Minimal commit shape; emails/urls never carried."""
        out = []
        for c in items if isinstance(items, list) else []:
            if not isinstance(c, dict):
                continue
            commit = c.get("commit") or {}
            author = commit.get("author") or {}
            login = (c.get("author") or {}).get("login")
            out.append({
                "sha": c.get("sha", ""),
                "commit": {
                    "message": str(commit.get("message", ""))[:4000],
                    "author": {"date": author.get("date", "")},
                },
                "author": {"login": login} if login else None,
            })
        return out

    @staticmethod
    def _require_commit_limit(limit: Any) -> int:
        if not isinstance(limit, int) or isinstance(limit, bool) \
                or not 1 <= limit <= 100:
            raise GitHubError("limit must be an int in 1..100")
        return limit

    def list_public_commits(
            self, full_name: str, *,
            limit: int = 30) -> list[dict[str, Any]]:
        """Recent commits of a PUBLIC repo — no token needed.

        Shaped minimal (sha/message/date/login, no emails).
        Garbage repo/limit refused before any call, value never
        echoed.  A private repo reads as 404 downstream.
        """
        repo = self._require_public_repo(full_name)
        cap = self._require_commit_limit(limit)
        raw = self._public_api(
            "GET", f"/repos/{repo}/commits",
            params={"per_page": cap})
        return self._shape_commits(raw)

    # ── issues / pull requests / contents / search ─────────────

    def _api_page(
        self, path: str, params: dict[str, Any] | None = None
    ) -> tuple[list[dict[str, Any]], dict[str, str]]:
        """One GET page returning ``(items, headers)`` for Link walking."""
        pat = self._require_credential().password
        url = f"{API_BASE}{path}"
        try:
            resp = self.http.get(url, headers=self._headers(pat), params=params)
        except ConnectorError:
            raise
        except Exception as exc:  # noqa: BLE001 - network layer is opaque
            raise GitHubError(f"github request failed: {exc}") from exc
        if not resp.ok:
            # Reuse the same error mapping as _api via a synthetic call.
            self._api("GET", path, params=params)
            raise GitHubError("unreachable")  # pragma: no cover
        data = resp.json()
        items = data if isinstance(data, list) else []
        return items, dict(resp.headers)

    def _list_all(
        self, path: str, params: dict[str, Any] | None = None,
        *, limit: int = 100,
    ) -> list[dict[str, Any]]:
        """All pages of a list endpoint (Link-header walk, bounded)."""
        collected: list[dict[str, Any]] = []

        def fetch_page(url: str = "") -> tuple[list[dict[str, Any]], dict[str, str]]:
            if url:
                # Follow the absolute next URL from the Link header.
                pat = self._require_credential().password
                try:
                    resp = self.http.get(url, headers=self._headers(pat))
                except Exception as exc:  # noqa: BLE001
                    raise GitHubError(f"github request failed: {exc}") from exc
                if not resp.ok:
                    raise GitHubError(
                        f"github GET {url} failed ({resp.status})",
                        status_code=resp.status,
                    )
                data = resp.json()
                return (data if isinstance(data, list) else [],
                        dict(resp.headers))
            return self._api_page(path, params)

        for item in paginate(fetch_page, style="link"):
            collected.append(item)
            if len(collected) >= limit:
                break
        return collected

    @staticmethod
    def _summarize_issue(raw: dict[str, Any]) -> dict[str, Any]:
        return {
            "number": raw.get("number"),
            "title": raw.get("title", ""),
            "state": raw.get("state", ""),
            "is_pull_request": "pull_request" in raw,
            "labels": [l.get("name", "") for l in raw.get("labels", [])
                       if isinstance(l, dict)],
            "author": (raw.get("user") or {}).get("login", ""),
            "author_association": raw.get("author_association", ""),
            "reactions": (raw.get("reactions") or {}).get(
                "total_count", 0),
            "comments": raw.get("comments", 0),
            "created_at": raw.get("created_at", ""),
            "updated_at": raw.get("updated_at", ""),
            "url": raw.get("html_url", ""),
            "body": (raw.get("body") or "")[:2000],
        }

    def list_issues(
        self, full_name: str, *, state: str = "open",
        labels: str = "", limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Issues for a repo — pull requests filtered out (Octokit rule).

        GitHub's issues endpoint returns PRs too (they carry a
        ``pull_request`` key); this filters them so "issues" means issues.
        """
        params: dict[str, Any] = {"state": state, "per_page": 100,
                                  "sort": "updated", "direction": "desc"}
        if labels:
            params["labels"] = labels
        items = self._list_all(f"/repos/{full_name}/issues", params,
                               limit=limit * 2)
        issues = [i for i in items if "pull_request" not in i][:limit]
        return [self._summarize_issue(i) for i in issues]

    def get_issue(self, full_name: str, number: int) -> dict[str, Any]:
        """One issue (or PR — the endpoint serves both) with its body."""
        raw = self._api("GET", f"/repos/{full_name}/issues/{number}")
        return self._summarize_issue(raw if isinstance(raw, dict) else {})

    def create_issue(
        self, full_name: str, title: str, *, body: str = "",
        labels: list[str] | None = None,
        assignees: list[str] | None = None,
    ) -> dict[str, Any]:
        """Open an issue. Returns the summary shape."""
        payload: dict[str, Any] = {"title": title}
        if body:
            payload["body"] = body
        if labels:
            payload["labels"] = labels
        if assignees:
            payload["assignees"] = assignees
        raw = self._api("POST", f"/repos/{full_name}/issues", payload)
        _log.info("github issue created: %s#%s", full_name,
                  raw.get("number"))
        return self._summarize_issue(raw if isinstance(raw, dict) else {})

    def list_issue_comments(
        self, full_name: str, number: int, *, limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Comments on one issue, oldest first (the relay's sync read).

        Returns the raw comment shape (``id``, ``body``, ``user``,
        ``created_at``) — the relay needs ids to tell new comments
        from ones it already delivered.
        """
        items = self._list_all(
            f"/repos/{full_name}/issues/{number}/comments",
            {"per_page": 100}, limit=limit)
        out = []
        for raw in items:
            if not isinstance(raw, dict):
                continue
            out.append({
                "id": raw.get("id"),
                "body": raw.get("body", ""),
                "user": raw.get("user") or {},
                "created_at": raw.get("created_at", ""),
            })
        return out

    def comment_issue(
        self, full_name: str, number: int, body: str
    ) -> dict[str, Any]:
        """Add a comment to an issue or pull request."""
        if not body.strip():
            raise GitHubError("refusing to post an empty comment")
        return self._api(
            "POST", f"/repos/{full_name}/issues/{number}/comments",
            {"body": body},
        )

    def close_issue(self, full_name: str, number: int) -> dict[str, Any]:
        """Close an issue (state=closed)."""
        raw = self._api(
            "PATCH", f"/repos/{full_name}/issues/{number}",
            {"state": "closed"},
        )
        return self._summarize_issue(raw if isinstance(raw, dict) else {})

    def set_issue_labels(self, full_name: str, number: int,
                         labels: list[str]) -> dict[str, Any]:
        """Replace an issue's labels (the triage Label stage's write
        seam: settled type labels go back to GitHub)."""
        raw = self._api(
            "PATCH", f"/repos/{full_name}/issues/{number}",
            {"labels": list(labels)},
        )
        return self._summarize_issue(raw if isinstance(raw, dict) else {})

    @staticmethod
    def _summarize_pr(raw: dict[str, Any]) -> dict[str, Any]:
        head = raw.get("head") or {}
        base = raw.get("base") or {}
        return {
            "number": raw.get("number"),
            "title": raw.get("title", ""),
            "state": raw.get("state", ""),
            "author": (raw.get("user") or {}).get("login", ""),
            "head": head.get("ref", "") if isinstance(head, dict) else "",
            "base": base.get("ref", "") if isinstance(base, dict) else "",
            # Exact SHAs: the deterministic-review repo door
            # (agents/review_changeset) plans against these, and a
            # ref name alone can never prove freshness.
            "head_sha": head.get("sha", "") if isinstance(head, dict) else "",
            "base_sha": base.get("sha", "") if isinstance(base, dict) else "",
            "mergeable": raw.get("mergeable"),
            "merged": raw.get("merged", False),
            "additions": raw.get("additions", 0),
            "deletions": raw.get("deletions", 0),
            "changed_files": raw.get("changed_files", 0),
            "created_at": raw.get("created_at", ""),
            "url": raw.get("html_url", ""),
            "body": (raw.get("body") or "")[:2000],
        }

    def list_pull_requests(
        self, full_name: str, *, state: str = "open", limit: int = 50
    ) -> list[dict[str, Any]]:
        """Pull requests for a repo (newest first)."""
        items = self._list_all(
            f"/repos/{full_name}/pulls",
            {"state": state, "per_page": 100,
             "sort": "created", "direction": "desc"},
            limit=limit,
        )
        return [self._summarize_pr(i) for i in items]

    def get_pull_request(
        self, full_name: str, number: int
    ) -> dict[str, Any]:
        """One pull request with merge state and diff stats."""
        raw = self._api("GET", f"/repos/{full_name}/pulls/{number}")
        return self._summarize_pr(raw if isinstance(raw, dict) else {})

    def list_pull_files(
        self, full_name: str, number: int, *, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Files changed in a pull request.

        Pages the files endpoint (100/page) up to ``limit``
        (hard ceiling ``PR_FILES_CEILING``, parity with the
        keyless public route); a shorter-than-changed list
        stays named-incomplete downstream.  Garbage
        repo/number/limit is refused before any call, the
        offending value never echoed.
        """
        repo = self._require_public_repo(full_name)
        if not isinstance(number, int) \
                or isinstance(number, bool) or number <= 0:
            raise GitHubError(
                "pull_number must be a positive integer")
        if not isinstance(limit, int) or isinstance(limit, bool) \
                or limit <= 0:
            raise GitHubError(
                "limit must be a positive integer")
        items = self._list_all(
            f"/repos/{repo}/pulls/{number}/files",
            {"per_page": 100},
            limit=min(limit, PR_FILES_CEILING),
        )
        return self._shape_pull_files(items)

    def get_compare(
        self, full_name: str, base: str, head: str
    ) -> dict[str, Any]:
        """Compare two refs: the repo door's GitHub payload.

        Returns the shape ``agents.review_changeset`` consumes:
        merge-base/base SHAs, commit SHAs, and per-file
        status/churn/patch.  Patch truncation and GitHub's
        300-file compare ceiling are named in the payload
        (``patch_truncated`` per file, ``files_at_ceiling``),
        never silently dropped.  Read-only.
        """
        for field, ref in (("base", base), ("head", head)):
            if (not isinstance(ref, str) or not ref.strip()
                    or ref.strip() != ref
                    or any(c in ref for c in " \t\r\n\x00")
                    or ".." in ref or ref.startswith("-")):
                raise GitHubError(
                    f"invalid compare {field} ref")
        raw = self._api(
            "GET",
            f"/repos/{full_name}/compare/{base}...{head}")
        return self._shape_compare(raw)


    def list_commits(
            self, full_name: str, *,
            limit: int = 30) -> list[dict[str, Any]]:
        """Recent commits through the connected credential.

        Same minimal shape as ``list_public_commits`` (no
        emails).  Garbage repo/limit refused before any call,
        value never echoed.  Read-only.
        """
        repo = self._require_public_repo(full_name)
        cap = self._require_commit_limit(limit)
        raw = self._api("GET", f"/repos/{repo}/commits",
                        params={"per_page": cap})
        return self._shape_commits(raw)

    def create_pull_request(
        self, full_name: str, head: str, base: str, title: str,
        *, body: str = "", draft: bool = False,
    ) -> dict[str, Any]:
        """Open a pull request from ``head`` into ``base``."""
        payload: dict[str, Any] = {
            "head": head, "base": base, "title": title,
        }
        if body:
            payload["body"] = body
        if draft:
            payload["draft"] = True
        raw = self._api("POST", f"/repos/{full_name}/pulls", payload)
        _log.info("github PR created: %s#%s", full_name, raw.get("number"))
        return self._summarize_pr(raw if isinstance(raw, dict) else {})

    def merge_pull_request(
        self, full_name: str, number: int, *,
        method: str = "squash", commit_title: str = "",
    ) -> dict[str, Any]:
        """Merge a pull request (``merge`` | ``squash`` | ``rebase``)."""
        if method not in ("merge", "squash", "rebase"):
            raise GitHubError(
                f"invalid merge method {method!r}: use merge, squash, or rebase"
            )
        payload: dict[str, Any] = {"merge_method": method}
        if commit_title:
            payload["commit_title"] = commit_title
        return self._api(
            "PUT", f"/repos/{full_name}/pulls/{number}/merge", payload
        )

    def get_file_content(
        self, full_name: str, path: str, *, ref: str = ""
    ) -> dict[str, Any]:
        """Read a file from the repo (base64-decoded, with its sha).

        The ``sha`` is needed for optimistic-concurrency writes via
        :meth:`create_or_update_file`.
        """
        params = {"ref": ref} if ref else None
        raw = self._api(
            "GET", f"/repos/{full_name}/contents/{path}", params=params
        )
        if not isinstance(raw, dict) or raw.get("type") != "file":
            raise GitHubError(
                f"{path} in {full_name} is not a file "
                f"(type={raw.get('type') if isinstance(raw, dict) else '?'})"
            )
        encoding = raw.get("encoding", "")
        content_b64 = (raw.get("content") or "").strip()
        try:
            content = base64.b64decode(content_b64).decode(
                "utf-8", errors="replace") if encoding == "base64" else content_b64
        except Exception as exc:  # noqa: BLE001 - corrupt payload
            raise GitHubError(
                f"could not decode {path}: {exc}") from exc
        return {
            "path": raw.get("path", path),
            "sha": raw.get("sha", ""),
            "size": raw.get("size", 0),
            "content": content,
            "url": raw.get("html_url", ""),
        }

    def create_or_update_file(
        self, full_name: str, path: str, content: str, message: str,
        *, branch: str = "", sha: str = "",
    ) -> dict[str, Any]:
        """Create or update a file via the contents API.

        Pass the ``sha`` from :meth:`get_file_content` when updating —
        GitHub rejects the write on sha mismatch (optimistic concurrency),
        so a stale read can't clobber a newer write.
        """
        payload: dict[str, Any] = {
            "message": message,
            "content": base64.b64encode(
                content.encode("utf-8")).decode("ascii"),
        }
        if branch:
            payload["branch"] = branch
        if sha:
            payload["sha"] = sha
        return self._api(
            "PUT", f"/repos/{full_name}/contents/{path}", payload
        )

    def search_repositories(
        self, query: str, *, limit: int = 20, sort: str = "updated"
    ) -> list[dict[str, Any]]:
        """Search repositories (``/search/repositories``)."""
        raw = self._api("GET", "/search/repositories", params={
            "q": query, "per_page": max(1, min(limit, 100)),
            "sort": sort, "order": "desc",
        })
        items = raw.get("items", []) if isinstance(raw, dict) else []
        return [
            {
                "full_name": i.get("full_name", ""),
                "description": (i.get("description") or "")[:200],
                "stars": i.get("stargazers_count", 0),
                "language": i.get("language", ""),
                "updated_at": i.get("updated_at", ""),
                "url": i.get("html_url", ""),
            }
            for i in items[:limit]
        ]

    def search_issues(
        self, query: str, *, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Search issues and PRs (``/search/issues``)."""
        raw = self._api("GET", "/search/issues", params={
            "q": query, "per_page": max(1, min(limit, 100)),
            "sort": "updated", "order": "desc",
        })
        items = raw.get("items", []) if isinstance(raw, dict) else []
        return [self._summarize_issue(i) for i in items[:limit]]

    def verify_webhook_signature(
        self, payload: bytes, signature: str, secret: str
    ) -> None:
        """Verify an inbound GitHub webhook (``x-hub-signature-256``)."""
        from .webhooks import verify_signature
        verify_signature("github", payload, signature, secret)

    def capabilities(self) -> dict[str, Any]:
        caps = super().capabilities()
        caps["webhooks"] = {"inbound": True, "outbound": True}
        return caps

    def create_branch(
        self, full_name: str, branch: str, *, from_branch: str = "main"
    ) -> dict[str, Any]:
        """Create ``branch`` from ``from_branch``'s HEAD."""
        base = self._api(
            "GET", f"/repos/{full_name}/git/ref/heads/{from_branch}"
        )
        sha = ((base.get("object") or {}).get("sha") or "")
        if not sha:
            raise GitHubError(
                f"could not resolve {from_branch} in {full_name}"
            )
        return self._api(
            "POST",
            f"/repos/{full_name}/git/refs",
            {"ref": f"refs/heads/{branch}", "sha": sha},
        )

    # ── releases / webhooks / deploy keys ──────────────────────

    def create_release(
        self,
        full_name: str,
        tag: str,
        *,
        name: str = "",
        body: str = "",
        draft: bool = False,
        prerelease: bool = False,
    ) -> dict[str, Any]:
        """Create a release for ``tag`` on ``owner/name``."""
        return self._api(
            "POST",
            f"/repos/{full_name}/releases",
            {
                "tag_name": tag,
                "name": name or tag,
                "body": body,
                "draft": draft,
                "prerelease": prerelease,
            },
        )

    def create_webhook(
        self,
        full_name: str,
        url: str,
        *,
        events: list[str] | None = None,
        secret: str | None = None,
        active: bool = True,
    ) -> dict[str, Any]:
        """Register a webhook on ``owner/name``."""
        config: dict[str, Any] = {"url": url, "content_type": "json"}
        if secret:
            # The secret itself is never returned by the API; the caller
            # hands it to the owner and vault-stores it.
            config["secret"] = secret
        return self._api(
            "POST",
            f"/repos/{full_name}/hooks",
            {
                "name": "web",
                "active": active,
                "events": events or ["push"],
                "config": config,
            },
        )

    def add_deploy_key(
        self,
        full_name: str,
        title: str,
        key: str,
        *,
        read_only: bool = True,
    ) -> dict[str, Any]:
        """Add a deploy key to ``owner/name``."""
        return self._api(
            "POST",
            f"/repos/{full_name}/keys",
            {"title": title, "key": key, "read_only": read_only},
        )

    # ── code push ──────────────────────────────────────────────

    def push_code(
        self,
        local_dir: str | Path,
        full_name: str,
        *,
        branch: str = "main",
        remote_name: str = "origin",
        timeout: float = 300.0,
    ) -> dict[str, Any]:
        """Push a local checkout to ``owner/name`` using the stored PAT.

        The token reaches git through a one-shot GIT_ASKPASS script fed from
        an environment variable — never on the command line, never written
        to git config or disk.

        FAIL-FAST: a failed push raises :class:`GitHubError` with git's
        output — it never returns a soft ``{"pushed": False}`` that a
        caller could silently ignore.
        """
        cred = self._require_credential()
        repo = Path(local_dir)
        self._git(repo, "rev-parse", "--git-dir", timeout=30.0)
        try:
            self._git(repo, "remote", "get-url", remote_name, timeout=30.0)
        except GitHubError:
            self._git(
                repo, "remote", "add", remote_name,
                f"https://github.com/{full_name}.git", timeout=30.0,
            )
        with self._askpass_env(cred.password) as env:
            proc = self._git_raw(
                repo, "push", remote_name, branch,
                timeout=timeout, env=env,
            )
        out = (proc.stdout + proc.stderr)[-2000:]
        if proc.returncode != 0:
            raise GitHubError(
                f"git push {remote_name} {branch} to {full_name} failed: "
                f"{out.strip() or '(no output)'}"
            )
        _log.info("github push %s %s: ok", full_name, branch)
        return {"pushed": True, "branch": branch, "output": out}

    # ── repo backup ────────────────────────────────────────────

    def backup_repo(
        self,
        repo_ref: str,
        dest_dir: str | Path,
        *,
        timeout: float = 900.0,
    ) -> dict[str, Any]:
        """Mirror-clone a repo to ``dest_dir`` and verify the mirror.

        ``repo_ref`` is ``owner/name`` or any git URL (``file://`` URLs work
        offline, which is how the tests exercise this). Produces
        ``<owner>__<repo>.git`` (a bare mirror: every branch, tag, and ref)
        plus a ``manifest.json``. Returns the manifest fields.
        """
        cred = self._load_credential()
        token = cred.password if cred else None
        url = (
            repo_ref
            if "://" in repo_ref
            else f"https://github.com/{repo_ref}.git"
        )
        label = repo_ref.replace("://", "_").replace("/", "__")
        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / f"{label}.git"
        if target.exists():
            with self._askpass_env(token) as env:
                self._git(
                    dest, "--git-dir", str(target), "remote", "update",
                    "--prune", timeout=timeout, env=env,
                )
        else:
            with self._askpass_env(token) as env:
                proc = self._git_raw(
                    dest, "clone", "--mirror", url, str(target),
                    timeout=timeout, env=env,
                )
            if proc.returncode != 0:
                raise GitHubError(
                    f"backup clone failed for {repo_ref}: "
                    f"{(proc.stderr or proc.stdout)[-500:]}"
                )
        fsck = self._git_raw(
            dest, "--git-dir", str(target), "fsck", "--full", timeout=timeout
        )
        verified = fsck.returncode == 0
        head = self._git(
            dest, "--git-dir", str(target), "rev-parse", "HEAD",
            timeout=60.0,
        ).stdout.strip()
        manifest = {
            "repo": repo_ref,
            "path": str(target),
            "cloned_at": time.time(),
            "head": head,
            "verified": verified,
        }
        (dest / f"{label}.manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        if not verified:
            raise GitHubError(
                f"backup of {repo_ref} failed integrity check: "
                f"{(fsck.stderr or fsck.stdout)[-500:]}"
            )
        _log.info("github backup ok: %s -> %s", repo_ref, target)
        return manifest

    # ── HTTP plumbing ──────────────────────────────────────────

    def _require_credential(self):
        cred = self._load_credential()
        if cred is None:
            raise ConnectorError(
                "github is not connected — connect it from chat with "
                "`/connect github` or run "
                "`nm connectors connect --name github` first"
            )
        return cred

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "Authorization": f"Bearer {token}",
        }

    def _api(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        params: dict[str, Any] | None = None,
        token: str | None = None,
    ) -> Any:
        """One GitHub API call; errors become GitHubError with status."""
        pat = token or self._require_credential().password
        url = f"{API_BASE}{path}"
        try:
            if method == "GET":
                resp = self.http.get(
                    url, headers=self._headers(pat), params=params
                )
            elif method == "POST":
                resp = self.http.post_json(
                    url, payload or {}, headers=self._headers(pat)
                )
            elif method == "PUT":
                resp = self.http.put_json(
                    url, payload or {}, headers=self._headers(pat)
                )
            elif method == "PATCH":
                headers = dict(self._headers(pat))
                headers["Content-Type"] = "application/json"
                resp = self.http.request(
                    "PATCH", url,
                    data=json.dumps(payload or {}).encode("utf-8"),
                    headers=headers,
                )
            elif method == "DELETE":
                resp = self.http.request(
                    "DELETE", url, headers=self._headers(pat)
                )
            else:
                raise ConnectorError(f"unsupported method {method}")
        except ConnectorError:
            raise
        except Exception as exc:  # noqa: BLE001 - network layer is opaque
            raise GitHubError(f"github request failed: {exc}") from exc
        if resp.status == 401:
            raise GitHubError(
                "github rejected the token (401): it is invalid, expired, "
                "or revoked — reconnect with a fresh token",
                status_code=401,
            )
        if resp.status == 429:
            # Secondary rate limit — the taxonomy carries the wait so
            # callers back off instead of hammering.
            try:
                advised = float(resp.headers.get("retry-after", 60) or 60)
            except (TypeError, ValueError):
                advised = 60.0
            raise ConnectorRateLimitError(
                "github secondary rate limit hit (429) — back off before "
                "retrying mutations",
                retry_after=advised,
            )
        if resp.status == 403 and "rate limit" in resp.text.lower():
            reset = resp.headers.get("x-ratelimit-reset", "")
            raise GitHubError(
                "github rate limit exceeded"
                + (f" (resets at unix ts {reset})" if reset else "")
                + " — wait or use a token with more quota",
                status_code=403,
            )
        if not resp.ok:
            try:
                detail = resp.json().get("message", "")
            except Exception:  # noqa: BLE001 - fall back to raw text
                detail = resp.text[:200]
            raise GitHubError(
                f"github {method} {path} failed ({resp.status}): {detail}",
                status_code=resp.status,
            )
        # stash the response for scope extraction on connect()
        self._last_response = resp
        return resp.json()

    def _scopes_from_headers(self, _me: dict[str, Any]) -> list[str]:
        resp = getattr(self, "_last_response", None)
        raw = ""
        if resp is not None:
            raw = resp.headers.get("x-oauth-scopes", "")
        scopes = [s.strip() for s in raw.split(",") if s.strip()]
        if scopes:
            return scopes
        # Fine-grained PATs don't report classic scopes; record that honestly.
        return ["fine-grained (see token settings)"]

    # ── git plumbing ───────────────────────────────────────────

    def _git(
        self,
        cwd: Path,
        *args: str,
        timeout: float,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        proc = self._git_raw(cwd, *args, timeout=timeout, env=env)
        if proc.returncode != 0:
            raise GitHubError(
                f"git {' '.join(args)} failed: "
                f"{(proc.stderr or proc.stdout)[-500:]}"
            )
        return proc

    @staticmethod
    def _git_raw(
        cwd: Path,
        *args: str,
        timeout: float,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                ["git", *args],
                cwd=str(cwd),
                env=env,
                capture_output=True,
                text=True, encoding="utf-8", errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitHubError(f"git {' '.join(args)} timed out") from exc
        except OSError as exc:
            raise GitHubError(f"git not available: {exc}") from exc

    @staticmethod
    @contextlib.contextmanager
    def _askpass_env(token: str | None) -> Iterator[dict[str, str] | None]:
        """GIT_ASKPASS plumbing that never puts the token on the command line.

        A one-shot script echoes the token from an environment variable; the
        script is removed afterwards. ``None`` token yields ``None`` env
        (public/file URLs need no auth).
        """
        if not token:
            yield None
            return
        fd, path = tempfile.mkstemp(prefix="nm-gh-askpass-", suffix=".sh")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write('#!/bin/sh\necho "$NM_GH_ASKPASS_TOKEN"\n')
            os.chmod(path, stat.S_IRWXU)
            env = {
                **os.environ,
                "GIT_ASKPASS": path,
                "NM_GH_ASKPASS_TOKEN": token,
                "GIT_TERMINAL_PROMPT": "0",
            }
            yield env
        finally:
            with contextlib.suppress(OSError):
                os.unlink(path)

    def connect_instructions(self) -> str:
        """The human steps for the one part the API cannot do: mint the PAT."""
        lines = [
            "1. Open " + TOKEN_URL,
            "2. 'Generate new token' -> fine-grained, give it a name + expiry.",
            "3. Repository access: 'All repositories' or select ones.",
            "4. Permissions (suggested):",
        ]
        lines.extend(f"   - {p}" for p in SUGGESTED_PERMISSIONS)
        lines.append("5. Generate, copy the token, and paste it below")
        lines.append("   (or set the GITHUB_TOKEN environment variable).")
        return "\n".join(lines)
