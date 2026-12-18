# 클라이언트(A) 연동 안내

배포 출력값을 Godot 클라이언트에 넣는 방법입니다. 값은 `sam deploy` 끝에 나오는 Outputs 에서 가져옵니다.

## 1. 로그인 (Cognito, SDK 없이 HTTPS 만으로)

모든 요청은 `POST https://cognito-idp.us-east-1.amazonaws.com/` 이고 헤더 두 개가 필요합니다.

```text
Content-Type: application/x-amz-json-1.1
X-Amz-Target: AWSCognitoIdentityProviderService.<동작>
```

| 동작 | 본문 | 비고 |
|---|---|---|
| `SignUp` | `{"ClientId":"<UserPoolClientId>","Username":"<email>","Password":"<pw>","UserAttributes":[{"Name":"email","Value":"<email>"},{"Name":"preferred_username","Value":"<닉네임>"}]}` | 메일로 6자리 코드가 옵니다 |
| `ConfirmSignUp` | `{"ClientId":"…","Username":"<email>","ConfirmationCode":"123456"}` | 이때 서버가 게임 계정(잔액 50)을 만듭니다 |
| `InitiateAuth` | `{"AuthFlow":"USER_PASSWORD_AUTH","ClientId":"…","AuthParameters":{"USERNAME":"<email>","PASSWORD":"<pw>"}}` | 응답 `AuthenticationResult.AccessToken`·`RefreshToken` |
| `InitiateAuth` (갱신) | `{"AuthFlow":"REFRESH_TOKEN_AUTH","ClientId":"…","AuthParameters":{"REFRESH_TOKEN":"…"}}` | 액세스 토큰은 60분, 갱신 토큰은 7일 |

비밀번호 규칙: 8자 이상, 소문자와 숫자 포함. 오류 응답은 `{"__type":"NotAuthorizedException","message":…}` 모양입니다.

액세스 토큰과 갱신 토큰은 Git 에 올라가는 파일에 저장하지 않습니다(`user://` 에만).

## 2. HTTP (`config/backend.cfg`)

```ini
[backend]
mode="online"
base_url="<RestApiUrl>"          ; 예: https://abcd1234.execute-api.us-east-1.amazonaws.com/dev
idempotency_header="Idempotency-Key"
auth_header="Authorization"
auth_token=""                    ; 로그인 뒤 코드에서 AccessToken 을 넣는다
wrap_lambda_event=false

[paths]
fish="/fish"
sell="/sell"
upgrade="/upgrade"
```

조회 API (B 의 Step 9.6·9.7, 2026-12-14 추가). 헤더는 `Authorization` 만 보내고 본문·쿼리·`Idempotency-Key` 는 보내지 않습니다(보내면 400).

| 경로 | 응답 `data` |
|---|---|
| `GET /me` | `{"balance":"50","inventory":{"catfish":"2"},"upgrades":{"rod":"0"}}` — 수량 0 은 빠짐. 사용자 없음 404, 낚싯대 없음 409 |
| `GET /ranking` | `{"ranking":[{"rank":1,"displayName":"해순","totalSalesRevenue":"150"}]}` — 누적 판매 수익 상위 10명, 동점은 같은 순위. 판매 직후 반영이 늦을 수 있음 |

B 의 Step 13 (2026-12-16 추가). 응답 모양은 B 의 `docs/api-contract.md`·`docs/handoff-client.md` 가 기준입니다.

| 경로 | 보내는 것 | 응답 `data` |
|---|---|---|
| `PUT /me/profile` | 본문 `{"look":0~7}`, `Idempotency-Key` 는 선택 | `{"look":"5"}` |
| `POST /dex/register` | 본문 `{"fishId":"…"}`, `Idempotency-Key` 필수 | `{"fishId":"…","registered":true}` |
| `GET /rankings/{kind}` | kind = `catches` `rare` `earnings` `rod` `dex`, 쿼리 `page`(0부터)·`size` | `{kind, page, size, total, entries:[{rank,name,look,value,me}], me:{rank,value}}` |
| `GET /policy` | 없음 | `{upgrades:{rod:[{previousState,nextState,cost,policyVersion}]}, market:{cycleSeconds,…}, initialBalance}` |

`GET /me` 응답에는 이제 `look`, `stats`, `dex` 도 들어 있습니다. 닉네임은 아직 서버에 저장하지 않습니다(가입 때 이름만 랭킹에 쓰임).

지금 클라이언트의 임시 경로·헤더와 같아서 주소와 토큰만 바꾸면 됩니다. 본문과 응답 봉투는 B 의 형식 그대로입니다.

| HTTP 상태 | `error_code` |
|---|---|
| 200 | 없음 (`ok: true`) |
| 400 | `invalid_input` |
| 401 | `authentication_required` (토큰 없음·만료 → 갱신 후 다시) |
| 404 | `resource_not_found` |
| 409 | `insufficient_balance`, `insufficient_inventory`, `data_conflict` |
| 429 | `fishing_cooldown` (낚시 간격 제한. 서버 값 `FishingCooldownMs`, 지금은 0 = 꺼짐. 켜기 전에 팀에 알림) |
| 503 | `temporarily_unavailable`, `commit_outcome_unknown`, `committed_response_unavailable` (같은 키로 재시도) |
| 500 | `internal_error` |

