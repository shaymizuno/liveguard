# ⚡ LiveGuard

> **Your AI sessions are running blind. LiveGuard fixes that.**

A runtime cost governor for LLM streaming — not a dashboard, not a token counter.  
A hard constraint system that kills runaway sessions before they drain your budget.

```
[LiveGuard] Cost: $0.38 (live estimate • adjusting)
            Rate: $0.27/min (stable)
            Budget: $5.00 (kill ~ $4.90 for safety)
```

-----

## The problem

You’re running a long Claude/GPT session. A loop starts. The model hallucinates its way into infinity.  
You look away for 30 seconds.  
**$12 later**, you find out.

Every streaming SDK lets this happen. None of them stop it.

-----

## What LiveGuard does

- **Kills the stream** the moment your budget is hit — hard stop, no overshoot
- **Detects loops** using cost growth + output similarity — no false positives on legitimate long runs
- **Preserves your output** — every partial response saved to `session/partial.md` before kill
- **Never lies** — cost display never decreases, always labeled as estimate, buffer shown explicitly
- **Works without you** — auto-kills on budget breach or loop detection, no user attention required

-----

## Install

```bash
pip install liveguard
```

-----

## Usage

```python
from liveguard import Guard, GuardedStream

guard = Guard(budget=5.00)

async with guard:
    stream = await anthropic.messages.create(..., stream=True)
    async for chunk in GuardedStream(stream, guard):
        print(chunk)
```

That’s it. LiveGuard handles the rest.

-----

## Architecture

```
stream.py   — GuardedStream: sliding window token smoothing, locked buffer, drain-after-kill
ticker.py   — LiveTicker: EMA rate (α=0.3), 0.5s throttle, idle warnings
loop.py     — LoopDetector: hash similarity + cost growth, alternating cycle detection
guard.py    — Guard: budget cap (98%), async handle_kill, budget lock anti-oscillation
session.py  — saves session/partial.md + timestamped JSON on every kill
```

-----

## Design principles

**Stability > accuracy.**  
Users tolerate estimation error. They don’t tolerate surprises.

**Governor, not estimator.**  
LiveGuard doesn’t try to be precise. It tries to be safe.

**Single failure = uninstall.**  
The HUD must feel invisible. The kill must feel safe. The output must never be lost.

-----

## Test suite

12 invariants, all enforced:

```
✅ Long streaming stability
✅ Mid-stream kill (no data loss)
✅ Loop detection accuracy (no false positives)
✅ Budget enforcement precision
✅ Idle handling correctness
✅ No-usage chunk fallback
✅ Alternating loop detection
✅ Ultra-fast response handling
✅ Token smoothing (no visual cliffs)
✅ Connection cleanup under load
✅ No backward cost movement
✅ Stable ticker under high frequency
```

```bash
pytest tests/ -v  # 12/12 in 0.07s
```

-----

## Who this is for

- Devs running long agent sessions locally
- Anyone using Claude Code, Cursor, or custom LLM pipelines
- Anyone who’s been surprised by an API bill

-----

## Status

`v1 — 48h real-world validation in progress`  
No new features until the governor proves itself in production.

-----

## License

MIT

-----

<p align="center">
  <sub>Built because every other tool watches the cost. LiveGuard controls it.</sub>
</p>
