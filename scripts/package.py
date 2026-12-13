"""배포 폴더 build/function/ 을 만든다: B 의 Lambda ZIP + C 의 src/ + config/.

  python scripts/package.py --backend-zip ../fishing-game-backend/dist/fishing-game-lambda.zip

B 의 ZIP 은 B 저장소에서 `python -m scripts.build_lambda` (Python 3.13) 로 만든다.
SHA-256 을 넘기면 압축을 풀기 전에 대조한다(B 의 문서 권고).
"""

import argparse
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "function"
OWN_PACKAGES = ("entry", "realtime")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_extract(archive: zipfile.ZipFile, target: Path) -> None:
    root = target.resolve()
    for member in archive.infolist():
        destination = (target / member.filename).resolve()
        if not destination.is_relative_to(root):
            raise SystemExit(f"unsafe path in zip: {member.filename}")
    archive.extractall(target)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend-zip", type=Path, required=True)
    parser.add_argument("--sha256", help="B 가 알려 준 ZIP 해시")
    args = parser.parse_args(argv)

    zip_path = args.backend_zip.resolve()
    actual = sha256(zip_path)
    if args.sha256 and actual != args.sha256.lower():
        print(f"SHA-256 불일치: {actual}", file=sys.stderr)
        return 1

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as archive:
        if "fishing_game/__init__.py" not in archive.namelist():
            print("B 의 ZIP 이 아닙니다 (fishing_game/ 없음)", file=sys.stderr)
            return 1
        safe_extract(archive, OUT)

    for name in OWN_PACKAGES:
        if (OUT / name).exists():
            print(f"이름 충돌: B 의 ZIP 에 {name}/ 이 있습니다", file=sys.stderr)
            return 1
        shutil.copytree(ROOT / "src" / name, OUT / name, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", OUT / "config")

    print(f"backend zip sha256={actual}")
    print(f"built {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
