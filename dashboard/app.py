"""운영자 대시보드 (EC2 에서 실행). 게임 DB 를 읽기만 한다.

ALB 뒤의 여러 EC2 가 같은 페이지를 보여 준다. 어느 서버가 응답했는지(인스턴스 ID·가용영역)를
화면에 함께 표시해 로드밸런싱과 장애 대응(한 대가 꺼져도 다른 서버가 응답)을 눈으로 확인한다.

  GET /           대시보드 HTML (5초마다 /api/stats 갱신)
  GET /api/stats  JSON
  GET /health     ALB 상태 검사

환경 변수: GAME_TABLE, CONNECTIONS_TABLE, AWS_REGION, FISH_FILE(또는 FISH_JSON), PORT
Python 표준 라이브러리 + boto3 만 쓴다.
"""

import json
import os
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import boto3
from boto3.dynamodb.conditions import Key

REGION = os.environ.get("AWS_REGION", "us-east-1")
GAME_TABLE = os.environ["GAME_TABLE"]
CONNECTIONS_TABLE = os.environ["CONNECTIONS_TABLE"]
# [[id, 이름, 기준가, 희귀], ...]
if os.environ.get("FISH_FILE"):
    with open(os.environ["FISH_FILE"], encoding="utf-8") as _file:
        FISH = json.load(_file)
else:
    FISH = json.loads(os.environ.get("FISH_JSON", "[]"))
PORT = int(os.environ.get("PORT", "8080"))
CACHE_SEC = 3

_ddb = boto3.resource("dynamodb", region_name=REGION)
_game = _ddb.Table(GAME_TABLE)
_conns = _ddb.Table(CONNECTIONS_TABLE)
_cw = boto3.client("cloudwatch", region_name=REGION)


def _metadata() -> dict:
    """IMDSv2 로 이 서버의 인스턴스 ID 와 가용영역을 읽는다."""
    try:
        token_req = urllib.request.Request(
            "http://169.254.169.254/latest/api/token",
            method="PUT",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "300"},
        )
        token = urllib.request.urlopen(token_req, timeout=1).read().decode()

        def get(path: str) -> str:
            req = urllib.request.Request(
                f"http://169.254.169.254/latest/meta-data/{path}",
                headers={"X-aws-ec2-metadata-token": token},
            )
            return urllib.request.urlopen(req, timeout=1).read().decode()

        return {"instanceId": get("instance-id"), "az": get("placement/availability-zone")}
    except OSError:
        return {"instanceId": "local", "az": "-"}


SERVER = _metadata()
STARTED = time.time()


