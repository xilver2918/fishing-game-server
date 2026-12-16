"""config/game.json 을 읽는다. 배포 ZIP 에서는 루트의 config/, 저장소에서는 저장소 루트의 config/."""

import json
import os
from decimal import Decimal
from functools import cache
from pathlib import Path

_HERE = Path(__file__).resolve()
_CANDIDATES = (
    _HERE.parents[1] / "config" / "game.json",  # ZIP 루트 (entry/ 와 같은 층)
    _HERE.parents[2] / "config" / "game.json",  # 저장소 (src/entry/)
)


def _config_path() -> Path:
    override = os.environ.get("FISHING_GAME_CONFIG")
    for path in (Path(override),) if override else _CANDIDATES:
        if path.is_file():
            return path
    raise RuntimeError("config/game.json not found")


@cache
def game_config() -> dict:
    with _config_path().open(encoding="utf-8") as file:
        return json.load(file)


@cache
def game_config_decimal() -> dict:
    """같은 파일을 소수는 Decimal 로 읽는다. GET /policy 표시용 (시세 계산은 game_config 그대로)."""
    with _config_path().open(encoding="utf-8") as file:
        return json.load(file, parse_float=Decimal)


def upgrade_paths() -> tuple[tuple[str, tuple[int, ...]], ...]:
    """시드하는 강화 표(upgrades)를 대상별 단계 순서로 바꾼다. 예: ("rod", (0, 1, 2, 3, 4, 5))."""
    paths = []
    for target, steps in game_config()["upgrades"].items():
        states = [int(steps[0]["state"])]
        for step in steps:
            if int(step["state"]) != states[-1]:
                raise RuntimeError(f"upgrades.{target} is not one chain")
            states.append(int(step["next_state"]))
        paths.append((target, tuple(states)))
    return tuple(paths)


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
