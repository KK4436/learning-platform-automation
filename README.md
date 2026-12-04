# Learning-Platform Automation (Windows)

> A Windows desktop tool that automates the tedious part of online courses: video progress points and chapter quizzes — with the engineering that went into making it *not* guess.

> **Scope note.** Built for personal study workflows on my own account. It does not do reading, discussion, homework, or exams. Use and risks are the user's.

## What it actually does

| Capability | How |
|---|---|
| Skip finished work | Two independent signals: directory-page checkmarks **and** the server-side `playTime`, so a half-watched section is not treated as done |
| Speed up playback | Drives the page's own `playbackRate` — the player believes 2×, the wall clock sees 8–16× |
| Back off automatically | Watches for progress regressions of even **1 second** and steps down a quarter each time, parking at the last known-safe rate |
| Answer quizzes | Screenshot → OCR → question text → a LLM API → click the matching option → submit → read the score back |
| Refuse to guess | If the model is not confident, the question is **left unsubmitted** rather than risking a lower score |
| Multi-course | Enumerates every course on the account, lets you pick several, runs them in order |
| Resume anywhere | Start from section N; everything before it is left untouched |

## Engineering highlights

```text
cxq/
  browser.py    Playwright driving the system Edge (no bundled Chromium)
  video.py      playbackRate control + the regression watchdog
  ocr.py        screen capture → text (system OCR language pack)
  webbrain.py   LLM client: prompt building, answer parsing, confidence gate
  quiz.py       option matching, submit, score read-back
  qbank.py      local question bank + cache
  session.py    login/session persistence
  gui.py        Tkinter front-end
  runner.py     per-course orchestration
  trace.py      structured run log (what was attempted, what was skipped and why)
```

Design decisions worth naming:

- **Never trust one signal.** "Is this section finished?" is answered by the DOM *and* the API value; disagreement means "treat as unfinished".
- **Adaptive degradation beats tuning.** Instead of one hardcoded "safe speed", the watchdog treats any progress rollback as evidence and lowers the rate — the tool finds the ceiling per course instead of shipping a guess.
- **Idempotent by construction.** Every decision is recorded in `trace.py`'s log, so a re-run skips exactly what was done and nothing more.
- **Packaging is part of the product.** PyInstaller spec ships a single `exe` so a non-technical user does not install Python.
- **The GUI is thin on purpose.** It collects three inputs (account, courses, start section) and shows progress; all logic stays in the library, which is testable headless.

## Quick start

```bash
pip install playwright requests pillow
playwright install msedge      # or rely on the system Edge
python -m cxq gui
```

The answer pipeline needs an LLM API key (the free GLM-4-Flash tier works). Configuration lives in `cxq/config.py`; nothing is committed.

## Limits

- Windows only (Edge + system OCR language pack)
- Videos and chapter quizzes only — no reading, discussion, homework, proctored exams
- Single account at a time; no parallel sessions

## What I took away

Playback-rate manipulation, DOM/API disagreement handling, OCR-to-structured-text, and a confidence gate that turns "the model is unsure" into a safe no-op rather than a wrong answer — those four patterns show up in every automation I have written since.

## License

MIT (code). Use responsibly — the upstream platform's terms are the user's responsibility.
