"""CloudWatch 지표를 발표용 PNG 로 저장한다 (콘솔 로그인 없이 API 로 그린다).
CloudWatch 이미지에는 한글 글꼴이 없어 제목은 영어로 쓴다.

  python scripts/capture_metrics.py --start 2026-12-18T08:00:00Z --end 2026-12-18T08:06:00Z --prefix load
"""

import argparse
import json
from pathlib import Path

import boto3


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--stage", default="dev")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "docs" / "captures"))
    args = parser.parse_args()
    cf = boto3.client("cloudformation", region_name=args.region)
    outputs = {o["OutputKey"]: o["OutputValue"]
               for o in cf.describe_stacks(StackName=f"fishing-game-{args.stage}")["Stacks"][0]["Outputs"]}
    rest = outputs["RestApiUrl"].split("//")[1].split(".")[0]
    ws = outputs["WebSocketUrl"].split("//")[1].split(".")[0]
    fn = lambda name: f"fishing-{name}-{args.stage}"  # noqa: E731
    charts = {
        "lambda-invocations": ("Lambda invocations / min", "Sum", [["AWS/Lambda", "Invocations", "FunctionName", fn(n), {"label": n}] for n in ("realtime", "fish", "market")]),
        "lambda-concurrency": ("Lambda concurrent executions (max)", "Maximum", [["AWS/Lambda", "ConcurrentExecutions", "FunctionName", fn(n), {"label": n}] for n in ("realtime", "fish")]),
        "lambda-duration": ("Lambda duration p95 (ms)", "p95", [["AWS/Lambda", "Duration", "FunctionName", fn(n), {"label": n}] for n in ("realtime", "fish")]),
        "lambda-errors": ("Lambda errors and throttles", "Sum", [["AWS/Lambda", m, "FunctionName", fn(n), {"label": f"{n} {m}"}] for n in ("realtime", "fish") for m in ("Errors", "Throttles")]),
        "api-requests": ("REST API requests, 4xx, 5xx / min", "Sum", [["AWS/ApiGateway", m, "ApiId", rest, "Stage", args.stage] for m in ("Count", "4xx", "5xx")]),
        "ws-messages": ("WebSocket messages / min", "Sum", [["AWS/ApiGateway", "MessageCount", "ApiId", ws, "Stage", args.stage]]),
        "ws-throttled": ("WebSocket client errors incl. 429 / min", "Sum", [["AWS/ApiGateway", "ClientError", "ApiId", ws, "Stage", args.stage]]),
    }
    cw = boto3.client("cloudwatch", region_name=args.region)
    for key, (title, stat, metrics) in charts.items():
        widget = {"title": title, "view": "timeSeries", "stat": stat, "period": 60, "region": args.region,
                  "start": args.start, "end": args.end, "timezone": "+0900", "width": 900, "height": 400,
                  "metrics": metrics, "yAxis": {"left": {"min": 0}}}
        png = cw.get_metric_widget_image(MetricWidget=json.dumps(widget))["MetricWidgetImage"]
        path = Path(args.out) / f"{args.prefix}-{key}.png"
        path.write_bytes(png)
        print(path.name, len(png))


if __name__ == "__main__":
    main()
