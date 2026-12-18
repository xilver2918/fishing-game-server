"""콜드 스타트 측정: 한동안 쉰 함수의 첫 호출과 이어지는 호출의 응답 시간을 비교한다.

  python loadtest/cold_start.py --rest <RestApiUrl>

tokens.json 의 첫 계정을 쓴다. 15분 이상 쉬었거나 막 배포한 직후에 재야 첫 호출이 콜드 스타트가 된다.
"""

import argparse
import http.client
import json
import statistics
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

CALLS = [
    ("내 정보", "GET", "/me", None),
    ("정책", "GET", "/policy", None),
    ("랭킹", "GET", "/rankings/catches", None),
    ("판매 랭킹", "GET", "/ranking", None),
    ("낚시", "POST", "/fish", "{}"),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rest", required=True)
    parser.add_argument("--repeat", type=int, default=10)
    args = parser.parse_args()
    url = urlsplit(args.rest)
    token = json.loads(Path(__file__).with_name("tokens.json").read_text(encoding="utf-8"))[0]
    conn = http.client.HTTPSConnection(url.netloc, timeout=30)
    conn.connect()  # TLS 연결 시간은 빼고 잰다

    def call(method: str, path: str, body: str | None) -> tuple[int, float]:
        headers = {"Authorization": f"Bearer {token}"}
        if body is not None:
            headers |= {"Content-Type": "application/json", "Idempotency-Key": f"cold-{uuid.uuid4().hex}"}
        started = time.perf_counter()
        conn.request(method, url.path + path, body, headers)
        response = conn.getresponse()
        response.read()
        return response.status, (time.perf_counter() - started) * 1000

    for name, method, path, body in CALLS:
        status, first = call(method, path, body)
        rest = [call(method, path, body) for _ in range(args.repeat)]
        median = statistics.median(ms for _, ms in rest)
        print(f"{name}: 첫 호출 {first:.0f}ms ({status}), 이후 {args.repeat}회 중앙값 {median:.0f}ms, 상태 {sorted({s for s, _ in rest})}")


if __name__ == "__main__":
    main()
