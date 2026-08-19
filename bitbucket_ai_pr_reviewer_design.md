# Bitbucket AI PR Reviewer 설계

**환경:** Bitbucket Free + Self-hosted Webhook + Claude Code/Codex CLI
**버전:** 1.0
**작성일:** 2026-08-19

## 1. 목표

Bitbucket Pipelines를 사용하지 않고 PR 리뷰와 승인을 자동화한다.

- 다른 팀원이 PR을 생성하면 AI가 자동으로 리뷰한다.
- AI reviewer는 **Claude Code 또는 Codex 중 하나만** 사용한다.
- 현재 구독 중인 서비스를 설정으로 선택한다.
- LLM API는 사용하지 않고 **구독형 CLI 인증**을 사용한다.
- AI가 `APPROVE`라고 판단하면 **사용자 본인 이름으로 즉시 Bitbucket PR을 승인**한다.
- AI가 문제를 발견하면 PR에 코멘트를 남기고 승인하지 않는다.
- 새 커밋마다 AI를 다시 호출하지 않는다.
- 사용자가 다시 확인해야 할 이벤트가 발생했을 때만 재리뷰한다.

### 비목표

- Claude와 Codex를 동시에 실행
- 두 모델의 다수결 또는 교차 검증
- 별도의 팀 공용 AI reviewer 계정 운영
- AI의 자동 merge
- Bitbucket Pipelines 사용
- 모든 push마다 즉시 전체 재리뷰

---

## 2. 전체 아키텍처

```text
Bitbucket Cloud
    │
    │ Webhook
    │ - PR created
    │ - PR updated / new commit
    │ - comment / reply
    ▼
Self-hosted AI Review Service
    ├── Webhook Receiver
    ├── Event Router
    ├── PR State Store
    ├── Git Workspace Manager
    ├── Reviewer Adapter
    │   ├── Claude Code CLI
    │   └── Codex CLI
    └── Bitbucket Client
        ├── Comment
        ├── Approve
        └── Unapprove
```

서비스는 항상 켜져 있는 사내 또는 개발 Linux 서버에서 실행한다.

Bitbucket Webhook이 이 서비스의 HTTPS endpoint를 직접 호출하므로 **Bitbucket Pipelines build minutes를 사용하지 않는다.**

---

## 3. 핵심 동작

### 최초 PR 생성

```text
다른 팀원이 PR 생성
    ↓
선택된 AI reviewer 실행
    ↓
APPROVE?
 ├─ Yes → 내 Bitbucket 계정으로 즉시 Approve
 └─ No  → 문제 코멘트 작성, Approve 안 함
```

사용자가 직접 만든 PR은 기본적으로 자동 리뷰하지 않는다.

### 새 커밋 push

새 커밋은 **즉시 재리뷰하지 않는다.**

```text
AI reviewed commit: A
        ↓
      APPROVE

commit B push
        ↓
AI 호출 안 함
current_head_sha = B
dirty = true
```

즉, 기존 리뷰 이후 코드가 바뀌었다는 사실만 저장한다.

### 재리뷰 트리거

다음 이벤트 중 하나가 발생하면 재리뷰한다.

1. PR에서 **사용자가 `@mention` 됨**
2. **사용자가 작성한 코멘트에 다른 팀원이 reply**
3. 사용자가 수동으로 `@review` 같은 명령 실행
4. 향후 선택적으로 추가한 안전장치가 발동

`reply`는 **사용자가 작성한 PR 코멘트 또는 inline comment의 thread에 다른 사용자가 답글을 다는 것**을 의미한다.

comment resolve 여부는 기본 재리뷰 트리거로 사용하지 않는다.

---

## 4. 재리뷰 흐름

```text
@mention / 내 comment에 reply / @review
        ↓
현재 PR HEAD 확인
        ↓
내 기존 Approval 취소
        ↓
git fetch
        ↓
last_reviewed_sha..HEAD 중심으로 AI 리뷰
        ↓
APPROVE?
 ├─ Yes → 다시 내 이름으로 Approve
 └─ No  → 문제 코멘트 작성
```

재리뷰가 시작되면 기존 approval을 먼저 취소한다.

이유는 해당 이벤트가 발생했다는 것 자체가 **"내가 다시 봐야 하는 상태"**라는 의미이기 때문이다.

AI 실행이나 서비스 오류가 발생하면 승인되지 않은 상태를 유지한다.

---

## 5. 리뷰 범위

### 최초 리뷰

destination branch와 PR branch의 merge-base부터 현재 HEAD까지 전체 PR 변경을 리뷰한다.

