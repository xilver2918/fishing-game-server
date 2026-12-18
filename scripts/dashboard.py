"""운영 대시보드 스택(EC2 + ALB + Auto Scaling) 만들기·지우기와 시연 도우미.

  python scripts/dashboard.py up        만들기(또는 갱신). 끝나면 주소를 보여 준다 (약 5분)
  python scripts/dashboard.py status    서버 목록과 ALB 상태 검사 결과
  python scripts/dashboard.py kill      서버 한 대를 강제로 끈다 (고가용성 시연)
  python scripts/dashboard.py load      ALB 에 요청을 보내 서버 수를 늘린다 (오토스케일링 시연)
  python scripts/dashboard.py down      지우기 (ALB 는 켜 두면 과금되므로 시연 뒤 꼭 실행)

게임 스택(fishing-game-<stage>)의 테이블 이름을 읽어 대시보드에 넘긴다. 기본 VPC 의 서로 다른 가용영역 서브넷 2개를 쓴다.
"""

import argparse
import base64
import gzip
import json
import random
import sys
import threading
import time
import urllib.request
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "dashboard" / "template.yaml"
APP = ROOT / "dashboard" / "app.py"
CONFIG = ROOT / "config" / "game.json"
PLACEHOLDER = "echo '__APP_GZ_B64__'"

FISH_NAMES = {
    "branch": "나뭇가지", "old_boot": "낡은 장화", "pale_chub": "피라미", "crucian_carp": "붕어",
    "mandarin_fish": "쏘가리", "catfish": "메기", "rainbow_trout": "무지개송어", "red_snapper": "참돔",
    "starlight_koi": "별빛 잉어", "golden_carp": "황금 잉어",
}


def _outputs(cfn, stack: str) -> dict:
    stack_info = cfn.describe_stacks(StackName=stack)["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in stack_info.get("Outputs", [])}


def _template_body() -> str:
    app = base64.b64encode(gzip.compress(APP.read_bytes(), mtime=0)).decode()
    body = TEMPLATE.read_text(encoding="utf-8")
    if body.count(PLACEHOLDER) != 1:
        raise SystemExit("template.yaml 의 앱 코드 자리를 찾지 못했습니다")
    return body.replace(PLACEHOLDER, f"echo '{app}'")


def _network(ec2) -> tuple[str, list[str]]:
    vpc = ec2.describe_vpcs(Filters=[{"Name": "is-default", "Values": ["true"]}])["Vpcs"][0]["VpcId"]
    subnets = ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc]}, {"Name": "default-for-az", "Values": ["true"]}])["Subnets"]
    by_az = {s["AvailabilityZone"]: s["SubnetId"] for s in subnets}
    chosen = [by_az[az] for az in sorted(by_az)[:2]]
    return vpc, chosen


def _fish_json() -> str:
    fish = json.loads(CONFIG.read_text(encoding="utf-8"))["fish"]
    rows = [[fid, FISH_NAMES.get(fid, fid), int(spec["base_price"]), bool(spec.get("rare"))] for fid, spec in fish.items()]
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def _has_lab_profile(session) -> bool:
    try:
        session.client("iam").get_instance_profile(InstanceProfileName="LabInstanceProfile")
        return True
    except ClientError as error:
        if error.response["Error"]["Code"] == "NoSuchEntity":
            return False
        raise


def up(args, session) -> None:
    cfn, ec2 = session.client("cloudformation"), session.client("ec2")
    game = _outputs(cfn, f"fishing-game-{args.stage}")
    vpc, subnets = _network(ec2)
    params = {
        "StageName": args.stage, "VpcId": vpc, "SubnetIds": ",".join(subnets),
        "GameTable": game["GameTableName"], "ConnectionsTable": game["ConnectionsTableName"],
        "FishJson": _fish_json(), "AllowedCidr": args.cidr,
        "CreateRole": "false" if _has_lab_profile(session) else "true",
    }
    kwargs = {
        "StackName": args.name, "TemplateBody": _template_body(), "Capabilities": ["CAPABILITY_IAM"],
        "Parameters": [{"ParameterKey": k, "ParameterValue": v} for k, v in params.items()],
    }
    try:
        cfn.describe_stacks(StackName=args.name)
        print(f"갱신: {args.name}")
        try:
            cfn.update_stack(**kwargs)
        except ClientError as error:
            if "No updates are to be performed" in str(error):
                print("바뀐 것이 없습니다")
            else:
                raise
        else:
            cfn.get_waiter("stack_update_complete").wait(StackName=args.name, WaiterConfig={"Delay": 15, "MaxAttempts": 80})
    except ClientError as error:
        if "does not exist" not in str(error):
            raise
        print(f"만들기: {args.name} (VPC {vpc}, 서브넷 {subnets})")
        cfn.create_stack(**kwargs, OnFailure="DELETE")
        cfn.get_waiter("stack_create_complete").wait(StackName=args.name, WaiterConfig={"Delay": 15, "MaxAttempts": 80})
    out = _outputs(cfn, args.name)
    print(f"대시보드: {out['DashboardUrl']}")
    print("EC2 가 앱을 설치하는 데 1~2분 더 걸릴 수 있습니다. `status` 로 healthy 를 확인하세요.")


