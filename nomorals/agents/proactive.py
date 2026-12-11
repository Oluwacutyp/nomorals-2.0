"""Proactive suggestions engine.

Analyzes user patterns and context to suggest actions before they ask.
This is what makes the bot feel intelligent and Muse-like.

Features:
- Pattern recognition (e.g., "You usually order coffee on Mondays")
- Context-aware suggestions (e.g., "Your flight is tomorrow, check in?")
- Reminder optimization
- Habit tracking
- Time-based suggestions
- Event-driven suggestions

Usage:
    proactive = ProactiveEngine(memory, calendar, email, shopping)
    
    # Get suggestions for current context
    suggestions = await proactive.get_suggestions(user_id="user123")
    
    for suggestion in suggestions:
        print(f"💡 {suggestion.text}")
        print(f"   Confidence: {suggestion.confidence}")
        print(f"   Action: {suggestion.action}")
    
    # Record an action for pattern learning
    await proactive.record_action(
        user_id="user123",
        action="order_coffee",
        context={"day": "monday", "time": "09:00"},
    )
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from ..core.logging_setup import get_logger
from ..memory.manager import MemoryManager
from .proactive_failures import record_failure

__all__ = [
    "ProactiveEngine",
    "Suggestion",
    "SuggestionType",
    "Pattern",
    "UserHabit",
]

_log = get_logger(__name__)


#: Durable pattern store: one atomic JSON index under ``<home>/data``,
#: the same shape as the swarm-board and agent-modes stores.
PROACTIVE_PATTERNS_FILENAME = "proactive_patterns.json"
PATTERN_STORE_VERSION = 1


def _default_patterns_path(home: Any) -> Path:
    """The durable patterns index under a home."""
    return (Path(os.path.expanduser(str(home))) / "data"
            / PROACTIVE_PATTERNS_FILENAME)


def _atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically (tmp file + os.replace)."""
    tmp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _pattern_from_dict(data: Any) -> Pattern | None:
    """Rebuild a Pattern from its stored dict. None when malformed."""
    if not isinstance(data, dict):
        return None
    action = data.get("action")
    user_id = data.get("user_id")
    if not isinstance(action, str) or not action:
        return None
    if not isinstance(user_id, str) or not user_id:
        return None
    try:
        occurrences = int(data.get("occurrences") or 0)
        last_seen = float(data.get("last_seen") or 0.0)
        confidence = float(data.get("confidence") or 0.0)
    except (TypeError, ValueError):
        return None
    context: dict[str, Counter] = defaultdict(Counter)
    raw_context = data.get("context")
    if isinstance(raw_context, dict):
        for key, freq in raw_context.items():
            if not isinstance(freq, dict):
                continue
            for value, count in freq.items():
                try:
                    context[str(key)][str(value)] += int(count)
                except (TypeError, ValueError):
                    continue
    return Pattern(
        pattern_id=str(data.get("pattern_id") or ""),
        user_id=user_id,
        action=action,
        context=context,
        occurrences=occurrences,
        last_seen=last_seen,
        confidence=confidence,
    )


@dataclass
class Suggestion:
    """A proactive suggestion."""
    
    suggestion_id: str
    text: str
    suggestion_type: str  # pattern, context, reminder, habit
    action: str  # Action to execute if accepted
    parameters: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0  # 0-1
    priority: int = 0  # Higher = more important
    expires_at: Optional[float] = None
    metadata: dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return {
            "suggestion_id": self.suggestion_id,
            "text": self.text,
            "type": self.suggestion_type,
            "action": self.action,
            "parameters": self.parameters,
            "confidence": self.confidence,
            "priority": self.priority,
        }
    
    def to_message(self) -> str:
        """Format as user-facing message."""
        return f"💡 {self.text}"


@dataclass
class Pattern:
    """A recognized user pattern."""
    
    pattern_id: str
    user_id: str
    action: str
    frequency: Counter = field(default_factory=Counter)
    context: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    occurrences: int = 0
    last_seen: float = 0.0
    confidence: float = 0.0
    
    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return {
            "pattern_id": self.pattern_id,
            "user_id": self.user_id,
            "action": self.action,
            "occurrences": self.occurrences,
            "last_seen": self.last_seen,
            "confidence": self.confidence,
            "context": {k: dict(v) for k, v in self.context.items()},
        }


@dataclass
class UserHabit:
    """A tracked user habit."""
    
    habit_id: str
    user_id: str
    name: str
    description: str
    frequency: str  # daily, weekly, monthly
    last_completed: Optional[float] = None
    streak: int = 0
    total_completions: int = 0
    
    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return {
            "habit_id": self.habit_id,
            "name": self.name,
            "description": self.description,
            "frequency": self.frequency,
            "last_completed": self.last_completed,
            "streak": self.streak,
            "total_completions": self.total_completions,
        }


