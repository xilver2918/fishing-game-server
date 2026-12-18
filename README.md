# fishing-game-server — 인프라·운영 (C 담당)

멀티플레이 낚시 게임의 AWS 인프라와 연동 코드입니다. AWS Academy Learner Lab(us-east-1)을 기준으로 합니다.

| 저장소 | 담당 | 내용 |
|---|---|---|
| [fishing-game-client](https://github.com/onestarluv/fishing-game-client) | A | Godot 클라이언트 |
| [fishing-game-backend](https://github.com/yohan-Park0713/fishing-game-backend) | B | 판정·판매·업그레이드·시세 Lambda, DynamoDB 설계 |
| **fishing-game-server** (이 저장소) | C | 배포, Cognito, API Gateway, 접속 관리·전체 알림, EventBridge, CloudWatch, 배포 자동화, 부하 테스트 |

## 아키텍처

```text
 브라우저 (Godot 웹 빌드)
   │ ① 게임 파일          ② 로그인              ③ 행동(HTTP)                 ④ 실시간(WebSocket)
   ▼                      ▼                     ▼                            ▼
 S3 (HTTPS 공개 읽기)  Cognito User Pool    HTTP API (JWT 권한 부여자)     WebSocket API ($connect 권한 부여자)
                          │ 가입 확인            │ POST /fish /sell /upgrade    │ join · move · state · ping
                          │                     │ GET /me /ranking /policy     │
                          │                     │ GET /rankings/{kind}         │
                          │                     │ PUT /me/profile              │
                          │                     │ POST /dex/register           │
                          ▼                     ▼                            ▼
                     user_init Lambda      entry.rest ──▶ B 핸들러        realtime.handler
                          │                     │   (runtime= 주입)          │
                          └──────────┬──────────┘                            │
                                     ▼                                       ▼
                          DynamoDB fishing-game (B 단일 테이블)    DynamoDB fishing-connections (C)
                                     ▲                                       │
       EventBridge rate(1 minute) ─▶ entry.market ──▶ B 시세 갱신 ──▶ 시세·희귀어·catch 방송
                                     
 CloudWatch: 로그 보관 14일, 오류 알람, 대시보드(fishing-game-<stage>)
```

B의 코드는 고치지 않습니다. B의 Lambda ZIP 위에 C의 `entry/`·`realtime/`·`config/`를 덧붙여 함수 ZIP 하나를 만들고, 7개 함수가 핸들러 이름만 다르게 씁니다.

| 함수 | 핸들러 | 하는 일 |
|---|---|---|
| fish / sell / upgrade | `entry.rest.*_handler` | Cognito `sub` → B의 `AuthenticatedUser`, B 핸들러를 `runtime=`으로 호출, 봉투 → HTTP 상태 코드 |
| me / ranking / policy | `entry.rest.profile_handler`, `ranking_handler`, `policy_handler` | 본문·쿼리 없는 GET 만 받아 B 의 읽기 핸들러에 `requestContext` 만 넘김. 정책은 `config/game.json` 에서 조립 |
| rankings | `entry.rest.rankings_handler` | 경로 `kind` 와 원본 쿼리 문자열만 B 에 넘김 |
| profile-update / dex-register | `entry.rest.profile_update_handler`, `dex_register_handler` | 외형 저장, 도감 등록 (본문 + `Idempotency-Key`) |
| market | `entry.market.lambda_handler` | 1분마다 물고기별 `refresh_market` (주기 = 현재 주기 + 1), 새 시세 전체 방송 |
| user-init | `entry.user_init.lambda_handler` | Cognito 가입 확인 직후 `USER#<sub>/META`, `UPG#rod` 생성 |
| ws-authorizer | `realtime.authorizer.lambda_handler` | `?token=` 의 Cognito 토큰 RS256 검증(표준 라이브러리만 사용) |
| realtime | `realtime.handler.lambda_handler` | 접속·종료, 방 입장, 위치·상태 전달 |

## 폴더

```text
template.yaml            SAM(CloudFormation) — 모든 AWS 리소스
config/game.json         물고기 가중치·기준가, 시세 정책, 신규 사용자 초기값, 강화 비용, 실시간 설정 (임시값)
src/entry/               B 연결: http.py(이벤트 변환), rest.py, market.py, users.py, user_init.py, settings.py
src/realtime/            WebSocket: protocol.py(메시지 검증), jwt.py, authorizer.py, store.py, broadcast.py, notify.py, handler.py
scripts/package.py       B 의 ZIP + src + config → build/function/
scripts/seed.py          첫 시세·강화 정책 넣기
scripts/upload_web.py    Godot 웹 빌드 → S3 웹사이트 버킷
loadtest/                users.py(테스트 계정·토큰), run.py(가상 플레이어)
.github/workflows/       deploy.yml (수동 실행)
docs/                    진행 계획, 클라이언트(A) 연동 안내
tests/                   unittest (AWS·B 코드 없이 실행)
```

## 배포

### 준비 (한 번)

- Python 3.13 (B 의 코드가 3.13 문법을 씁니다), [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html), AWS CLI
- Learner Lab 에서 **Start Lab** → **AWS Details** → **AWS CLI: Show** 의 내용을 `~/.aws/credentials` 의 `[default]` 에 붙여 넣습니다. 세션이 끝나면 다시 붙여 넣어야 합니다.

### 순서

```powershell
# 1) B 의 Lambda ZIP 만들기 (B 저장소에서)
cd ..\fishing-game-backend
py -3.13 -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m scripts.build_lambda

# 2) 함수 폴더 조립 (이 저장소에서)
cd ..\fishing-game-server
py -3.13 scripts\package.py --backend-zip ..\fishing-game-backend\dist\fishing-game-lambda.zip

# 3) 배포 (처음엔 변경 목록을 보여 주고 확인을 받습니다)
#    GSI 가 하나도 없는 테이블이면 한 번에 하나만 추가할 수 있어 두 번 나눈다:
#    sam deploy --parameter-overrides LeaderboardIndex=false   → 그다음 아래 sam deploy
sam deploy

# 4) 첫 시세·강화 정책
py -3.13 -m pip install -r requirements-dev.txt
py -3.13 scripts\seed.py --table fishing-game-dev
```

배포가 끝나면 출력값(`RestApiUrl`, `WebSocketUrl`, `UserPoolClientId`, `WebUrl` …)을 A 에게 전달합니다. 연결 방법은 [docs/client-guide.md](docs/client-guide.md) 에 있습니다.

GitHub Actions 로 배포하려면 저장소 Secrets 에 Learner Lab 의 `AWS_ACCESS_KEY_ID`·`AWS_SECRET_ACCESS_KEY`·`AWS_SESSION_TOKEN` 을 넣고 **Actions → deploy → Run workflow** 를 누릅니다. Lab 세션이 바뀔 때마다 세 값을 갱신해야 합니다.

### 지우기

Lab 크레딧을 아끼려면 발표 뒤 스택을 지웁니다. 웹 버킷은 비워야 지워집니다.

```powershell
sam delete --stack-name fishing-game-dev
```

## 테스트

```powershell
py -3.13 -m unittest discover -s tests -v
cfn-lint template.yaml
```

테스트는 AWS 와 B 의 코드 없이 돕니다: HTTP 이벤트 변환·상태 코드, Cognito 토큰 검증(서명·발급자·만료·클라이언트), 실시간 메시지 검증, 게임 설정 → B 시세 정책 변환.

## Learner Lab 에서 주의할 점

- **CloudFront 를 쓸 수 없습니다**(배포판·OAC·OAI·응답 헤더 정책 모두 AccessDenied). 그래서 웹은 S3 버킷을 공개 읽기로 두고 **HTTPS 주소(`https://<버킷>.s3.us-east-1.amazonaws.com/index.html`)** 로 엽니다. Godot 4 웹 빌드는 HTTP(s3-website 주소)에서는 실행되지 않습니다. 스레드 없이 내보냅니다.
- IAM 역할을 만들 수 없어 모든 함수가 `LabRole` 을 씁니다(`ExecutionRoleArn` 파라미터로 바꿀 수 있음). 권한을 함수별로 좁히는 대신 리소스 정책(EventBridge 만 시세 함수 호출, API Gateway 만 게임 함수 호출)으로 호출 경로를 막습니다.
- 계정 동시 실행 한도가 낮아 예약 동시성(Reserved concurrency)을 쓰지 않습니다.
- Cognito 기본 메일 발송은 하루 50통 한도입니다. 부하 테스트 계정은 `loadtest/users.py` 가 관리자 API 로 만듭니다.
- 세션이 끝나도 리소스는 남지만 Lab 크레딧이 줄어듭니다. EventBridge 가 1분마다 시세 Lambda 를 부르므로 쓰지 않을 때는 스택을 지우거나 규칙을 끕니다.

남은 일과 팀 합의가 필요한 항목은 [docs/plan.md](docs/plan.md) 에 있습니다.

## 다른 계정으로 옮기기 (Learner Lab → 개인 계정)

12/18 부터 개인 계정의 시드니(ap-southeast-2)에서 운영합니다. Learner Lab 이 아닌 계정에는 LabRole 이 없어 역할을 먼저 만듭니다.

1. `iam/execution-role.yaml` 을 스택 `fishing-iam-dev` 로 배포하고 출력값 `RoleArn` 을 확인합니다.
2. `sam deploy --parameter-overrides "StageName=dev ExecutionRoleArn=<RoleArn>"`
3. `python scripts/seed.py --table fishing-game-dev --region ap-southeast-2`
4. `python scripts/repoint_build.py --src <온라인 웹 빌드> --out <새 폴더> --region ap-southeast-2` 로 서버 주소만 바꾼 뒤 `scripts/upload_web.py` 로 올립니다.

다른 스크립트의 `--region` 기본값은 us-east-1 이므로 `--region ap-southeast-2` 를 붙입니다. 운영 대시보드(`scripts/dashboard.py`)는 기본값이 시드니이고, LabInstanceProfile 이 없으면 읽기 전용 역할을 만들어 씁니다. 켜 두면 시간당 약 $0.06 이 크레딧에서 빠지므로 시연 뒤 `down` 으로 지웁니다.
