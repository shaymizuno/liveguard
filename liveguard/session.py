import json
import time
from pathlib import Path

SESSION_DIR = Path("session")


def save_partial(text: str, cost: float, output_tokens: int) -> Path:
    SESSION_DIR.mkdir(exist_ok=True)
    ts = int(time.time())

    md_path = SESSION_DIR / "partial.md"
    md_path.write_text(text, encoding="utf-8")

    json_path = SESSION_DIR / f"partial_{ts}.json"
    json_path.write_text(
        json.dumps(
            {
                "timestamp": ts,
                "cost": cost,
                "output_tokens": output_tokens,
                "chars": len(text),
                "text": text,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    return md_path