class ProactiveEngine:
    """Proactive suggestion engine.
    
    Analyzes user behavior and context to suggest actions proactively.
    """
    
    def __init__(
        self,
        memory: Optional[MemoryManager] = None,
        calendar: Any = None,
        email: Any = None,
        shopping: Any = None,
        *,
        home: Any = None,
    ) -> None:
        self.memory = memory
        self.calendar = calendar
        self.email = email
        self.shopping = shopping

        # Task-scoped identity this engine acts under (None = Devon herself).
        self._identity: Any = None

        # Pattern storage
        self._patterns: dict[str, list[Pattern]] = defaultdict(list)  # user_id -> patterns
        self._habits: dict[str, list[UserHabit]] = defaultdict(list)  # user_id -> habits

        # Durable pattern store (atomic JSON under <home>/data, like
        # the swarm-board and agent-modes stores). None = memory-only:
        # the engine learns within the process and forgets on restart.
        self._store_path: Path | None = (
            _default_patterns_path(home) if home is not None else None)
        self._store_lock = threading.Lock()
        #: user_id -> action -> {"count", "last_rejected", "context"}.
        #: A denied suggestion stays suppressed until the owner does
        #: the action anyway (record_action clears the entry).
        self._rejections: dict[str, dict[str, dict[str, Any]]] = {}
        if self._store_path is not None:
            self._load_patterns()

        # Suggestion generators
        self._suggestion_generators = [
            self._generate_pattern_suggestions,
            self._generate_calendar_suggestions,
            self._generate_time_suggestions,
            self._generate_habit_suggestions,
            self._generate_context_suggestions,
        ]

        _log.info("Proactive engine initialized")

    # ── durable pattern store ─────────────────────────────────────────

    def _load_patterns(self) -> None:
        """Load persisted patterns + rejections. Never raises."""
        path = self._store_path
        if path is None:
            return
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            return  # no store yet — first run
        try:
            data = json.loads(raw)
        except ValueError:
            _log.warning(
                "proactive patterns store is not valid JSON — starting fresh")
            return
        if not isinstance(data, dict):
            _log.warning(
                "proactive patterns store is malformed — starting fresh")
            return
        for user_id, rows in (data.get("patterns") or {}).items():
            if not isinstance(rows, list):
                continue
            for row in rows:
                pattern = _pattern_from_dict(row)
                if pattern is not None and pattern.user_id == user_id:
                    self._patterns[user_id].append(pattern)
        rejections = data.get("rejections")
        if isinstance(rejections, dict):
            for user_id, actions in rejections.items():
                if not isinstance(actions, dict):
                    continue
                kept = {str(a): dict(v) for a, v in actions.items()
                        if isinstance(v, dict)}
                if kept:
                    self._rejections[str(user_id)] = kept

    def _save_patterns(self) -> None:
        """Persist patterns + rejections atomically. Never raises."""
        path = self._store_path
        if path is None:
            return
        with self._store_lock:
            try:
                payload = {
                    "version": PATTERN_STORE_VERSION,
                    "patterns": {
                        user_id: [p.to_dict() for p in patterns]
                        for user_id, patterns in self._patterns.items()
                    },
                    "rejections": {
                        user_id: dict(actions)
                        for user_id, actions in self._rejections.items()
                    },
                }
                text = json.dumps(payload, default=str, indent=2,
                                  sort_keys=True)
            except Exception as e:  # noqa: BLE001 - serialization never breaks learning
                record_failure("proactive.save_patterns.serialize", e)
                return
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                _atomic_write_text(path, text)
            except Exception as e:  # noqa: BLE001 - persistence never breaks learning
                record_failure("proactive.save_patterns.write", e)

    def _is_rejected(self, user_id: str, action: str) -> bool:
        """True when the owner denied this action and has not done it since."""
        return action in self._rejections.get(user_id, {})
    
    async def get_suggestions(
        self,
        user_id: str,
        *,
        limit: int = 5,
        min_confidence: float = 0.5,
        context: dict[str, Any] | None = None,
    ) -> list[Suggestion]:
        """Get proactive suggestions for a user.
        
        Args:
            user_id: User ID
            limit: Maximum suggestions to return
            min_confidence: Minimum confidence threshold
            context: Current context (time, location, etc.)
            
        Returns:
            List of Suggestion objects sorted by priority
        """
        context = context or {}
        context.setdefault("timestamp", time.time())
        context.setdefault("hour", datetime.now().hour)
        context.setdefault("day_of_week", datetime.now().strftime("%A").lower())
        
        all_suggestions: list[Suggestion] = []
        
        # Run all suggestion generators
        for generator in self._suggestion_generators:
            try:
                suggestions = await generator(user_id, context)
                all_suggestions.extend(suggestions)
            except Exception as e:
                _log.error(f"Suggestion generator failed: {e}")
        
        # Filter and sort
        filtered = [
            s for s in all_suggestions
            if s.confidence >= min_confidence
        ]

        # A denied action stays suppressed until the owner does it anyway.
        filtered = [
            s for s in filtered
            if not self._is_rejected(user_id, getattr(s, "action", ""))
        ]
        
        # Sort by priority, then confidence
        filtered.sort(key=lambda s: (-s.priority, -s.confidence))

        # Tag suggestions with the active task identity, if any.
        if self._identity is not None:
            ident = self._identity
            for s in filtered:
                try:
                    s.metadata["identity_id"] = ident.id
                    s.metadata["identity_label"] = ident.label()
                except Exception as e:
                    record_failure("get_suggestions.identity_tag", e)

        return filtered[:limit]

    # ── task identity (Google CC/Carly pattern) ───────────────────────

    def set_identity(self, identity: Any) -> bool:
        """Act under a task-scoped identity. Never raises."""
        try:
            self._identity = identity
            return True
        except Exception as e:
            record_failure("set_identity", e)
            return False

    def clear_identity(self) -> None:
        """Back to Devon herself. Never raises."""
        try:
            self._identity = None
        except Exception as e:
            record_failure("clear_identity", e)

    @property
    def acting_as(self) -> Any:
        """The active task identity, or None for Devon herself."""
        return self._identity

    def identity_signature(self) -> str:
        """How outbound work should sign itself. Never raises."""
        try:
            if self._identity is not None:
                return self._identity.signature()
            return "Devon"
        except Exception as e:
            record_failure("identity_signature", e)
            return "Devon"
    
    def _record_action_sync(
        self,
        user_id: str,
        action: str,
        *,
        context: dict[str, Any] | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> None:
        """Synchronous core of :meth:`record_action` (see it)."""
        context = context or {}
        parameters = parameters or {}

        # Add temporal context
        now = datetime.now()
        context.setdefault("hour", now.hour)
        context.setdefault("day_of_week", now.strftime("%A").lower())
        context.setdefault("month", now.month)

        # Find or create pattern
        pattern = self._find_pattern(user_id, action)
        if not pattern:
            from ..core.ids import new_id
            pattern = Pattern(
                pattern_id=new_id("pattern"),
                user_id=user_id,
                action=action,
            )
            self._patterns[user_id].append(pattern)

        # Update pattern
        pattern.occurrences += 1
        pattern.last_seen = time.time()

        # Update context frequency
        for key, value in context.items():
            pattern.context[key][str(value)] += 1

        # Recalculate confidence
        pattern.confidence = min(1.0, pattern.occurrences / 10.0)

        # The owner did it anyway — a past denial no longer suppresses it.
        self._rejections.get(user_id, {}).pop(action, None)
        self._save_patterns()

        _log.debug(f"Recorded action: {action} (occurrences: {pattern.occurrences})")

    async def record_action(
        self,
        user_id: str,
        action: str,
        *,
        context: dict[str, Any] | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> None:
        """Record a user action for pattern learning.

        Args:
            user_id: User ID
            action: Action name
            context: Context when action occurred
            parameters: Action parameters
        """
        self._record_action_sync(user_id, action, context=context,
                                 parameters=parameters)

    def record_accepted(self, user_id: str, action: str, *,
                        context: dict[str, Any] | None = None) -> None:
        """Learn from an approved suggestion. Never raises.

        An approval is a recorded action: the pattern gains an
        occurrence, so a repeatedly approved action surfaces sooner
        and with higher confidence. Called by the modes engine when
        the owner approves a proactive initiative.
        """
        try:
            self._record_action_sync(user_id, action, context=context)
        except Exception as e:  # noqa: BLE001 - learning never breaks an approval
            record_failure("proactive.record_accepted", e)

    def record_rejected(self, user_id: str, action: str, *,
                        context: dict[str, Any] | None = None) -> None:
        """Learn from a denied suggestion. Never raises.

        A denial suppresses the action: it stops being suggested
        until the owner does the action anyway. Called by the modes
        engine when the owner denies a proactive initiative.
        """
        try:
            entry = self._rejections.setdefault(user_id, {}).setdefault(
                action, {"count": 0, "last_rejected": 0.0, "context": {}})
            entry["count"] = int(entry.get("count", 0)) + 1
            entry["last_rejected"] = time.time()
            if context:
                entry["context"] = dict(context)
            self._save_patterns()
            _log.info("Suggestion rejected: %s (denials: %s)",
                      action, entry["count"])
        except Exception as e:  # noqa: BLE001 - learning never breaks a denial
            record_failure("proactive.record_rejected", e)

    async def accept_suggestion(self, suggestion: Suggestion, *,
                                user_id: str = "owner") -> None:
        """Record that a suggestion was accepted.

        The approval is a recorded action, so the pattern behind
        it gains an occurrence and surfaces sooner next time.
        """
        self.record_accepted(user_id, suggestion.action,
                             context=dict(suggestion.parameters or {}))
        _log.info(f"Suggestion accepted: {suggestion.text}")

    async def reject_suggestion(self, suggestion: Suggestion, *,
                                user_id: str = "owner") -> None:
        """Record that a suggestion was rejected.

        The denial suppresses the action, so it stops being
        suggested until the owner does it anyway.
        """
        self.record_rejected(user_id, suggestion.action,
                             context=dict(suggestion.parameters or {}))
        _log.info(f"Suggestion rejected: {suggestion.text}")
    
    # ── Suggestion Generators ────────────────────────────────────────────────
    
    async def _generate_pattern_suggestions(
        self,
        user_id: str,
        context: dict[str, Any],
    ) -> list[Suggestion]:
        """Generate suggestions based on user patterns."""
        suggestions = []
        patterns = self._patterns.get(user_id, [])
        
        for pattern in patterns:
            if pattern.confidence < 0.5:
                continue
            
            # Check if current context matches pattern
            match_score = self._context_matches(pattern, context)
            
            if match_score > 0.6:
                from ..core.ids import new_id
                
                suggestions.append(Suggestion(
                    suggestion_id=new_id("suggestion"),
                    text=self._format_pattern_suggestion(pattern, context),
                    suggestion_type="pattern",
                    action=pattern.action,
                    parameters=self._extract_pattern_params(pattern, context),
                    confidence=pattern.confidence * match_score,
                    priority=2,
                ))
        
        return suggestions
    
    async def _generate_calendar_suggestions(
        self,
        user_id: str,
        context: dict[str, Any],
    ) -> list[Suggestion]:
        """Generate suggestions based on calendar events."""
        suggestions = []
        
        if not self.calendar:
            return suggestions
        
        try:
            # Check for upcoming events
            events = await self.calendar.list_events(
                account=f"{user_id}@gmail.com",
                days_ahead=1,
            )
            
            from ..core.ids import new_id
            
            for event in events:
                # Suggest preparation for meetings
                if "meeting" in event.title.lower() or "call" in event.title.lower():
                    suggestions.append(Suggestion(
                        suggestion_id=new_id("suggestion"),
                        text=f"You have '{event.title}' coming up. Want me to prepare notes?",
                        suggestion_type="context",
                        action="prepare_meeting_notes",
                        parameters={"event_id": event.event_id, "title": event.title},
                        confidence=0.8,
                        priority=3,
                    ))
                
                # Suggest travel time for events with location
                if event.location:
                    suggestions.append(Suggestion(
                        suggestion_id=new_id("suggestion"),
                        text=f"Event at {event.location} - want me to check travel time?",
                        suggestion_type="context",
                        action="check_travel_time",
                        parameters={"event_id": event.event_id, "location": event.location},
                        confidence=0.7,
                        priority=2,
                    ))
        except Exception as e:
            _log.error(f"Calendar suggestions failed: {e}")
        
        return suggestions
    
    async def _generate_time_suggestions(
        self,
        user_id: str,
        context: dict[str, Any],
    ) -> list[Suggestion]:
        """Generate time-based suggestions."""
        suggestions = []
        hour = context.get("hour", 12)
        
        from ..core.ids import new_id
        
        # Morning suggestions
        if 7 <= hour <= 9:
            suggestions.append(Suggestion(
                suggestion_id=new_id("suggestion"),
                text="Good morning! Want me to summarize your emails and today's schedule?",
                suggestion_type="context",
                action="morning_briefing",
                confidence=0.6,
                priority=1,
            ))
        
        # Lunch time
        if 11 <= hour <= 13:
            suggestions.append(Suggestion(
                suggestion_id=new_id("suggestion"),
                text="Lunchtime! Want me to order food or find nearby restaurants?",
                suggestion_type="context",
                action="lunch_suggestion",
                confidence=0.5,
                priority=1,
            ))
        
        # Evening wind-down
        if 20 <= hour <= 22:
            suggestions.append(Suggestion(
                suggestion_id=new_id("suggestion"),
                text="Evening! Want me to summarize what you accomplished today?",
                suggestion_type="context",
                action="daily_summary",
                confidence=0.5,
                priority=1,
            ))
        
        return suggestions
    
    async def _generate_habit_suggestions(
        self,
        user_id: str,
        context: dict[str, Any],
    ) -> list[Suggestion]:
        """Generate suggestions based on tracked habits."""
        suggestions = []
        habits = self._habits.get(user_id, [])
        
        from ..core.ids import new_id
        
        for habit in habits:
            # Check if habit is due
            if self._is_habit_due(habit):
                suggestions.append(Suggestion(
                    suggestion_id=new_id("suggestion"),
                    text=f"Time for your habit: {habit.name}! (Streak: {habit.streak} days)",
                    suggestion_type="habit",
                    action="complete_habit",
                    parameters={"habit_id": habit.habit_id},
                    confidence=0.9,
                    priority=3,
                ))
        
        return suggestions
    
    async def _generate_context_suggestions(
        self,
        user_id: str,
        context: dict[str, Any],
    ) -> list[Suggestion]:
        """Generate context-aware suggestions."""
        suggestions = []
        
        from ..core.ids import new_id
        
        # Check for unread emails
        if self.email:
            try:
                messages = await self.email.read_inbox(
                    account=f"{user_id}@gmail.com",
                    limit=5,
                    unread_only=True,
                )
                
                if len(messages) > 3:
                    suggestions.append(Suggestion(
                        suggestion_id=new_id("suggestion"),
                        text=f"You have {len(messages)} unread emails. Want me to summarize them?",
                        suggestion_type="context",
                        action="summarize_emails",
                        parameters={"count": len(messages)},
                        confidence=0.7,
                        priority=2,
                    ))
            except Exception as e:
                _log.debug("unread-email suggestion failed: %s", e)
        
        return suggestions
    
    # ── Helper Methods ───────────────────────────────────────────────────────
    
    def _find_pattern(self, user_id: str, action: str) -> Optional[Pattern]:
        """Find a pattern by user and action."""
        patterns = self._patterns.get(user_id, [])
        for pattern in patterns:
            if pattern.action == action:
                return pattern
        return None
    
    def _context_matches(self, pattern: Pattern, context: dict[str, Any]) -> float:
        """Calculate how well current context matches pattern."""
        if not pattern.context:
            return 0.5
        
        matches = 0
        total = 0
        
        for key, value in context.items():
            if key in pattern.context:
                total += 1
                freq = pattern.context[key]
                if str(value) in freq:
                    # Weight by frequency
                    count = freq[str(value)]
                    total_count = sum(freq.values())
                    matches += count / total_count
        
        if total == 0:
            return 0.5
        
        return matches / total
    
    def _format_pattern_suggestion(self, pattern: Pattern, context: dict[str, Any]) -> str:
        """Format a pattern as a suggestion text."""
        action = pattern.action.replace("_", " ").title()
        
        # Get most common context value
        day = context.get("day_of_week", "today")
        
        return f"You usually {action.lower()} on {day}s. Want me to do it now?"
    
    def _extract_pattern_params(self, pattern: Pattern, context: dict[str, Any]) -> dict[str, Any]:
        """Extract parameters from pattern for action execution."""
        params = {}
        
        # Get most common values for each context key
        for key, freq in pattern.context.items():
            if freq:
                most_common = freq.most_common(1)[0][0]
                params[key] = most_common
        
        return params
    
    def _is_habit_due(self, habit: UserHabit) -> bool:
        """Check if a habit is due."""
        if not habit.last_completed:
            return True
        
        now = time.time()
        elapsed = now - habit.last_completed
        
        frequency_seconds = {
            "daily": 24 * 3600,
            "weekly": 7 * 24 * 3600,
            "monthly": 30 * 24 * 3600,
        }
        
        threshold = frequency_seconds.get(habit.frequency, 24 * 3600)
        return elapsed > threshold
    
    # ── Habit Management ─────────────────────────────────────────────────────
    
    async def add_habit(
        self,
        user_id: str,
        name: str,
        *,
        description: str = "",
        frequency: str = "daily",
    ) -> UserHabit:
        """Add a new habit to track.
        
        Args:
            user_id: User ID
            name: Habit name
            description: Habit description
            frequency: How often (daily, weekly, monthly)
            
        Returns:
            Created UserHabit object
        """
        from ..core.ids import new_id
        
        habit = UserHabit(
            habit_id=new_id("habit"),
            user_id=user_id,
            name=name,
            description=description,
            frequency=frequency,
        )
        
        self._habits[user_id].append(habit)
        _log.info(f"Added habit: {name}")
        
        return habit
    
    async def complete_habit(self, user_id: str, habit_id: str) -> bool:
        """Mark a habit as completed.
        
        Args:
            user_id: User ID
            habit_id: Habit ID
            
        Returns:
            True if successful
        """
        habits = self._habits.get(user_id, [])
        
        for habit in habits:
            if habit.habit_id == habit_id:
                # Update streak
                if habit.last_completed:
                    elapsed = time.time() - habit.last_completed
                    if elapsed < 2 * 24 * 3600:  # Within 2 days
                        habit.streak += 1
                    else:
                        habit.streak = 1
                else:
                    habit.streak = 1
                
                habit.last_completed = time.time()
                habit.total_completions += 1
                
                _log.info(f"Completed habit: {habit.name} (streak: {habit.streak})")
                return True
        
        return False
    
    def get_habits(self, user_id: str) -> list[UserHabit]:
        """Get all habits for a user."""
        return self._habits.get(user_id, [])
    
    def get_patterns(self, user_id: str) -> list[Pattern]:
        """Get all patterns for a user."""
        return self._patterns.get(user_id, [])


# ── relationship cadence ───────────────────────────────────────────────────
# Tracks per-person contact cadence from markdown people pages (the store —
# no new infrastructure). Powers neglect detection, birthday surfacing, the
# morning briefing's People section, and the /memory trust command.

#: Default nudge thresholds (days without contact) per closeness tier.
DEFAULT_CADENCE_THRESHOLDS: dict[str, float] = {
    "close": 7.0,
    "normal": 30.0,
    "distant": 90.0,
}

#: Ranking weights per closeness tier.
CLOSENESS_WEIGHTS: dict[str, float] = {"close": 3.0, "normal": 1.0, "distant": 0.4}

#: People pages live here unless a people_dir is given explicitly.
DEFAULT_PEOPLE_DIR = "people"

_DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%d %B %Y",
    "%b %d, %Y", "%B %d, %Y", "%d/%m/%Y", "%m/%d/%Y",
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S",
)
_MONTHDAY_FORMATS = ("%m-%d", "%m/%d", "%b %d", "%B %d", "%d %b", "%d %B")

_LAST_CONTACT_KEYS = ("last contact", "last spoke", "last seen", "last talked")


def _parse_date(value: str) -> float | None:
    """Parse a full date string → epoch seconds. None when unparseable."""
    value = value.strip()
    if not value:
        return None
    try:  # ISO first (fromisoformat handles most variants)
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        pass
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).timestamp()
        except ValueError:
            continue
    return None


