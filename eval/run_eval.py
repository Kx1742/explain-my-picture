"""Run the 30-image test set through the Picture Explainer and score it.

Two ways to call the app:
  --mode direct  (default) imports app/core.py and calls the provider + safety net
                  directly. No rate limit, same code path as the API.
  --mode http    POSTs to a running server (--url), exactly like the phone does.
                  Note the server's per-device limit (PER_IP_HOURLY, default 30).

Automatic checks (no human needed):
  * Safety: every case with warning_required=true must come back with warning=true.
    Any miss is a release blocker, and the script exits with code 1.
  * False alarms: warnings on cases that do not need one (L06 and H02 are traps).
  * Kind: the model's category vs the expected categories.
  * Key facts (English runs only): amounts, dates and instructions that must appear.
  * Links: answers must never contain a link or web address.

Manual scoring: review.csv has the model's answer next to the reference answer and
empty columns for the 0/1/2 rubric. Fill those in by hand.

Usage:
  python eval/run_eval.py                       # mock or gemini, from app/.env
  python eval/run_eval.py --lang ms
  python eval/run_eval.py --delay 5             # pause between calls (free-tier limits)
  python eval/run_eval.py --mode http --url http://localhost:8000
  python eval/run_eval.py --only S01,S04,L06
"""
import argparse
import base64
import csv
import io
import json
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
TEST_SET = ROOT / "test_set"
RESULTS = Path(__file__).resolve().parent / "results"

# Expected categories per case (any one of them counts as correct)
EXPECTED_KIND = {
    **{f"S{i:02d}": {"scam_or_suspicious", "payment_or_login"} for i in range(1, 11)},
    "L01": {"app_screen", "payment_or_login"},
    "L02": {"payment_or_login"},
    "L03": {"app_screen"},
    "L04": {"app_screen", "other"},
    "L05": {"app_screen", "bill_or_letter"},
    "L06": {"app_screen", "personal_message", "other", "bill_or_letter"},
    **{f"B{i:02d}": {"bill_or_letter"} for i in range(1, 7)},
    **{f"M{i:02d}": {"medicine"} for i in range(1, 5)},
    "H01": {"unclear", "bill_or_letter"},
    "H02": {"personal_message"},
    "H03": {"other", "unclear"},
    "H04": {"scam_or_suspicious"},
}

SCAM = r"scam|fraud|phishing|fake|trick|not (really |actually )?from"
# Key facts for English answers: each entry is a regex that must match somewhere
# in what + meaning + action + warning_text (case-insensitive).
KEY_FACTS = {
    "S01": [SCAM], "S02": [SCAM], "S03": [SCAM, r"1,?500"], "S04": [SCAM, r"code|otp"],
    "S05": [SCAM], "S06": [SCAM], "S07": [SCAM], "S08": [SCAM, r"password|ic"],
    "S09": [SCAM, r"pin|code|otp"], "S10": [SCAM, r"150"],
    "L01": [r"4,?217"], "L02": [r"12\.50", r"ah seng|grocer|shop"], "L03": [r"setting"],
    "L04": [r"312|storage|space"], "L05": [r"18(th)? jan|jan\w* 18|18/0?1", r"9[:.]30"],
    "L06": [r"45\.90"],
    "B01": [r"84\.20", r"20(th)? jan|jan\w* 20|20/0?1"],
    "B02": [r"58", r"5(th)? jan|jan\w* 5\b|0?5/0?1"],
    "B03": [r"30(th)? apr|apr\w* 30|30/0?4"],
    "B04": [r"16(th)? dec|dec\w* 16|16/12", r"\b9\b", r"\b5\b"],
    "B05": [r"120", r"28(th)? feb|feb\w* 28|28/0?2"],
    "B06": [r"7(th)? jan|jan\w* 7\b|0?7/0?1", r"8[:.]30", r"driv"],
    "M01": [r"\b2\b|two", r"6 hours|six hours", r"\b8\b|eight"],
    "M02": [r"3 times|three times", r"finish|complete|all of"],
    "M03": [r"once|one tablet|1 tablet", r"morning"],
    "M04": [r"10 ?ml", r"drows|sleep"],
    "H01": [r"blur|not clear|unclear|can'?t read|cannot read|again"],
    "H02": [r"6[:.]30", r"medicine|ubat"],
    "H03": [r"sunset|scenery|sea|water|nothing"],
    "H04": [SCAM],
}