```text
merge-base(destination, HEAD)..HEAD
```

### 재리뷰

마지막 AI 리뷰 이후 변경분을 우선적으로 본다.

```text
last_reviewed_sha..HEAD
```

다만 AI가 판단을 위해 다음을 추가로 읽는 것은 허용한다.

- 변경된 함수 주변 코드
- 호출하는 코드
- 관련 테스트
- 설정 파일
- 전체 PR diff
- 필요 시 repository 내부의 다른 파일

즉, **diff-only reviewer로 제한하지 않는다.**

목표는 전체 PR을 매번 처음부터 읽는 비용은 줄이면서 코드 문맥을 충분히 확인하게 하는 것이다.

---

## 6. Reviewer 선택

Claude와 Codex를 동시에 실행하지 않는다.

`config/config.json`에서 reviewer와 model을 선택한다.

```json
{"reviewer": "claude", "model": "sonnet"}
```

또는:

```json
{"reviewer": "codex", "model": "gpt-5.6-terra"}
```

서비스는 리뷰를 시작할 때 설정과 prompt를 다시 읽으므로 재시작 없이 전환된다.

각 리뷰 기록에는 어떤 reviewer가 사용됐는지 저장한다.

---

## 7. Reviewer 인터페이스

두 CLI는 동일한 내부 인터페이스로 감싼다.

```python
class Reviewer(Protocol):
    def review(
        self,
        repo_path: Path,
        context: ReviewContext,
    ) -> ReviewResult:
        ...
```

구현:

```text
Reviewer
├── ClaudeReviewer
└── CodexReviewer
```

서비스의 나머지 로직은 어떤 AI가 선택되었는지 알 필요가 없다.

---

## 8. AI 판단 계약

AI의 설명 문장은 자유롭게 작성할 수 있지만, 최종 판단은 기계가 읽을 수 있는 형식으로 강제한다.

예:

```json
{
  "decision": "APPROVE",
  "summary": "No blocking issues found.",
  "issues": []
}
```

또는:

```json
{
  "decision": "REQUEST_CHANGES",
  "summary": "One blocking issue found.",
  "issues": [
    {
      "severity": "blocking",
      "path": "src/example.py",
      "line": 42,
      "message": "None이 전달될 경우 예외가 발생할 수 있음"
    }
  ]
}
```

### 승인 규칙

규칙은 의도적으로 단순하게 유지한다.

```text
AI decision == APPROVE
    ↓
Bitbucket Approve
```

별도의 deterministic quality gate는 두지 않는다.

두 번째 AI 확인도 하지 않는다.

---

## 9. PR에 표시되는 결과

### AI가 APPROVE

기본적으로 **코멘트를 남기지 않고 승인만 한다.**

PR 화면에는 사용자의 일반적인 approval처럼 보인다.

### AI가 REQUEST_CHANGES

발견한 문제를 PR comment 또는 inline comment로 남긴다.

```text
REQUEST_CHANGES
    ↓
문제 코멘트 작성
    ↓
승인하지 않음
```

### Warning

AI가 warning을 발견했지만 최종 판단이 `APPROVE`라면 승인한다.

warning을 PR에 표시할지는 설정으로 선택할 수 있다.

`config/config.json`의 `comment_on_approve`, `comment_warnings`, `inline_comments`로
출력 방식을 선택한다.

---

## 10. 사용자 계정으로 승인

별도의 `ai-reviewer` 계정을 만들지 않는다.

Bitbucket API 호출은 **사용자 본인의 인증 정보**를 사용한다.

따라서 다음 작업은 모두 사용자 이름으로 기록된다.

- PR comment
- inline comment
- Approve
- Unapprove

AI CLI에는 Bitbucket 인증 정보를 직접 넘기지 않는다.

```text
Claude/Codex
    │
    │ ReviewResult만 반환
    ▼
Review Service
    │
    ├── comment
    ├── approve
    └── unapprove
```

즉 AI는 판단만 하고, 실제 Bitbucket write 작업은 review service가 담당한다.

---

## 11. 상태 모델

3명 팀 규모에서는 SQLite 하나면 충분하다.

예:

```text
pr_state
├── workspace
├── repo_slug
├── repo_uuid
├── pr_id
├── author_account_id
├── last_reviewed_sha
├── current_head_sha
├── dirty
├── last_decision
├── approved_by_service
├── reviewer
├── last_reviewed_at
├── review_in_progress
└── pending_retrigger
```

### 주요 필드

#### `last_reviewed_sha`

AI가 마지막으로 실제 판정에 사용한 PR HEAD.