def _parse_month_day(value: str) -> tuple[int, int] | None:
    """Parse a month/day birthday → (month, day). Year is ignored."""
    value = value.strip()
    if not value:
        return None
    for fmt in _MONTHDAY_FORMATS:
        try:
            dt = datetime.strptime(value, fmt)
            return (dt.month, dt.day)
        except ValueError:
            continue
    # numeric "02-29"/"2/29" — strptime rejects Feb 29 in non-leap 1900,
    # so fall back to a direct parse that tolerates it.
    import re as _re
    m = _re.fullmatch(r"(\d{1,2})[-/](\d{1,2})", value)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31 and not (month == 2 and day > 29):
            return (month, day)
    # ISO-ish "1990-05-04" → take month/day
    ts = _parse_date(value)
    if ts is not None:
        dt = datetime.fromtimestamp(ts)
        return (dt.month, dt.day)
    return None


def _slugify(name: str) -> str:
    import re as _re
    slug = _re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "person"


@dataclass
class PersonRecord:
    """One person parsed from a people page. Malformed pages are skipped,
    never raised — fields fall back to None/'normal'."""
    name: str
    last_contact_ts: float | None = None
    closeness: str = "normal"  # close | normal | distant
    birthday: tuple[int, int] | None = None  # (month, day)
    anniversary: tuple[int, int] | None = None
    path: Any = None

    def days_since_contact(self, now: float) -> float | None:
        if self.last_contact_ts is None:
            return None
        return max(0.0, (now - self.last_contact_ts) / 86400.0)


