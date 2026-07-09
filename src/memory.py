"""
Agent memory.

Every time the agent decides an action (including "do nothing"), a
`MemoryEntry` is created with:
    - the perceived state at that moment (EEG + home)
    - the chosen action and its parameters
    - the reason given by the model

That entry stays "pending evaluation". After some time (EVAL_DELAY_SECONDS),
the state perceived THEN is compared with the CURRENT state, and the result
is filled in: whether stress went down, whether the temperature moved toward
a comfort range, etc. That evaluation is what gets shown to the model on the
next call, so it can say "I already tried this and it did not work, try
something else" instead of blindly repeating itself.
"""

import time
import json
from dataclasses import dataclass, asdict
from typing import Optional

EVAL_DELAY_SECONDS = 25  # how long to wait before judging whether an action worked


@dataclass
class MemoryEntry:
    timestamp: float
    perception_before: dict
    action: str
    params: dict
    reason: str
    perception_after: Optional[dict] = None
    evaluation: Optional[str] = None  # "worked" | "did not work" | "neutral"
    evaluated: bool = False

    def to_prompt_line(self) -> str:
        ago = int(time.time() - self.timestamp)
        base = f"- {ago}s ago: action='{self.action}' params={self.params} reason=\"{self.reason}\""
        if self.evaluated:
            base += f" -> result: {self.evaluation}"
        else:
            base += " -> result: not evaluated yet"
        return base


class AgentMemory:
    def __init__(self, max_entries: int = 20, persist_path: str | None = None):
        self.entries: list[MemoryEntry] = []
        self.max_entries = max_entries
        self.persist_path = persist_path
        if persist_path:
            self._load()

    def record(self, perception: dict, action: str, params: dict, reason: str) -> MemoryEntry:
        entry = MemoryEntry(
            timestamp=time.time(),
            perception_before=perception,
            action=action,
            params=params,
            reason=reason,
        )
        self.entries.append(entry)
        self.entries = self.entries[-self.max_entries:]
        self._save()
        return entry

    def evaluate_pending(self, current_perception: dict):
        """Walks over unevaluated entries and, if enough time has passed, evaluates them."""
        now = time.time()
        changed = False
        for entry in self.entries:
            if entry.evaluated:
                continue
            if now - entry.timestamp < EVAL_DELAY_SECONDS:
                continue

            entry.perception_after = current_perception
            entry.evaluation = self._evaluate(entry.action, entry.perception_before, current_perception)
            entry.evaluated = True
            changed = True

        if changed:
            self._save()

    COMFORT_TEMP_C = 22.0  # midpoint of the comfort band used to judge climate actions

    def _evaluate(self, action: str, before: dict, after: dict) -> str:
        """
        Evaluation heuristic. The stress delta is the primary verdict for
        every intervention: stress down = worked, stress up = did not work.
        When stress is inconclusive (neutral), an action-specific secondary
        signal breaks the tie:
        - adjust_climate: did the temperature move toward the comfort midpoint?
        - adjust_light / adjust_cover: did focus improve?
        - adjust_music: no secondary signal.

        The lux/noise sensors are deliberately NOT used as success signals:
        in the demo setup they are `random` platform entities, so their
        changes carry no information about the intervention.

        For 'do_nothing', not intervening while the person calmed down (or
        stayed stable) is fine; it only "did not work" if stress spiked
        while the agent stood by.
        """
        delta_stress = after["stress"] - before["stress"]

        if action == "do_nothing":
            if delta_stress > 0.1:
                return "did not work"
            elif delta_stress < -0.1:
                return "worked"
            else:
                return "neutral"

        if delta_stress < -0.08:
            return "worked"
        elif delta_stress > 0.08:
            return "did not work"

        # Stress inconclusive: fall back to the action-specific signal
        if action == "adjust_climate":
            dist_before = abs(before["temperature_c"] - self.COMFORT_TEMP_C)
            dist_after = abs(after["temperature_c"] - self.COMFORT_TEMP_C)
            if dist_after < dist_before - 0.3:
                return "worked"
            elif dist_after > dist_before + 0.3:
                return "did not work"

        elif action in ("adjust_light", "adjust_cover"):
            delta_focus = after["focus"] - before["focus"]
            if delta_focus > 0.08:
                return "worked"
            elif delta_focus < -0.08:
                return "did not work"

        return "neutral"

    def summary_for_prompt(self, n: int = 5) -> str:
        recent = self.entries[-n:]
        if not recent:
            return "No previous actions recorded yet."
        return "\n".join(e.to_prompt_line() for e in recent)

    # --- Simple on-disk persistence (optional, useful between runs) ---

    def _save(self):
        if not self.persist_path:
            return
        with open(self.persist_path, "w") as f:
            json.dump([asdict(e) for e in self.entries], f, indent=2)

    def _load(self):
        try:
            with open(self.persist_path) as f:
                raw = json.load(f)
            self.entries = [MemoryEntry(**e) for e in raw]
        except FileNotFoundError:
            self.entries = []
        except (json.JSONDecodeError, TypeError, KeyError) as e:
            # Corrupt or incompatible (old-format) log: start fresh instead of crashing
            print(f"[Memory] Could not load {self.persist_path} ({type(e).__name__}); starting with empty memory.")
            self.entries = []
