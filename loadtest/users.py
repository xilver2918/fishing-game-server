"""부하 테스트용 Cognito 사용자를 만들고 토큰을 tokens.json 에 저장한다 (Git 제외).

  python loadtest/users.py --pool <UserPoolId> --client <UserPoolClientId> --count 30

비밀번호는 실행마다 무작위로 만들고 파일에 남기지 않는다. 토큰은 1시간 뒤 만료된다.
"""

import argparse
import json
import secrets
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

OUT = Path(__file__).with_name("tokens.json")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", required=True)
    parser.add_argument("--client", required=True)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--prefix", default="loadtest")
    parser.add_argument("--region", default="us-east-1")
    args = parser.parse_args(argv)

    idp = boto3.client("cognito-idp", region_name=args.region)
    tokens = []
    for i in range(args.count):
        email = f"{args.prefix}+{i:03d}@example.com"
        password = "Lt-" + secrets.token_urlsafe(16) + "9a"
        try:
            idp.admin_create_user(
                UserPoolId=args.pool,
                Username=email,
                UserAttributes=[{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}],
                MessageAction="SUPPRESS",
            )
        except ClientError as error:
            if error.response["Error"]["Code"] != "UsernameExistsException":
                raise
        idp.admin_set_user_password(UserPoolId=args.pool, Username=email, Password=password, Permanent=True)
        auth = idp.initiate_auth(
            ClientId=args.client,
            AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": email, "PASSWORD": password},
        )["AuthenticationResult"]
        tokens.append(auth["AccessToken"])
        print(f"ready {email}")
    OUT.write_text(json.dumps(tokens), encoding="utf-8")
    print(f"saved {len(tokens)} tokens -> {OUT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
