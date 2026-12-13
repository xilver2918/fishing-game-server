"""config/game.json 을 읽는다. 배포 ZIP 에서는 루트의 config/, 저장소에서는 저장소 루트의 config/."""

import json
import os
from functools import cache
from pathlib import Path

_HERE = Path(__file__).resolve()
_CANDIDATES = (
    _HERE.parents[1] / "config" / "game.json",  # ZIP 루트 (entry/ 와 같은 층)
    _HERE.parents[2] / "config" / "game.json",  # 저장소 (src/entry/)
)


@cache
def game_config() -> dict:
    override = os.environ.get("FISHING_GAME_CONFIG")
    paths = (Path(override),) if override else _CANDIDATES
    for path in paths:
        if path.is_file():
            with path.open(encoding="utf-8") as file:
                return json.load(file)
    raise RuntimeError("config/game.json not found")


def fish_catalog() -> dict[str, dict]:
    return game_config()["fish"]


def is_rare(fish_id: str) -> bool:
    return bool(fish_catalog().get(fish_id, {}).get("rare"))


def market_policy_values(fish_id: str) -> dict:
    """B 의 MarketPolicy.from_balance 가 받는 키로 바꾼다."""
    base = int(fish_catalog()[fish_id]["base_price"])
    rule = game_config()["market_policy"]
    return {
        "base_price": base,
        "min_price": max(1, round(base * rule["min_price_ratio"])),
        "max_price": max(base, round(base * rule["max_price_ratio"])),
        "sensitivity": base * rule["sensitivity_ratio"],
        "recovery_rate": rule["recovery_rate"],
    }
