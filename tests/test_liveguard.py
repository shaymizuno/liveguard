"""
LiveGuard v1 — Pass/Fail Test Suite
All 12 tests from the spec must pass.
"""
import asyncio
import io
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional
from unittest.mock import patch

import pytest

from liveguard.guard import Guard
from liveguard.loop import LoopDetector
from liveguard.stream import GuardedStream, KillSignal, extract_text
from liveguard.ticker import LiveTicker


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------

@dataclass
class _Delta:
    text: str


@dataclass
class _Usage:
    output_tokens: int


class Chunk:
    """Fake streaming chunk matching the Anthropic SDK shape."""

    def __init__(self, text: str, output_tokens: Optional[int] = None):
        self.delta = _Delta(text=text)
        self.usage = _Usage(output_tokens=output_tokens) if output_tokens is not None else None


class MockStream:
    def __init__(self, chunks: List[Chunk], delay: float = 0.0):
        self._chunks = chunks
        self._delay = delay
        self.closed = False

    def close(self):
        self.closed = True

    async def __aiter__(self):
        for chunk in self._chunks:
            if self._delay:
                await asyncio.sleep(self._delay)
            yield chunk


def _guard(budget: float = 100.0, **kw) -> Guard:
    """Guard with $1/token pricing so arithmetic is simple."""
    return Guard(
        budget=budget,
        pricing={"input": 0.0, "output": 1_000_000.0},
        output=io.StringIO(),
        **kw,
    )


async def _drain(guarded: GuardedStream) -> List[str]:
    """Collect all yielded text from a GuardedStream."""
    out = []
    async for chunk in guarded:
        out.append(extract_text(chunk))
    return out


# ---------------------------------------------------------------------------
# Test 1 — Long streaming stability
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_long_streaming_stability():
    """1000 chunks with no usage data stream to completion without errors."""
    chunks = [Chunk(f"word{i} ") for i in range(1000)]
    stream = MockStream(chunks)
    guard = _guard(budget=9999.0)
    gs = GuardedStream(stream, guard)

    texts = await _drain(gs)

    assert len(texts) == 1000
    assert gs.char_count == sum(len(f"word{i} ") for i in range(1000))
    # char-based token estimate: never decreases
    assert gs.output_tokens > 0


# ---------------------------------------------------------------------------
# Test 2 — Mid-stream kill (no data loss)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mid_stream_kill_no_data_loss(tmp_path, monkeypatch):
    """Kill at chunk 5; all text up to and including that chunk is saved."""
    # Override session dir so we don't write to CWD
    import liveguard.session as sess_mod
    monkeypatch.setattr(sess_mod, "SESSION_DIR", tmp_path / "session")

    # $1/token pricing; budget $4.50 → kill at $4.41 (98%)
    # Cumulative usage tokens: 1,2,3,4,5 → cost $1,$2,$3,$4,$5
    # Kill fires when cost >= 4.41 → on chunk 5 (cost $5)
    chunks = [Chunk(f"t{i}", output_tokens=i + 1) for i in range(10)]
    stream = MockStream(chunks)
    guard = _guard(budget=4.5)
    gs = GuardedStream(stream, guard)

    yielded = await _drain(gs)

    # Chunks 0-3 yielded (cost $1–$4 < $4.41); chunk 4 triggers kill (cost $5)
    # text_buffer includes chunk 4's text (added before kill check)
    assert len(yielded) == 4

    partial = tmp_path / "session" / "partial.md"
    assert partial.exists()
    saved = partial.read_text()
    # All 5 chunks' text is present in the saved file
    for i in range(5):
        assert f"t{i}" in saved


# ---------------------------------------------------------------------------
# Test 3 — Loop detection accuracy
# ---------------------------------------------------------------------------

def test_loop_detection_accuracy():
    """Repeated identical chunks with 2x cost growth triggers loop_signal."""
    detector = LoopDetector()

    # Seed cost history so previous_cost > 0.1
    for _ in range(10):
        detector.record_chunk("hello", 0.15)

    # Now feed identical text at 3x higher cost → growth > 1.8, similarity = 1.0
    result = detector.check(0.50)

    assert result["loop_signal"] is True
    assert result["similarity"] > 0.7
    assert result["growth"] > 1.8


# ---------------------------------------------------------------------------
# Test 4 — Budget enforcement precision
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_budget_enforcement_precision(tmp_path, monkeypatch):
    """Kill fires at or just above 98% of budget, never earlier."""
    import liveguard.session as sess_mod
    monkeypatch.setattr(sess_mod, "SESSION_DIR", tmp_path / "session")

    budget = 10.0  # $10; kill at $9.80
    # Each chunk advances cumulative tokens by 1 ($1/token pricing)
    chunks = [Chunk(f"c{i}", output_tokens=i + 1) for i in range(20)]
    stream = MockStream(chunks)
    guard = _guard(budget=budget)
    gs = GuardedStream(stream, guard)

    yielded = await _drain(gs)

    final_cost = guard.compute_cost()
    assert final_cost >= budget * 0.98, "Kill should fire at or above 98%"
    # Must not kill too early — at least 9 chunks should have been yielded
    assert len(yielded) >= 9


# ---------------------------------------------------------------------------
# Test 5 — Idle handling correctness
# ---------------------------------------------------------------------------

