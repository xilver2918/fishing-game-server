"""과부하 차단 시험: 짧은 시간에 요청을 몰아 보내 API Gateway 한도(초당 100, 순간 200)를 넘으면 429 로 막는지 본다.

읽기 전용 GET /policy 만 부른다. 끝난 뒤 정상 속도 요청이 다시 200 인지 확인한다.
  python loadtest/burst.py --rest <RestApiUrl>
"""

import argparse
import collections
import http.client
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rest", required=True)
    parser.add_argument("--threads", type=int, default=80)
    parser.add_argument("--seconds", type=float, default=10)
    args = parser.parse_args()
    url = urlsplit(args.rest)
    token = json.loads(Path(__file__).with_name("tokens.json").read_text(encoding="utf-8"))[0]
    headers = {"Authorization": f"Bearer {token}"}
    counts, per_second, lock = collections.Counter(), collections.defaultdict(collections.Counter), threading.Lock()
    ready = threading.Barrier(args.threads + 1)

    def worker() -> None:
        conn = http.client.HTTPSConnection(url.netloc, timeout=15)
        conn.connect()
        ready.wait()
        while (elapsed := time.perf_counter() - begin[0]) < args.seconds:
            try:
                conn.request("GET", url.path + "/policy", headers=headers)
                response = conn.getresponse()
                response.read()
                status = response.status
            except OSError as error:
                status = type(error).__name__
                conn.close()
            with lock:
                counts[status] += 1
                per_second[int(elapsed)][status] += 1

    begin = [0.0]
    threads = [threading.Thread(target=worker) for _ in range(args.threads)]
    for thread in threads:
        thread.start()
    begin[0] = time.perf_counter()
    ready.wait()
    for thread in threads:
        thread.join()
    print(f"{args.seconds:.0f}초 동안 {sum(counts.values())}회 (초당 {sum(counts.values()) / args.seconds:.0f}):", dict(counts))
    for second in sorted(per_second):
        print(f"  {second}초: {dict(per_second[second])}")
    time.sleep(3)
    after = collections.Counter()
    conn = http.client.HTTPSConnection(url.netloc, timeout=15)
    for _ in range(10):
        conn.request("GET", url.path + "/policy", headers=headers)
        response = conn.getresponse()
        response.read()
        after[response.status] += 1
    print("3초 뒤 정상 속도 10회:", dict(after))


if __name__ == "__main__":
    main()
