# Picture Explainer: Web App

A phone-first webpage: take a photo or choose a screenshot, and hear what it means.

```
app/
  core.py            Shared logic: prompt, schema, providers, safety net, rate limits
  server.py          Local server (standard library only): serves the page + POST /api/explain
  api/explain.py     The same API as a Vercel function
  vercel.json        Vercel settings (static files from public/, function config)
  .python-version    Python 3.12 for Vercel
  public/
    index.html       One page, four screens: home, reading, result, error
    style.css        Phone-first layout, large type, no decoration
    app.js           Image resize, upload, read-aloud, three languages
    manifest.json    Lets family "Add to Home screen"
    icon.svg
  .env.example       Copy to .env for settings (never commit .env)
```

## Run it

**Mock mode** (no API key, fixed sample answer, for testing the page):

```powershell
python app/server.py
```

Open http://localhost:8000.

**Real mode with Gemini:**

1. Get a Gemini API key from Google AI Studio yourself. Check the free tier's current limits and whether it uses your data for training.
2. Copy `.env.example` to `.env` in the `app` folder and set `PROVIDER=gemini` and `GEMINI_API_KEY=...`. Do not paste the key anywhere else.
3. Check the current model name in Google's docs and set `GEMINI_MODEL` if `gemini-2.5-flash` is no longer offered.
4. Run `python app/server.py` again.

**Test on your own phone:** connect the phone to the same Wi-Fi as the PC, find the PC's IP address (`ipconfig`), and open `http://<that-ip>:8000` on the phone. Windows Firewall may ask to allow Python; allow it on private networks only.

## Deploy free on Vercel

1. Sign in at vercel.com with your GitHub account (Hobby plan, free for personal non-commercial projects).
2. **Add New → Project**, pick this repository, and set **Root Directory** to `app`. Framework preset: **Other**.
3. Under **Environment Variables**, add `PROVIDER` = `gemini`, `GEMINI_API_KEY` = your key, and optionally `GEMINI_MODEL`. Type the key there yourself; it never goes in the code.
4. Click **Deploy**. The page is served from `public/`, and `api/explain.py` becomes `/api/explain`.
5. In Google AI Studio, check your key's quota. On Vercel the in-app rate limit is per function instance (a soft limit), so the key's quota is the real cap on cost.

Without step 3 the site runs in mock mode and always shows the same sample answer.

## What it does

| Step | Where | Detail |
|---|---|---|
| Pick picture | Phone | Camera button opens the camera directly; album button opens the gallery |
| Shrink + clean | Phone | Resized to max 1280 px, re-encoded as JPEG. This removes EXIF data such as GPS location |
| Explain | Server | Gemini with a fixed JSON schema: kind, what, meaning, action, warning, warning_text, readable |
| Safety net | Server | If the kind is scam or payment/login, the warning is forced on even if the model forgot it |
| Read aloud | Phone | Browser speech, free. Waits for the voice list; shows a note if the phone has no voice for that language |
| Limits | Server | 30 requests per hour per device, 300 per day in total (change in `.env`; soft limit on Vercel) |

Nothing is stored. Logs contain only provider, language, kind, warning flag and time taken.

## Design choices

- **Phone first**, like YouTube, TikTok and RedNote mobile pages: full-height screen, sticky language bar, main buttons low in the thumb zone, a fixed bottom bar on the result screen, safe-area padding for notches and home bars.
- **Plain look**, like Google Search: white background, one system font, one blue, simple line icons with text labels, no gradients or animations beyond a three-dot "reading" indicator.
- **For older users:** buttons at least 84 px tall, text 20 to 24 px, icon plus word on every button, no menus, no sign-in, and no links in answers.

## Tested (11 December 2026, Chrome-based browser pane, mock mode)

- Layouts: 375×812 phone, 320×568 small phone (no sideways scrolling), 812×375 landscape (buttons side by side), desktop.
- Flow: upload → reading screen → result with warning box → read aloud → "Another picture" back to home.
- Language switch in English, Malay and Chinese. This PC has English and Chinese voices but no Malay voice, and the "no voice" note appeared only for Malay.
- API: bad request → 400, unknown path → 404, 31st request in an hour → 429.

## Not tested yet

- **Real phones**: Safari on iPhone (camera input, the speech unlock on tap) and Chrome on a budget Android phone.
- **Gemini mode**: no key was used. The request format follows Google's REST API for `generateContent` with `responseSchema`, but it has not been run.
- Malay and Chinese wording of the buttons and messages: needs a check by a native speaker.
- The Vercel function was tested locally (valid request, bad request, empty body, GET) but not yet on Vercel itself.

## Evaluation

See `../eval/README.md`.