토큰이 없거나 틀리면 API Gateway 가 Lambda 전에 `401 {"message":"Unauthorized"}` 로 막습니다(B 봉투가 아님).

- CORS 허용 출처: 게임 주소 `https://fishing-game-dev-webbucket-hxtuusa4fevk.s3.ap-southeast-2.amazonaws.com` 와 로컬 확인용 `http://localhost:8765`, `http://127.0.0.1:8765` (템플릿 `HttpApi` 의 `AllowOrigins`, 발표 때 localhost 두 줄 삭제).
- 멱등성 결과는 B 코드가 만료 시각을 쓰지 않아 **기한 없이** 보관됩니다. 클라이언트가 24시간 뒤 버리는 것과 충돌하지 않습니다.
- 토큰 폐기(`RevokeToken`)는 앱 클라이언트 기본값(켜짐)입니다. API Gateway 접근 로그는 켜지 않았고 Lambda 는 쿼리스트링·토큰을 로그에 쓰지 않습니다.
- Cognito 기본 메일은 하루 약 50통까지입니다. 팀 시험에는 충분하고, 부하 테스트 계정은 관리자 API 로 만들어 메일을 쓰지 않습니다.

## 3. WebSocket (`[presence]`)

```ini
[presence]
url="<WebSocketUrl>"             ; 접속할 때 뒤에 ?token=<AccessToken> 을 붙인다
room="harbor-1"
```

토큰이 없거나 틀리면 접속 단계에서 403 으로 끊깁니다. 연결은 10분 동안 메시지가 없으면 끊기므로 움직이지 않을 때도 `{"type":"ping"}` 을 5분마다 보내 주세요(응답은 없습니다).

메시지는 클라이언트 README 「실시간(Lobby) 메시지 제안안」을 그대로 따릅니다. 서버가 정하는 것:

- `welcome.you.id` 등 플레이어 `id` 는 서버가 만든 12자리 값입니다.
- 이름은 `join.name` 을 쓰되 16자로 자르고, 비어 있으면 `낚시꾼xxxx` 입니다. 방은 `harbor-1` 만 받습니다.
- 시작 위치는 (600, 408) px — `harbor.json` 의 spawn 칸 중앙입니다.
- `move` 는 맵 범위(1600×1024) 안, `dir` 0~3, `moving` 은 bool 이어야 합니다. `state` 는 `idle charging casting waiting bite reeling caught` 중 하나.
- 같은 방에 `join` 을 다시 보내면(닉네임·외형 변경) 위치·방향·상태는 그대로 두고 이름·외형만 바꿉니다. 다른 사람에게는 `joined` 가 다시 갑니다(같은 `id`).
- 잘못된 메시지에는 `{"type":"error","code":"invalid_move" | "invalid_state" | "invalid_room" | "not_joined" | "unknown_type" | "invalid_message"}` 이 옵니다.

새로 추가한 서버 → 클라 메시지 (클라이언트에서 처리를 추가해야 함):

| 메시지 | 언제 |
|---|---|
| `{"type":"catch","id":"…","fishId":"…","eventId":"…"}` | 같은 방 누군가의 낚시 보상이 커밋된 뒤 (제안안과 같음, 본인 포함) |
| `{"type":"rare_catch","name":"…","fishId":"starlight_koi","eventId":"…"}` | 희귀어(`starlight_koi`, `golden_carp`)를 누가 낚으면 모든 접속자에게 |

`eventId` 는 같은 낚시 행동(같은 사용자·같은 `Idempotency-Key`)이면 재시도로 두 번 와도 같은 16자리 값입니다. 서버 `request_id` 는 재시도마다 바뀌어 중복 제거에 쓸 수 없어서 이 값을 넣었습니다. `(id, fishId)` 3초 규칙 대신 `eventId` 로 거르면 같은 물고기를 연속으로 낚아도 빠지지 않습니다.
| `{"type":"market","prices":{"branch":"1","catfish":"28",…}}` | 1분마다 새 시세. 값은 10진 문자열 |

## 4. 웹 내보내기

- 내보내기 프리셋의 「리소스가 아닌 파일 포함」에 `*.cfg, *.json` 추가 (클라이언트 README 8번).
- 내보낼 HTML 파일 이름을 `index.html` 로 합니다. 폴더째 C 에게 주면 `scripts/upload_web.py` 로 올립니다.
- **스레드 지원(Thread Support)을 끄고** 내보냅니다. Learner Lab 에서 CloudFront 를 쓸 수 없어 S3 에 바로 올리는데, 여기서는 스레드에 필요한 COOP/COEP 헤더를 붙일 수 없습니다.
- 게임 주소는 `https://fishing-game-dev-webbucket-hxtuusa4fevk.s3.ap-southeast-2.amazonaws.com/index.html` 입니다. **http 주소(s3-website)에서는 Godot 가 「Secure Context」 오류로 실행되지 않습니다.**
- 2026-12-13 오프라인 모드 웹 빌드를 올려 이 주소에서 실행되는 것을 확인했습니다.