#### `current_head_sha`

현재 PR HEAD.

#### `dirty`

```text
current_head_sha != last_reviewed_sha
```

이면 `true`.

새 commit이 올라왔지만 아직 재리뷰하지 않았다는 의미다.

#### `approved_by_service`

review service가 사용자의 Bitbucket approval을 실행했는지 기록한다.

#### `pending_retrigger`

리뷰 진행 중에 mention/reply 등의 트리거가 다시 발생했을 때 즉시 두 번째 AI 프로세스를 실행하지 않고, 현재 리뷰가 끝난 뒤 필요한 경우 한 번 더 실행하기 위한 상태다.

---

## 12. Webhook 이벤트 처리

### PR 생성

```python
if pr.author_id != MY_ACCOUNT_ID:
    request_review(pr, reason="created")
```

### 새 커밋

```python
state.current_head_sha = event.head_sha
state.dirty = (
    state.current_head_sha != state.last_reviewed_sha
)

# AI review는 실행하지 않음
```

### 사용자 mention

comment 또는 reply에서 사용자의 Atlassian account ID가 mention되었는지 확인한다.

표시 이름 문자열보다 account ID/UUID 기반 판별을 사용한다.

서비스 자신이 작성한 자동 코멘트 때문에 재귀 호출되지 않도록 event actor를 검사한다.

### 사용자 코멘트에 reply

reply의 parent comment 작성자가 사용자라면 재리뷰한다.

단, 사용자가 자기 코멘트에 직접 reply한 경우는 재리뷰하지 않는다.

```python
if (
    event.is_reply
    and event.parent.author_id == MY_ACCOUNT_ID
    and event.actor_id != MY_ACCOUNT_ID
):
    request_review(pr, reason="reply-to-my-comment")
```

### 수동 재리뷰

예:

```text
@review
```

또는:

```text
/ai-review
```

기본적으로 사용자가 직접 작성한 명령만 허용한다.

---

## 13. 핵심 이벤트 라우팅

```python
def handle_event(event):
    pr = event.pr

    if pr.author_id == MY_ACCOUNT_ID:
        return

    if event.type == "pullrequest:created":
        request_review(pr, reason="created")
        return

    if event.has_new_head:
        mark_dirty(pr, event.head_sha)

    should_review = (
        event.mentions(MY_ACCOUNT_ID)
        or event.is_reply_to_comment_by(MY_ACCOUNT_ID)
        or event.is_manual_review_command_by(MY_ACCOUNT_ID)
    )

    if should_review:
        request_review(pr, reason=event.type)
```

---

## 14. 리뷰 실행

```python
def run_review(pr):
    with pr_lock(pr):
        head = bitbucket.get_pr_head(pr)

        if state.last_reviewed_sha:
            bitbucket.unapprove_if_approved_by_me(pr)

        workspace = git.prepare(pr)

        context = build_context(
            last_reviewed_sha=state.last_reviewed_sha,
            head=head,
        )

        result = reviewer.review(
            workspace,
            context,
        )

        # 리뷰 도중 코드가 바뀌었는지 확인
        latest_head = bitbucket.get_pr_head(pr)

        if latest_head != head:
            mark_dirty(pr, latest_head)
            return

        if result.decision == "APPROVE":
            bitbucket.approve(pr)
        else:
            bitbucket.post_issues(
                pr,
                result.issues,
            )

        save_review_result(
            pr=pr,
            reviewed_sha=head,
            result=result,
        )
```

---

## 15. Stale review 방지

AI 리뷰 중 새 commit이 push될 수 있다.

예:

```text
리뷰 시작: HEAD=A
        ↓
AI 리뷰 중
        ↓
새 commit B push
        ↓
AI APPROVE
```

이 결과를 그대로 승인하면 안 된다.

따라서 AI 결과를 적용하기 전에 현재 HEAD를 다시 조회한다.

```text
reviewed HEAD == current HEAD
```

일 때만 approve한다.

다르면:

```text
dirty = true
approve 하지 않음
```

기존 결과는 stale 결과로 버린다.

---

## 16. 동시성

PR 하나에 동시에 여러 리뷰를 실행하지 않는다.

```text
PR #123
    ↓
per-PR lock
```

리뷰 중에 추가 mention/reply가 들어오면:

```text
pending_retrigger = true
```

로 기록하고 현재 AI 실행을 끝낸다.

현재 리뷰가 끝난 뒤:

```text
HEAD 변경 또는 새로운 재리뷰 필요
    ↓
한 번 더 실행
```

