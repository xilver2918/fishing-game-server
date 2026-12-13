"""다른 Lambda(낚시·시세)가 커밋을 확인한 뒤 실시간 채널로 알리는 함수. 실패해도 게임 결과는 바뀌지 않는다."""

import logging

from realtime import broadcast, store

log = logging.getLogger(__name__)


def announce_catch(user_id: str, fish_id: str, *, rare: bool, event_id: str) -> None:
    """낚시 보상 커밋 뒤: 낚은 사람이 있는 방에 catch, 희귀어면 전체에 rare_catch.

    event_id 는 같은 낚시 행동이면 재시도해도 같다. 클라이언트는 이 값으로 중복 알림을 거른다.
    """
    try:
        connections = store.user_connections(user_id)
        for conn in connections:
            room = conn.get("room")
            if room:
                broadcast.to_room(room, {"type": "catch", "id": conn["publicId"], "fishId": fish_id, "eventId": event_id})
        if rare:
            name = next((c.get("name") for c in connections if c.get("name")), "")
            broadcast.to_everyone({"type": "rare_catch", "name": name, "fishId": fish_id, "eventId": event_id})
    except Exception:  # noqa: BLE001 - 알림 실패가 응답을 막지 않게 한다
        log.exception("announce_catch failed")


def announce_market(prices: dict[str, str]) -> None:
    try:
        if prices:
            broadcast.to_everyone({"type": "market", "prices": prices})
    except Exception:  # noqa: BLE001
        log.exception("announce_market failed")
