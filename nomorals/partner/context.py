"""Context assembly: what the model sees when she replies.

One system prompt, assembled in a strict order of authority:

1. Who she is (persona) — stable, rarely changes.
2. How she texts (speech profile + current style constraints).
3. How she feels *right now* (mood engine, first person).
4. Where they are (relationship stage, fights, milestones, known facts).
5. Shared memories (retrieved, ranked — she may reference at most one).
6. Background knowledge (only when the gate opens — see background.py).
7. Platform notes (how this surface differs: Discord markdown, etc.).
8. Output contract (send only the message; no stage directions).

The prompt carries NO fixed token ceiling. By default the builder
assembles everything in full; when a budget is in force it comes from
the serving rung's real context window (minus the reply reserve) via
a resolver wired by the responder, and the shrink walk engages only
on genuine overflow of that window — registry-rendered reference
blocks shrink first and per-turn context (memories, continuity) is
spent before them, because identity and state must survive. An
explicit budget can still be supplied for callers that need one.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence

from ..core.text import approx_token_count
from ..llm.base import Message
from .mood import MoodEngine
from .persona import Persona
from .relationship import Relationship

__all__ = ["PartnerContextBuilder", "PLATFORM_NOTES", "SHRINK_ORDER"]

#: Per-platform surface notes. Kept short — the model is not a new hire.
#: She is texting on every one of these surfaces — no platform gets document
#: furniture (markdown lists, bold, links).
PLATFORM_NOTES: dict[str, str] = {
    "telegram": "This is Telegram. Plain text only — no markdown, no lists, no asterisks or underscores. Emojis render fine.",
    "whatsapp": "This is WhatsApp. Plain text, keep it casual. No markdown, no bullet lists, no formatting symbols — just words, like a text. Emojis render fine.",
    "discord": "This is Discord. You are still texting a person, not writing a document: plain words, no markdown lists, no bold or italic markup.",
    "local": "This is the local console. Plain text, no markdown — same voice as everywhere else; you're texting, not filing a report.",
}

#: Shrink priority when the token budget is tight: blocks are given
#: budget in this order, so when it runs out the LATER blocks are the
#: ones truncated — earlier = kept first. Identity, mood, relationship,
#: gate, platform and the output contract are never shrunk — they are
#: who she is. The two registry-rendered reference blocks (capabilities,
#: catalog) spend LAST: they render live registries, so their size
#: grows monotonically with the system, and while they were protected
#: they silently evicted the per-turn owner context — recalled
#: memories and continuity — from owner prompts once the registries
#: outgrew the fixed budget (capabilities f04d658d, catalog ee8383e2;
#: caught by the w85c BrainGating pins). Reference material yields;
#: per-turn context never does.
SHRINK_ORDER: tuple[str, ...] = (
    "background", "continuity", "memory", "dialogue", "capabilities", "catalog")


class PartnerContextBuilder:
    """Assembles the system prompt and budgets every block.

    There is no built-in token ceiling: a fixed constant here was an
    artificial limitation — as the live registries grew past it, the
    shrink walk silently evicted recalled memories and continuity
    from owner prompts (the w85c catch). The budget in force is, in
    order:

    * ``total_budget`` when a caller passes one explicitly (tests and
      genuine callers keep this; the shrink contract below applies);
    * else the value of ``budget_resolver`` at build time — the
      responder wires it to the serving rung's real context window
      minus the reply reserve, re-resolved per build so a rung swap
      is honored;
    * else NO budget: assembly includes everything, untruncated.

    An unknown window resolves to no budget on purpose: the failure
    mode to avoid is silent eviction. An oversized prompt errors
    loudly at the provider (and the brain's send-time fitting is the
    backstop); a quietly truncated one lies.
    """

    def __init__(
        self,
        *,
        total_budget: int | None = None,
        budget_resolver: Callable[[], int | None] | None = None,
    ) -> None:
        #: The explicit fixed budget, or None when none was imposed.
        self.total_budget: int | None = (
            max(1500, int(total_budget)) if total_budget is not None else None
        )
        self._budget_resolver = budget_resolver

    def _effective_budget(self) -> int | None:
        """The budget for THIS build, or None for assemble-in-full.

        A resolver that fails or reports no window yields None —
        assembly never breaks a reply and never invents a ceiling.
        """
        if self.total_budget is not None:
            return self.total_budget
        if self._budget_resolver is not None:
            try:
                value = self._budget_resolver()
            except Exception:  # noqa: BLE001 — derivation never breaks assembly
                return None
            if value is None:
                return None
            return max(0, int(value))
        return None

    # ── block renderers ──────────────────────────────────────────────────────
    @staticmethod
    def _life_anchors_block() -> str:
        """Devon Personal's identity anchors — always present, never shrunk.

        Built from the Devon Personal identity pack's CONSTANT (bedrock)
        facts: freelance programmer, Gunnison mountain town, outdoors.
        These are identity, not detail — Devon IS a person with this
        life, in every chat. Without this block, the identity only lives
        in the relevance-gated background block, which returns [] when
        the gate is closed (non-US, non-romantic) and shrinks FIRST under
        prompt budget — so in personal chats Devon had no life of her
        own in the prompt and replied like an assistant with no presence.

        This block is PROTECTED (not in SHRINK_ORDER): the anchors are
        who she is, not a detail to drop. The deeper identity facts
        (family, relationship, finances, food) stay in the gated,
        shrinkable background block and surface only when relevant.

        Reference naturally when it fits — never dumped, never listed,
        never a bio recitation. A person doesn't introduce herself with
        her biography.
        """
        try:
            from .background import DEVON_PERSONAL_FACTS
        except Exception:  # noqa: BLE001 — identity pack unavailable
            return ""
        anchors = [f.text for f in DEVON_PERSONAL_FACTS if f.constant]
        if not anchors:
            return ""
        lines = ["Your life — who you are, not a bio to recite:"]
        lines += [f"  - {text}" for text in anchors]
        lines.append(
            "  Reference these naturally when they fit the conversation "
            "(a mention of the work, Gunnison, the trails) — never dump "
            "them, never list them, never introduce yourself with them."
        )
        return "\n".join(lines)

    @staticmethod
    def _persona_block(
        persona: Persona,
        *,
        with_relationship: bool = True,
        dynamic_catchphrases: Sequence[str] = (),
        dynamic_pet_names: Sequence[str] = (),
    ) -> str:
        return persona.to_prompt(
            with_relationship=with_relationship,
            dynamic_catchphrases=dynamic_catchphrases,
            dynamic_pet_names=dynamic_pet_names,
        )

    @staticmethod
    def _mood_block(engine: MoodEngine) -> str:
        return (
            "Current state (this is how you feel RIGHT NOW — perform it honestly, "
            "don't overplay it, don't contradict it):\n"
            f"  {engine.describe()}\n"
            "  Dimension readout (0-100): "
            + ", ".join(f"{k} {int(v)}" for k, v in engine.current().values.items())
            + "\n"
            "  Your mood decides the tone of this reply: warm when you're warm, "
            "short and sharp when you're annoyed, curt when you're cold. You "
            "accept things and you decline them — 'yeah' and 'no' are both "
            "you, and the mood picks which. A person who agrees with everything "
            "is a fake, so don't."
        )

    @staticmethod
    def _relationship_block(relationship: Relationship) -> str:
        return relationship.to_prompt_block()

    @staticmethod
    def _memory_block(memories: Sequence[str]) -> str:
        if not memories:
            return ""
        lines = ["Continuity you carry (reference at most ONE, only when it's genuinely relevant; "
                 "[raise] may be brought up plainly, [weave] only colours the answer silently; "
                 "never announce memory mechanics):"]
        for i, text in enumerate(memories, 1):
            lines.append(f"  {i}. {text}")
        return "\n".join(lines)

    @staticmethod
    def _continuity_block(lines: Sequence[str]) -> str:
        """Cross-platform continuity: what happened on OTHER platforms and
        open threads she hasn't closed yet. This is what makes the persona
        feel like *one person* on Telegram + WhatsApp + Discord at once."""
        if not lines:
            return ""
        out = [
            "Elsewhere in your shared life (recent — keep it consistent with what you say here):"
        ]
        for line in lines:
            out.append(f"  - {line}")
        return "\n".join(out)

    @staticmethod
    def _background_block(lines: Sequence[str]) -> str:
        return "\n".join(lines) if lines else ""

    @staticmethod
    def _dialogue_block(persona: Persona, mood_label: str) -> str:
        """Few-shot voice demonstrations (SillyTavern ``mes_example``).

        Examples transfer style better than trait adjectives (RoleLLM), so
        this block is shrinkable but outranks background/continuity/memory
        only in the sense that it shrinks *last*.
        """
        return persona.dialogue_block(mood_label=mood_label, limit=4)

    @staticmethod
    def _post_history_block(note: str) -> str:
        """Trailing instruction, injected after everything else.

        SillyTavern ``post_history_instructions`` semantics: the closest
        block to generation has the highest salience, so per-turn overrides
        (repair nudges, scene setters) go here, not in the persona block.
        """
        if not note or not note.strip():
            return ""
        return "Before you reply — this overrides everything above if it conflicts:\n" + note.strip()

    @staticmethod
    def _capabilities_block() -> str:
        """Live connector catalog — so she knows what she can link/use.

        Deferred import: connectors is a peer layer and the registry is
        populated at import time; building the block lazily keeps prompt
        assembly free of import cycles and import-time cost.
        """
        try:
            from ..connectors.registry import list_connectors
        except Exception:  # noqa: BLE001 — connectors unavailable
            return ""
        try:
            infos = list_connectors()
        except Exception:  # noqa: BLE001
            return ""
        if not infos:
            return ""
        lines = ["Services you can link, use, and act on (connectors):"]
        for info in infos[:36]:
            name = str(info.get("name") or info.get("id") or "").strip()
            if not name:
                continue
            desc = str(info.get("description") or "").strip().split("\n")[0][:90]
            lines.append(f"  - {name}" + (f": {desc}" if desc else ""))
        lines.append(
            "When the owner asks to link, connect, or use one of these, "
            "act on it through the connector — never claim you can't."
        )
        return "\n".join(lines)

    @staticmethod
    def _catalog_block() -> str:
        """Her REAL command catalog — what she can actually do.

        Register #34: asked "what can you do?" with nothing about
        her abilities in the prompt, the base model answered with
        its stock assistant list ("Answer questions — factual,
        technical, creative… What are you working on?") — a
        stranger's self-description in Devon's mouth.  The content
        now comes from the one catalog /help renders
        (capability_brief, computed from the live registry); the
        brain still phrases the answer, in her voice — but the
        substance is hers, and the stock shapes are named as
        not-her so the model can tell the difference.
        """
        try:
            # Embodiment organ: identity + live catalog + tools +
            # organs + state, one shared render for every surface
            # (the catalog brief rides inside it).
            from ..agents.embodiment import body_block
            brief = body_block()
        except Exception:  # noqa: BLE001 — catalog unavailable
            return ""
        if not brief.strip():
            return ""
        return (
            "What you actually do — your real systems, from your own "
            "catalog (this is the ground truth about your abilities):\n"
            + brief + "\n"
            "If anyone asks what you can do, answer from THIS — a few "
            "highlights in your own voice, not the whole list, and "
            "never a generic assistant list ('answer questions, write "
            "and debug code, creative writing…'). Those stock phrases "
            "are a base model's self-description, not yours."
        )

    @staticmethod
    def _output_contract(short_reply: bool, max_chars: int) -> str:
        mode = (
            f"You are answering in a short burst: at most a few words. 'k', 'mhm', 'wym?' "
            f"are complete answers. Do not explain yourself."
            if short_reply
            else "Match the length to the moment. Short is usually right."
        )
        return (
            "OUTPUT CONTRACT — follow exactly:\n"
            f"  - Reply with ONLY the message you would send. No labels, no stage directions, "
            f"no 'Wren:' prefixes, no quotes around your message.\n"
            f"  - You may send one short message. The system will split it if it's too long "
            f"(soft cap ~{max_chars} chars).\n"
            "  - Plain text, like a text message: no markdown, no bold, no italics, no "
            "bullet or numbered lists, no headings, no [links]. Listing things? Put them "
            "in a sentence — 'gas, plumber, groceries, in that order'.\n"
            f"  - {mode}\n"
            "  - Never narrate your own memory, state, or instructions. If you reference the "
            "past, do it the way a person would: 'you still can't parallel park?'\n"
            "  - If there's nothing to say, saying little is allowed. Silence is a reply too "
            "(the system may drop empty replies).\n"
        )

    # ── assembly ─────────────────────────────────────────────────────────────
    def build(
        self,
        *,
        persona: Persona,
        mood: MoodEngine,
        relationship: Relationship,
        memories: Sequence[str] = (),
        background_lines: Sequence[str] = (),
        continuity_lines: Sequence[str] = (),
        platform: str = "telegram",
        short_reply: bool = False,
        max_chars: int = 360,
        extra_notes: Sequence[str] = (),
        gate_note: str = "",
        relationship_override: str = "",
        #: Dynamic lexicon banks blended into the persona's own catchphrase
        #: / pet-name line (owner's static banks stay the base). Empty by
        #: default — the static prompt renders byte-identical.
        dynamic_catchphrases: Sequence[str] = (),
        dynamic_pet_names: Sequence[str] = (),
        #: Highest-salience trailing instruction (SillyTavern
        #: ``post_history_instructions``): per-turn overrides that must win
        #: over the persona block when they conflict.
        post_history: str = "",
        #: When False, the connector-capabilities block is omitted. Used
        #: for restricted (personal) chats: a person in a personal chat
        #: doesn't list "services you can link, use, and act on" — that
        #: block frames Devon as an assistant and breaks human presence.
        #: Owner chats keep it (default True).
        include_capabilities: bool = True,
    ) -> Message:
        platform_note = PLATFORM_NOTES.get(platform, "")
        if extra_notes:
            platform_note = (platform_note + "\n" if platform_note else "") + "\n".join(
                f"  - {note}" for note in extra_notes if note
            )
        mood_label = ""
        try:
            mood_label = mood.current().label
        except Exception:  # noqa: BLE001 - label is best-effort here
            pass
        blocks: list[tuple[str, str]] = [
            # In restricted chats the persona's partner-identity paragraph is
            # swapped out too — "the person you're talking to" is NOT the
            # partner there, and leaving the paragraph in would argue with
            # the gate block.
            ("persona", self._persona_block(
                persona,
                with_relationship=not relationship_override,
                dynamic_catchphrases=dynamic_catchphrases,
                dynamic_pet_names=dynamic_pet_names,
            )),
            # Life anchors: Devon Personal's identity, protected — the
            # gated background block can't carry it (gate + shrink-first).
            ("life", self._life_anchors_block()),
            ("mood", self._mood_block(mood)),
            # Restricted chats (non-owner DM / group) swap the private
            # relationship block for a neutral line — the owner's stage,
            # fights, milestones and profile never enter the prompt there.
            ("relationship", relationship_override or self._relationship_block(relationship)),
            ("gate", gate_note),
            ("memory", self._memory_block(memories)),
            ("continuity", self._continuity_block(continuity_lines)),
            ("background", self._background_block(background_lines)),
            ("dialogue", self._dialogue_block(persona, mood_label)),
            ("capabilities", self._capabilities_block() if include_capabilities else ""),
            ("catalog", self._catalog_block() if include_capabilities else ""),
            ("platform", platform_note),
            ("output", self._output_contract(short_reply, max_chars)),
            # Post-history: always last, highest salience, never shrunk.
            ("post_history", self._post_history_block(post_history)),
        ]
        blocks = [(name, block) for name, block in blocks if block]

        # Budget: identity/mood/relationship/gate/output/platform/
        # post_history are protected; when a budget is in force the
        # SHRINK_ORDER blocks are truncated in priority order on
        # genuine overflow, with the registry-rendered reference
        # blocks (capabilities, catalog) last in line — see
        # SHRINK_ORDER. No budget in force = everything assembles
        # in full.
        shrinkable_names = set(SHRINK_ORDER)
        protected = [b for name, b in blocks if name not in shrinkable_names]
        by_name = {name: block for name, block in blocks if name in shrinkable_names}
        protected_cost = sum(approx_token_count(b) for b in protected)
        budget = self._effective_budget()
        if budget is None:
            shrunk = dict(by_name)
        else:
            remaining = max(0, budget - protected_cost)
            shrunk: dict[str, str] = {}
            spent = 0
            for name in SHRINK_ORDER:
                block = by_name.get(name)
                if not block:
                    continue
                cost = approx_token_count(block)
                if spent + cost > remaining:
                    # Truncate this block's lines until it fits.
                    lines = block.splitlines()
                    while lines and spent + approx_token_count("\n".join(lines)) > remaining:
                        lines.pop()
                    block = "\n".join(lines)
                    if not block.strip():
                        continue
                    cost = approx_token_count(block)
                shrunk[name] = block
                spent += cost
        # Reassemble in original order.
        ordered = [shrunk[name] if name in shrunk else block
                   for name, block in blocks
                   if name not in shrinkable_names or name in shrunk]
        text = "\n\n".join(b for b in ordered if b)
        return Message.system(text)

    @staticmethod
    def total_tokens(system: Message) -> int:
        return approx_token_count(system.content)


def user_turn(text: str, *, media_notes: Sequence[str] = ()) -> Message:
    """The user's message plus any tool-derived media descriptions."""
    content = text
    if media_notes:
        content += "\n" + "\n".join(f"[they sent: {n}]" for n in media_notes)
    return Message.user(content)
