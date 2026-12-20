---
name: git-flow
description: 이 레포에서 코드를 구현·수정할 때 따르는 git flow. GitHub 이슈 → origin/develop에서 딴 브랜치 → .claude/worktrees/ 아래 worktree → develop 대상 PR → 자체 리뷰까지 하고, 머지·릴리스는 owner가 시킬 때만 한다. hotfix 절차 포함.
---

# git-flow

## 규칙

- `<N>`은 이슈 번호, `<slug>`는 영어 소문자·숫자와 `-`로 쓴다.
- 1~6단계는 매번 순서대로 한다. 7단계(머지)는 owner가 시킬 때만, 8단계(정리)는 머지된 뒤에만 한다.
- **PR은 만들기까지만 하고 머지하지 않는다.** 머지·릴리스는 owner의 이번 메시지가 그 PR 번호의 머지(릴리스는 릴리스 자체)를 시킬 때만 한다. 모호하면 한 줄로 묻는다.
- `main`·`develop`에 직접 push하지 않는다. 이 레포에는 막아 주는 훅이 없으니 push 전에 브랜치 이름을 확인한다.
- 레포 루트 체크아웃에서는 커밋하지 않는다. 작업은 worktree에서만 한다.
- 큰 구조 변경은 착수 전에 설계를 owner에게 확인받는다.

## 1. 이슈
기존 이슈가 있으면 그 번호를 쓴다(`gh issue list --label status:pending`). 없으면 새로 만든다.
```sh
gh issue create --label status:pending --title "<무엇을 바꾸나>" --body "<왜 · 범위 · 완료 기준>"
```

## 2. 착수: 브랜치·worktree·wip
브랜치 종류는 `feat`·`fix`·`refactor`·`chore` 중 하나다. 이름은 `<종류>/<N>-<slug>`다.
```sh
BR=feat/<N>-<slug>; WT="$(git rev-parse --show-toplevel)/.claude/worktrees/${BR//\//-}"
git fetch origin develop && git worktree add --no-track -b "$BR" "$WT" origin/develop
cd "$WT"
gh issue edit <N> --add-label status:wip --remove-label status:pending
```
이후 명령의 `$BR`·`$WT`는 위 값을 쓴다(셸이 바뀌면 다시 정의한다).

## 3. 구현·커밋
- worktree 안에서 작업하고, 자기 파일만 경로로 `git add`해 커밋한다(`git add -A`·`.` 금지).
- `./gate`는 dev-standards 린터와 Python·JS 문법 검사를 돌린다. dev-standards가 `~/dev-standards`에 없으면 `DEV_STANDARDS=<경로>`로 알려 준다.

## 4. PR
gate가 통과하는지 **종료 코드로** 확인하고 push한다.
```sh
cd "$WT" && ./gate && git push -u origin "$BR"
gh pr create --base develop --head "$BR" --title "<종류>: <한 줄>" --body "Closes #<N>

<무엇을 · 왜 · 어떻게 확인했나>"
```
PR을 만든 직후 바로 5단계로 간다.

## 5. 자체 리뷰 (PR 생성 직후, 매번)
구현한 세션의 맥락에 묶이지 않도록 **새 서브에이전트**에게 맡긴다. Agent 도구로 `model: "opus"`, `effort: "high"`, `run_in_background: false`를 지정하고(포크 금지), 프롬프트에는 결론이 아니라 재료만 준다 — PR 번호·URL, 이슈 번호와 완료 기준, worktree 절대경로(`$WT`), 그리고 아래 판단 기준.

**서브에이전트에게 줄 판단 기준**
- `gh pr view <PR> --json title,body`와 `gh pr diff <PR>`로 변경 내용을 본다. 필요하면 `$WT`에서 주변 코드와 CLAUDE.md·dev-standards 규칙을 대조한다. 코드는 고치지 않는다.
- 정확성 버그, 규칙 위반, 이슈 완료 기준 누락만 본다. 취향 지적은 빼고, 항목마다 근거(파일:줄)를 단다.
- 각 항목을 **확실한 결함**과 **논의할 점**으로 나눈다. 아무것도 못 찾았으면 그렇다고 적는다.

**리뷰 결과 처리 (메인 세션)**
- 리뷰 단계에서는 아무것도 고치지 않는다. PR URL → 확실한 결함(근거와 고칠 방법) → 논의할 점(선택지·추천안) 순으로 owner에게 보고하고 멈춘다.
- owner가 답하면 6단계로 반영한다.

## 6. 리뷰 반영
같은 worktree에서 커밋하고 push한다. develop과 충돌하면 합친다.
```sh
cd "$WT" && git fetch origin develop && git merge origin/develop
```

## 7. 머지 — owner가 시킬 때만
gate를 develop과 합친 상태에서 다시 돌린 뒤 squash 머지한다. 실패하면 머지하지 않고 보고한다.
```sh
cd "$WT" && git fetch origin develop && git merge origin/develop && ./gate && git push origin "$BR"
gh pr merge <PR번호> --squash
gh issue edit <N> --add-label status:implemented --remove-label status:wip
```

## 8. 정리 (PR이 머지된 뒤)
커밋하지 않은 변경과 push하지 않은 커밋이 없는지 먼저 확인한다. 레포 루트에서 돌린다.
```sh
gh pr view "$BR" --json state -q .state
git worktree remove "$WT" && git branch -D "$BR" && git push origin --delete "$BR"
```
첫 줄이 `MERGED`일 때만 둘째 줄을 돌린다. squash 머지라 `-d`는 실패하므로 `-D`를 쓴다.

## hotfix
owner가 "hotfix"라고 한 수정만 해당한다. 브랜치를 `origin/main`에서 따고 PR을 `main` 대상으로 만드는 것만 다르다. 머지된 뒤 `main`을 `develop`에 합치는 PR을 따로 만든다.

## develop → main 릴리스 — owner가 시킬 때만
```sh
gh pr create --base main --head develop --title "release: <날짜>" --body "<포함된 이슈>"
gh pr merge <PR번호> --merge
```
squash하지 않는다. 머지 뒤 포함된 이슈를 닫는다. `develop`은 지우지 않는다.