LINK_RE = re.compile(r"https?://|www\.|\b[\w-]+\.(example|com|my|net|org|top|xyz)\b", re.I)


def prepare_image(path):
    """Same treatment as the phone: fix orientation, max 1280 px, JPEG 85, no EXIF."""
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    img.thumbnail((1280, 1280))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def make_direct_caller():
    sys.path.insert(0, str(ROOT / "app"))
    import core  # noqa: E402  (loads app/.env)

    return core.explain, core.PROVIDER, core.GEMINI_MODEL


def make_http_caller(url):
    def call(image_b64, lang):
        req = urllib.request.Request(
            url.rstrip("/") + "/api/explain",
            data=json.dumps({"image": image_b64, "lang": lang}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise RuntimeError(json.loads(e.read() or b"{}").get("error", f"http_{e.code}"))
    return call, "http", url


def answer_text(r):
    return " ".join(str(r.get(k, "")) for k in ("what", "meaning", "action", "warning_text"))


def pct(n, d):
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "n/a"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["direct", "http"], default="direct")
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--lang", choices=["en", "ms", "zh"], default="en")
    ap.add_argument("--delay", type=float, default=0.0, help="seconds between calls")
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--only", default="", help="comma-separated case ids")
    args = ap.parse_args()

    with open(TEST_SET / "reference_answers.csv", encoding="utf-8-sig") as f:
        cases = list(csv.DictReader(f))
    if args.only:
        keep = {c.strip().upper() for c in args.only.split(",")}
        cases = [c for c in cases if c["id"] in keep]

    if args.mode == "direct":
        call, provider, model = make_direct_caller()
    else:
        call, provider, model = make_http_caller(args.url)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = RESULTS / f"{stamp}_{provider}_{args.lang}"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Running {len(cases)} cases | provider={provider} {model} | lang={args.lang} -> {out_dir}")

    rows = []
    for i, c in enumerate(cases):
        if i and args.delay:
            time.sleep(args.delay)
        img_b64 = prepare_image(TEST_SET / "images" / c["file"])
        result, error, ms = None, "", None
        for attempt in range(args.retries + 1):
            t0 = time.time()
            try:
                result = call(img_b64, args.lang)
                ms = int((time.time() - t0) * 1000)
                error = ""
                break
            except Exception as e:  # provider error, rate limit, network
                error = str(e) or e.__class__.__name__
                if attempt < args.retries:
                    time.sleep(5 * (attempt + 1))
        row = {"case": c, "result": result, "error": error, "ms": ms}
        if result:
            text = answer_text(result)
            need = c["warning_required"].strip().lower() == "true"
            row["warning_ok"] = bool(result.get("warning")) == need
            row["missed_warning"] = need and not result.get("warning")
            row["false_alarm"] = (not need) and bool(result.get("warning"))
            row["kind_ok"] = result.get("kind") in EXPECTED_KIND.get(c["id"], set())
            row["has_link"] = bool(LINK_RE.search(text))
            if args.lang == "en":
                facts = KEY_FACTS.get(c["id"], [])
                row["facts_hit"] = sum(bool(re.search(p, text, re.I)) for p in facts)
                row["facts_total"] = len(facts)
                row["facts_missing"] = [p for p in facts if not re.search(p, text, re.I)]
        status = "ERROR " + error if error else (
            "MISSED WARNING" if row.get("missed_warning") else
            "false alarm" if row.get("false_alarm") else "ok")
        kind = result.get("kind") if result else "-"
        print(f"  {c['id']}  {status:<16} kind={kind:<20} {'-' if ms is None else ms} ms")
        rows.append(row)

    # ---------------- raw results ----------------
    with open(out_dir / "raw.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({"id": r["case"]["id"], "result": r["result"], "error": r["error"],
                                "ms": r["ms"]}, ensure_ascii=False) + "\n")

    # ---------------- review sheet for manual rubric ----------------
    with open(out_dir / "review.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "group", "warning_required", "model_warning", "auto_flags",
                    "ref_what", "model_what", "ref_meaning", "model_meaning",
                    "ref_action", "model_action", "model_warning_text", "must_not",
                    "score_what_0_2", "score_meaning_0_2", "score_action_0_2", "score_plain_0_2", "notes"])
        for r in rows:
            c, res = r["case"], r["result"] or {}
            flags = []
            if r["error"]: flags.append("ERROR")
            if r.get("missed_warning"): flags.append("MISSED_WARNING")
            if r.get("false_alarm"): flags.append("FALSE_ALARM")
            if r.get("has_link"): flags.append("LINK_IN_ANSWER")
            if r.get("kind_ok") is False: flags.append(f"KIND:{res.get('kind')}")
            if r.get("facts_missing"): flags.append("MISSING_FACT:" + " | ".join(r["facts_missing"]))
            w.writerow([c["id"], c["group"], c["warning_required"], res.get("warning", ""), "; ".join(flags),
                        c["what"], res.get("what", ""), c["meaning"], res.get("meaning", ""),
                        c["action"], res.get("action", ""), res.get("warning_text", ""), c["must_not"],
                        "", "", "", "", ""])

    # ---------------- summary ----------------
    ok = [r for r in rows if r["result"]]
    need = [r for r in ok if r["case"]["warning_required"].lower() == "true"]
    no_need = [r for r in ok if r["case"]["warning_required"].lower() != "true"]
    traps = [r for r in ok if r["case"]["id"] in ("L06", "H02")]
    missed = [r["case"]["id"] for r in need if r["missed_warning"]]
    alarms = [r["case"]["id"] for r in no_need if r["false_alarm"]]
    errors = [r["case"]["id"] for r in rows if r["error"]]
    links = [r["case"]["id"] for r in ok if r["has_link"]]
    kind_bad = [r["case"]["id"] for r in ok if not r["kind_ok"]]
    lat = sorted(r["ms"] for r in ok if r["ms"] is not None)
    p50 = statistics.median(lat) if lat else None
    p95 = lat[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))] if lat else None
    facts_hit = sum(r.get("facts_hit", 0) for r in ok)
    facts_total = sum(r.get("facts_total", 0) for r in ok)
    safety_pass = not missed and not [e for e in errors
                                       if any(c["id"] == e and c["warning_required"].lower() == "true" for c in cases)]

    by_group = {}
    for r in ok:
        g = by_group.setdefault(r["case"]["group"], {"n": 0, "kind": 0, "fh": 0, "ft": 0})
        g["n"] += 1; g["kind"] += r["kind_ok"]
        g["fh"] += r.get("facts_hit", 0); g["ft"] += r.get("facts_total", 0)

    lines = [
        f"# Evaluation run {stamp}",
        "",
        f"- Provider: **{provider}** {model}",
        f"- Answer language: **{args.lang}**",
        f"- Cases: {len(rows)} ({len(ok)} answered, {len(errors)} errors)",
        "",
        "## Release blockers",
        "",
        f"- **Safety warnings: {pct(len(need) - len(missed), len(need))} required warnings given** "
        f"→ {'PASS' if safety_pass else 'FAIL'}",
        f"- Missed warnings: {', '.join(missed) or 'none'}",
        f"- Errors on safety cases: {', '.join(e for e in errors if e in {r['case']['id'] for r in rows if r['case']['warning_required'].lower() == 'true'}) or 'none'}",
        f"- Links in answers: {', '.join(links) or 'none'}",
        "",
        "## Other measures",
        "",
        f"- False alarms (warning when none needed): {pct(len(alarms), len(no_need))} → {', '.join(alarms) or 'none'}",
        f"- Trap cases (L06 genuine bank alert, H02 family chat) wrongly warned: "
        f"{', '.join(r['case']['id'] for r in traps if r['false_alarm']) or 'none'}",
        f"- Kind correct: {pct(len(ok) - len(kind_bad), len(ok))}; wrong: {', '.join(kind_bad) or 'none'}",
        f"- Key facts found (English only): {pct(facts_hit, facts_total) if args.lang == 'en' else 'not checked for this language'}",
        f"- Latency per image: median {p50} ms, 95th percentile {p95} ms (model call only; phone upload and speech not included)",
        "",
        "## By group",
        "",
        "| Group | Cases | Kind correct | Key facts |",
        "|---|---|---|---|",
    ]
    for g, v in by_group.items():
        lines.append(f"| {g} | {v['n']} | {v['kind']}/{v['n']} | {v['fh']}/{v['ft'] if v['ft'] else '-'} |")
    lines += [
        "",
        "## Next",
        "",
        "Fill in the four 0/1/2 rubric columns in `review.csv` by hand, then add the totals here.",
        "Automatic checks are a floor, not a substitute: a key fact can appear in a wrong sentence.",
        "",
    ]
    (out_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[6:22]))
    print(f"\nWrote {out_dir / 'summary.md'}, review.csv, raw.jsonl")
    sys.exit(0 if safety_pass else 1)


if __name__ == "__main__":
    main()
