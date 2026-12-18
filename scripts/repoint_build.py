"""다른 AWS 계정·지역으로 옮길 때, A 의 온라인 웹 빌드에서 서버 주소만 바꾼 사본을 만든다.

Godot 4 의 index.pck 안에 있는 config/deploy.cfg 를 스택 출력값으로 새로 쓴다. 게임 코드·에셋은 그대로다.
  python scripts/repoint_build.py --src <웹 빌드 폴더> --out <새 폴더> --region ap-southeast-2
"""

import argparse
import hashlib
import re
import shutil
import struct
from pathlib import Path

import boto3

TARGET = "config/deploy.cfg"


def replace_file(pack: bytes, content: bytes) -> bytes:
    """TARGET 의 내용을 바꾼다. 새 내용은 목록(디렉터리) 바로 앞에 넣고 목록의 위치·크기·해시를 고친다."""
    if pack[:4] != b"GDPC":
        raise SystemExit("Godot pck 가 아닙니다")
    version, *_, flags = struct.unpack_from("<5I", pack, 4)
    if version not in (3, 4) or flags & 1:
        raise SystemExit(f"지원하지 않는 pck (버전 {version}, 플래그 {flags})")
    base, directory = struct.unpack_from("<QQ", pack, 24)
    body = pack[:directory]
    body += b"\0" * (-(len(body) - base) % 32)
    start = len(body)
    body += content
    body += b"\0" * (-(len(body) - base) % 32)
    listing = bytearray(pack[directory:])
    count, = struct.unpack_from("<I", listing, 0)
    pos, found = 4, 0
    for _ in range(count):
        length, = struct.unpack_from("<I", listing, pos)
        name = bytes(listing[pos + 4:pos + 4 + length]).rstrip(b"\0").decode()
        pos += 4 + length
        if name.removeprefix("res://") == TARGET:
            struct.pack_into("<QQ16s", listing, pos, start - base, len(content), hashlib.md5(content).digest())
            found += 1
        pos += 36
    if found != 1:
        raise SystemExit(f"{TARGET} 를 찾지 못했습니다. 온라인 빌드인지 확인하세요.")
    out = bytearray(body) + listing
    struct.pack_into("<Q", out, 32, len(body))
    return bytes(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--stage", default="dev")
    parser.add_argument("--region", default="us-east-1")
    args = parser.parse_args()
    stack = boto3.client("cloudformation", region_name=args.region).describe_stacks(
        StackName=f"fishing-game-{args.stage}")["Stacks"][0]
    out = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
    config = (f'[backend]\nmode="online"\nbase_url="{out["RestApiUrl"]}"\n\n'
              f'[auth]\nregion="{args.region}"\nclient_id="{out["UserPoolClientId"]}"\n\n'
              f'[presence]\nurl="{out["WebSocketUrl"]}"\n').encode()
    shutil.copytree(args.src, args.out)
    pck = args.out / "index.pck"
    pck.write_bytes(replace_file(pck.read_bytes(), config))
    html = args.out / "index.html"
    text, n = re.subn(r'("index\.pck":)\d+', rf"\g<1>{pck.stat().st_size}", html.read_text(encoding="utf-8"))
    if n != 1:
        raise SystemExit("index.html 의 pck 크기를 고치지 못했습니다")
    html.write_text(text, encoding="utf-8", newline="\n")
    print(config.decode())
    print("만든 폴더:", args.out, "pck", pck.stat().st_size)


if __name__ == "__main__":
    main()
