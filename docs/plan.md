# C 담당 계획과 진행 상황

기준일 2026-12-16. 분담표(`분담.txt`)의 C 항목별로 정리했습니다.

## 진행 상황

| 분담 항목 | 상태 | 위치 |
|---|---|---|
| S3·CloudFront 배포 | Learner Lab 이 CloudFront 를 막아 S3 공개 읽기 + HTTPS 주소로 변경. 오프라인 웹 빌드 업로드·실행 확인(12/13) | `template.yaml` WebBucket, `scripts/upload_web.py` |
| Cognito 로그인 | User Pool·공개 App Client, 가입 확인 트리거 | `template.yaml` UserPool, `src/entry/user_init.py` |
| API Gateway 구성 | HTTP API(JWT) 3개 경로, WebSocket API(토큰 권한 부여자) | `template.yaml`, `src/entry/rest.py`, `src/realtime/authorizer.py` |
| 접속 관리, 전체 알림 | 연결 테이블, 방 입장·이동·상태 전달, catch·rare_catch·market 방송 | `src/realtime/` |
| EventBridge, CloudWatch | 1분 주기 시세, 로그 보관, 오류 알람, 대시보드 | `template.yaml`, `src/entry/market.py` |
| 배포 자동화 | GitHub Actions 수동 배포 (B ZIP 빌드 → 조립 → sam deploy → seed) | `.github/workflows/deploy.yml` |
| 부하 테스트 | 테스트 계정 생성, 가상 플레이어 스크립트 | `loadtest/` |
| B 인계 (Step 12) | `GET /me`·`GET /ranking` 래퍼와 경로, 랭킹 GSI, 쿨다운 429, 시세 민감도 0.005. 로컬 확인 완료, **배포 대기** | `src/entry/rest.py`, `template.yaml` |
| B 인계 (Step 13) | `PUT /me/profile`·`POST /dex/register`·`GET /rankings/{kind}`·`GET /policy` 래퍼와 경로, `GameLeaderboardIndex`, CORS PUT, 정책 로더(`load_public_policy`). 12/16 배포·실서버 확인 완료 | `src/entry/rest.py`, `template.yaml` |
| A 요청 (online-setup.md 4절) | CORS 좁힘, 같은 방 재입장 위치 유지, catch `eventId`. 로컬 확인 완료, **배포 대기** | `template.yaml`, `src/realtime/` |
| 발표 아키텍처·비용 | 아직 | 아래 「발표 자료」 |

12/13 첫 배포와 실제 호출 시험(낚시·판매·강화·시세·WebSocket)을 마쳤습니다. 12/14 변경분은 Lab 을 켜고 다시 배포해야 합니다.

배포 기록: B `e6229a4` 를 `git archive` 로 꺼내 빌드한 ZIP. 18,172,517 bytes, SHA-256 `44a2cd0bb52ca168732d8a3d4b0a898d0598dc23264bc50c091618a95a829478` — B 가 `docs/handoff-infrastructure.md` 에 적은 값과 같음을 확인(12/16).

12/16 배포 완료: `LeaderboardIndex=false` 로 SalesRevenueRankingIndex(약 9분) → 기본값으로 GameLeaderboardIndex(약 6분). 실서버 자동 확인 27개 항목 통과(내 정보·외형·낚시·멱등성·eventId·도감·판매·정책·랭킹 6종·CORS·계정 분리), 로그 오류 0.
배포하며 고친 것: SAM 이 CORS 의 `!If` 를 잘못 변환해 적용되지 않던 문제(목록으로 변경), 닉네임 없는 계정의 공개 이름에 Cognito 내부 ID 앞부분이 쓰이던 문제(빈 이름 → 「낚시꾼」).

(참고) GSI 를 처음 둘 추가할 때는 두 번에 나눴습니다. DynamoDB 는 한 번의 배포에서 GSI 를 하나만 추가할 수 있습니다.
1. `sam deploy --parameter-overrides LeaderboardIndex=false` → SalesRevenueRankingIndex 만 추가, ACTIVE 확인
2. `sam deploy` → GameLeaderboardIndex 추가, ACTIVE 확인
3. `scripts/seed.py` 다시 실행(정책이 이미 있으면 그대로) 후 B 의 Step 14 체크리스트로 공동 확인

## 팀별 남은 일 (2026-12-17 기준)

기능 구현은 세 사람 모두 끝났습니다. 남은 것은 수치 확정, 코드 정리, 발표 준비입니다.

| 담당 | 끝난 것 | 남은 것 |
|---|---|---|
| A 게임 | 화면·연출·UI, 로그인, WebSocket, 새 기능 화면 연결, 웹 빌드 v3 | v2·v3 코드를 GitHub 에 푸시. `eventId` 중복 거르기(선택) |
| B 백엔드 | 판정·판매·강화·시세, 내 정보·외형·도감·랭킹·정책, DynamoDB 설계, 멱등성·트랜잭션 | 밸런스 수치 확정(지금은 `draft-1` 잠정값). `feature/admin-center` 브랜치 사용 여부 |
| C 인프라 | 배포, Cognito, API Gateway, 실시간 알림, EventBridge, CloudWatch, 실서버·화면 테스트 | 부하 테스트 실행, GitHub Actions 배포 실제 실행, 발표 C 파트(아키텍처·비용) |
| 공동 | | 낚시 쿨다운 사용 여부, 닉네임 변경의 랭킹 반영 여부, 발표 자료 분담 |

발표 직전 C 할 일: 테스트 데이터 정리 여부 결정, CORS 의 localhost 두 줄 삭제 후 배포, 당일 30분 전 Lab 켜고 로그인 확인(문제 시 `/offline/` 으로 시연).

