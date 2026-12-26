"""Title/abstract screening for evidence reviews (Elicit core).

The systematic-review state machine around the extraction table:
a paper set × inclusion criteria → one decision per paper —
include | exclude | borderline — each naming the criterion that
decided it and the reason in words.

Rules, in order (first match decides; the decision is reproducible
from the criteria alone — re-running the same criteria over the same
paper set returns the same decisions):

1. No abstract and abstracts required → exclude ("abstract").
2. Known year outside [min_year, max_year] → exclude ("year").
3. Unknown year while a year bound is set → borderline ("year"):
   the paper cannot be judged on recency, so it is flagged for the
   owner instead of silently dropped or silently kept.
4. An excluded keyword in title or abstract → exclude ("keywords").
5. Required keywords given and none present → exclude ("keywords").
6. Otherwise → include ("all").

Nothing here ever raises: a paper with missing fields is decided
by the rules above, not by an exception.
"""

from __future__ import annotations

__all__ = [
    "InclusionCriteria",
    "ScreenDecision",
    "screen_papers",
    "ScreenSession",
]

import re
from dataclasses import dataclass, field
from typing import Any

from .extraction import (Paper, _int_or_none, _str_list,
                         _str_list_or_empty, _str_or_empty)

_WORD = re.compile(r"[a-z0-9]+")


@dataclass
class InclusionCriteria:
    """What a paper must satisfy to enter the extraction table."""

    min_year: int | None = None
    max_year: int | None = None
    require_abstract: bool = True
    keywords_include: list[str] = field(default_factory=list)
    keywords_exclude: list[str] = field(default_factory=list)
    require_doi: bool = False

    def __post_init__(self) -> None:
        # Garbage criteria are named, never laundered: a string
        # keywords field char-split into one-letter keywords
        # excluded the whole corpus, a string year crashed the
        # comparison, "yes" silently meant True.
        for name in ("min_year", "max_year"):
            value = getattr(self, name)
            if value is not None and (
                    isinstance(value, bool)
                    or not isinstance(value, int)):
                raise TypeError(f"{name} must be an integer year")
        for name in ("require_abstract", "require_doi"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(f"{name} must be true or false")
        self.keywords_include = _str_list(
            self.keywords_include, "keywords_include")
        self.keywords_exclude = _str_list(
            self.keywords_exclude, "keywords_exclude")

    def to_dict(self) -> dict[str, Any]:
        return {"min_year": self.min_year, "max_year": self.max_year,
                "require_abstract": self.require_abstract,
                "keywords_include": list(self.keywords_include),
                "keywords_exclude": list(self.keywords_exclude),
                "require_doi": self.require_doi}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InclusionCriteria:
        if not isinstance(data, dict):
            data = {}
        require_abstract = data.get("require_abstract", True)
        require_doi = data.get("require_doi", False)
        return cls(min_year=_int_or_none(data.get("min_year")),
                   max_year=_int_or_none(data.get("max_year")),
                   require_abstract=(require_abstract if isinstance(
                       require_abstract, bool) else True),
                   keywords_include=_str_list_or_empty(
                       data.get("keywords_include")),
                   keywords_exclude=_str_list_or_empty(
                       data.get("keywords_exclude")),
                   require_doi=(require_doi if isinstance(
                       require_doi, bool) else False))


@dataclass(frozen=True)
class ScreenDecision:
    """One screening decision: the verdict, the criterion, the reason."""

    paper_id: str
    decision: str  # include | exclude | borderline
    criterion: str
    reason: str

    def __post_init__(self) -> None:
        for name in ("paper_id", "decision", "criterion", "reason"):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"{name} must be a string")

    def to_dict(self) -> dict[str, Any]:
        return {"paper_id": self.paper_id, "decision": self.decision,
                "criterion": self.criterion, "reason": self.reason}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScreenDecision:
        if not isinstance(data, dict):
            data = {}
        return cls(paper_id=_str_or_empty(data.get("paper_id")),
                   decision=_str_or_empty(data.get("decision")),
                   criterion=_str_or_empty(data.get("criterion")),
                   reason=_str_or_empty(data.get("reason")))


def _words(text: str) -> set[str]:
    return set(_WORD.findall((text or "").lower()))


