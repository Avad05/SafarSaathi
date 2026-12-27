"""Score how well Gemini understands a set of questions, typed or spoken.

    uv run python -m eval.run_eval                                      # typed, default model
    uv run python -m eval.run_eval --model gemini-helium
    uv run python -m eval.run_eval --questions eval/questions/follow_ups.jsonl
    uv run python -m eval.run_eval --questions eval/questions/days.jsonl
    uv run python -m eval.run_eval --service groq --per-minute 5        # one of the backups
    uv run python -m eval.run_eval --clips data/clips                   # voice, one call
    uv run python -m eval.run_eval --clips data/clips --transcribe      # voice, two calls

Clips are numbered after the lines of the questions file: 01.ogg is line 1. Missing ones are skipped.
For voice, place names are printed for you to judge, because Gemini may choose either script.

Uses the free key: these are our own questions, never commuters' messages.
"""

import argparse
import asyncio
import csv
import io
import json
import logging
import statistics
import sys
import time
import zipfile
from collections import defaultdict
from pathlib import Path

from app.config import settings
from app.sessions.store import Session
from app.understanding import backups
from app.understanding.gemini import TEXT_MODEL, Audio, Gemini
from app.understanding.schema import Query

FIELDS = (
    "language",
    "intent",
    "origin",
    "destination",
    "via",
    "mode",
    "service",
    "minutes_before",
    "follow_up",
)


class RateLimitCounter(logging.Handler):
    """Counts Gemini's "too many requests" replies, which the SDK retries without telling us."""

    count = 0

    def emit(self, record: logging.LogRecord) -> None:
        self.count += " 429 " in record.getMessage()


def same(field: str, expected, got) -> bool:
    if field == "stops":
        got = [[visit["place"].strip().lower(), visit["minutes"]] for visit in got]
        return got == [[place.lower(), minutes] for place, minutes in expected]
    if field in ("origin", "destination", "via"):
        return (got.strip().lower() if got else None) in [e and e.lower() for e in expected]
    # A follow-up may repeat the previous vehicle: the merged question is the same
    return got in expected if isinstance(expected, list) else got == expected


def context(question: dict) -> str | None:
    """The previous question, if this one is a follow-up."""
    if "previous" not in question:
        return None
    previous = {
        "heard": None,
        "route": None,
        "via": None,
        "follow_up": False,
        **question["previous"],
    }
    return Session(Query(**previous), missing=question.get("missing")).context()


def station_names() -> list[str]:
    """Metro and rail station names in English, Hindi and Marathi, from the newest feeds."""
    names = set()
    for feed in ("metro", "rail"):
        path = max(Path("data/raw").glob(f"*/{feed}/{feed}.gtfs.zip"))
        with zipfile.ZipFile(path) as z:

            def rows(name, z=z):
                return csv.DictReader(io.TextIOWrapper(z.open(name), "utf-8-sig"))

            names |= {row["stop_name"] for row in rows("stops.txt")}
            names |= {
                row["translation"]
                for row in rows("translations.txt")
                if row["table_name"] == "stops" and row["field_name"] == "stop_name"
            }
    return sorted(names)[:1000]  # the transcription model's limit


