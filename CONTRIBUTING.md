# Contributing

## 개발 환경

```bash
scripts/setup-hooks.sh                  # core.hooksPath = .githooks
uv sync
uv run pytest -n auto                   # 한컴 오피스가 있으면 한컴 판정도 한다
uv run ruff check .
```

테스트 코퍼스는 한컴 오피스로 만든 `tests/fixtures/hancom/`이다. 만들고 바꾸는 법은
[docs/hancom-fixtures.md](docs/hancom-fixtures.md)에 있다.

## 작업 방식

- `main` 브랜치에서 작업한다.
- 마일스톤마다 GitHub issue를 하나 열고, 마일스톤이 끝나면 닫는다.

## 커밋 메시지 규칙 (`.githooks/commit-msg`가 검사)

```
<type>(<scope>)?: <요약> (#이슈번호)

<본문 (선택)>

Closes #이슈번호   ← 마일스톤을 끝내는 커밋에만
```

- `type`: `feat` `fix` `docs` `test` `refactor` `perf` `build` `ci` `chore`
- `scope` 예: `hwp5`, `hwpx`, `cfb`, `model`, `api`
- 메시지 어딘가에 `#N` 이슈 참조가 있어야 한다.
- AI 도구의 attribution 줄(`Co-Authored-By: Claude …`, `Generated with Claude Code` 등)은 넣지 않는다. hook이 거부한다.
