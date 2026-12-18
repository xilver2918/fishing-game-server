"""자동 롤백 시연. 게임 스택은 건드리지 않고 작은 별도 스택으로 보여 준다.

v1 함수를 배포 → v2 로 바꾸면서 일부러 실패하는 리소스를 함께 배포 → CloudFormation 이 v1 로 되돌리는지 확인 → 스택 삭제.
  python scripts/rollback_demo.py
"""

import json
import time

import boto3
from botocore.exceptions import WaiterError

STACK = "fishing-rollback-demo"


def template(version: str, broken: bool) -> str:
    resources = {"Fn": {"Type": "AWS::Lambda::Function", "Properties": {
        "FunctionName": STACK, "Runtime": "python3.13", "Handler": "index.handler",
        "Role": {"Fn::Sub": "arn:aws:iam::${AWS::AccountId}:role/LabRole"},
        "Code": {"ZipFile": f"def handler(event, context):\n    return '{version}'\n"}}}}
    if broken:  # 함수를 v2 로 바꾼 다음에 실패하게 해서, 이미 바뀐 것까지 되돌리는지 본다
        resources["Broken"] = {"Type": "AWS::Lambda::Permission", "DependsOn": "Fn", "Properties": {
            "Action": "lambda:InvokeFunction", "FunctionName": "fishing-no-such-function", "Principal": "events.amazonaws.com"}}
    return json.dumps({"Resources": resources})


def main() -> None:
    cf = boto3.client("cloudformation", region_name="us-east-1")
    fn = boto3.client("lambda", region_name="us-east-1")
    call = lambda: json.loads(fn.invoke(FunctionName=STACK)["Payload"].read())  # noqa: E731
    fast = {"Delay": 3, "MaxAttempts": 100}
    cf.create_stack(StackName=STACK, TemplateBody=template("v1", False))
    try:
        cf.get_waiter("stack_create_complete").wait(StackName=STACK, WaiterConfig=fast)
        print("1) v1 배포 완료, 함수 응답:", call())
        started = time.time()
        cf.update_stack(StackName=STACK, TemplateBody=template("v2", True))
        print("2) 잘못된 v2 배포 시작")
        try:
            cf.get_waiter("stack_update_complete").wait(StackName=STACK, WaiterConfig=fast)
        except WaiterError:
            pass
        while (status := cf.describe_stacks(StackName=STACK)["Stacks"][0]["StackStatus"]).endswith("IN_PROGRESS"):
            time.sleep(2)
        print(f"3) 결과: {status} ({time.time() - started:.0f}초), 함수 응답: {call()}")
        for e in reversed(cf.describe_stack_events(StackName=STACK)["StackEvents"]):
            if e["Timestamp"].timestamp() >= started - 2:
                print(f"   {e['Timestamp']:%H:%M:%S} {e['LogicalResourceId']:22} {e['ResourceStatus']:36} {e.get('ResourceStatusReason', '')[:90]}")
    finally:
        cf.delete_stack(StackName=STACK)
        cf.get_waiter("stack_delete_complete").wait(StackName=STACK, WaiterConfig=fast)
        print("4) 시연 스택 삭제 완료")


if __name__ == "__main__":
    main()
