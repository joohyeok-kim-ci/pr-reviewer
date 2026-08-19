# AI PR Reviewer

Bitbucket Cloud webhook을 받아 Claude Code 또는 Codex CLI 하나로 PR을 검토하고,
판정이 `APPROVE`일 때 인증된 사용자 계정으로 승인하는 self-hosted 서비스다.

## 동작 범위

- 모든 허용 workspace에서 내가 reviewer로 지정될 때 최초 전체 PR 리뷰
- `pullrequest:push`: HEAD와 `dirty`만 갱신하고 AI를 호출하지 않음
- 내 account ID mention, 내 코멘트에 대한 reply, 내가 작성한 `@review`: 재리뷰
- 재리뷰 전 기존 내 approval 취소
- 리뷰 중 HEAD가 바뀌면 결과 폐기 및 미승인 유지
- webhook request UUID 중복 제거와 PR별 단일 실행
- AI subprocess에서 Bitbucket credential 제거

자동 merge와 Bitbucket Pipelines는 사용하지 않는다.

## 준비

Python 3.12와 시스템 `git`, 그리고 선택할 CLI가 필요하다. CLI 로그인은 서비스를
실행할 OS 사용자로 먼저 완료한다.

```bash
codex login
# 또는
claude
```

프로젝트 설치:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env
```

`.env`에 다음 필수 값을 설정한다.

- `BITBUCKET_NETRC_PATH`: 기본값 `~/.netrc`
- `BITBUCKET_NETRC_MACHINE`: 기본값 `api.bitbucket.org`
- `BITBUCKET_MY_ACCOUNT_ID`: 승인자로 기록될 사용자 account ID
- `BITBUCKET_WEBHOOK_SECRET`: Bitbucket webhook secret
- `ALLOWED_WORKSPACES`: 쉼표로 구분한 workspace slug

API token에는 repository 읽기와 pull request 읽기/쓰기 권한만 부여한다. Merge를
수행하는 API는 코드에 없지만, 저장소 권한 자체도 필요한 최소 범위로 제한한다.
서비스는 `.netrc`의 다음 항목을 REST API와 Git 인증에 사용하며 token을 `.env`에
복사하지 않는다.

```netrc
machine api.bitbucket.org
  login <Atlassian 이메일>
password <API token>
```

## 리뷰 설정

`config/config.json`에서 reviewer, model, 리뷰 조건과 출력 방식을 설정한다.

```json
{
  "reviewer": "codex",
  "model": "gpt-5.6-terra",
  "review_on_reviewer_assigned": true,
  "review_on_my_mention": true,
  "review_on_reply_to_my_comment": true,
  "allow_manual_review": true,
  "manual_review_command": "@review",
  "comment_on_approve": true,
  "comment_warnings": false,
  "inline_comments": true
}
```

`reviewer`는 `codex` 또는 `claude`다. `model`은 선택한 CLI의 `--model`로 전달하며,
Claude Sonnet은 `"model": "sonnet"`으로 선택한다. 생략하면 CLI 기본값을 사용한다. 공통 review prompt는
`config/review_prompt.md`에 둔다. prompt에는 PR 제목과 본문도 신뢰하지 않는 참고 정보로
전달되며, diff는 checkout된 저장소에서 CLI가 직접 확인한다. 서비스는 리뷰가 시작될 때 두 파일을 읽으므로 저장 후
restart나 image rebuild 없이 다음 리뷰부터 변경 내용이 적용된다. 이미 진행 중인
리뷰는 시작할 때 읽은 설정을 끝까지 사용한다.

## 실행

```bash
set -a
. ./.env
set +a
.venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

TLS와 rate limit은 nginx/Caddy 같은 reverse proxy에서 적용하고 외부 URL을
`https://<host>/webhooks/bitbucket`으로 연결한다. Bitbucket webhook에는 secret을
설정하고 다음 이벤트를 선택한다.

- Pull request created
- Pull request pushed
- Pull request updated
- Pull request comment created
- Pull request comment updated

확인:

```bash
curl http://127.0.0.1:8000/healthz
```

## Docker Compose

이미지는 두 CLI를 설치하지만 `config/config.json`에서 선택한 하나만 실행한다.

```bash
cp .env.example .env
export HOST_UID="$(id -u)"
export HOST_GID="$(id -g)"
mkdir -p data workspaces .runtime/codex .runtime/claude
docker compose build
docker compose run --rm reviewer codex login --device-auth
# Claude를 선택하면: docker compose run --rm reviewer claude
docker compose up -d
```

Compose는 host의 `~/.netrc`를 read-only로 마운트한다. `HOST_UID`와 `HOST_GID`를
host 사용자 값으로 설정해야 권한이 `600`인 `.netrc`와 CLI 로그인 상태를 읽을 수
있다. `config/`도 read-only로 마운트한다. CLI 로그인 상태는
`.runtime/`, SQLite는 `data/`, clone은 `workspaces/`에 유지된다. 운영에서는 8000
포트를 직접 공개하지 말고 TLS reverse proxy 뒤에 둔다.

## 테스트

```bash
.venv/bin/pytest -q
```

테스트는 AI나 Bitbucket에 접속하지 않고 승인, 변경 요청, push dirty 처리, 재리뷰,
stale HEAD, webhook 서명과 중복 전달을 검증한다.

## 실패 정책

CLI 실패, timeout, JSON 계약 위반, git fetch 실패, stale HEAD, Bitbucket 오류는 모두
자동 승인하지 않는다. 마지막 오류는 `pr_state.last_error`에 기록된다. 승인 뒤 DB
저장처럼 외부 write와 로컬 트랜잭션 사이의 장애는 운영 로그를 확인해 수동으로
조정해야 한다.
