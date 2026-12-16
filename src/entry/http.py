"""HTTP API(v2) 이벤트 ↔ B 의 임시 Lambda 봉투 변환. AWS·B 코드 없이 테스트할 수 있다."""

import base64
import hashlib
import json
import re
import uuid

# Cognito sub 는 UUID 다. 그 밖의 값은 사용자 ID 로 쓰지 않는다.
_SUBJECT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

STATUS_BY_ERROR = {
    None: 200,
    "invalid_input": 400,
    "authentication_required": 401,
    "resource_not_found": 404,
    "insufficient_balance": 409,
    "insufficient_inventory": 409,
    "data_conflict": 409,
    "fishing_cooldown": 429,
    "temporarily_unavailable": 503,
    "commit_outcome_unknown": 503,
    "committed_response_unavailable": 503,
    "internal_error": 500,
}


def to_backend_event(event: dict) -> dict:
    """B 의 dispatch_user 가 읽는 {body, idempotencyKey} 와 인증 근거(requestContext)만 넘긴다.

    클라이언트가 보낸 다른 필드(쿼리·임의 헤더)는 넘기지 않는다.
    requestContext 는 API Gateway 가 채우므로 클라이언트가 바꿀 수 없다.
    """
    headers = {str(k).lower(): v for k, v in (event.get("headers") or {}).items()}
    body = event.get("body")
    if body is not None and event.get("isBase64Encoded"):
        try:
            body = base64.b64decode(body, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            body = None
    return {
        "body": body,
        "idempotencyKey": headers.get("idempotency-key"),
        "requestContext": event.get("requestContext") or {},
    }


def to_read_event(event: dict) -> dict | None:
    """GET /me·/ranking: 본문·쿼리·멱등성 키가 없는 요청만 받는다. 그 밖이면 None.

    B 의 dispatch_read 에는 API Gateway 가 만든 requestContext 만 넘긴다.
    """
    headers = {str(k).lower() for k in (event.get("headers") or {})}
    if (
        event.get("body") not in (None, "")
        or event.get("rawQueryString")
        or event.get("queryStringParameters")
        or "idempotency-key" in headers
    ):
        return None
    return {"requestContext": event.get("requestContext") or {}}


def has_query(event: dict) -> bool:
    return bool(event.get("rawQueryString") or event.get("queryStringParameters"))


def to_rankings_event(event: dict) -> dict | None:
    """GET /rankings/{kind}: 경로의 kind 와 원본 쿼리 문자열을 그대로 넘긴다.

    queryStringParameters 는 같은 이름이 여러 번 오면 합쳐 버리므로 쓰지 않는다.
    page·size 검사(중복 포함)는 B 가 rawQueryString 으로 한다.
    """
    headers = {str(k).lower() for k in (event.get("headers") or {})}
    path = event.get("pathParameters") or {}
    if event.get("body") not in (None, "") or "idempotency-key" in headers or set(path) != {"kind"}:
        return None
    return {
        "requestContext": event.get("requestContext") or {},
        "pathParameters": {"kind": path["kind"]},
        "rawQueryString": event.get("rawQueryString") or "",
    }


def invalid_input_envelope() -> dict:
    return {"request_id": str(uuid.uuid4()), "ok": False, "data": None, "error_code": "invalid_input"}


def catch_event_id(subject: str, idempotency_key: str) -> str:
    """같은 낚시 행동(같은 사용자·같은 멱등성 키)이면 재시도해도 같은 값. 클라이언트 중복 제거용.

    서버 request_id 는 호출마다 바뀌므로 쓰지 않는다. 원래 키·사용자 ID 는 드러내지 않는다.
    """
    return hashlib.sha256(f"catch:{subject}:{idempotency_key}".encode()).hexdigest()[:16]


def verified_subject(evidence_event: object) -> str | None:
    """JWT 권한 부여자가 검증한 클레임에서 sub 를 꺼낸다. 없거나 모양이 다르면 None."""
    if not isinstance(evidence_event, dict):
        return None
    try:
        claims = evidence_event["requestContext"]["authorizer"]["jwt"]["claims"]
    except (KeyError, TypeError):
        return None
    if not isinstance(claims, dict):
        return None
    sub = claims.get("sub")
    if claims.get("token_use") not in ("access", "id"):
        return None
    if not isinstance(sub, str) or not _SUBJECT.fullmatch(sub):
        return None
    return sub


def request_fish_id(body: object) -> str | None:
    """판매 공급 구간을 정할 때만 쓴다. 본문 검증 자체는 B 가 먼저 한다."""
    if not isinstance(body, str):
        return None
    try:
        parsed = json.loads(body)
    except ValueError:
        return None
    fish_id = parsed.get("fishId") if isinstance(parsed, dict) else None
    return fish_id if isinstance(fish_id, str) else None


def to_http_response(envelope: dict) -> dict:
    status = STATUS_BY_ERROR.get(envelope.get("error_code"), 500)
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/json; charset=utf-8",
            "cache-control": "no-store",
        },
        "body": json.dumps(envelope, ensure_ascii=False, separators=(",", ":")),
    }
