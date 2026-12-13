"""HTTP API(v2) 이벤트 ↔ B 의 임시 Lambda 봉투 변환. AWS·B 코드 없이 테스트할 수 있다."""

import base64
import json
import re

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
