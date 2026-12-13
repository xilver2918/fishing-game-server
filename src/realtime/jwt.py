"""Cognito 토큰(RS256) 검증. 네이티브 의존성 없이 표준 라이브러리만 쓴다.

WebSocket $connect 는 HTTP API 의 JWT 권한 부여자를 쓸 수 없어서 직접 검증한다.
"""

import base64
import hashlib
import hmac
import json
import re
import time
import urllib.request

_SUBJECT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# DER DigestInfo prefix for SHA-256 (RFC 8017 9.2)
_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
_LEEWAY_SEC = 30
_MAX_TOKEN_CHARS = 8192


class TokenError(ValueError):
    pass


def _b64url(segment: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    except (ValueError, TypeError):
        raise TokenError("bad encoding") from None


def _json_segment(segment: str) -> dict:
    try:
        value = json.loads(_b64url(segment))
    except ValueError:
        raise TokenError("bad json") from None
    if not isinstance(value, dict):
        raise TokenError("bad json")
    return value


def rsa_sha256_verify(message: bytes, signature: bytes, n: int, e: int) -> bool:
    """RSASSA-PKCS1-v1_5 + SHA-256 검증."""
    k = (n.bit_length() + 7) // 8
    if len(signature) != k or k < 256:  # 2048비트 미만 키는 받지 않는다
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    encoded = pow(s, e, n).to_bytes(k, "big")
    digest_info = _SHA256_PREFIX + hashlib.sha256(message).digest()
    padding = k - len(digest_info) - 3
    expected = b"\x00\x01" + b"\xff" * padding + b"\x00" + digest_info
    return hmac.compare_digest(encoded, expected)


def verify(token: str, jwks: dict, *, issuer: str, client_id: str, now: float | None = None) -> dict:
    """서명·발급자·만료·클라이언트를 확인하고 클레임을 돌려준다. 실패하면 TokenError."""
    if not isinstance(token, str) or len(token) > _MAX_TOKEN_CHARS or token.count(".") != 2:
        raise TokenError("malformed")
    header_b64, payload_b64, signature_b64 = token.split(".")
    header = _json_segment(header_b64)
    if header.get("alg") != "RS256":
        raise TokenError("alg")
    key = next((k for k in jwks.get("keys", []) if k.get("kid") == header.get("kid")), None)
    if key is None or key.get("kty") != "RSA":
        raise TokenError("unknown kid")
    n = int.from_bytes(_b64url(key["n"]), "big")
    e = int.from_bytes(_b64url(key["e"]), "big")
    signed = f"{header_b64}.{payload_b64}".encode("ascii")
    if not rsa_sha256_verify(signed, _b64url(signature_b64), n, e):
        raise TokenError("signature")

    claims = _json_segment(payload_b64)
    now = time.time() if now is None else now
    if claims.get("iss") != issuer:
        raise TokenError("issuer")
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or exp + _LEEWAY_SEC < now:
        raise TokenError("expired")
    token_use = claims.get("token_use")
    if token_use == "access":
        if claims.get("client_id") != client_id:
            raise TokenError("client")
    elif token_use == "id":
        if claims.get("aud") != client_id:
            raise TokenError("client")
    else:
        raise TokenError("token_use")
    if not isinstance(claims.get("sub"), str) or not _SUBJECT.fullmatch(claims["sub"]):
        raise TokenError("subject")
    return claims


_jwks_cache: dict[str, tuple[float, dict]] = {}
_JWKS_TTL_SEC = 3600
_JWKS_MIN_REFRESH_SEC = 300


def fetch_jwks(issuer: str, *, force: bool = False) -> dict:
    cached = _jwks_cache.get(issuer)
    now = time.time()
    if cached and (now - cached[0] < _JWKS_TTL_SEC) and not (force and now - cached[0] > _JWKS_MIN_REFRESH_SEC):
        return cached[1]
    if not issuer.startswith("https://cognito-idp."):
        raise TokenError("issuer")
    with urllib.request.urlopen(f"{issuer}/.well-known/jwks.json", timeout=2) as response:  # noqa: S310 - 고정 https 주소
        jwks = json.loads(response.read())
    _jwks_cache[issuer] = (now, jwks)
    return jwks


def verify_cognito(token: str, *, issuer: str, client_id: str) -> dict:
    try:
        return verify(token, fetch_jwks(issuer), issuer=issuer, client_id=client_id)
    except TokenError as error:
        if str(error) != "unknown kid":
            raise
    # 키가 교체됐을 수 있으니 한 번만 새로 받아 다시 확인한다.
    return verify(token, fetch_jwks(issuer, force=True), issuer=issuer, client_id=client_id)
