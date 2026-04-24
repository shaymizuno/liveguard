# ⚡ LiveGuard

> Your AI sessions are running blind.  
> LiveGuard stops the bleed **before** it happens.

**The runtime cost governor for LLM streaming.**  
Not a dashboard. Not a token counter.  
A hard constraint system that **kills runaway sessions** before they drain your budget.

```
[LiveGuard] Cost: $0.38 (live estimate • adjusting)
            Rate: $0.27/min (stable)
            Budget: $5.00 (kill ~ $4.90 for safety)

⚠  Loop signal + cost acceleration (2.1x growth)
   Press K to kill — or wait for auto-kill
```

-----

## The pain every serious builder feels right now

You start a Claude Code session.  
A loop kicks in. Tokens explode.  
You look away for 30 seconds → **$12 gone**.

Or worse: hidden token inflation hits 2,206x, your $200 plan evaporates in 90 minutes, and you find out after.

Every streaming SDK lets this happen.  
None of them stop it.

**LiveGuard does.**

-----

## What LiveGuard actually does

- **Live burn-rate HUD** — real-time ticker with EMA smoothing (α=0.3), idle warnings, never lies
- **Safe kill** — hard stop at 98% budget, kill threshold shown explicitly, partial output saved to `session/partial.md`
- **Intelligent loop radar** — cost growth + output hash similarity combined (no false positives on legitimate long runs)
- **Zero attention required** — auto-kills on budget breach or dangerous loops, no user presence needed
- **Works everywhere** — Anthropic Claude, OpenAI GPT, or any async Python stream

-----

## Install

```bash
pip install liveguard
```

-----

## Quickstart

### Anthropic Claude

```python
from liveguard import Guard, GuardedStream
import anthropic

client = anthropic.Anthropic()
guard = Guard(budget=5.00)

async with guard:
    stream = await client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=4096,
        messages=[{"role": "user", "content": "your task"}],
        stream=True
    )
    async for chunk in GuardedStream(stream, guard):
        print(chunk)
```

### OpenAI GPT

```python
from liveguard import Guard, GuardedStream
import openai

client = openai.AsyncOpenAI()
guard = Guard(budget=5.00)

async with guard:
    stream = await client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": "your task"}],
        stream=True
    )
    async for chunk in GuardedStream(stream, guard):
        print(chunk)
```

-----

## Why switch?

|                        |Anthropic `/cost`|Passive monitors|**LiveGuard**|
|------------------------|-----------------|----------------|-------------|
|Live ticker             |❌                |❌               |✅            |
|Safe kill               |❌                |❌               |✅            |
|Loop detection          |❌                |❌               |✅            |
|Output preserved on kill|❌                |❌               |✅            |
|Works without you       |❌                |❌               |✅            |

-----

## Architecture

```
stream.py   — GuardedStream: sliding window token smoothing, locked buffer, drain-after-kill
ticker.py   — LiveTicker: live HUD, EMA rate (α=0.3), 0.5s throttle, idle warnings
loop.py     — LoopDetector: hash similarity + cost growth, alternating A→B→A→B detection
guard.py    — Guard: budget cap (98%), async handle_kill, budget lock anti-oscillation
session.py  — saves session/partial.md + timestamped JSON on every kill
```

-----

## Test suite

12 invariants — all passing:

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

- Heavy Claude Code / Cursor / Aider users tired of surprise bills
- Devs running long agent sessions or debugging loops
- Anyone who’s ever been hit by $42/hour or 2,206x token inflation

-----

## Status

`v1 — 48h real-world validation in progress`  
No new features until the governor proves itself in production.

-----

## License

MIT

-----

<p align="center">
  <b>Star if you're done bleeding money on blind AI sessions.</b><br>
  <sub>Built because every other tool watches the cost. LiveGuard controls it.</sub>
</p>