async def ask(gemini: Gemini, question: dict, wait: float, vocabulary: list[str] | None) -> dict:
    await asyncio.sleep(wait)
    message = question["text"]
    if "clip" in question:
        message = Audio(question["clip"].read_bytes())
    started = time.monotonic()
    try:
        heard = None
        if vocabulary:
            message = heard = await gemini.transcribe(message, vocabulary)
        query = (await gemini.understand(message, context(question))).model_dump()
        query["heard"] = heard or query["heard"]
        query["time_type"], query["day"] = query["time"]["type"], query["time"]["day"]
    except Exception as error:  # noqa: BLE001, one failed call must not lose the rest
        return {"question": question, "error": f"{type(error).__name__}: {error}"[:300]}
    seconds = time.monotonic() - started
    expected = {
        "follow_up": False,
        "via": [None],
        "service": None,
        "minutes_before": None,
        **question,
    }
    checked = [
        f for f in FIELDS if "clip" not in question or f not in ("origin", "destination", "via")
    ]
    more = ("time_type", "day", "stops", "in_order", "route", "interest", "minutes_free")
    checked += [f for f in more if f in question]
    wrong = [f for f in checked if not same(f, expected[f], query[f])]
    return {"question": question, "query": query, "wrong": wrong, "seconds": seconds}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--service", choices=("gemini", "groq", "openrouter"), default="gemini")
    parser.add_argument("--model", help="default: the one the bot uses")
    parser.add_argument("--questions", type=Path, default=Path("eval/questions/smoke.jsonl"))
    parser.add_argument(
        "--per-minute", type=int, default=10, help="keep below the key's rate limit for the model"
    )
    parser.add_argument("--clips", type=Path, help="folder of voice notes: 01.ogg, 02.ogg, ...")
    parser.add_argument("--transcribe", action="store_true", help="transcribe first, then read")
    args = parser.parse_args()
    if args.transcribe and not args.clips:
        parser.error("--transcribe needs --clips")
    sys.stdout.reconfigure(encoding="utf-8")
    if args.transcribe and args.service != "gemini":
        parser.error("--transcribe is for Gemini only")
    key, build, model = {
        "gemini": ("gemini_free_key", Gemini, TEXT_MODEL),
        "groq": ("groq_api_key", backups.groq, backups.GROQ_MODEL),
        "openrouter": ("openrouter_api_key", backups.openrouter, backups.OPENROUTER_MODEL),
    }[args.service]
    args.model = args.model or model
    if not getattr(settings, key):
        sys.exit(f"{key.upper()} is empty in .env")

    lines = args.questions.read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line) for line in lines if line.strip()]
    if args.clips:
        for number, question in enumerate(questions, 1):
            question["clip"] = args.clips / f"{number:02}.ogg"
        questions = [q for q in questions if q["clip"].exists()]
        if not questions:
            sys.exit(f"No clips found in {args.clips}")
    vocabulary = station_names() if args.transcribe else None
    service, gap = build(getattr(settings, key), args.model), 60 / args.per_minute
    rate_limited = RateLimitCounter()
    logging.getLogger("httpx").setLevel(logging.INFO)
    logging.getLogger("httpx").addHandler(rate_limited)
    results = await asyncio.gather(
        *(ask(service, q, i * gap, vocabulary) for i, q in enumerate(questions))
    )

    failed = [r for r in results if "error" in r]
    answered = [r for r in results if "error" not in r]
    print(f"{args.model}: {len(answered)} answered, {len(failed)} failed")
    if rate_limited.count:
        print(
            f"  Rate-limited {rate_limited.count} times, so failures and times below are not fair."
        )
        if args.service == "gemini":
            print("  See your limits at https://aistudio.google.com/rate-limit")
    for r in failed:
        print(f"  FAILED {r['question']['text']}\n         {r['error']}")
    if not answered:
        sys.exit(1)

    by_language = defaultdict(list)
    for r in answered:
        by_language["all"].append(r)
        by_language[r["question"]["language"]].append(r)
    for language, rows in sorted(by_language.items()):
        right = {f: sum(f not in r["wrong"] for r in rows) for f in FIELDS}
        everything = sum(not r["wrong"] for r in rows)
        scores = "  ".join(f"{f} {n}/{len(rows)}" for f, n in right.items())
        print(f"  {language:<4} fully right {everything}/{len(rows)}   {scores}")

    seconds = sorted(r["seconds"] for r in answered)
    slowest = seconds[max(0, round(0.95 * len(seconds)) - 1)]
    print(f"  time: median {statistics.median(seconds):.1f} s, 95th percentile {slowest:.1f} s")
    if args.clips:
        for r in answered:
            q = r["query"]
            print(f"  SAID  {r['question']['text']}\n  HEARD {q['heard']}")
            print(f"        from {q['origin']} to {q['destination']}")
    for r in answered:
        if r["wrong"]:
            got = {f: r["query"][f] for f in r["wrong"]}
            print(f"  WRONG {r['question']['text']}\n        got {got}")


if __name__ == "__main__":
    asyncio.run(main())
