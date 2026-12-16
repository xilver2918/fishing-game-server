"""Godot 웹 내보내기 폴더를 S3 웹사이트 버킷에 올린다. (CloudFront 를 쓰는 계정이면 --distribution 으로 캐시도 비운다.)

  python scripts/upload_web.py --dir ../fishing-game-client/export/web --bucket <WebBucketName>
"""

import argparse
import mimetypes
import time
from pathlib import Path

import boto3

TYPES = {
    ".wasm": "application/wasm",
    ".pck": "application/octet-stream",
    ".js": "text/javascript",
    ".html": "text/html; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".json": "application/json",
}
# index.html 과 엔진 진입 파일은 자주 바뀌므로 캐시를 짧게 둔다.
SHORT_CACHE = {".html", ".js", ".pck", ".wasm"}
# Godot 편집기용 파일과 압축 파일은 올리지 않는다.
SKIP_SUFFIXES = {".import", ".zip"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--prefix", default="", help="버킷 안 하위 폴더. 예: offline (예비 오프라인 빌드)")
    parser.add_argument("--distribution")
    parser.add_argument("--region", default="us-east-1")
    args = parser.parse_args(argv)

    root = args.dir.resolve()
    if not (root / "index.html").is_file():
        raise SystemExit(f"{root} 에 index.html 이 없습니다. Godot 내보내기 파일 이름을 index.html 로 하세요.")
    s3 = boto3.client("s3", region_name=args.region)
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() not in SKIP_SUFFIXES)
    for path in files:
        key = path.relative_to(root).as_posix()
        if args.prefix.strip("/"):
            key = f"{args.prefix.strip('/')}/{key}"
        suffix = path.suffix.lower()
        content_type = TYPES.get(suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        cache = "no-cache" if suffix in SHORT_CACHE else "public, max-age=86400"
        s3.upload_file(str(path), args.bucket, key, ExtraArgs={"ContentType": content_type, "CacheControl": cache})
        print(f"uploaded {key} ({content_type})")

    if args.distribution:
        cloudfront = boto3.client("cloudfront")
        cloudfront.create_invalidation(
            DistributionId=args.distribution,
            InvalidationBatch={"Paths": {"Quantity": 1, "Items": ["/*"]}, "CallerReference": str(time.time())},
        )
        print("cloudfront invalidation requested")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
