import sys
import time
from typing import IO, Optional


class LiveTicker:
    ALPHA = 0.3
    THROTTLE_SECS = 0.5

    def __init__(
        self,
        budget: float,
        kill_fraction: float = 0.98,
        output: Optional[IO] = None,
    ) -> None:
        self.budget = budget
        self.kill_fraction = kill_fraction
        self._out = output if output is not None else sys.stderr

        self._cost: float = 0.0
        self._rate_ema: Optional[float] = None
        self._last_update: float = 0.0
        self._start_time: float = time.time()
        self._last_chunk_time: float = time.time()
        self._prev_lines: int = 0

    @property
    def cost(self) -> float:
        return self._cost

    def update(self, cost: float) -> None:
        now = time.time()
        # Cost never decreases
        cost = max(cost, self._cost)
        self._last_chunk_time = now
        self._cost = cost

        if now - self._last_update < self.THROTTLE_SECS:
            return

        self._update_rate(cost, now)
        self._last_update = now
        self._render(now)

    def refresh(self, now: Optional[float] = None) -> None:
        """Call periodically for idle detection without a new chunk."""
        if now is None:
            now = time.time()
        if now - self._last_update < self.THROTTLE_SECS:
            return
        self._last_update = now
        self._render(now)

    def _update_rate(self, cost: float, now: float) -> None:
        elapsed = now - self._start_time
        if elapsed <= 0 or cost <= 0:
            return
        instant_rate = cost / elapsed * 60.0
        if self._rate_ema is None:
            self._rate_ema = instant_rate
        else:
            self._rate_ema = (
                self.ALPHA * instant_rate + (1 - self.ALPHA) * self._rate_ema
            )

    def _render(self, now: float) -> None:
        kill_at = self.budget * self.kill_fraction
        idle_secs = now - self._last_chunk_time

        lines: list = []

        if self._rate_ema is None:
            lines.append(
                f"[LiveGuard] Cost: ${self._cost:.4f} (live estimate • adjusting)"
            )
            lines.append("            Rate: calibrating…")
        else:
            lines.append(
                f"[LiveGuard] Cost: ${self._cost:.4f} (live estimate • adjusting)"
            )
            lines.append(f"            Rate: ${self._rate_ema:.2f}/min (stable)")

        lines.append(
            f"            Budget: ${self.budget:.2f} (kill ~ ${kill_at:.2f} for safety)"
        )

        if idle_secs >= 15:
            lines.append(
                "            ⚠ Response delay unusually long — possible stall"
            )
        elif idle_secs >= 5:
            lines.append("            Waiting for model response…")

        self._write(lines)

    def _write(self, lines: list) -> None:
        out = self._out
        if self._prev_lines:
            # Move up and clear to end-of-screen
            out.write(f"\033[{self._prev_lines}A\033[J")
        for line in lines:
            out.write(line + "\n")
        out.flush()
        self._prev_lines = len(lines)

    def clear(self) -> None:
        if self._prev_lines:
            self._out.write(f"\033[{self._prev_lines}A\033[J")
            self._out.flush()
            self._prev_lines = 0
