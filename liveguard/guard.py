import asyncio
import sys
import time
from typing import IO, Dict, List, Optional

from .loop import LoopDetector
from .session import save_partial
from .ticker import LiveTicker

PRICING: Dict[str, Dict[str, float]] = {
    "claude-opus-4-7":   {"input": 15.0,  "output": 75.0},
    "claude-sonnet-4-6": {"input": 3.0,   "output": 15.0},
    "claude-haiku-4-5":  {"input": 0.8,   "output": 4.0},
}
_DEFAULT_PRICING: Dict[str, float] = {"input": 3.0, "output": 15.0}


class Guard:
    """
    Runtime cost governor.  Wires together LiveTicker, LoopDetector, and the
    kill/save machinery.  Meant to be used as an async context manager so the
    idle-monitor task is properly cleaned up.

        async with Guard(budget=5.0) as guard:
            async for chunk in GuardedStream(stream, guard):
                process(chunk)
    """

    def __init__(
        self,
        budget: float,
        input_tokens: int = 0,
        model: str = "claude-sonnet-4-6",
        pricing: Optional[Dict[str, float]] = None,
        output: Optional[IO] = None,
    ) -> None:
        self.budget = budget
        self.input_tokens = input_tokens
        self._pricing = pricing if pricing is not None else PRICING.get(model, _DEFAULT_PRICING)
        self._out = output if output is not None else sys.stderr

        # Set by GuardedStream on construction
        self._stream = None

        self._budget_locked: bool = False
        self._killed: bool = False
        self._buffer_lock = asyncio.Lock()

        self._loop_alerts: int = 0

        self.ticker = LiveTicker(budget, output=self._out)
        self.loop_detector = LoopDetector()

        self._idle_task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------------
    # Context manager — manages idle-monitor lifecycle
    # ------------------------------------------------------------------

    async def __aenter__(self) -> "Guard":
        self._idle_task = asyncio.create_task(self._run_idle_monitor())
        return self

    async def __aexit__(self, *_) -> None:
        if self._idle_task:
            self._idle_task.cancel()
            try:
                await self._idle_task
            except asyncio.CancelledError:
                pass

    async def _run_idle_monitor(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            self.ticker.refresh()

    # ------------------------------------------------------------------
    # Cost computation
    # ------------------------------------------------------------------

    def compute_cost(self, output_tokens: Optional[int] = None) -> float:
        if output_tokens is None:
            output_tokens = self._stream.output_tokens if self._stream is not None else 0
        input_cost  = self.input_tokens  * self._pricing["input"]  / 1_000_000
        output_cost = output_tokens      * self._pricing["output"] / 1_000_000
        return input_cost + output_cost

    # ------------------------------------------------------------------
    # Called by GuardedStream per chunk
    # ------------------------------------------------------------------

    def update_ticker(self) -> None:
        if self._stream is None:
            return
        cost = self.compute_cost()
        delta = self._stream.text_buffer[-1] if self._stream.text_buffer else ""
        self.loop_detector.record_chunk(delta, cost)
        self.ticker.update(cost)

    def should_kill(self) -> bool:
        if self._budget_locked or self._killed:
            return True

        cost = self.compute_cost()

        # Hard budget cap
        if cost >= self.budget * 0.98:
            self._budget_locked = True
            return True

        # Loop detection with non-blocking first alert
        result = self.loop_detector.check(cost)
        if result["loop_signal"]:
            self._loop_alerts += 1
            if self._loop_alerts == 1:
                growth = result["growth"]
                self._out.write(
                    f"\r\033[K⚠ Loop signal detected ({growth:.1f}x growth)\n"
                    "Press K to kill\n"
                )
                self._out.flush()
            elif self._loop_alerts >= 2:
                return True

        return False

    # ------------------------------------------------------------------
    # Called by GuardedStream on kill or exception
    # ------------------------------------------------------------------

    async def handle_kill(self, text_buffer: List[str]) -> None:
        async with self._buffer_lock:
            final_text = "".join(text_buffer)

        if self._killed:
            return
        self._killed = True

        cost = self.compute_cost()
        output_tokens = self._stream.output_tokens if self._stream is not None else 0

        save_partial(final_text, cost, output_tokens)

        self.ticker.clear()
        self._out.write("\n[LiveGuard] Session safely terminated.\n")
        self._out.write(f"Final cost (reconciled): ${cost:.4f}\n")
        self._out.write("-" * 40 + "\n")
        self._out.flush()