def _screen_one(paper: Paper, criteria: InclusionCriteria) -> ScreenDecision:
    pid = paper.id
    if criteria.require_abstract and not (paper.abstract or "").strip():
        return ScreenDecision(
            paper_id=pid, decision="exclude", criterion="abstract",
            reason="no abstract to screen — nothing to extract from")
    if criteria.require_doi and not paper.doi:
        return ScreenDecision(
            paper_id=pid, decision="exclude", criterion="doi",
            reason="no DOI — cannot identify the paper")
    if paper.year is not None:
        if criteria.min_year is not None and paper.year < criteria.min_year:
            return ScreenDecision(
                paper_id=pid, decision="exclude", criterion="year",
                reason=f"published {paper.year}, before min year "
                       f"{criteria.min_year}")
        if criteria.max_year is not None and paper.year > criteria.max_year:
            return ScreenDecision(
                paper_id=pid, decision="exclude", criterion="year",
                reason=f"published {paper.year}, after max year "
                       f"{criteria.max_year}")
    elif criteria.min_year is not None or criteria.max_year is not None:
        return ScreenDecision(
            paper_id=pid, decision="borderline", criterion="year",
            reason="year unknown — cannot judge recency; needs a human look")
    haystack = f"{paper.title} {paper.abstract}".lower()

    def _present(keyword: str) -> bool:
        # Word-boundary phrase match: "cat" must not exclude a paper
        # about education, and an empty keyword must not match
        # everything ("" in haystack is always True — it excluded
        # the entire corpus).
        kw = keyword.strip().lower()
        if not kw:
            return False
        return re.search(r"(?<!\w)" + re.escape(kw) + r"(?!\w)",
                         haystack) is not None

    for keyword in criteria.keywords_exclude:
        if _present(keyword):
            return ScreenDecision(
                paper_id=pid, decision="exclude", criterion="keywords",
                reason=f"excluded keyword “{keyword.strip()}” present")
    include = [k for k in criteria.keywords_include if k.strip()]
    if include:
        missing = [k for k in include if not _present(k)]
        if len(missing) == len(include):
            return ScreenDecision(
                paper_id=pid, decision="exclude", criterion="keywords",
                reason="none of the required keywords "
                       f"({', '.join(include)}) present")
    return ScreenDecision(
        paper_id=pid, decision="include", criterion="all",
        reason="meets all inclusion criteria")


def screen_papers(papers: list[Paper],
                  criteria: InclusionCriteria,
                  *, workers: int | None = None) -> list[ScreenDecision]:
    """Screen a paper set. Pure function — same input, same decisions.

    Large sets screen in parallel lanes (order preserved); owner pin
    NM_RESEARCH_WORKERS wins without limit, workers=1 forces serial.
    An inverted year window is a caller bug and raises instead of
    excluding every paper one by one."""
    if not isinstance(criteria, InclusionCriteria):
        raise TypeError("criteria must be InclusionCriteria")
    if isinstance(papers, (str, bytes)) or not isinstance(
            papers, (list, tuple)) or not all(
            isinstance(paper, Paper) for paper in papers):
        raise TypeError("papers must be a list of Paper")
    if workers is not None and (isinstance(workers, bool)
                                 or not isinstance(workers, int)
                                 or workers < 1):
        raise TypeError("workers must be a positive integer")
    if (criteria.min_year is not None and criteria.max_year is not None
            and criteria.min_year > criteria.max_year):
        raise ValueError(
            f"min_year {criteria.min_year} > max_year {criteria.max_year}")
    items = list(papers)
    width = workers
    if width is None:
        import os
        try:
            width = int((os.environ.get("NM_RESEARCH_WORKERS") or "8").strip())
        except ValueError:
            width = 8
    width = max(1, min(len(items), width)) if items else 1
    if width > 1 and len(items) > 1:
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=width,
                                thread_name_prefix="nm-research-screen", work_kind="unknown") as pool:
            return list(pool.map(lambda p: _screen_one(p, criteria), items))
    return [_screen_one(paper, criteria) for paper in items]


class ScreenSession:
    """The screening state of one review: decisions over its paper set."""

    def __init__(self, decisions: list[ScreenDecision],
                 papers: list[Paper]) -> None:
        if not isinstance(decisions, (list, tuple)) or not all(
                isinstance(d, ScreenDecision) for d in decisions):
            raise TypeError(
                "decisions must be a list of ScreenDecision")
        if not isinstance(papers, (list, tuple)) or not all(
                isinstance(paper, Paper) for paper in papers):
            raise TypeError("papers must be a list of Paper")
        self.decisions = list(decisions)
        self._papers = {p.id: p for p in papers}

    def included(self) -> list[Paper]:
        return [self._papers[d.paper_id] for d in self.decisions
                if d.decision == "include" and d.paper_id in self._papers]

    def excluded(self) -> list[tuple[Paper, ScreenDecision]]:
        return [(self._papers[d.paper_id], d) for d in self.decisions
                if d.decision == "exclude" and d.paper_id in self._papers]

    def borderline(self) -> list[tuple[Paper, ScreenDecision]]:
        return [(self._papers[d.paper_id], d) for d in self.decisions
                if d.decision == "borderline"
                and d.paper_id in self._papers]

    def counts(self) -> dict[str, int]:
        return {"include": sum(1 for d in self.decisions
                               if d.decision == "include"),
                "exclude": sum(1 for d in self.decisions
                               if d.decision == "exclude"),
                "borderline": sum(1 for d in self.decisions
                                  if d.decision == "borderline")}
