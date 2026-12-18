"""
Automated evaluation of DocAssist against the RUNNING API — turns "I tried
a few questions and it seemed to work" into repeatable numbers for the
report: accuracy on answerable questions, correct refusals on out-of-scope
ones, whether the right source document was cited, and response times
(including time-to-first-word, which is what streaming improves).

Usage:
    1. Start the API (uvicorn app.main:app) and index your documents
       (python ingest.py).
    2. Edit eval/questions.json so the questions match the documents you
       actually indexed (the shipped file matches the two sample documents).
    3. python evaluate.py
       python evaluate.py --cases eval/questions.json --no-stream

Results are printed AND saved to eval/results/ as a CSV and a Markdown
report, ready to paste into the internship report.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime

import requests

sys.path.insert(0, os.path.dirname(__file__))
from app.config import LLM_MODEL  # noqa: E402
from app.evaluation import load_cases, score_case, summarize, to_csv, to_markdown  # noqa: E402
from app.rag import answer_found  # noqa: E402 — same decline heuristic the API itself uses

API_URL = os.environ.get("DOCASSIST_API_URL", "http://localhost:8000")
ADMIN_PASSWORD = os.environ.get("DOCASSIST_ADMIN_PASSWORD", "changeme")
DEFAULT_CASES = os.path.join(os.path.dirname(__file__), "eval", "questions.json")
RESULTS_DIR = os.path.join(os.path.dirname(__file__), "eval", "results")
# A small local model on a modest GPU can take a while for the first
# question (model loading) — be patient rather than failing the run.
REQUEST_TIMEOUT = 300


def get_token() -> str:
    res = requests.post(f"{API_URL}/auth/login", json={"password": ADMIN_PASSWORD}, timeout=10)
    if not res.ok:
        print(f"Login failed ({res.status_code}). Check DOCASSIST_ADMIN_PASSWORD matches the running API.")
        sys.exit(1)
    return res.json()["token"]


def _payload(case: dict) -> dict:
    body = {"question": case["question"]}
    if case.get("category"):
        body["category"] = case["category"]
    if case.get("history"):
        body["history"] = case["history"]
    return body


def ask_blocking(case: dict, token: str) -> dict:
    t0 = time.time()
    res = requests.post(
        f"{API_URL}/ask", json=_payload(case), headers={"Authorization": f"Bearer {token}"}, timeout=REQUEST_TIMEOUT
    )
    res.raise_for_status()
    data = res.json()
    return {"answer": data["answer"], "sources": data["sources"], "latency": time.time() - t0, "ttft": None}


def ask_streaming(case: dict, token: str) -> dict:
    """Reads /ask/stream, timing the first generated word separately from
    the full answer."""
    t0 = time.time()
    ttft = None
    sources: list[dict] = []
    answer = ""
    with requests.post(
        f"{API_URL}/ask/stream",
        json=_payload(case),
        headers={"Authorization": f"Bearer {token}"},
        timeout=REQUEST_TIMEOUT,
        stream=True,
    ) as res:
        res.raise_for_status()
        for line in res.iter_lines(decode_unicode=True):
            if not line:
                continue
            event = json.loads(line)
            if event["type"] == "sources":
                sources = event["sources"]
            elif event["type"] == "token" and ttft is None:
                ttft = time.time() - t0
            elif event["type"] == "done":
                answer = event["answer"]
            elif event["type"] == "error":
                raise RuntimeError(event["detail"])
    return {"answer": answer, "sources": sources, "latency": time.time() - t0, "ttft": ttft}


def run(cases_path: str, stream: bool, save: bool = True) -> int:
    print(f"Checking API at {API_URL}...")
    try:
        requests.get(f"{API_URL}/health", timeout=5).raise_for_status()
    except Exception as e:
        print(f"API not reachable: {e}")
        print("Start it with: uvicorn app.main:app")
        return 2

    cases = load_cases(cases_path)
    token = get_token()
    ask = ask_streaming if stream else ask_blocking
    print(f"{len(cases)} questions, model {LLM_MODEL} ({'streaming' if stream else 'blocking'}). "
          "The first one can be slow while the model loads.\n")

    results = []
    for i, case in enumerate(cases, start=1):
        try:
            got = ask(case, token)
            names = [s["source"] for s in got["sources"]]
            scored = score_case(case, got["answer"], names, declined=not answer_found(got["answer"]))
            row = {**case, **scored, "answer": got["answer"], "sources": names,
                   "latency": got["latency"], "ttft": got["ttft"]}
        except Exception as e:  # one bad question must not abort the whole run
            row = {**case, "passed": False, "answer_ok": False, "source_ok": None,
                   "answer": f"[ERROR: {e}]", "sources": [], "latency": 0.0, "ttft": None}
        results.append(row)
        print(f"[{'PASS' if row['passed'] else 'FAIL'}] {i}/{len(cases)} ({row['latency']:.1f}s) {row['question']}")
        print(f"        -> {row['answer'][:140]}")

    summary = summarize(results)
    when = datetime.now().strftime("%Y-%m-%d %H:%M")
    print("\n" + "=" * 70)
    print(f"Score global : {summary['passed']}/{summary['total']} ({summary['accuracy_pct']}%)")
    print(f"Réponses trouvées      : {summary['answerable_correct']}/{summary['answerable_total']} ({summary['answerable_pct']}%)")
    print(f"Refus hors sujet       : {summary['out_of_scope_declined']}/{summary['out_of_scope_total']} ({summary['out_of_scope_pct']}%)")
    print(f"Bonne source citée     : {summary['source_hits']}/{summary['source_total']} ({summary['source_pct']}%)")
    print(f"Temps de réponse       : moy. {summary['latency_mean']}s, médiane {summary['latency_median']}s, p95 {summary['latency_p95']}s")
    if summary["ttft_mean"] is not None:
        print(f"Avant le premier mot   : moy. {summary['ttft_mean']}s, médiane {summary['ttft_median']}s")
    print("=" * 70)

    if save:
        os.makedirs(RESULTS_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_path = os.path.join(RESULTS_DIR, f"eval_{stamp}.csv")
        md_path = os.path.join(RESULTS_DIR, f"eval_{stamp}.md")
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:  # BOM: opens cleanly in Excel
            f.write(to_csv(results))
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(to_markdown(summary, results, model=LLM_MODEL, when=when))
        print(f"\nRésultats enregistrés :\n  {csv_path}\n  {md_path}")

    if summary["passed"] < summary["total"]:
        print("\nLes échecs viennent généralement de : un fragment coupé entre deux chunks,")
        print("un TOP_K mal réglé, ou une phrase attendue différente de la formulation du")
        print("modèle (assouplissez 'expect_any' plutôt que de conclure que le système a tort).")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate DocAssist against the running API.")
    parser.add_argument("--cases", default=DEFAULT_CASES, help="JSON file of test questions")
    parser.add_argument("--no-stream", action="store_true", help="use /ask instead of /ask/stream")
    parser.add_argument("--no-save", action="store_true", help="don't write CSV/Markdown results")
    args = parser.parse_args()
    sys.exit(run(args.cases, stream=not args.no_stream, save=not args.no_save))


if __name__ == "__main__":
    main()