여러 이벤트가 연속으로 들어와도 AI 프로세스를 여러 개 띄우지 않는다.

---

## 17. Idempotency

Webhook은 다음 상황이 발생할 수 있다고 가정한다.

- 같은 이벤트 중복 전달
- 이벤트 순서 변경
- 네트워크 재시도

가능하면 Bitbucket이 제공하는 event/request identifier를 저장한다.

없으면 주요 payload를 기반으로 event key를 만든다.

예:

```text
repo + pr_id + event_type + comment_id + head_sha
```

최근 처리한 event key를 일정 기간 저장하여 중복 처리를 막는다.

Approve/Unapprove 전에 현재 승인 상태도 확인한다.

---

## 18. Claude 실행

개념적으로 다음과 같이 실행한다.

```bash
claude -p "<review prompt>"
```

self-hosted service에서 구독 계정 인증을 유지한다.

예:

```env
CLAUDE_CODE_OAUTH_TOKEN=...
```

Reviewer adapter가:

1. repository working directory를 설정
2. review prompt 전달
3. 결과 수집
4. JSON 결과 검증
5. `ReviewResult`로 변환

한다.

---

## 19. Codex 실행

개념적으로:

```bash
codex exec "<review prompt>"
```

trusted self-hosted 환경에서 ChatGPT 구독 로그인 상태를 사용한다.

Reviewer adapter는 Claude와 동일하게 결과를 `ReviewResult`로 변환한다.

---

## 20. AI 실행 권한

AI reviewer는 코드 리뷰만 수행해야 한다.

기본 허용:

- repository 파일 읽기
- `git diff`
- `git log`
- 테스트 코드 읽기
- 관련 설정 읽기
- 필요 시 read-only 분석 명령

기본 금지:

- 코드 수정
- commit
- push
- branch 생성
- merge
- Bitbucket API 직접 호출
- Bitbucket credential 접근

가능하면 shell command allowlist 또는 sandbox를 적용한다.

---

## 21. Bitbucket 인증

예:

```env
BITBUCKET_EMAIL=...
BITBUCKET_API_TOKEN=...
BITBUCKET_MY_ACCOUNT_ID=...
```

필요한 작업:

- PR 조회
- PR HEAD 조회
- comment 조회
- comment 작성
- inline comment 작성
- Approve
- Unapprove

Merge는 이 서비스의 역할이 아니다.

가능하면 merge에 필요한 권한은 부여하지 않는다.

---

## 22. Webhook 보안

Webhook endpoint는 HTTPS만 사용한다.

추가 보호:

- webhook secret/signature 검증
- repository/workspace allowlist
- reverse proxy rate limit
- 충분히 긴 endpoint URL
- 사용자 판단은 account ID 기준
- payload size 제한
- 요청 timeout

예:

```text
allowed repositories:
- my-workspace/repo-a
- my-workspace/repo-b
```

등록되지 않은 repository의 이벤트는 즉시 무시한다.

---

## 23. Secret 관리

secret은 repository에 commit하지 않는다.

예:

```text
.env
secrets/
```

등을 사용할 수 있지만 실제 운영에서는 systemd environment, Docker secret, OS credential store 등을 권장한다.

특히 다음 credential은 AI subprocess environment에서 제거하는 편이 좋다.

```text
BITBUCKET_API_TOKEN
```

AI가 command injection 등의 이유로 environment를 읽더라도 Bitbucket write credential까지 얻지 못하도록 한다.

---

## 24. 실패 처리

### AI 실행 실패

```text
기존 approval이 이미 취소된 상태
    ↓
AI 실패
    ↓
approve 하지 않음
```

상태에 오류를 기록하고 종료한다.

### JSON parsing 실패

AI 응답이 규격을 따르지 않으면 자동 승인하지 않는다.

```text
invalid result → fail closed
```

### Bitbucket comment 실패

재시도 가능하게 기록한다.

### Approve 실패

AI 판단은 저장할 수 있지만 `approved_by_service=false`로 유지한다.

### Git fetch 실패

AI 리뷰를 시작하지 않는다.

---

## 25. 설정 예시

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

Bitbucket identity, 경로, timeout과 병렬 실행 수처럼 재시작이 필요한 값은 `.env`에 둔다.

---

## 26. 디렉터리 구조

```text
ai-pr-reviewer/
├── app/
│   ├── main.py
│   ├── events.py
│   ├── state.py
│   ├── review_service.py
│   ├── git_workspace.py
│   ├── bitbucket.py
│   └── reviewers/
│       ├── base.py
│       ├── claude.py
│       └── codex.py
│
├── config/
│   ├── config.json
│   └── review_prompt.md
│
├── data/
│   └── state.db
│
├── .env
└── docker-compose.yml
```