## 다음 순서 (초기 계획, 1~4 완료)

1. ~~**Learner Lab 에서 첫 배포**~~ (완료, CloudFront 만 막혀 S3 웹사이트로 변경): `sam deploy` 가 통과하는지, 특히 Cognito 트리거·WebSocket 권한 부여자가 Lab 권한으로 만들어지는지 확인. 막히는 리소스가 있으면 기록하고 대체안을 정합니다.
2. **B 와 함께 실제 호출 시험**: Postman 이나 `curl` 로 가입 → 토큰 → `/fish` → `/sell` → `/upgrade` 를 돌려 보고 CloudWatch 로그 확인. B 의 체크리스트에 있는 Linux 콜드 스타트 import, `ALL_OLD` 반환, 타임아웃도 이때 확인합니다.
3. **A 에게 주소 전달**: `docs/client-guide.md` 대로 `backend.cfg` 를 `online` 으로 바꿔 붙여 보기. 로그인 화면(A)은 Cognito `InitiateAuth` 를 직접 호출합니다.
4. **웹 빌드 올리기**: A 의 Godot 웹 내보내기 → `upload_web.py` → S3 웹사이트 주소로 접속.
5. **부하 테스트**: 20명 → 50명으로 늘려 가며 `loadtest/run.py`, 같은 시간대의 대시보드 캡처.
6. **발표 자료**: 아키텍처 그림, 수업 내용과의 연결, 비용 추정.

## 팀 합의가 필요한 항목

C 코드에 임시값으로 넣어 두고 합의되면 바꿀 것들입니다.

| 항목 | 지금 C 가 쓰는 값 | 누구와 |
|---|---|---|
| 물고기 ID·가중치·기준가 | 클라이언트 `data/fish.json` 사본 (`config/game.json`) | A·B |
| 시세 정책 | 최저 기준가×0.5, 최고 ×2, 1마리당 기준가×0.5% 하락(B 시뮬레이션 잠정값), 회복률 0.1 | B |
| 낚시 쿨다운 | 0(꺼짐). B 제안 3000ms. A 화면의 429 처리 확인 뒤 `--parameter-overrides FishingCooldownMs=3000` | A·B |
| 랭킹 닉네임 | 가입 때 META 에 저장한 이름만 씀. Cognito 닉네임을 바꿔도 랭킹에는 반영 안 됨 | A·B |
| 시세 주기 번호 | 물고기별 `현재 주기 + 1`. 판매는 이 「열린 구간」에 쌓이고 시세 Lambda 가 닫음. 시계와 무관해서 빠진 주기가 없음 | B |
| 신규 사용자 초기값 | 잔액 50, 낚싯대 0단계 (클라이언트 목업과 같음) | A·B |
| 강화 비용 | 0→1: 50, 1→2: 150, 2→3: 400, 3→4: 1000, 4→5: 2500 (목업과 같음) | A·B |
| 낚시 보상 수량 | 항상 1마리 | B |
| REST 경로·헤더 | `POST /fish /sell /upgrade`, `Authorization`, `Idempotency-Key` (클라이언트 임시값과 같음) | A·B |
| HTTP 상태 코드 | 200 / 400 / 401 / 404 / 409(잔액·재고 부족, 충돌) / 503(재시도 대상) / 500 — 본문은 B 의 봉투 그대로 | A |
| 실시간 메시지 | 클라이언트 제안안 그대로 + 새로 `market`, `rare_catch` | A |
| 조회 API | `GET /me`, `GET /ranking`, `GET /rankings/{kind}`, `GET /policy`, `PUT /me/profile`, `POST /dex/register` 모두 연결 | A |
| 시세 주기 | `market_cycle_seconds: 60` = 템플릿 `rate(1 minute)` (테스트가 둘이 같은지 확인) | B |

## 알려진 한계

- **catch 알림 중복**: 낚시가 `commit_outcome_unknown` 뒤 같은 키로 재시도되면 두 번째 성공 응답에서도 알림이 나갈 수 있습니다. 결과(보상)는 B 의 멱등성으로 한 번만 지급되고, 알림에는 같은 `eventId` 가 붙어 클라이언트가 거를 수 있습니다.
- **move 비용**: 이동마다 연결 테이블 갱신 1회 + 방 조회 1회를 합니다. 수십 명까지는 괜찮고, 그 이상이면 위치 저장을 멈췄을 때만 하거나 방 목록을 함수 메모리에 짧게 캐시합니다.
- **전체 방송**: 연결 테이블 Scan 입니다. 발표 규모에서는 충분합니다.
- **LabRole**: 함수마다 최소 권한을 주지 못합니다. 발표 때 실제 서비스라면 함수별 역할을 둔다고 설명합니다(B 문서의 권한 후보 표 참고).

## 발표 자료 (C 파트) 메모

- 수업 내용과 연결: 09강 S3 정적 웹사이트를 그대로 활용(원래 CloudFront + HTTPS 계획이었으나 Learner Lab 권한 제한으로 변경 — 실서비스라면 CloudFront 로 HTTPS·캐시를 붙인다). 14·15강 고가용성(ELB·Auto Scaling) → 서버리스에서는 Lambda·API Gateway·DynamoDB 가 여러 AZ 에 걸쳐 자동 확장됨. 11강 VPC → 이 구성은 관리형 서비스만 써서 VPC 가 필요 없음(필요하면 VPC 엔드포인트).
- 비용: 요청 수 × 단가로 추정. 부하 테스트 결과(요청 수·메시지 수)로 1인당 시간당 비용을 계산해 EC2 상시 구동(t3.small 24시간)과 비교.
- 부하 테스트: 동시 접속 수별 p50/p95 지연, 오류율, Lambda 동시 실행 수 그래프.
