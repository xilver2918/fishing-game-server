"""가상 플레이어 N 명: WebSocket 접속·입장·이동을 계속 보내고, 몇 초마다 REST 로 낚시한다.

  pip install websockets
  python loadtest/run.py --rest <RestApiUrl> --ws <WebSocketUrl> --seconds 120

결과(지연 시간 분위수, 오류 수)를 출력하고 loadtest/results/ 에 JSON 으로 저장한다.
같은 시간대의 CloudWatch 대시보드를 함께 캡처해 발표 자료로 쓴다.
"""

import argparse
import asyncio
import json
import multiprocessing
import random
import statistics
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import websockets

HERE = Path(__file__).parent


class Stats:
    def __init__(self) -> None:
        self.latency: dict[str, list[float]] = {}
        self.counts: dict[str, int] = {}

    def add(self, name: str, ms: float | None = None) -> None:
        self.counts[name] = self.counts.get(name, 0) + 1
        if ms is not None:
            self.latency.setdefault(name, []).append(ms)

    def merge(self, other: "Stats") -> None:
        for name, n in other.counts.items():
            self.counts[name] = self.counts.get(name, 0) + n
        for name, values in other.latency.items():
            self.latency.setdefault(name, []).extend(values)

    def summary(self) -> dict:
        result = {"counts": self.counts, "latency_ms": {}}
        for name, values in self.latency.items():
            values = sorted(values)
            result["latency_ms"][name] = {
                "n": len(values),
                "p50": round(statistics.median(values), 1),
                "p95": round(values[int(len(values) * 0.95) - 1 if len(values) > 1 else 0], 1),
                "max": round(values[-1], 1),
            }
        return result


def rest_fish(base: str, token: str) -> tuple[int, float, dict]:
    request = urllib.request.Request(
        f"{base}/fish",
        data=b"{}",
        method="POST",
        headers={
            "Authorization": token,
            "Content-Type": "application/json",
            "Idempotency-Key": f"lt-{uuid.uuid4().hex}",
        },
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            body = json.loads(response.read())
            status = response.status
    except urllib.error.HTTPError as error:
        body = json.loads(error.read() or b"{}")
        status = error.code
    return status, (time.perf_counter() - started) * 1000, body


async def player(index: int, token: str, args, stats: Stats, stop: float) -> None:
    try:
        async with websockets.connect(f"{args.ws}?token={token}", open_timeout=10) as ws:
            sent_at = time.perf_counter()
            await ws.send(json.dumps({"type": "join", "room": args.room, "name": f"bot{index}", "look": index % 4}))
            while True:
                message = json.loads(await asyncio.wait_for(ws.recv(), 10))
                if message.get("type") == "welcome":
                    stats.add("ws_join", (time.perf_counter() - sent_at) * 1000)
                    break

            async def reader():
                async for raw in ws:
                    message = json.loads(raw)
                    # API Gateway 가 직접 보내는 오류(한도 초과 등)에는 type 이 없다.
                    stats.add(f"recv_{message['type']}" if "type" in message else f"gateway_{message.get('message', '?')}")

            reader_task = asyncio.create_task(reader())
            x, y = 600.0, 408.0
            next_fish = time.time() + random.uniform(1, args.fish_every)
            while time.time() < stop:
                x = min(1590.0, max(10.0, x + random.uniform(-8, 8)))
                y = min(1010.0, max(10.0, y + random.uniform(-8, 8)))
                await ws.send(json.dumps({"type": "move", "x": x, "y": y, "dir": random.randint(0, 3), "moving": True}))
                stats.add("sent_move")
                if time.time() >= next_fish:
                    status, ms, body = await asyncio.to_thread(rest_fish, args.rest, token)
                    stats.add(f"fish_{status}", ms)
                    next_fish = time.time() + args.fish_every
                await asyncio.sleep(1 / args.move_hz)
            reader_task.cancel()
    except Exception as error:  # noqa: BLE001
        stats.add(f"error_{type(error).__name__}")


async def run_shard(args, shard: list[tuple[int, str]]) -> Stats:
    stats = Stats()
    stop = time.time() + args.seconds
    await asyncio.gather(*(player(i, t, args, stats, stop) for i, t in shard))
    return stats


def shard_entry(args, shard: list[tuple[int, str]]) -> Stats:
    return asyncio.run(run_shard(args, shard))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rest", required=True)
    parser.add_argument("--ws", required=True)
    parser.add_argument("--room", default="harbor-1")
    parser.add_argument("--players", type=int, default=20)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--move-hz", type=float, default=5)
    parser.add_argument("--fish-every", type=float, default=8)
    parser.add_argument("--procs", type=int, default=5, help="나눠 돌릴 프로세스 수")
    args = parser.parse_args(argv)

    tokens = json.loads((HERE / "tokens.json").read_text(encoding="utf-8"))[: args.players]
    players = list(enumerate(tokens))
    shards = [players[i :: args.procs] for i in range(min(args.procs, len(players)))]
    stats = Stats()
    # 수신량이 많아 한 프로세스로는 측정하는 PC 가 먼저 막힌다. 나눠서 돌리고 합친다.
    with multiprocessing.Pool(len(shards)) as pool:
        for part in pool.starmap(shard_entry, [(args, shard) for shard in shards]):
            stats.merge(part)
    summary = stats.summary() | {"players": len(tokens), "seconds": args.seconds, "move_hz": args.move_hz}
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / f"run-{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