### 파일 역할

`main.py`
: HTTP webhook endpoint

`events.py`
: Bitbucket webhook payload parsing 및 trigger 판정

`state.py`
: SQLite 기반 PR 상태 관리

`review_service.py`
: review orchestration

`git_workspace.py`
: clone/fetch/worktree 관리

`bitbucket.py`
: comment, approve, unapprove 등 Bitbucket REST API wrapper

`reviewers/base.py`
: 공통 Reviewer interface

`reviewers/claude.py`
: Claude Code CLI adapter

`reviewers/codex.py`
: Codex CLI adapter

`config/config.json`
: reviewer, model, trigger 및 PR 출력 정책

`config/review_prompt.md`
: PR 제목·본문을 참고하고 checkout된 diff와 관련 코드를 검사하는 공통 review prompt

---

## 27. 선택적 안전장치

초기 버전에서는 없어도 된다.

운영하면서 필요할 경우 추가한다.

### 큰 변경 자동 재리뷰

승인 이후 변경량이 일정 기준을 넘으면 mention/reply가 없어도 재리뷰한다.

예:

```text
changed files >= 20
or
changed lines >= 500
```

임계치는 실제 팀 PR 크기를 보고 결정한다.

### 중요 파일 변경

다음 종류의 파일이 바뀌면 자동 재리뷰할 수 있다.

- dependency lockfile
- authentication/authorization
- CI/CD
- deployment
- database migration
- security-related configuration

### Repository별 enable

특정 repository만 자동 리뷰할 수 있다.

### Reviewer 일회성 override

향후 필요하면:

```text
@review claude
@review codex
```

처럼 해당 PR의 한 번의 리뷰만 reviewer를 바꾸는 기능을 추가할 수 있다.

기본 reviewer는 계속 `config/config.json` 설정을 따른다.

---

## 28. 구현 순서

### Phase 1 — 최소 동작

1. Bitbucket webhook receiver
2. payload logging
3. 사용자 account ID 식별
4. PR author 필터
5. SQLite PR 상태
6. Git clone/fetch
7. Reviewer 하나 구현
8. PR created → AI review
9. APPROVE → 사용자 이름으로 Approve
10. REQUEST_CHANGES → comment

이 단계에서 end-to-end 자동 리뷰가 동작한다.

### Phase 2 — 재리뷰

1. HEAD SHA 추적
2. push 시 `dirty=true`
3. 사용자 mention 감지
4. 사용자 comment reply 감지
5. 기존 approval unapprove
6. `last_reviewed_sha..HEAD` 리뷰
7. 재승인

### Phase 3 — 안정성

1. per-PR lock
2. webhook idempotency
3. stale HEAD 검증
4. pending retrigger
5. retry/error handling
6. timeout
7. structured logging

### Phase 4 — 두 번째 reviewer adapter

현재 사용하지 않는 provider도 adapter만 구현해 둔다.

```json
{"reviewer": "claude", "model": "sonnet"}
```

에서:

```json
{"reviewer": "codex", "model": "gpt-5.6-terra"}
```

로 바꾸는 것만으로 교체할 수 있게 한다.

---

## 29. 최종 정책 요약

```text
다른 팀원이 PR 생성
        ↓
Claude 또는 Codex 하나 실행
        ↓
AI decision
  ├─ APPROVE
  │     ↓
  │  내 이름으로 Approve
  │
  └─ REQUEST_CHANGES
        ↓
     문제 comment
```

이후 새 commit:

```text
push
 ↓
AI 호출 안 함
 ↓
dirty=true
```

다음 이벤트가 발생하면:

```text
- 내가 @mention 됨
- 내가 작성한 comment에 다른 팀원이 reply
- 내가 @review 실행
```

재리뷰:

```text
기존 내 Approval 취소
        ↓
last_reviewed_sha..HEAD 중심 리뷰
        ↓
APPROVE → 다시 승인
REQUEST_CHANGES → comment
```

추가 원칙:

- Claude와 Codex를 동시에 사용하지 않는다.
- reviewer는 설정으로 선택한다.
- AI가 `APPROVE`하면 별도 조건 없이 승인한다.
- merge는 자동화하지 않는다.
- AI에게 Bitbucket write credential을 주지 않는다.
- 리뷰 도중 HEAD가 변경되면 stale 결과로 승인하지 않는다.
- Bitbucket Pipelines는 사용하지 않는다.
