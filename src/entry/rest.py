"""REST(HTTP API) 진입점: Cognito JWT 로 확인된 사용자를 B 의 핸들러에 주입한다.

B 의 기본 lambda_handler 는 runtime 이 없으면 모든 요청을 거부한다.
여기서 신뢰된 인증 어댑터·낚시 엔진·공급 주기를 만들어 runtime= 으로 넘긴다.
"""

from functools import cache

import boto3
from fishing_game.common.errors import ResourceNotFoundError
from fishing_game.config.balance import BalanceSettings
from fishing_game.config.dynamodb import DynamoDBSettings
from fishing_game.handler import fishing, profile, ranking, sell, upgrade
from fishing_game.handler.authentication import AuthenticatedUser
from fishing_game.handler.runtime import (
    FishingRuntime,
    ProfileRuntime,
    RankingRuntime,
    SaleRuntime,
    UserRuntime,
)
from fishing_game.model.identifiers import UserId
from fishing_game.repository.dynamodb_executor import transaction_client_config
from fishing_game.repository.dynamodb_reader import DynamoDBReader
from fishing_game.service.fishing import FishingEngine

from entry.http import (
    catch_event_id,
    invalid_input_envelope,
    request_fish_id,
    to_backend_event,
    to_http_response,
    to_read_event,
    verified_subject,
)
from entry.settings import fish_catalog, is_rare


def authenticate(evidence: object) -> AuthenticatedUser | None:
    """B 의 UserAuthenticator. evidence.event 는 to_backend_event 가 넘긴 requestContext 만 담는다."""
    sub = verified_subject(getattr(evidence, "event", None))
    return AuthenticatedUser(UserId(sub)) if sub else None


@cache
def _engine() -> FishingEngine:
    weights = {fish_id: spec["weight"] for fish_id, spec in fish_catalog().items()}
    return FishingEngine.from_balance(BalanceSettings(weights))


@cache
def _reader() -> DynamoDBReader:
    settings = DynamoDBSettings.from_env()
    client = boto3.client("dynamodb", region_name=settings.region, config=transaction_client_config())
    return DynamoDBReader(settings, client)


def open_supply_cycle(fish_id: str) -> int:
    """판매량을 쌓을 구간 = 현재 시세 주기 + 1. 시세 Lambda 가 이 구간을 닫으며 가격에 반영한다."""
    quote = _reader().get_market_quote(fish_id)
    if quote is None:
        raise ResourceNotFoundError("Market quote not found")
    return quote.cycle_id + 1


def _single_fish(_result) -> int:
    return 1


def fish_handler(event, context):
    # 쿨다운(FISHING_COOLDOWN_MS)은 B 의 FishingRuntime 기본값이 환경변수에서 읽는다.
    runtime = FishingRuntime(authenticate=authenticate, engine=_engine(), reward_quantity=_single_fish)
    backend_event = to_backend_event(event)
    envelope = fishing.lambda_handler(backend_event, context, runtime=runtime)
    if envelope.get("ok"):
        fish_id = (envelope.get("data") or {}).get("fishId")
        sub = verified_subject(backend_event)
        key = backend_event.get("idempotencyKey")
        if fish_id and sub and isinstance(key, str):
            from realtime.notify import announce_catch

            announce_catch(sub, fish_id, rare=is_rare(fish_id), event_id=catch_event_id(sub, key))
    return to_http_response(envelope)


def sell_handler(event, context):
    backend_event = to_backend_event(event)
    fish_id = request_fish_id(backend_event["body"])

    def supply_cycle() -> int:
        # B 가 본문을 검증한 뒤에만 부른다. 그 시점의 fishId 는 검증된 값과 같다.
        if fish_id is None:
            raise ResourceNotFoundError("Market quote not found")
        return open_supply_cycle(fish_id)

    runtime = SaleRuntime(authenticate=authenticate, supply_cycle=supply_cycle)
    return to_http_response(sell.lambda_handler(backend_event, context, runtime=runtime))


def upgrade_handler(event, context):
    runtime = UserRuntime(authenticate=authenticate)
    return to_http_response(upgrade.lambda_handler(to_backend_event(event), context, runtime=runtime))


def _read(event, context, handler, runtime):
    read_event = to_read_event(event)
    if read_event is None:
        return to_http_response(invalid_input_envelope())
    return to_http_response(handler(read_event, context, runtime=runtime))


def profile_handler(event, context):
    """GET /me: 잔액·가방·낚싯대 단계."""
    return _read(event, context, profile.lambda_handler, ProfileRuntime(authenticate=authenticate))


def ranking_handler(event, context):
    """GET /ranking: 누적 판매 수익 상위 10명 (FISHING_RANKING_INDEX)."""
    return _read(event, context, ranking.lambda_handler, RankingRuntime(authenticate=authenticate))
