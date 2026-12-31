# Question-to-query writer

Read `../PLAN.md` before starting work. Work on one step at a time and stop at its check.

## How to work with me
- This is a learning project about the reflection pattern. I write `prompts.py`,
  `reflect.py` and `grade.py` myself. For those files, give hints, ask questions and
  review my code. Write them only if I ask you to.
- You may write everything else.
- Use plain language and spell out abbreviations the first time.

## Code rules
- Functional style: frozen dataclasses, pure functions, no classes with behaviour.
- Effects live only in `database.py`, `model.py` and `cli.py`. Pass them in as functions.
- Expected failures are return values, not exceptions.
- `uv run mypy --strict src` and `uv run pytest` must pass before a step is done.
- Tests never call the real model.

## Never
- Never put a reference query or expected answer into a prompt.
- Never add tool use, planning, extra agents or an agent framework.
- Never run `evaluate` without asking me first. It costs money.