def status(args, session) -> None:
    cfn, asg, elb = session.client("cloudformation"), session.client("autoscaling"), session.client("elbv2")
    out = _outputs(cfn, args.name)
    group = asg.describe_auto_scaling_groups(AutoScalingGroupNames=[out["AutoScalingGroupName"]])["AutoScalingGroups"][0]
    health = {
        t["Target"]["Id"]: t["TargetHealth"]["State"]
        for t in elb.describe_target_health(TargetGroupArn=out["TargetGroupArn"])["TargetHealthDescriptions"]
    }
    print(f"대시보드: {out['DashboardUrl']}")
    print(f"Auto Scaling: 원하는 {group['DesiredCapacity']}대 (최소 {group['MinSize']} · 최대 {group['MaxSize']})")
    for inst in sorted(group["Instances"], key=lambda i: i["AvailabilityZone"]):
        print(f"  {inst['InstanceId']}  {inst['AvailabilityZone']}  {inst['LifecycleState']:<12} ALB:{health.get(inst['InstanceId'], '-')}")
    for activity in asg.describe_scaling_activities(AutoScalingGroupName=group["AutoScalingGroupName"], MaxRecords=3)["Activities"]:
        print(f"  최근 활동: {activity['StartTime']:%H:%M:%S} {activity['Description']}")


def kill(args, session) -> None:
    cfn, asg, ec2 = session.client("cloudformation"), session.client("autoscaling"), session.client("ec2")
    out = _outputs(cfn, args.name)
    group = asg.describe_auto_scaling_groups(AutoScalingGroupNames=[out["AutoScalingGroupName"]])["AutoScalingGroups"][0]
    alive = [i for i in group["Instances"] if i["LifecycleState"] == "InService"]
    if not alive:
        raise SystemExit("켜져 있는 서버가 없습니다")
    victim = random.choice(alive)
    ec2.terminate_instances(InstanceIds=[victim["InstanceId"]])
    print(f"강제 종료: {victim['InstanceId']} ({victim['AvailabilityZone']})")
    print("대시보드를 새로고침하면 다른 서버가 응답하고, 1~3분 뒤 Auto Scaling 이 새 서버를 띄웁니다. `status` 로 확인하세요.")


def load(args, session) -> None:
    url = _outputs(session.client("cloudformation"), args.name)["DashboardUrl"] + "api/stats"
    stop = time.time() + args.minutes * 60
    counts = {"ok": 0, "fail": 0}
    lock = threading.Lock()

    def worker() -> None:
        while time.time() < stop:
            try:
                urllib.request.urlopen(url, timeout=5).read()
                key = "ok"
            except OSError:
                key = "fail"
            with lock:
                counts[key] += 1
            time.sleep(1 / args.rps * args.workers)

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(args.workers)]
    for thread in threads:
        thread.start()
    print(f"{args.minutes}분 동안 초당 약 {args.rps}회 요청 중… (`status` 로 서버 수 변화를 보세요)")
    while any(t.is_alive() for t in threads):
        time.sleep(15)
        print(f"  성공 {counts['ok']} · 실패 {counts['fail']}")


def down(args, session) -> None:
    cfn = session.client("cloudformation")
    cfn.delete_stack(StackName=args.name)
    print(f"지우는 중: {args.name}")
    cfn.get_waiter("stack_delete_complete").wait(StackName=args.name, WaiterConfig={"Delay": 15, "MaxAttempts": 80})
    print("삭제 완료")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["up", "status", "kill", "load", "down"])
    parser.add_argument("--stage", default="dev")
    parser.add_argument("--region", default="ap-southeast-2")
    parser.add_argument("--cidr", default="0.0.0.0/0", help="접속 허용 범위 (up)")
    parser.add_argument("--rps", type=float, default=20, help="초당 요청 수 (load)")
    parser.add_argument("--workers", type=int, default=10, help="동시 요청 수 (load)")
    parser.add_argument("--minutes", type=float, default=6, help="부하 시간 (load)")
    args = parser.parse_args(argv)
    args.name = f"fishing-dashboard-{args.stage}"
    session = boto3.Session(region_name=args.region)
    {"up": up, "status": status, "kill": kill, "load": load, "down": down}[args.command](args, session)
    return 0


if __name__ == "__main__":
    sys.exit(main())