def _number(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _prices() -> list[dict]:
    rows = []
    for fish_id, name, base, rare in FISH:
        item = _game.get_item(Key={"PK": f"MARKET#{fish_id}", "SK": "QUOTE"}).get("Item") or {}
        price = _number(item.get("price"))
        rows.append({
            "fishId": fish_id, "name": name, "rare": rare, "base": base, "price": price,
            "change": round((price - base) * 100 / base, 1) if base else 0,
            "cycle": _number(item.get("cycle_id")),
        })
    return rows


def _ranking() -> list[dict]:
    items = _game.query(
        IndexName="SalesRevenueRankingIndex",
        KeyConditionExpression=Key("ranking_pk").eq("SALES#ALL_TIME"),
        ScanIndexForward=False,
        Limit=10,
    ).get("Items", [])
    return [
        {"rank": i, "name": item.get("display_name") or "낚시꾼", "revenue": _number(item.get("total_sales_revenue"))}
        for i, item in enumerate(items, 1)
    ]


def _online() -> dict:
    count, rooms, start = 0, {}, None
    while True:
        kwargs = {"ProjectionExpression": "room"}
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = _conns.scan(**kwargs)
        for item in page.get("Items", []):
            count += 1
            room = item.get("room") or "(입장 전)"
            rooms[room] = rooms.get(room, 0) + 1
        start = page.get("LastEvaluatedKey")
        if not start:
            return {"total": count, "rooms": rooms}


def _lambda_metrics() -> dict:
    """계정 전체 Lambda 호출·오류 수 (최근 15분, 1분 단위)."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=15)
    queries = [
        {"Id": name.lower(), "MetricStat": {"Metric": {"Namespace": "AWS/Lambda", "MetricName": name},
                                            "Period": 60, "Stat": "Sum"}}
        for name in ("Invocations", "Errors")
    ]
    data = _cw.get_metric_data(MetricDataQueries=queries, StartTime=start, EndTime=end)
    out = {}
    for result in data["MetricDataResults"]:
        points = sorted(zip(result["Timestamps"], result["Values"]))
        out[result["Id"]] = {"total": int(sum(v for _, v in points)), "series": [int(v) for _, v in points]}
    return out


_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None}


def stats() -> dict:
    with _lock:
        if _cache["data"] is not None and time.time() - _cache["at"] < CACHE_SEC:
            data = dict(_cache["data"])
        else:
            data = {"errors": []}
            for key, fn in (("prices", _prices), ("ranking", _ranking), ("online", _online), ("lambda", _lambda_metrics)):
                try:
                    data[key] = fn()
                except Exception as error:  # 하나가 실패해도 나머지는 보여 준다
                    data[key] = None
                    data["errors"].append(f"{key}: {type(error).__name__}")
            data["updatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            _cache.update(at=time.time(), data=data)
            data = dict(data)
    data["server"] = SERVER | {"uptimeSec": int(time.time() - STARTED)}
    return data


PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>물때 운영 대시보드</title>
<style>
body{font-family:system-ui,-apple-system,"Malgun Gothic",sans-serif;margin:0;background:#0f1b2a;color:#e6edf5}
header{padding:16px 24px;background:#16273b;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px}
h1{font-size:20px;margin:0}.srv{font-size:14px;padding:6px 10px;border-radius:6px;background:#244a6b}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px;padding:16px 24px}
section{background:#16273b;border-radius:10px;padding:14px 16px}h2{font-size:15px;margin:0 0 10px;color:#9fc3e6}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:4px 6px;text-align:right}td:first-child,th:first-child{text-align:left}
th{color:#8aa4bf;font-weight:500}.big{font-size:34px;font-weight:700}.up{color:#ff8a80}.down{color:#80cbc4}.rare{color:#ffd54f}
.muted{color:#8aa4bf;font-size:12px}.bar{display:inline-block;width:6px;margin-right:2px;background:#4f9be0;vertical-align:bottom}
.err{color:#ff8a80;font-size:12px}
</style></head><body>
<header><h1>물때 운영 대시보드</h1><div class="srv" id="srv">서버 확인 중…</div></header>
<main>
<section><h2>지금 접속자</h2><div class="big" id="online">-</div><div id="rooms" class="muted"></div></section>
<section><h2>Lambda 호출 (최근 15분, 계정 전체)</h2><div class="big" id="inv">-</div><div id="spark"></div>
<div class="muted">오류 <span id="errs">-</span>건</div></section>
<section style="grid-column:1/-1"><h2>실시간 시세 (1분마다 갱신)</h2>
<table><thead><tr><th>물고기</th><th>기준가</th><th>현재가</th><th>변동</th><th>주기</th></tr></thead><tbody id="prices"></tbody></table></section>
<section style="grid-column:1/-1"><h2>판매 수익 랭킹 TOP 10</h2>
<table><thead><tr><th>순위</th><th>이름</th><th>누적 수익</th></tr></thead><tbody id="rank"></tbody></table></section>
</main>
<p class="muted" style="padding:0 24px">갱신 <span id="upd">-</span> · 5초마다 자동 갱신 · <span class="err" id="e"></span></p>
<script>
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function tick(){
 try{
  const d=await (await fetch('/api/stats',{cache:'no-store'})).json();
  $('srv').textContent='응답한 서버: '+d.server.instanceId+' ('+d.server.az+')';
  if(d.online){$('online').textContent=d.online.total+'명';
   $('rooms').textContent=Object.entries(d.online.rooms).map(([r,n])=>r+' '+n+'명').join(' · ')||'접속자 없음';}
  if(d.lambda){$('inv').textContent=(d.lambda.invocations?.total??0).toLocaleString()+'회';
   $('errs').textContent=d.lambda.errors?.total??0;
   const s=d.lambda.invocations?.series||[];const m=Math.max(1,...s);
   $('spark').innerHTML=s.map(v=>'<span class="bar" style="height:'+Math.max(2,v/m*40)+'px"></span>').join('');}
  if(d.prices){$('prices').innerHTML=d.prices.map(p=>'<tr><td class="'+(p.rare?'rare':'')+'">'+esc(p.name)+'</td><td>'+p.base+'G</td><td>'+p.price+'G</td><td class="'+(p.change>0?'up':p.change<0?'down':'')+'">'+(p.change>0?'+':'')+p.change+'%</td><td>'+p.cycle+'</td></tr>').join('');}
  if(d.ranking){$('rank').innerHTML=d.ranking.length?d.ranking.map(r=>'<tr><td>'+r.rank+'</td><td>'+esc(r.name)+'</td><td>'+r.revenue.toLocaleString()+'G</td></tr>').join(''):'<tr><td colspan=3 class="muted">아직 판매 기록이 없습니다</td></tr>';}
  $('upd').textContent=new Date(d.updatedAt).toLocaleTimeString();$('e').textContent=(d.errors||[]).join(', ');
 }catch(err){$('e').textContent='불러오기 실패: '+err;}
}
tick();setInterval(tick,5000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "fishing-dashboard"

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._send(200, b"ok", "text/plain")
        elif path == "/api/stats":
            self._send(200, json.dumps(stats(), ensure_ascii=False).encode(), "application/json; charset=utf-8")
        elif path in ("/", "/index.html"):
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")

    def log_message(self, *args) -> None:  # 요청마다 로그를 남기지 않는다
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
