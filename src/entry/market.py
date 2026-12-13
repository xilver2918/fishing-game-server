"""EventBridge 1분 주기: 물고기마다 B 의 시세 갱신을 부르고 새 시세를 전체에 알린다.

신뢰 근거: 이 함수는 EventBridge 규칙만 호출할 수 있다(Lambda 리소스 정책).
작업 대상(물고기·주기)은 이벤트 내용이 아니라 서버 설정과 DynamoDB 의 현재 주기에서 정한다.
"""

import logging

from fishing_game.config.balance import BalanceSettings
from fishing_game.handler import market_price
from fishing_game.handler.authentication import AuthorizedMarketJob
from fishing_game.handler.runtime import MarketRuntime
from fishing_game.model.market_price import MarketPolicy

from entry.rest import _reader
from entry.settings import fish_catalog, market_policy_values

log = logging.getLogger(__name__)
log.setLevel(logging.INFO)

_MIN_REMAINING_MS = 3000


def _policy(fish_id: str) -> MarketPolicy:
    return MarketPolicy.from_balance(BalanceSettings(market_policy_values(fish_id)))


def _remaining_ms(context) -> int:
    getter = getattr(context, "get_remaining_time_in_millis", None)
    return getter() if callable(getter) else 60_000


def lambda_handler(event, context):
    prices: dict[str, str] = {}
    failures: dict[str, str] = {}
    for fish_id in fish_catalog():
        if _remaining_ms(context) < _MIN_REMAINING_MS:
            failures[fish_id] = "skipped_time"
            continue
        quote = _reader().get_market_quote(fish_id)
        if quote is None:
            failures[fish_id] = "not_seeded"
            continue
        job = AuthorizedMarketJob(fish_id, quote.cycle_id + 1)
        runtime = MarketRuntime(authorize=lambda _evidence, job=job: job, policy=_policy)
        envelope = market_price.lambda_handler({}, context, runtime=runtime)
        if envelope.get("ok"):
            prices[fish_id] = envelope["data"]["price"]
        else:
            failures[fish_id] = envelope.get("error_code") or "unknown"

    if prices:
        from realtime.notify import announce_market

        announce_market(prices)
    if failures:
        log.warning("market refresh failures: %s", failures)
    return {"updated": len(prices), "failures": failures}