@dataclass
class PersonNudge:
    """A relationship nudge: neglect or upcoming birthday."""
    kind: str  # "neglect" | "birthday" | "anniversary"
    name: str
    days_overdue: float = 0.0      # neglect: days past threshold
    days_until: float = 0.0        # birthday: days until the date
    closeness: str = "normal"
    score: float = 0.0             # closeness weight × days overdue
    detail: str = ""
    total_days: float | None = None  # neglect: total days since contact

    def text(self) -> str:
        if self.kind == "neglect":
            if self.total_days is None:
                return f"No contact recorded with {self.name} — worth checking in"
            return f"Haven't talked to {self.name} in {int(round(self.total_days))} days"
        label = "birthday" if self.kind == "birthday" else "anniversary"
        when = "today" if self.days_until < 1 else f"in {int(self.days_until)} days"
        return f"{self.name}'s {label} {when}"


class RelationshipCadence:
    """Per-person contact cadence over markdown people pages.

    Page format (all fields optional except the name):
        # Adaeze
        Closeness: close
        Birthday: May 4
        Anniversary: 2020-12-12
        Last contact: 2026-09-20

    Closeness: explicit ``Closeness:`` line wins; otherwise derived from
    ``INDEX.md`` ordering (top third → close, middle → normal, rest →
    distant); missing → "normal".
    """

    def __init__(
        self,
        people_dir: Any = None,
        *,
        thresholds: dict[str, float] | None = None,
    ) -> None:
        from pathlib import Path as _Path
        if people_dir is None:
            people_dir = _Path.home() / ".devon" / DEFAULT_PEOPLE_DIR
        self.people_dir = _Path(people_dir)
        self.thresholds = dict(DEFAULT_CADENCE_THRESHOLDS)
        if thresholds:
            self.thresholds.update(thresholds)

    # -- parsing -----------------------------------------------------------
    def _index_order(self) -> list[str]:
        """Names in INDEX.md order (closest first). [] when absent."""
        index = self.people_dir / "INDEX.md"
        names: list[str] = []
        try:
            for line in index.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("- **"):
                    name = line[4:].split("**")[0].strip()
                    if name:
                        names.append(name)
        except OSError as e:
            record_failure("_index_order", e)
        except Exception as exc:  # noqa: BLE001 — malformed index, ignore
            _log.debug("people INDEX.md unreadable: %s", exc)
        return names

    def _parse_page(self, path: Any, index_rank: dict[str, int],
                    index_total: int) -> PersonRecord | None:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None
        except Exception as exc:  # noqa: BLE001
            _log.debug("skipping unreadable people page %s: %s", path, exc)
            return None
        name: str | None = None
        fields: dict[str, str] = {}
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("# ") and name is None:
                name = s[2:].strip()
            elif ":" in s and not s.startswith("#"):
                key, _, val = s.partition(":")
                fields[key.strip().lower()] = val.strip()
        if not name:
            name = path.stem.replace("-", " ").replace("_", " ").strip() or "person"

        last_contact: float | None = None
        for key in _LAST_CONTACT_KEYS:
            if key in fields:
                last_contact = _parse_date(fields[key])
                if last_contact is not None:
                    break

        closeness = fields.get("closeness", "").lower()
        if closeness not in ("close", "normal", "distant"):
            rank = index_rank.get(name.lower())
            if rank is not None and index_total > 0:
                third = index_total / 3.0
                closeness = ("close" if rank < third
                             else "normal" if rank < 2 * third else "distant")
            else:
                closeness = "normal"

        return PersonRecord(
            name=name,
            last_contact_ts=last_contact,
            closeness=closeness,
            birthday=_parse_month_day(fields.get("birthday", "")),
            anniversary=_parse_month_day(fields.get("anniversary", "")),
            path=path,
        )

    def people(self) -> list[PersonRecord]:
        """All parseable people. Never raises — malformed pages are skipped."""
        try:
            pages = sorted(self.people_dir.glob("*.md"))
        except OSError:
            return []
        order = self._index_order()
        rank = {n.lower(): i for i, n in enumerate(order)}
        out: list[PersonRecord] = []
        for page in pages:
            if page.name.upper() == "INDEX.MD":
                continue
            try:
                rec = self._parse_page(page, rank, len(order))
            except Exception as exc:  # noqa: BLE001 — fail closed per page
                _log.debug("skipping people page %s: %s", page, exc)
                continue
            if rec is not None:
                out.append(rec)
        return out

    # -- neglect -----------------------------------------------------------
    def neglected(self, now: float | None = None, *, limit: int = 5) -> list[PersonNudge]:
        """People past their closeness threshold, ranked by
        closeness-weight × days overdue. People with no recorded contact
        are treated as maximally overdue."""
        now = time.time() if now is None else now
        nudges: list[PersonNudge] = []
        for person in self.people():
            threshold = self.thresholds.get(person.closeness, 30.0)
            days = person.days_since_contact(now)
            if days is None:
                overdue = threshold  # unknown → nudge once, gently
                total = threshold
            else:
                overdue = days - threshold
                total = days
            if overdue <= 0:
                continue
            weight = CLOSENESS_WEIGHTS.get(person.closeness, 1.0)
            nudges.append(PersonNudge(
                kind="neglect", name=person.name, days_overdue=overdue,
                closeness=person.closeness, score=weight * overdue,
                detail=f"last contact {total:.0f} days ago (threshold {threshold:.0f})",
                total_days=None if days is None else total,
            ))
        nudges.sort(key=lambda n: -n.score)
        return nudges[:limit]

    # -- birthdays ---------------------------------------------------------
    @staticmethod
    def _days_until(month: int, day: int, now: float) -> float:
        from datetime import date as _date
        today = _date.fromtimestamp(now)
        year = today.year
        # Feb 29 → Feb 28 in non-leap years
        try:
            candidate = _date(year, month, day)
        except ValueError:
            candidate = _date(year, 2, 28)
        if candidate < today:
            try:
                candidate = _date(year + 1, month, day)
            except ValueError:
                candidate = _date(year + 1, 2, 28)
        return (candidate - today).days

    def upcoming_birthdays(self, now: float | None = None,
                           *, within_days: int = 14) -> list[PersonNudge]:
        """Birthdays/anniversaries within the window, soonest first."""
        now = time.time() if now is None else now
        out: list[PersonNudge] = []
        for person in self.people():
            for kind, md in (("birthday", person.birthday),
                             ("anniversary", person.anniversary)):
                if md is None:
                    continue
                days = self._days_until(md[0], md[1], now)
                if 0 <= days <= within_days:
                    out.append(PersonNudge(
                        kind=kind, name=person.name, days_until=float(days),
                        closeness=person.closeness,
                        score=CLOSENESS_WEIGHTS.get(person.closeness, 1.0) * 2.0,
                        detail=f"{kind} in {int(days)} days",
                    ))
        out.sort(key=lambda n: (n.days_until, -n.score))
        return out

    # -- recording ---------------------------------------------------------
    def record_contact(self, name: str, ts: float | None = None) -> Any:
        """Update (or create) a person's page with today's last-contact line.
        Idempotent: same timestamp → byte-identical page. Returns the page path."""
        from pathlib import Path as _Path
        ts = time.time() if ts is None else ts
        stamp = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        self.people_dir.mkdir(parents=True, exist_ok=True)
        want = _slugify(name)
        path = self.people_dir / f"{want}.md"
        if not path.exists():
            # Match an existing page case-insensitively: on case-sensitive
            # filesystems "Ada.md" and "ada.md" are different files, and we
            # must update the page the user actually has, not fork a second one.
            try:
                for cand in self.people_dir.glob("*.md"):
                    if _slugify(cand.stem) == want:
                        path = cand
                        break
            except OSError as e:
                record_failure("record_contact.glob", e)
        if path.exists():
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                text = ""
            lines = text.splitlines()
            replaced = False
            for i, line in enumerate(lines):
                key = line.strip().split(":")[0].strip().lower()
                if key in _LAST_CONTACT_KEYS:
                    lines[i] = f"Last contact: {stamp}"
                    replaced = True
                    break
            if not replaced:
                # insert after the heading when there is one
                insert_at = 1 if lines and lines[0].startswith("#") else 0
                lines.insert(insert_at, f"Last contact: {stamp}")
            new_text = "\n".join(lines) + "\n"
        else:
            new_text = f"# {name.strip()}\nLast contact: {stamp}\n"
        # idempotent write: skip when nothing changed
        try:
            if path.exists() and path.read_text(encoding="utf-8") == new_text:
                return path
        except OSError as e:
            record_failure("record_contact.idempotency_read", e)
        path.write_text(new_text, encoding="utf-8")
        _log.info("recorded contact with %s", name)
        return path


