"""Cognito 토큰 검증: 테스트용 RSA 키를 표준 라이브러리만으로 만들어 서명한다."""

import base64
import hashlib
import json
import random
import time
import unittest

import _path  # noqa: F401
from realtime.jwt import _SHA256_PREFIX, TokenError, verify

ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TEST"
CLIENT = "testclient123"
SUB = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"


def _probable_prime(bits, rng):
    while True:
        candidate = rng.getrandbits(bits) | (1 << (bits - 1)) | 1
        if all(candidate % p for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)) and _miller_rabin(candidate, rng):
            return candidate


def _miller_rabin(n, rng, rounds=24):
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        x = pow(rng.randrange(2, n - 2), d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _keypair(seed):
    rng = random.Random(seed)
    e = 65537
    while True:
        p, q = _probable_prime(1024, rng), _probable_prime(1024, rng)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            return p * q, e, pow(e, -1, phi)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _int_b64(value: int) -> str:
    return _b64(value.to_bytes((value.bit_length() + 7) // 8, "big"))


N, E, D = _keypair(2026)
N2, E2, D2 = _keypair(2027)
JWKS = {"keys": [{"kid": "k1", "kty": "RSA", "alg": "RS256", "n": _int_b64(N), "e": _int_b64(E)}]}


def sign(claims, *, kid="k1", alg="RS256", key=(N, D)):
    n, d = key
    header = _b64(json.dumps({"kid": kid, "alg": alg}).encode())
    payload = _b64(json.dumps(claims).encode())
    k = (n.bit_length() + 7) // 8
    info = _SHA256_PREFIX + hashlib.sha256(f"{header}.{payload}".encode()).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(info) - 3) + b"\x00" + info
    signature = pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")
    return f"{header}.{payload}.{_b64(signature)}"


def access_claims(**overrides):
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "client_id": CLIENT,
        "token_use": "access",
        "exp": int(time.time()) + 600,
        "username": SUB,
    }
    claims.update(overrides)
    return claims


class VerifyTest(unittest.TestCase):
    def run_verify(self, token):
        return verify(token, JWKS, issuer=ISSUER, client_id=CLIENT)

    def test_valid_access_token(self):
        self.assertEqual(self.run_verify(sign(access_claims()))["sub"], SUB)

    def test_valid_id_token(self):
        claims = access_claims(token_use="id", aud=CLIENT)
        del claims["client_id"]
        self.assertEqual(self.run_verify(sign(claims))["sub"], SUB)

    def assertRejected(self, token):
        with self.assertRaises(TokenError):
            self.run_verify(token)

    def test_tampered_payload(self):
        header, _, signature = sign(access_claims()).split(".")
        forged = _b64(json.dumps(access_claims(sub="11111111-2222-3333-4444-555555555555")).encode())
        self.assertRejected(f"{header}.{forged}.{signature}")

    def test_other_key(self):
        self.assertRejected(sign(access_claims(), key=(N2, D2)))

    def test_unknown_kid(self):
        self.assertRejected(sign(access_claims(), kid="other"))

    def test_alg_none_or_hs256(self):
        header = _b64(json.dumps({"kid": "k1", "alg": "none"}).encode())
        payload = _b64(json.dumps(access_claims()).encode())
        self.assertRejected(f"{header}.{payload}.")
        self.assertRejected(sign(access_claims(), alg="HS256"))

    def test_expired(self):
        self.assertRejected(sign(access_claims(exp=int(time.time()) - 120)))

    def test_wrong_issuer(self):
        self.assertRejected(sign(access_claims(iss="https://cognito-idp.us-east-1.amazonaws.com/other")))

    def test_wrong_client(self):
        self.assertRejected(sign(access_claims(client_id="someone-else")))

    def test_refresh_or_missing_token_use(self):
        self.assertRejected(sign(access_claims(token_use="refresh")))
        claims = access_claims()
        del claims["token_use"]
        self.assertRejected(sign(claims))

    def test_bad_subject(self):
        self.assertRejected(sign(access_claims(sub="admin")))

    def test_malformed(self):
        for token in [None, "", "a.b", "a.b.c.d", "x" * 9000, "!!.!!.!!"]:
            self.assertRejected(token)


if __name__ == "__main__":
    unittest.main()
