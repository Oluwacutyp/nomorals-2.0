"""Game playing: Devon plays games *on the system* — phone,
console, workstation, server-streamed, anything — as a player,
not a spectator.

Perception-action loop with a frame deadline: capture → extract
game state (HUD/entities/score via semantic tree, OCR or injected
vision leg) → policy decides an abstract intent → intent maps to
host-native input (keyboard/mouse, touch zones, gamepad) →
latency accounted against the frame budget, frames skipped
honestly when over budget. Owner stop and owner take-back pause
play instantly; episodes are recorded; per-game skill memory
learns which intents pay off in which states, so she gets better
at *this* game on *this* device over time.

Ships a deterministic fake game world (collector) so the whole
loop is proven end-to-end over fake drivers. Real games bind the
same capture/perform legs; no real game is touched here.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .devices import Device, DeviceKind
from .drivers import FakeDeviceDriver, VirtualApp
from .errors import OwnerActiveError, StoppedError
from .inputs import (Action, GamepadInput, InputExecutor, KeyPress,
                     TouchTap)
from .sovereignty import OwnerGate, Scope
from .vision import Element, Rect

__all__ = [
    "GameProfile", "GameState", "FakeGameWorld", "install_fake_game",
    "intent_to_action", "collector_policy", "SkillMemory",
    "GameLoop", "EpisodeResult", "GENRE_ACTION_SPACES",
]

#: abstract intents per genre — the policy thinks in intents,
#: the mapper speaks host.
GENRE_ACTION_SPACES: dict[str, tuple[str, ...]] = {
    "collector": ("move_left", "move_right", "stay"),
    "platformer": ("move_left", "move_right", "jump", "fire", "stay"),
    "racer": ("steer_left", "steer_right", "accelerate", "brake"),
    "shooter": ("move_left", "move_right", "aim", "fire", "reload"),
    "puzzle": ("tap", "swipe_left", "swipe_right", "swipe_up",
               "swipe_down"),
    "strategy": ("select", "move", "build", "attack", "end_turn"),
    "sports": ("move_left", "move_right", "pass", "shoot", "sprint"),
    "generic": ("move_left", "move_right", "jump", "fire", "stay",
                "confirm", "cancel"),
}


@dataclass
class GameProfile:
    title: str
    genre: str = "generic"
    app: str = "game"
    fps_target: int = 30
    latency_budget_ms: int = 33
    hud_fields: tuple[str, ...] = ("score", "health", "level")

    @property
    def action_space(self) -> tuple[str, ...]:
        return GENRE_ACTION_SPACES.get(self.genre,
                                       GENRE_ACTION_SPACES["generic"])


@dataclass
class GameState:
    score: float = 0
    health: float = 100
    level: int = 1
    entities: list[dict[str, Any]] = field(default_factory=list)
    player: dict[str, Any] = field(default_factory=dict)
    terminal: bool = False
    reward: float = 0
    frame_seq: int = 0
    hud: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"score": self.score, "health": self.health,
                "level": self.level, "entities": self.entities,
                "player": self.player, "terminal": self.terminal,
                "reward": self.reward, "frame_seq": self.frame_seq,
                "hud": self.hud}

    def state_key(self) -> str:
        """Coarse key for skill memory."""
        px = int(self.player.get("x", 0)) // 100
        nearest = ""
        if self.entities:
            e = min(self.entities,
                    key=lambda e: abs(e.get("x", 0)
                                      - self.player.get("x", 0)))
            nearest = ("L" if e.get("x", 0) < self.player.get("x", 0)
                       else "R")
        return f"px{px}:{nearest}:hp{int(self.health)//25}"


class FakeGameWorld:
    """Deterministic collector: targets fall in lanes; move the
    catcher under them. Score +10 per catch, miss costs health.
    Rendered as semantic elements so vision sees what a real
    semantic/vision leg would report."""

    def __init__(self, *, seed: int = 7, width: int = 1000,
                 height: int = 1000, max_ticks: int = 200) -> None:
        self.rng = random.Random(seed)
        self.width, self.height = width, height
        self.max_ticks = max_ticks
        self.tick = 0
        self.player_x = width // 2
        self.score = 0
        self.health = 100
        self.targets: list[dict[str, Any]] = []
        self._spawn()

    def _spawn(self) -> None:
        self.targets.append({
            "id": f"t{self.tick}-{len(self.targets)}",
            "x": self.rng.randrange(60, self.width - 60),
            "y": 0, "vy": self.rng.choice([90, 120, 150]),
            "kind": "target"})

    def step(self, intent: str) -> GameState:
        self.tick += 1
        reward = 0.0
        if intent == "move_left":
            self.player_x = max(40, self.player_x - 90)
        elif intent == "move_right":
            self.player_x = min(self.width - 40, self.player_x + 90)
        survivors = []
        for t in self.targets:
            t = dict(t)
            t["y"] += t["vy"]
            if t["y"] >= self.height - 80:
                if abs(t["x"] - self.player_x) <= 90:
                    self.score += 10
                    reward += 10
                else:
                    self.health -= 10
                    reward -= 5
            else:
                survivors.append(t)
        self.targets = survivors
        if self.tick % 3 == 0:
            self._spawn()
        terminal = self.health <= 0 or self.tick >= self.max_ticks
        return GameState(
            score=self.score, health=max(0, self.health),
            entities=[dict(t) for t in self.targets],
            player={"x": self.player_x, "y": self.height - 60},
            terminal=terminal, reward=reward, frame_seq=self.tick,
            hud={"score": self.score, "health": self.health})

    def elements(self) -> list[Element]:
        els = [Element(id="hud-score", role="label",
                       name=f"Score {self.score}",
                       bounds=Rect(20, 20, 240, 40), app="game",
                       source="game"),
               Element(id="hud-health", role="label",
                       name=f"Health {self.health}",
                       bounds=Rect(280, 20, 240, 40), app="game",
                       source="game"),
               Element(id="player", role="sprite", name="catcher",
                       bounds=Rect(self.player_x - 45,
                                   self.height - 90, 90, 40),
                       app="game", source="game")]
        for t in self.targets:
            els.append(Element(id=t["id"], role="sprite",
                               name="target",
                               bounds=Rect(t["x"] - 25, t["y"], 50, 50),
                               app="game", source="game"))
        return els


def install_fake_game(driver: FakeDeviceDriver, *,
                      seed: int = 7,
                      max_ticks: int = 200) -> FakeGameWorld:
    world = FakeGameWorld(seed=seed, max_ticks=max_ticks)
    app = VirtualApp("game", "Collector")
    app.elements = world.elements()
    driver.install_app(app)
    driver.game_state["world"] = world
    return world


def intent_to_action(intent: str, device: Device) -> Action:
    """Abstract intent → host-native input, any device kind."""
    w = device.primary_display.width
    h = device.primary_display.height
    touch = device.kind in (DeviceKind.PHONE, DeviceKind.TABLET,
                            DeviceKind.WATCH)
    console = device.kind in (DeviceKind.CONSOLE, DeviceKind.TV)
    if console:
        mapping = {"move_left": GamepadInput(stick="left",
                                             stick_x=-1),
                   "move_right": GamepadInput(stick="left",
                                              stick_x=1),
                   "jump": GamepadInput(button="a"),
                   "fire": GamepadInput(trigger="rt",
                                        trigger_value=1),
                   "confirm": GamepadInput(button="a"),
                   "cancel": GamepadInput(button="b"),
                   "stay": GamepadInput(button="")}
        action = mapping.get(intent, GamepadInput(button="a"))
        if intent == "stay":
            from .inputs import Wait
            return Wait(16)
        return action
    if touch:
        zones = {"move_left": (0.15, 0.85), "move_right": (0.35, 0.85),
                 "jump": (0.85, 0.8), "fire": (0.9, 0.65),
                 "confirm": (0.85, 0.8), "cancel": (0.7, 0.8),
                 "stay": (0.5, 0.85), "tap": (0.5, 0.5)}
        fx, fy = zones.get(intent, (0.5, 0.5))
        return TouchTap(int(w * fx), int(h * fy))
    keys = {"move_left": "a", "move_right": "d", "jump": "space",
            "fire": "f", "confirm": "enter", "cancel": "escape",
            "stay": "s", "steer_left": "a", "steer_right": "d",
            "accelerate": "w", "brake": "s", "reload": "r",
            "pass": "e", "shoot": "f", "sprint": "shift+w"}
    if intent == "sprint":
        return KeyPress("shift+w")
    return KeyPress(keys.get(intent, "space"))


def collector_policy(state: GameState) -> str:
    """Built-in heuristic player for the fake world — proves the
    loop; real policies are injected brains / learned skills."""
    if not state.entities:
        return "stay"
    target = max(state.entities, key=lambda e: e.get("y", 0))
    dx = target.get("x", 0) - state.player.get("x", 0)
    if dx < -40:
        return "move_left"
    if dx > 40:
        return "move_right"
    return "stay"


class SkillMemory:
    """Per-game learned intent values: (state_key, intent) →
    running mean reward. Devon improves at the game she plays."""

    def __init__(self) -> None:
        self.values: dict[tuple[str, str], dict[str, float]] = {}
        self.episodes = 0
        self.best_score = 0.0

    def observe(self, state_key: str, intent: str,
                reward: float) -> None:
        cell = self.values.setdefault((state_key, intent),
                                      {"n": 0, "mean": 0.0})
        cell["n"] += 1
        cell["mean"] += (reward - cell["mean"]) / cell["n"]

    def best_intent(self, state_key: str,
                    action_space: tuple[str, ...]) -> Optional[str]:
        scored = [(self.values[(state_key, i)]["mean"], i)
                  for i in action_space
                  if (state_key, i) in self.values
                  and self.values[(state_key, i)]["n"] >= 2]
        if not scored:
            return None
        return max(scored)[1]

    def to_dict(self) -> dict[str, Any]:
        return {"episodes": self.episodes,
                "best_score": self.best_score,
                "cells": {f"{k[0]}|{k[1]}": v
                          for k, v in sorted(self.values.items())}}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SkillMemory":
        mem = cls()
        mem.episodes = int(data.get("episodes", 0))
        mem.best_score = float(data.get("best_score", 0))
        for key, v in (data.get("cells") or {}).items():
            state_key, _, intent = key.partition("|")
            mem.values[(state_key, intent)] = {
                "n": float(v["n"]), "mean": float(v["mean"])}
        return mem


@dataclass
class EpisodeResult:
    title: str
    device_id: str
    score: float
    steps: int
    reason: str
    avg_latency_ms: float
    frames_skipped: int
    actions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return dict(vars(self))


Policy = Callable[[GameState], str]
Perception = Callable[[Any], GameState]


class GameLoop:
    """Real-time-ish play loop over a bound driver.

    ``perceive`` extracts GameState from the driver/frame (fake
    world by default; injected vision leg for real games).
    ``apply_intent`` advances the world in fake mode; with a real
    leg the intent action itself is the advance and perception
    reads the next frame.
    """

    def __init__(self, device: Device, driver: Any, gate: OwnerGate,
                 profile: GameProfile, *,
                 policy: Optional[Policy] = None,
                 memory: Optional[SkillMemory] = None) -> None:
        self.device = device
        self.driver = driver
        self.gate = gate
        self.profile = profile
        self.policy = policy or collector_policy
        self.memory = memory or SkillMemory()
        self.executor = InputExecutor(gate)

    def _perceive_fake(self) -> GameState:
        world: FakeGameWorld = self.driver.game_state["world"]
        return GameState(
            score=world.score, health=world.health,
            entities=[dict(t) for t in world.targets],
            player={"x": world.player_x, "y": world.height - 60},
            terminal=world.health <= 0
            or world.tick >= world.max_ticks,
            frame_seq=world.tick,
            hud={"score": world.score, "health": world.health})

    def play(self, *, max_steps: int = 500,
             use_memory: bool = True) -> EpisodeResult:
        self.gate.check(self.device.id, Scope.GAMES)
        if self.profile.app in getattr(self.driver, "apps", {}):
            self.driver.launch_app(self.profile.app)
        generation = self.gate.generation
        world: Optional[FakeGameWorld] = getattr(
            self.driver, "game_state", {}).get("world")
        state = self._perceive_fake() if world else GameState()
        actions: list[str] = []
        latencies: list[float] = []
        skipped = 0
        unchanged = 0
        last_score = state.score
        reason = "max_steps"
        for step in range(max_steps):
            try:
                self.gate.assert_live(generation)
                self.gate.check(self.device.id, Scope.GAMES)
            except StoppedError:
                reason = "owner stop / take-back — play paused"
                break
            if state.terminal:
                reason = "terminal"
                break
            t0 = time.perf_counter()
            intent = None
            if use_memory:
                intent = self.memory.best_intent(
                    state.state_key(), self.profile.action_space)
            if intent is None:
                intent = self.policy(state)
            if intent not in self.profile.action_space:
                intent = "stay" if "stay" in \
                    self.profile.action_space else \
                    self.profile.action_space[0]
            action = intent_to_action(intent, self.device)
            try:
                self.executor.execute(self.device, self.driver,
                                      action, scope=Scope.GAMES)
            except (StoppedError, OwnerActiveError):
                reason = "owner stop / take-back — play paused"
                break
            prev_key = state.state_key()
            if world is not None:
                state = world.step(intent)
                # keep the semantic screen in sync for vision
                app = self.driver.apps.get(self.profile.app)
                if app is not None:
                    app.elements = world.elements()
            latency = (time.perf_counter() - t0) * 1000
            latencies.append(latency)
            if latency > self.profile.latency_budget_ms:
                skipped += 1
            self.memory.observe(prev_key, intent, state.reward)
            actions.append(intent)
            if state.score == last_score and state.reward == 0:
                unchanged += 1
            else:
                unchanged = 0
            last_score = state.score
            if unchanged >= 60:
                reason = "stuck — exploration/escalation point"
                break
        else:
            reason = "max_steps"
        self.memory.episodes += 1
        self.memory.best_score = max(self.memory.best_score,
                                     state.score)
        return EpisodeResult(
            title=self.profile.title, device_id=self.device.id,
            score=state.score, steps=len(actions), reason=reason,
            avg_latency_ms=round(sum(latencies) / len(latencies), 3)
            if latencies else 0.0,
            frames_skipped=skipped, actions=actions)