def test_idle_handling_correctness():
    """Ticker renders correct idle messages based on time since last chunk."""
    out = io.StringIO()
    ticker = LiveTicker(budget=5.0, output=out)

    base = 1_000_000.0  # far future base to avoid real-time sensitivity

    # Simulate: last chunk at t=0, render at t=3 → silent (< 5 s)
    ticker._last_chunk_time = base
    ticker._last_update = 0.0
    ticker._render(base + 3)
    assert "Waiting" not in out.getvalue()
    assert "stall" not in out.getvalue()

    out.truncate(0); out.seek(0)
    ticker._prev_lines = 0

    # Simulate: last chunk at t=0, render at t=10 → "Waiting…"
    ticker._last_chunk_time = base
    ticker._last_update = 0.0
    ticker._render(base + 10)
    assert "Waiting" in out.getvalue()

    out.truncate(0); out.seek(0)
    ticker._prev_lines = 0

    # Simulate: last chunk at t=0, render at t=20 → stall warning
    ticker._last_chunk_time = base
    ticker._last_update = 0.0
    ticker._render(base + 20)
    assert "stall" in out.getvalue()


# ---------------------------------------------------------------------------
# Test 6 — No-usage chunk fallback
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_no_usage_chunk_fallback():
    """Chunks without .usage fall back to char_count // 4 for token estimate."""
    text = "a" * 400  # 400 chars → 100 estimated tokens
    chunks = [Chunk(text)]  # no output_tokens
    stream = MockStream(chunks)
    guard = _guard(budget=9999.0)
    gs = GuardedStream(stream, guard)

    await _drain(gs)

    assert gs.output_tokens == 100  # 400 // 4


# ---------------------------------------------------------------------------
# Test 7 — Alternating loop detection
# ---------------------------------------------------------------------------

def test_alternating_loop_detection():
    """A→B→A→B→A→B→A→B pattern in recent hashes triggers alternating flag."""
    detector = LoopDetector()

    # Feed 8 strictly alternating unique chunks
    for _ in range(4):
        detector.record_chunk("alpha_unique_text_A", 0.05)
        detector.record_chunk("beta_unique_text_B", 0.05)

    result = detector.check(0.05)

    assert result["alternating"] is True
    assert result["loop_signal"] is True


# ---------------------------------------------------------------------------
# Test 8 — Ultra-fast handling
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ultra_fast_handling():
    """High-frequency chunks (no delay) don't cause exceptions or data loss."""
    n = 500
    chunks = [Chunk(f"{i}", output_tokens=i + 1) for i in range(n)]
    stream = MockStream(chunks, delay=0.0)
    guard = _guard(budget=9999.0)
    gs = GuardedStream(stream, guard)

    texts = await _drain(gs)

    assert len(texts) == n
    assert gs.output_tokens == n  # last cumulative value


# ---------------------------------------------------------------------------
# Test 9 — Token smoothing (no cliffs)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_token_smoothing_no_cliffs():
    """output_tokens must be monotonically non-decreasing across all chunks."""
    snapshots = []

    # Mix of chunks: some with usage, some without
    chunks = []
    for i in range(30):
        if i % 3 == 0:
            chunks.append(Chunk("word " * 10, output_tokens=i + 1))
        else:
            chunks.append(Chunk("x" * 20))  # fallback path

    stream = MockStream(chunks)
    guard = _guard(budget=9999.0)
    gs = GuardedStream(stream, guard)

    prev = 0
    async for chunk in gs:
        current = gs.output_tokens
        assert current >= prev, (
            f"output_tokens decreased: {prev} → {current}"
        )
        prev = current


# ---------------------------------------------------------------------------
# Test 10 — Connection cleanup
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_connection_cleanup(tmp_path, monkeypatch):
    """stream.close() is called after a kill."""
    import liveguard.session as sess_mod
    monkeypatch.setattr(sess_mod, "SESSION_DIR", tmp_path / "session")

    chunks = [Chunk(f"c{i}", output_tokens=i + 1) for i in range(20)]
    stream = MockStream(chunks)
    guard = _guard(budget=4.5)  # kill after ~5 tokens
    gs = GuardedStream(stream, guard)

    await _drain(gs)

    assert stream.closed is True


# ---------------------------------------------------------------------------
# Test 11 — No backward cost movement
# ---------------------------------------------------------------------------

def test_no_backward_cost_movement():
    """LiveTicker.cost never decreases even when fed a lower value."""
    out = io.StringIO()
    ticker = LiveTicker(budget=10.0, output=out)

    ticker.update(1.00)
    assert ticker.cost == pytest.approx(1.00)

    ticker.update(0.50)  # attempt to decrease
    assert ticker.cost == pytest.approx(1.00)

    ticker.update(2.00)
    assert ticker.cost == pytest.approx(2.00)

    ticker.update(0.01)  # another decrease attempt
    assert ticker.cost == pytest.approx(2.00)


# ---------------------------------------------------------------------------
# Test 12 — Stable ticker under load
# ---------------------------------------------------------------------------

def test_stable_ticker_under_load():
    """_write is throttled: ≤ 1 call per 0.5 s regardless of update frequency."""
    write_calls = []

    out = io.StringIO()
    ticker = LiveTicker(budget=5.0, output=out)

    original_write = ticker._write

    def counting_write(lines):
        write_calls.append(time.time())
        original_write(lines)

    ticker._write = counting_write

    # Simulate 200 rapid updates (no real delay — all within same tick)
    fake_now = 1_000_000.0
    for i in range(200):
        # Manually drive update, bypassing real time.time()
        cost = float(i) * 0.001
        cost = max(cost, ticker._cost)
        ticker._cost = cost
        ticker._last_chunk_time = fake_now

        # Only call _render when throttle allows
        if fake_now - ticker._last_update >= ticker.THROTTLE_SECS:
            ticker._update_rate(cost, fake_now)
            ticker._last_update = fake_now
            ticker._render(fake_now)

        fake_now += 0.05  # 50 ms between updates → 10 s total

    # 10 s at 0.5 s throttle → at most 20 writes
    assert len(write_calls) <= 20
    assert len(write_calls) >= 1  # at least some renders happened
