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
    name = claims.get("preferred_username") or claims.get("username") or ""
    return _policy("Allow", resource, claims["sub"], {"userId": claims["sub"], "name": str(name)[:32]})