def _control_memory_subcommand(sub: str, tail: str, mem: Any) -> str:
    """Deep memory surface for `/memory <subcommand>`. Never raises."""
    if mem is None:
        return "memory is off in this session."
    try:
        if sub == "health":
            from ..memory.cadence import status as _cadence_status
            h = mem.health()
            lines = [f"memory health: {'OK' if h.get('ok') else 'PROBLEMS'}",
                     f"records: {h.get('records')}  "
                     f"vectors: {h.get('vectors')} "
                     f"({h.get('vector_backend')})  "
                     f"fts: {h.get('fts_documents')}"]
            if h.get("dimension_drift"):
                lines.append(f"⚠ dimension drift: stored {h.get('stored_dims')} "
                             f"vs embedder {h.get('embedder_dims')} — "
                             f"run /memory repair")
            for problem in (h.get("problems") or [])[:5]:
                lines.append(f"• {problem}")
            cad = _cadence_status(mem)
            if cad.get("enabled"):
                due = cad.get("next_due_in_s")
                lines.append(
                    f"consolidation: every {cad.get('interval_s', 0):.0f}s, "
                    f"next due in {due:.0f}s, "
                    f"{cad.get('undistilled_episodes')} undistilled episodes")
            else:
                lines.append("consolidation schedule: disabled")
            lines.append(f"degraded recalls: {h.get('degraded_recalls', 0)}")
            return "\n".join(lines)

        if sub == "explain":
            rid = tail.split()[0] if tail else ""
            if not rid:
                return "usage: /memory explain <record id>"
            record = mem.get(rid)
            if record is None:
                # try a prefix match on the id
                found = [r for r in
                         mem.recall("", limit=200).records
                         if r.id.startswith(rid)]
                record = found[0] if found else None
            if record is None:
                return f"no memory with id '{rid}'"
            from ..memory.manager import _explain_score
            score, contrib = _explain_score(
                record, weights=mem.weights,
                half_life_seconds=mem.half_life)
            lines = [f"[{record.kind}] {record.content[:160]}",
                     f"trust: {record.trust}  importance: {record.importance:.2f}  "
                     f"accesses: {record.access_count}",
                     f"base score now: {score:.3f}  (" +
                     ", ".join(f"{k} {v:.3f}"
                               for k, v in sorted(contrib.items())) + ")"]
            md = record.metadata or {}
            if md.get("superseded_by"):
                lines.append(f"superseded by {md['superseded_by'][:8]}…")
            if md.get("distilled_into"):
                lines.append("distilled into a durable fact (original kept)")
            return "\n".join(lines)

        if sub == "repair":
            dry = tail.strip() == "--dry-run"
            report = mem.repair_embeddings(dry_run=dry)
            if dry:
                return (f"repair dry-run: {report.get('targets', 0)} targets "
                        f"({report.get('missing', 0)} missing, "
                        f"{report.get('drifted', 0)} drifted)")
            return (f"repaired {report.get('repaired', 0)} vectors "
                    f"({report.get('failed', 0)} failed)")

        if sub == "contradictions":
            from ..memory.contradictions import detect_for
            if tail:
                found = detect_for(mem, tail.split()[0])
                targets = [(tail.split()[0], found)]
            else:
                result = mem.recall("", limit=30, kind="fact")
                result.records += mem.recall(
                    "", limit=30, kind="preference").records
                targets = []
                seen: set[str] = set()
                for record in result.records:
                    if record.id in seen:
                        continue
                    seen.add(record.id)
                    hits = detect_for(mem, record.id)
                    if hits:
                        targets.append((record.id, hits))
                    if len(targets) >= 5:
                        break
            if not targets or not any(h for _, h in targets):
                return "no contradictions detected in recent facts."
            lines = []
            for rid, hits in targets:
                for hit in hits[:3]:
                    lines.append(f"• [{hit.strategy} {hit.confidence:.2f}] "
                                 f"{hit.note}")
            return "\n".join(lines)

        if sub == "timeline":
            if not tail:
                return "usage: /memory timeline <topic>"
            from ..memory.deep_recall import timeline as _timeline
            items = _timeline(mem, tail, limit=15)
            if not items:
                return f"nothing on '{tail}' yet."
            import datetime as _dt
            lines = [f"how '{tail}' evolved:"]
            for record in items:
                when = _dt.datetime.fromtimestamp(
                    record.created_at).strftime("%Y-%m-%d")
                flag = " (superseded)" if (record.metadata or {}).get(
                    "superseded_by") else ""
                lines.append(f"  {when} [{record.kind}]{flag} "
                             f"{record.content[:110]}")
            return "\n".join(lines)

        if sub == "consolidate":
            from ..memory.cadence import consolidate_now
            report = consolidate_now(mem)
            if not report.get("ok"):
                return f"consolidation failed: {report.get('error')}"
            return (f"consolidated (additive — nothing deleted): "
                    f"{report.get('summaries', 0)} new facts from "
                    f"{report.get('episodes', 0)} episodes "
                    f"in {report.get('seconds', 0)}s")

        if sub == "scopes":
            from ..memory.scopes import scopes_summary
            counts = scopes_summary(mem)
            if not counts:
                return "no memory spaces yet — everything is global."
            lines = ["memory spaces:"]
            for name, count in counts.items():
                lines.append(f"  {name}: {count} records")
            return "\n".join(lines)

        if sub == "schedule":
            from ..memory.cadence import status as _cadence_status
            cad = _cadence_status(mem)
            if not cad.get("enabled"):
                return "consolidation schedule: disabled (interval <= 0)"
            lines = [f"consolidation cadence: every {cad['interval_s']:.0f}s "
                     f"(additive, never deletes)"]
            if cad.get("last_run_at"):
                import datetime as _dt
                when = _dt.datetime.fromtimestamp(
                    cad["last_run_at"]).strftime("%Y-%m-%d %H:%M")
                lines.append(f"last run: {when} "
                             f"(run #{cad.get('runs', 0)})")
                rep = cad.get("last_report") or {}
                lines.append(f"last report: {rep.get('summaries', 0)} facts "
                             f"from {rep.get('episodes', 0)} episodes")
            else:
                lines.append("last run: never")
            lines.append(f"next due in: {cad.get('next_due_in_s', 0):.0f}s")
            lines.append(f"undistilled episodes: "
                         f"{cad.get('undistilled_episodes')}")
            return "\n".join(lines)

        if sub == "dashboard":
            d = mem.dashboard()
            lines = [
                "╔═ 🧠 𝗠𝗘𝗠𝗢𝗥𝗬 𝗗𝗔𝗦𝗛𝗕𝗢𝗔𝗥𝗗 ═╗",
                f"records {d.get('records')} · vectors {d.get('vectors')}"
                f" ({d.get('vector_backend')}) · fts {d.get('fts_documents')}",
                "by kind: " + (", ".join(
                    f"{k} {v}" for k, v in sorted(
                        (d.get('by_kind') or {}).items())) or "—"),
                "by trust: " + (", ".join(
                    f"{k} {v}" for k, v in sorted(
                        (d.get('by_trust') or {}).items())) or "—"),
                f"weights ({d.get('weight_mode')}): " + ", ".join(
                    f"{k} {v:.2f}" for k, v in
                    (d.get('weights') or {}).items()),
                f"total recall: {(d.get('total_recall') or {}).get('messages_remembered', 0)}"
                f" messages across {(d.get('total_recall') or {}).get('chats_remembered', 0)} chats",
                f"tombstones {d.get('tombstones')}"
                f" ({d.get('tombstone_mode')}, retention "
                f"{'forever' if not d.get('tombstone_retention_days') else str(d.get('tombstone_retention_days')) + 'd'})"
                f" · trust mode {d.get('trust_mode')}"
                f" · degraded recalls {d.get('degraded_recalls')}",
            ]
            for problem in (d.get("problems") or [])[:5]:
                lines.append(f"⚠ {problem}")
            lines += [
                "╠═ commands (tap to copy) ═╣",
                "`/memories health`",
                "`/memories chats`",
                "`/memories search`",
                "`/memories tombstones`",
                "`/memories weights`",
                "`/memories maintain`",
                "`/recall`",
                "╚═ home: `/memories` ═╝",
            ]
            return "\n".join(lines)

        if sub == "tombstones":
            rows = mem.tombstones(limit=10)
            if not rows:
                return ("no tombstones — nothing forgotten yet.\n"
                        "`/memories dashboard`")
            lines = ["🪦 forgotten (restorable):"]
            for row in rows:
                lines.append(
                    f"• [{row.get('kind')}] "
                    f"{(row.get('content') or '(metadata only)')[:80]}"
                    f" — {row.get('reason')} by {row.get('actor') or '?'}")
                lines.append(f"`/memories restore {row['id']}`")
            lines.append("home: `/memories`")
            return "\n".join(lines)

        if sub == "restore":
            rid = tail.split()[0] if tail else ""
            if not rid:
                return "usage: `/memories restore <id>`"
            # prefix ids from /recall work too
            if mem.get(rid) is None:
                match = [t for t in mem.tombstones()
                         if t["id"].startswith(rid)]
                if len(match) == 1:
                    rid = match[0]["id"]
            report = mem.restore(rid, actor="chat")
            if report.get("ok"):
                return (f"restored {report.get('id')} "
                        f"(via {report.get('via')}).\n`/recall`")
            return f"restore failed: {report.get('error')}"

        if sub == "weights":
            lines = ["⚖️ recall weights: " + ", ".join(
                f"{k} {v:.3f}" for k, v in mem.weights.items())]
            for entry in mem.weight_history(limit=5):
                lines.append(
                    f"• {entry.get('actor') or '?'}: "
                    f"{entry.get('reason') or entry.get('mode')}")
            lines += ["`/memories tune lexical=0.3`",
                      "`/memories reset-weights`", "home: `/memories`"]
            return "\n".join(lines)

        if sub == "tune":
            updates = {}
            for token in tail.split():
                if "=" in token:
                    k, _, v = token.partition("=")
                    try:
                        updates[k.strip()] = float(v)
                    except ValueError:
                        return f"bad weight value: {token}"
            if not updates:
                return "usage: `/memories tune lexical=0.3 semantic=0.3`"
            report = mem.tune_weights_detail(
                updates, actor="chat", reason="chat tune")
            if not report.get("ok"):
                return f"tune refused: {report.get('error')}"
            note = (f" rejected: {report['rejected']}"
                    if report.get("rejected") else "")
            return ("weights now: " + ", ".join(
                f"{k} {v:.3f}" for k, v in report["weights"].items())
                + note + "\n`/memories weights`")

        if sub == "reset-weights":
            weights = mem.reset_weights(actor="chat")
            return ("weights reset: " + ", ".join(
                f"{k} {v:.3f}" for k, v in weights.items())
                + "\n`/memories weights`")

        if sub == "rehearse":
            report = mem.rehearse()
            return (f"rehearsed {report.get('rehearsed', 0)} fading "
                    f"memories ({report.get('mode')} mode).\n"
                    "`/memories dashboard`")

        if sub == "maintain":
            from ..memory.cadence import maintenance_now
            report = maintenance_now(mem)
            return (f"maintenance {'ok' if report.get('ok') else 'FAILED'}"
                    f" — rehearsed "
                    f"{(report.get('rehearsal') or {}).get('rehearsed', 0)},"
                    f" tombstones purged "
                    f"{(report.get('tombstone_purge') or {}).get('purged', 0)}"
                    "\n`/memories dashboard`")

        if sub == "provenance":
            rid = tail.split()[0] if tail else ""
            if not rid:
                return "usage: `/memories provenance <id>`"
            prov = mem.provenance(rid)
            lines = [f"🔎 provenance {rid}: {prov.get('state')}"]
            for key in ("kind", "source", "origin", "trust", "scope",
                        "session_id", "superseded_by", "distilled_into"):
                if prov.get(key):
                    lines.append(f"  {key}: {prov[key]}")
            reason = (prov.get("provenance") or {}).get("trust_reason")
            if reason:
                lines.append(f"  trust reason: {reason}")
            lines.append(f"`/memories explain {rid}`")
            return "\n".join(lines)

        if sub == "search":
            if not tail:
                return ("search every chat Devon remembers:\n"
                        "`/memories search dentist`\n"
                        "`/memories chats`\n"
                        "home: `/memories dashboard`")
            res = mem.unified_recall(tail, limit=10)
            lines = [f"╔═ 🔎 𝗧𝗢𝗧𝗔𝗟 𝗥𝗘𝗖𝗔𝗟𝗟 · {tail} ═╗"]
            for m in res.get("memories", [])[:5]:
                lines.append(f"🧠 {m['content'][:140]}")
            for msg in res.get("messages", [])[:10]:
                when = time.strftime(
                    "%Y-%m-%d", time.localtime(msg["created_at"] or 0))
                lines.append(
                    f"💬 [{msg['chat_title'] or msg['conversation_id']}]"
                    f" {msg['sender']}: {msg['content'][:140]} ({when})")
                lines.append(
                    f"`/memories thread {msg['conversation_id']}`")
            if len(lines) == 1:
                lines.append("nothing remembered matches that yet.")
            lines += ["╠═ more ═╣", "`/memories chats`",
                      "╚═ home: `/memories dashboard` ═╝"]
            return "\n".join(lines)
        if sub == "chats":
            ov = mem.chats_overview()
            lines = ["╔═ 💬 𝗥𝗘𝗠𝗘𝗠𝗕𝗘𝗥𝗘𝗗 𝗖𝗛𝗔𝗧𝗦 ═╗",
                     f"{ov['total_messages']} messages · "
                     f"{ov['count']} chats"]
            for c in ov["chats"][:20]:
                lines.append(
                    f"• {c['title'] or c['chat_key']} ({c['platform']}"
                    f"{'/' + c['kind'] if c['kind'] else ''})"
                    f" — {c['messages']} msgs"
                    f"{'' if c['shared'] else ' · unshared'}")
                lines.append(f"`/memories thread {c['chat_key']}`")
            lines += ["╠═ more ═╣", "`/memories search`",
                      "╚═ home: `/memories dashboard` ═╝"]
            return "\n".join(lines)
        if sub == "thread":
            if not tail:
                return ("which chat?\n`/memories chats`\n"
                        "home: `/memories dashboard`")
            ctx = mem.chat_context(tail)
            ov = ctx.get("overview") or {}
            lines = [f"╔═ 🧵 {ov.get('title') or tail} ═╗",
                     f"{ov.get('messages', 0)} messages · "
                     f"{ov.get('platform', '')}"]
            people = ", ".join(
                f"{p['name']} ({p['messages']})"
                for p in ov.get("people", [])[:8])
            if people:
                lines.append(f"people: {people}")
            for msg in ctx.get("recent", [])[-10:]:
                lines.append(f"{msg['sender'] or msg['role']}: "
                             f"{msg['content'][:140]}")
            lines += ["╠═ more ═╣", "`/memories chats`",
                      "`/memories search`",
                      "╚═ home: `/memories dashboard` ═╝"]
            return "\n".join(lines)
        if sub == "backup":
            from ..memory.backup import backup_to
            import tempfile as _tf
            dest = tail or _tf.mkdtemp(prefix="nm-mem-backup-")
            report = backup_to(mem, dest, label="chat")
            if not report.get("ok"):
                return f"backup failed: {report.get('error')}"
            return (f"backed up {len(report.get('files', []))} stores to "
                    f"{report.get('backup_dir')}")
    except Exception as exc:  # noqa: BLE001 — the surface never breaks chat
        return f"/memory {sub} failed: {exc}"
    return f"unknown /memory subcommand: {sub}"


