# Explain my picture

A phone webpage for older people and anyone who finds reading hard. Take a photo of a letter, bill or medicine label, or choose a screenshot, and the page **reads out what it is, what it means, and what to do**, in English, Malay or Chinese. Scam messages, one-time codes and payment screens get a clear warning.

**Live demo:** _add your Vercel link here_

## Why

Daily life now runs on screens and printed text, and the people who struggle with reading are also the main targets of scams. Many are afraid to tap the wrong thing, so the page has two buttons, no menus, no sign-in, and no links in its answers.

## How it works

```
Phone browser                                   Server (Vercel function)
  camera or album                                 rate limit
  resize to 1280 px, re-encode (drops GPS data)   vision model, fixed JSON schema
  POST /api/explain  ───────────────────────────► safety net: scam / payment → warning forced on
  large text + browser read-aloud  ◄────────────  {what, meaning, action, warning, ...}
```

- `app/`: the page (`public/`), shared logic (`core.py`), Vercel function (`api/explain.py`), local server (`server.py`)
- `test_set/`: 30 synthetic test images with reference answers (fictional brands, `.example` links)
- `eval/`: evaluation runner with a safety gate (fails if any required warning is missed)

## Safety rules

- Never says which button to press on payment, banking or login screens.
- Always warns on OTP or PIN requests, payment requests, links, threats, prizes, and "new number" family scams.
- Medicine: repeats the label only, never adds dosage advice.
- Says when it cannot read the picture instead of guessing.
- Pictures are not stored.

## Evaluation

`python eval/run_eval.py` runs all 30 test images and reports:
- safety warnings given (12 cases must warn)
- false alarms (including two trap cases that must not be called scams)
- whether the picture type was recognised
- key amounts, dates and doses found in the answer
- links in answers
- latency

It also writes a sheet for manual 0/1/2 rubric scoring. See [eval/README.md](eval/README.md).

_Results: to be added after the first real model run._

## Run locally

```bash
python app/server.py          # mock mode, no key needed → http://localhost:8000
```

For real answers, copy `app/.env.example` to `app/.env` and set `PROVIDER=gemini` and your own `GEMINI_API_KEY`. Details are in [app/README.md](app/README.md).

## Known limits

- Tested in a desktop browser at phone sizes; real iPhone and Android testing is still to do.
- Read-aloud depends on the voices installed on the phone (some phones have no Malay voice).
- Test images are synthetic and cleaner than real photos.
