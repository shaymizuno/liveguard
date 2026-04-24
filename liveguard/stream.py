import asyncio


class KillSignal(Exception):
    pass


def extract_text(chunk):
    try:
        if hasattr(chunk, "delta") and hasattr(chunk.delta, "text"):
            return chunk.delta.text or ""
        if hasattr(chunk, "content"):
            out = []
            for c in chunk.content:
                if hasattr(c, "text") and c.text:
                    out.append(c.text)
            return "".join(out)
        return str(chunk) if isinstance(chunk, str) else ""
    except Exception:
        return ""


class GuardedStream:
    def __init__(self, stream, guard):
        self.stream = stream
        self.guard = guard
        guard._stream = self  # back-reference so guard can read token counts

        self.buffer = []
        self.text_buffer = []

        self.char_count = 0
        self.output_tokens = 0

        self.cancel_fn = getattr(stream, "close", None)
        self._killed = False

        self._correction_history = []
        self._buffer_lock = asyncio.Lock()

    async def _drain_after_kill(self):
        try:
            async for _ in self.stream:
                pass
        except Exception:
            pass

    async def __aiter__(self):
        if self._killed:
            return

        try:
            async for chunk in self.stream:

                if self._killed:
                    return

                delta_text = extract_text(chunk)
                self.char_count += len(delta_text)

                # LOCKED append (race condition fix)
                async with self._buffer_lock:
                    self.text_buffer.append(delta_text)

                # TOKEN TRACKING — sliding window smoothing
                if (
                    hasattr(chunk, "usage")
                    and chunk.usage
                    and hasattr(chunk.usage, "output_tokens")
                ):
                    real = chunk.usage.output_tokens
                    est = self.output_tokens

                    self._correction_history.append((est, real))

                    if len(self._correction_history) >= 3:
                        window = self._correction_history[-5:]
                        ratios = [r / max(e, 1) for e, r in window]
                        avg_ratio = sum(ratios) / len(ratios)

                        smooth_target = int(self.output_tokens * avg_ratio)
                        new_value = max(self.output_tokens, smooth_target)
                    else:
                        new_value = max(self.output_tokens, real)

                    self.output_tokens = new_value
                else:
                    est = self.char_count // 4
                    self.output_tokens = max(self.output_tokens, est)

                self.buffer.append(chunk)

                self.guard.update_ticker()

                if self.guard.should_kill():
                    self._killed = True
                    raise KillSignal()

                yield chunk

        except KillSignal:
            if self.cancel_fn:
                try:
                    self.cancel_fn()
                except Exception:
                    pass

            await self._drain_after_kill()
            await self.guard.handle_kill(self.text_buffer)
            return

        except Exception:
            await self.guard.handle_kill(self.text_buffer)
            raise