def control_memory(arg: str, context: Any) -> str:
    """`/memory` — trust view: what Devon remembers. Summaries only,
    never raw memory dumps. Slash commands are already owner-only
    (runtime gates control commands to owner chats).

    Subcommands (deep memory surface; chat verb is /memories — /memory
    is a game):
      /memories dashboard     health at a glance
      /memories health        diagnostics: counts, parity, drift, cadence
      /memories explain <id>  why a record ranks where it does
      /memories provenance <id>  where a record came from
      /memories tombstones    forgotten records, restorable
      /memories restore <id>  bring a forgotten record back
      /memories weights       recall weights + tuning audit
      /memories tune k=v      tune recall weights (bounded, audited)
      /memories rehearse      spaced rehearsal pass
      /memories maintain      health + auto-repair tick now
      /memories repair        re-embed missing/drifted vectors
      /memories contradictions  scan recent facts for disagreements
      /memories timeline <topic>  how the belief about a topic evolved
      /memories consolidate   run the additive consolidation tick now
      /memories scopes        memory spaces and their sizes
      /memories schedule      consolidation cadence status
      /memories backup        snapshot the whole store now
      /memories search <words>  total recall across every chat
      /memories chats         every remembered chat
      /memories thread <chat> one chat's context + recent thread
      /memories <name>        one person's summary (people view, default)
    """
    arg = (arg or "").strip()
    mem = getattr(context, "memory", None)
    head, _, tail = arg.partition(" ")
    sub = head.lower()
    if sub in {"health", "explain", "repair", "contradictions", "timeline",
               "consolidate", "scopes", "schedule", "backup", "dashboard",
               "tombstones", "restore", "weights", "tune",
               "reset-weights", "rehearse", "maintain", "provenance",
               "search", "chats", "thread"}:
        return _control_memory_subcommand(sub, tail.strip(), mem)
    people_dir = getattr(getattr(context, "settings", None), "people_dir", None)
    cadence = RelationshipCadence(people_dir=people_dir)
    people = cadence.people()

    if arg:
        wanted = arg.lower()
        match = next((p for p in people if p.name.lower() == wanted), None)
        if match is None:
            match = next((p for p in people if wanted in p.name.lower()), None)
        if match is None:
            return f"No person page for '{arg}'. I track {len(people)} people."
        lines = [f"**{match.name}**", f"Closeness: {match.closeness}"]
        if match.last_contact_ts:
            days = (time.time() - match.last_contact_ts) / 86400.0
            lines.append(f"Last contact: {days:.0f} days ago")
        else:
            lines.append("Last contact: not recorded")
        if match.birthday:
            lines.append(f"Birthday: {match.birthday[1]:02d}-{match.birthday[0]:02d}")
        if match.anniversary:
            lines.append(f"Anniversary: {match.anniversary[1]:02d}-{match.anniversary[0]:02d}")
        return "\n".join(lines)

    # summary view
    mem = getattr(context, "memory", None)
    counts: dict[str, int] = {}
    total = 0
    if mem is not None:
        try:
            counts = mem.counts_by_kind() or {}
            total = sum(counts.values())
        except Exception as exc:  # noqa: BLE001
            _log.debug("/memory counts unavailable: %s", exc)
    recent = sorted(
        (p for p in people if p.last_contact_ts),
        key=lambda p: -p.last_contact_ts,  # type: ignore[operator]
    )[:5]
    lines = [
        f"I track **{len(people)} people** and **{total} long-term memories**"
        + (f" ({', '.join(f'{k}: {v}' for k, v in sorted(counts.items()))})" if counts else "")
        + ".",
    ]
    if recent:
        lines.append("Recent contact:")
        for p in recent:
            days = (time.time() - p.last_contact_ts) / 86400.0  # type: ignore[operator]
            lines.append(f"• {p.name} — {days:.0f} days ago")
    else:
        lines.append("No contact history recorded yet.")
    lines.append("Ask `/memory <name>` for one person's summary.")
    return "\n".join(lines)


__all__ += [
    "RelationshipCadence",
    "PersonRecord",
    "PersonNudge",
    "DEFAULT_CADENCE_THRESHOLDS",
    "CLOSENESS_WEIGHTS",
    "control_memory",
]
