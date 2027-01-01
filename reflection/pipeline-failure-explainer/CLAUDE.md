# Pipeline failure explainer

Read PLAN.md before starting work. Work on one step at a time and stop at its check.

## How to work with me
- This is a learning project about the reflection pattern. I write `prompts.py`,
  `check.py`, `reflect.py` and `grade.py` myself. For those files, give hints, ask
  questions and review my code. Write them only if I ask you to.
- You may write everything else.
- Do not tell me the cause of a practice case unless I ask. I solve them first.
- Use plain language and spell out abbreviations the first time.

## Code rules
- Functional style: frozen dataclasses, pure functions, no classes with behaviour.
- Effects live only in `evidence.py`, `model.py` and `cli.py`. Pass them in as functions.
- Expected failures are return values, not exceptions.
- `uv run mypy --strict src` and `uv run pytest` must pass before a step is done.
- Tests never call the real model.
- Do not edit anything in `practice/`. The pipeline there is broken on purpose.

## Never
- Never put a true culprit, a case name or a case type into a prompt.
- Never add tool use, planning, extra agents or an agent framework.
- Never run `evaluate` without asking me first. It costs money.
