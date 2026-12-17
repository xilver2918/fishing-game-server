"""백업·복원 시연 (DynamoDB 시점 복구, S3 버전 관리).

게임 데이터 (테스트 계정 하나로만 시연한다):
  python scripts/restore_demo.py show    --email <테스트 계정 메일>   지금 저장된 잔액·물고기·낚싯대
  python scripts/restore_demo.py delete  --email <...> --yes          그 계정의 게임 데이터를 지운다 (사고 재현)
  python scripts/restore_demo.py restore --email <...> --time <삭제 전 시각, ISO 예: 2026-12-17T19:05:00+09:00>
      시점 복구로 그 시각의 테이블을 새로 만들고(약 10~20분), 그 계정 항목만 원래 테이블로 되돌린 뒤 임시 테이블을 지운다.

게임 웹 파일:
  python scripts/restore_demo.py web-delete --yes    index.html 을 지운다 (게임 주소가 안 열림)
  python scripts/restore_demo.py web-restore         삭제 표시를 지워 이전 버전으로 되돌린다 (다시 열림)

전체 테이블을 되돌리지 않고 한 계정만 되돌려, 시연하는 동안 다른 사람의 데이터는 건드리지 않는다.
"""

import argparse
import sys
import time
from datetime import datetime

import boto3
from boto3.dynamodb.conditions import Key

STACK = "fishing-game-{stage}"


def _outputs(session, stage: str) -> dict:
    stack = session.client("cloudformation").describe_stacks(StackName=STACK.format(stage=stage))["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in stack.get("Outputs", [])}


def _user_pk(session, out: dict, email: str) -> str:
    user = session.client("cognito-idp").admin_get_user(UserPoolId=out["UserPoolId"], Username=email)
    sub = next(a["Value"] for a in user["UserAttributes"] if a["Name"] == "sub")
    return f"USER#{sub}"


def _items(table, pk: str) -> list[dict]:
    items, start = [], None
    while True:
        kwargs = {"KeyConditionExpression": Key("PK").eq(pk), "ConsistentRead": True}
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = table.query(**kwargs)
        items += page.get("Items", [])
        start = page.get("LastEvaluatedKey")
        if not start:
            return items


def _summary(items: list[dict]) -> str:
    meta = next((i for i in items if i["SK"] == "META"), None)
    fish = {i["SK"][5:]: int(i.get("quantity", 0)) for i in items if i["SK"].startswith("FISH#")}
    rod = next((int(i.get("state", 0)) for i in items if i["SK"] == "UPG#rod"), None)
    if meta is None:
        return f"게임 데이터 없음 (항목 {len(items)}개)"
    return f"잔액 {int(meta.get('balance', 0))}G · 낚싯대 {rod}단계 · 물고기 {fish or '없음'} · 항목 {len(items)}개"


def show(args, session) -> None:
    out = _outputs(session, args.stage)
    table = session.resource("dynamodb").Table(out["GameTableName"])
    pk = _user_pk(session, out, args.email)
    print(f"[{datetime.now():%H:%M:%S}] {args.email}: {_summary(_items(table, pk))}")


def delete(args, session) -> None:
    if not args.yes:
        raise SystemExit("--yes 를 붙여야 지웁니다 (테스트 계정만 쓰세요)")
    out = _outputs(session, args.stage)
    table = session.resource("dynamodb").Table(out["GameTableName"])
    pk = _user_pk(session, out, args.email)
    items = _items(table, pk)
    print(f"삭제 직전 시각(복원에 쓰세요): {datetime.now().astimezone().isoformat(timespec='seconds')}")
    print(f"지우기 전: {_summary(items)}")
    time.sleep(2)
    with table.batch_writer() as batch:
        for item in items:
            batch.delete_item(Key={"PK": item["PK"], "SK": item["SK"]})
    print(f"지운 뒤: {_summary(_items(table, pk))}")


def restore(args, session) -> None:
    out = _outputs(session, args.stage)
    source = out["GameTableName"]
    when = datetime.fromisoformat(args.time)
    temp = f"{source}-restore-{int(time.time())}"
    ddb = session.client("dynamodb")
    pk = _user_pk(session, out, args.email)
    print(f"시점 복구 시작: {source} @ {when.isoformat()} → 임시 테이블 {temp}")
    ddb.restore_table_to_point_in_time(
        SourceTableName=source, TargetTableName=temp, RestoreDateTime=when, BillingModeOverride="PAY_PER_REQUEST",
    )
    started = time.time()
    while True:
        status = ddb.describe_table(TableName=temp)["Table"]["TableStatus"]
        print(f"  {int(time.time() - started)}초 · {status}")
        if status == "ACTIVE":
            break
        time.sleep(30)
    resource = session.resource("dynamodb")
    items = _items(resource.Table(temp), pk)
    print(f"그 시각의 데이터: {_summary(items)}")
    with resource.Table(source).batch_writer() as batch:
        for item in items:
            batch.put_item(Item=item)
    print(f"원래 테이블에 되돌림: {_summary(_items(resource.Table(source), pk))}")
    if args.keep:
        print(f"임시 테이블을 남겼습니다: {temp} (직접 지우세요)")
    else:
        ddb.delete_table(TableName=temp)
        print(f"임시 테이블 삭제: {temp}")


def web_delete(args, session) -> None:
    if not args.yes:
        raise SystemExit("--yes 를 붙여야 지웁니다 (게임 주소가 잠시 안 열립니다)")
    bucket = _outputs(session, args.stage)["WebBucketName"]
    session.client("s3").delete_object(Bucket=bucket, Key="index.html")
    print(f"index.html 삭제 (삭제 표시만 남고 이전 버전은 보관됨). 게임 주소를 열면 오류가 납니다.")


def web_restore(args, session) -> None:
    bucket = _outputs(session, args.stage)["WebBucketName"]
    s3 = session.client("s3")
    markers = [m for m in s3.list_object_versions(Bucket=bucket, Prefix="index.html").get("DeleteMarkers", [])
               if m["Key"] == "index.html" and m["IsLatest"]]
    if not markers:
        print("index.html 이 지워져 있지 않습니다")
        return
    s3.delete_object(Bucket=bucket, Key="index.html", VersionId=markers[0]["VersionId"])
    print("삭제 표시를 지워 이전 버전으로 되돌렸습니다. 게임 주소가 다시 열립니다.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["show", "delete", "restore", "web-delete", "web-restore"])
    parser.add_argument("--stage", default="dev")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--email")
    parser.add_argument("--time", help="복원할 시각 (ISO 8601, 시간대 포함)")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--keep", action="store_true", help="임시 복원 테이블을 지우지 않는다")
    args = parser.parse_args(argv)
    if args.command in ("show", "delete", "restore") and not args.email:
        parser.error("--email 이 필요합니다")
    if args.command == "restore" and not args.time:
        parser.error("--time 이 필요합니다")
    session = boto3.Session(region_name=args.region)
    handlers = {"show": show, "delete": delete, "restore": restore, "web-delete": web_delete, "web-restore": web_restore}
    handlers[args.command](args, session)
    return 0


if __name__ == "__main__":
    sys.exit(main())
