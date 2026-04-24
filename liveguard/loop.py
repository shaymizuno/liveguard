import hashlib
from collections import deque
from typing import TypedDict


class LoopResult(TypedDict):
    loop_signal: bool
    growth: float
    similarity: float
    alternating: bool


class LoopDetector:
    _HASH_WINDOW = 20
    _COST_WINDOW = 20

    def __init__(self) -> None:
        self._recent_hashes: deque = deque(maxlen=self._HASH_WINDOW)
        self._cost_history: deque = deque(maxlen=self._COST_WINDOW)

    def record_chunk(self, delta_text: str, current_cost: float) -> None:
        chunk_hash = hashlib.md5(delta_text.encode()).hexdigest()[:8]
        self._recent_hashes.append(chunk_hash)
        self._cost_history.append(current_cost)

    def _similarity(self) -> float:
        hashes = list(self._recent_hashes)
        if len(hashes) < 4:
            return 0.0
        counts: dict = {}
        for h in hashes:
            counts[h] = counts.get(h, 0) + 1
        return max(counts.values()) / len(hashes)

    def _cost_growth(self) -> float:
        costs = list(self._cost_history)
        if len(costs) < 2:
            return 1.0
        first = costs[0]
        last = costs[-1]
        if first <= 0:
            return 1.0
        return last / first

    def _alternating_pattern(self) -> bool:
        hashes = list(self._recent_hashes)
        if len(hashes) < 8:
            return False
        segment = hashes[-8:]
        # Require exactly 2 distinct values forming A-B-A-B…
        if len(set(segment)) != 2:
            return False
        return all(segment[i] == segment[i - 2] for i in range(2, len(segment)))

    def check(self, current_cost: float) -> LoopResult:
        costs = list(self._cost_history)
        previous_cost = costs[0] if costs else 0.0
        growth = current_cost / max(previous_cost, 1e-9)
        similarity = self._similarity()
        alternating = self._alternating_pattern()

        loop_signal = (
            previous_cost > 0.1
            and growth > 1.8
            and similarity > 0.7
        )

        return LoopResult(
            loop_signal=loop_signal or alternating,
            growth=growth,
            similarity=similarity,
            alternating=alternating,
        )
