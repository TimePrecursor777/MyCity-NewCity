# Working rules for this repo

## Token efficiency (user's standing instructions)
- Don't repeat what has already been said unless asked.
- Only message the user for a problem, a question, or a permission; otherwise work silently and send a notification when long jobs finish.
- Default model: Sonnet, medium effort (`.claude/settings.json`); use high effort only when genuinely needed.
- Compact the session at 300k tokens (`autoCompactWindow` in `.claude/settings.json`).
- Turn any repetitive task into a program. Index of helper programs: `scripts/README.md`.

## Project notes
- Never force-push; use a new branch instead. Work branch: `hamilton-calibration`.
- Run one heavy job (calibration/benchmark) at a time.
- Tests: `python -m pytest -q`.
