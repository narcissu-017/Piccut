from __future__ import annotations

import json
from pathlib import Path


def load_messages(locale: str = "zh_cn") -> dict[str, str]:
    base_dir = Path(__file__).resolve().parent
    locale_path = base_dir / f"{locale}.json"
    with locale_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)
