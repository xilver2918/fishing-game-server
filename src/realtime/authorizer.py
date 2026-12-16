"""WebSocket $connect 권한 부여자: wss://...?token=<Cognito 토큰>."""

import os

from realtime.jwt import TokenError, verify_cognito


def _policy(effect: str, resource: str, principal: str, context: dict | None = None) -> dict:
    result = {
        "principalId": principal,
        "policyDocument": {
            "Version": "2012-10-17",
            "Statement": [{"Action": "execute-api:Invoke", "Effect": effect, "Resource": resource}],
        },
    }
    if context:
        result["context"] = context
    return result


def lambda_handler(event, context):
    resource = event.get("methodArn", "*")
    token = (event.get("queryStringParameters") or {}).get("token", "")
    try:
        claims = verify_cognito(
            token,
            issuer=os.environ["COGNITO_ISSUER"],
            client_id=os.environ["COGNITO_CLIENT_ID"],
        )
    except (TokenError, OSError, ValueError, KeyError):
        return _policy("Deny", resource, "anonymous")
    # Cognito 의 username 은 이 풀에서 내부 ID(sub)라 공개 이름으로 쓰지 않는다.
    # 닉네임이 없으면 빈 값 → WebSocket 은 「낚시꾼xxxx」, 랭킹은 B 의 기본 이름 「낚시꾼」.
    name = claims.get("preferred_username") or ""
    return _policy("Allow", resource, claims["sub"], {"userId": claims["sub"], "name": str(name)[:32]})
