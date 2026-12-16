import base64
import json
import unittest

import _path  # noqa: F401
from entry.http import (
    catch_event_id,
    request_fish_id,
    to_backend_event,
    to_http_response,
    to_rankings_event,
    to_read_event,
    verified_subject,
)

SUB = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"


def api_event(**overrides):
    event = {
        "version": "2.0",
        "routeKey": "POST /sell",
        "headers": {"Idempotency-Key": "op-1", "x-user-id": "attacker"},
        "queryStringParameters": {"userId": "attacker"},
        "body": '{"fishId":"catfish","quantity":2}',
        "isBase64Encoded": False,
        "requestContext": {"authorizer": {"jwt": {"claims": {"sub": SUB, "token_use": "access"}}}},
    }
    event.update(overrides)
    return event


class BackendEventTest(unittest.TestCase):
    def test_passes_only_body_key_and_request_context(self):
        result = to_backend_event(api_event())
        self.assertEqual(set(result), {"body", "idempotencyKey", "requestContext"})
        self.assertEqual(result["idempotencyKey"], "op-1")
        self.assertEqual(result["body"], '{"fishId":"catfish","quantity":2}')

    def test_header_lookup_is_case_insensitive(self):
        result = to_backend_event(api_event(headers={"idempotency-key": "op-2"}))
        self.assertEqual(result["idempotencyKey"], "op-2")

    def test_missing_key_stays_missing(self):
        self.assertIsNone(to_backend_event(api_event(headers=None))["idempotencyKey"])

    def test_base64_body(self):
        raw = base64.b64encode(b"{}").decode()
        self.assertEqual(to_backend_event(api_event(body=raw, isBase64Encoded=True))["body"], "{}")

    def test_bad_base64_body_becomes_none(self):
        self.assertIsNone(to_backend_event(api_event(body="%%%", isBase64Encoded=True))["body"])


class SubjectTest(unittest.TestCase):
    def test_reads_verified_claim(self):
        self.assertEqual(verified_subject(to_backend_event(api_event())), SUB)

    def test_rejects_without_authorizer(self):
        self.assertIsNone(verified_subject(to_backend_event(api_event(requestContext={}))))
        self.assertIsNone(verified_subject(None))
        self.assertIsNone(verified_subject({"requestContext": {"authorizer": None}}))

    def test_rejects_non_uuid_subject(self):
        for bad in ["attacker", "", 123, SUB.upper(), SUB + "x"]:
            ctx = {"authorizer": {"jwt": {"claims": {"sub": bad, "token_use": "access"}}}}
            self.assertIsNone(verified_subject({"requestContext": ctx}), bad)

    def test_rejects_unknown_token_use(self):
        ctx = {"authorizer": {"jwt": {"claims": {"sub": SUB, "token_use": "refresh"}}}}
        self.assertIsNone(verified_subject({"requestContext": ctx}))


class ResponseTest(unittest.TestCase):
    def check(self, code, status):
        envelope = {"request_id": "r", "ok": code is None, "data": None, "error_code": code}
        response = to_http_response(envelope)
        self.assertEqual(response["statusCode"], status)
        self.assertEqual(json.loads(response["body"]), envelope)

    def test_status_codes(self):
        self.check(None, 200)
        self.check("invalid_input", 400)
        self.check("authentication_required", 401)
        self.check("resource_not_found", 404)
        self.check("insufficient_balance", 409)
        self.check("data_conflict", 409)
        self.check("commit_outcome_unknown", 503)
        self.check("internal_error", 500)
        self.check("something_new", 500)

    def test_korean_text_is_not_escaped(self):
        body = to_http_response({"ok": True, "error_code": None, "data": {"n": "낚시"}})["body"]
        self.assertIn("낚시", body)


class FishIdTest(unittest.TestCase):
    def test_extracts(self):
        self.assertEqual(request_fish_id('{"fishId":"catfish","quantity":1}'), "catfish")

    def test_invalid(self):
        for body in [None, "", "[]", "{", '{"fishId":3}', 5]:
            self.assertIsNone(request_fish_id(body), body)


class ReadEventTest(unittest.TestCase):
    def test_only_request_context(self):
        ctx = {"authorizer": {"jwt": {"claims": {}}}}
        event = {"headers": {"Authorization": "Bearer x"}, "requestContext": ctx, "body": None, "extra": 1}
        self.assertEqual(to_read_event(event), {"requestContext": ctx})

    def test_rejects_body_query_key(self):
        for extra in [{"body": "{}"}, {"rawQueryString": "a=1"}, {"queryStringParameters": {"a": "1"}},
                      {"headers": {"Idempotency-Key": "k"}}]:
            self.assertIsNone(to_read_event({"requestContext": {}, **extra}), extra)


class RankingsEventTest(unittest.TestCase):
    def test_keeps_kind_and_raw_query(self):
        event = {"requestContext": {"a": 1}, "pathParameters": {"kind": "rod"}, "rawQueryString": "page=1&page=2",
                 "queryStringParameters": {"page": "1,2"}, "headers": {"Authorization": "Bearer x"}}
        self.assertEqual(to_rankings_event(event), {"requestContext": {"a": 1}, "pathParameters": {"kind": "rod"},
                                                    "rawQueryString": "page=1&page=2"})

    def test_rejects(self):
        for event in [{"pathParameters": {}}, {"pathParameters": {"kind": "rod"}, "body": "{}"},
                      {"pathParameters": {"kind": "rod"}, "headers": {"Idempotency-Key": "k"}}]:
            self.assertIsNone(to_rankings_event(event), event)


class CatchEventIdTest(unittest.TestCase):
    def test_stable_per_user_and_key(self):
        a = catch_event_id("u1", "fish-1")
        self.assertEqual(a, catch_event_id("u1", "fish-1"))
        self.assertNotEqual(a, catch_event_id("u1", "fish-2"))
        self.assertNotEqual(a, catch_event_id("u2", "fish-1"))
        self.assertEqual(len(a), 16)


class CooldownStatusTest(unittest.TestCase):
    def test_429(self):
        self.assertEqual(to_http_response({"ok": False, "error_code": "fishing_cooldown"})["statusCode"], 429)


if __name__ == "__main__":
    unittest.main()
