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

## 릴리스

1. `src/pyhangeul/__init__.py`의 `__version__`을 올리고 커밋한다(`pyproject.toml`은 여기서 읽는다).
2. `main`의 CI가 통과하면 같은 버전의 태그를 푸시한다: `git tag v0.1.0 && git push origin v0.1.0`.
3. `.github/workflows/release.yml`이 태그와 버전이 같은지 보고, sdist와 휠을 빌드해 Python 3.11–3.14에서
   sdist의 테스트를 돌린 뒤 PyPI에 올린다. 토큰은 없다: PyPI의 Trusted Publisher(저장소
   `k2sebeom/pyhangeul`, 워크플로 `release.yml`, 환경 `pypi`)로 올린다.
