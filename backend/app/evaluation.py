"""
Pure scoring logic for the evaluation harness (no network, no model), kept
separate from the CLI in evaluate.py so it can be unit-tested.

A case PASSES only if every check it declares passes:
- answer check — for an answerable question, the answer contains at least
  one of the expected phrases (`expect_any`) and/or all of `expect_phrases`;
  for an out-of-scope question, the assistant declined instead of inventing.
- source check — if `expect_source` is given, that file appears among the
  sources the answer was grounded on. This catches the failure that a
  phrase match alone can't: a right-sounding answer built on the wrong
  document.
"""
from __future__ import annotations

import csv
import io
import statistics
from typing import Any


def load_cases(path: str) -> list[dict]:
    import json

    with open(path, "r", encoding="utf-8") as f:
        cases = json.load(f)
    if not isinstance(cases, list) or not cases:
        raise ValueError(f"{path} must contain a non-empty JSON list of test cases")
    for i, case in enumerate(cases, start=1):
        if not str(case.get("question", "")).strip():
            raise ValueError(f"Case #{i} has no question")
        if "should_answer" not in case:
            raise ValueError(f"Case #{i} ({case['question'][:40]!r}) is missing 'should_answer'")
    return cases


def score_case(case: dict, answer: str, source_names: list[str], declined: bool) -> dict:
    """`declined` = the assistant said it couldn't find the answer (the
    caller computes it with the same heuristic the API uses)."""
    lowered = answer.lower()

    if case["should_answer"]:
        any_ok = True
        if case.get("expect_any"):
            any_ok = any(p.lower() in lowered for p in case["expect_any"])
        all_ok = all(p.lower() in lowered for p in case.get("expect_phrases", []))
        answer_ok = (not declined) and any_ok and all_ok
    else:
        answer_ok = declined

    expected_source = case.get("expect_source")
    if expected_source and case["should_answer"]:
        source_ok: bool | None = expected_source in source_names
    else:
        source_ok = None  # not applicable

    passed = answer_ok and (source_ok is not False)
    return {"answer_ok": answer_ok, "source_ok": source_ok, "passed": passed}


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return ordered[index]


def summarize(results: list[dict]) -> dict[str, Any]:
    total = len(results)
    answerable = [r for r in results if r["should_answer"]]
    out_of_scope = [r for r in results if not r["should_answer"]]
    with_source = [r for r in results if r["source_ok"] is not None]

    latencies = [r["latency"] for r in results if r["latency"] > 0]
    ttfts = [r["ttft"] for r in results if r.get("ttft")]

    def pct(n: int, d: int) -> float:
        return round(100 * n / d, 1) if d else 0.0

    return {
        "total": total,
        "passed": sum(1 for r in results if r["passed"]),
        "accuracy_pct": pct(sum(1 for r in results if r["passed"]), total),
        "answerable_total": len(answerable),
        "answerable_correct": sum(1 for r in answerable if r["passed"]),
        "answerable_pct": pct(sum(1 for r in answerable if r["passed"]), len(answerable)),
        "out_of_scope_total": len(out_of_scope),
        "out_of_scope_declined": sum(1 for r in out_of_scope if r["passed"]),
        "out_of_scope_pct": pct(sum(1 for r in out_of_scope if r["passed"]), len(out_of_scope)),
        "source_total": len(with_source),
        "source_hits": sum(1 for r in with_source if r["source_ok"]),
        "source_pct": pct(sum(1 for r in with_source if r["source_ok"]), len(with_source)),
        "latency_mean": round(statistics.mean(latencies), 1) if latencies else 0.0,
        "latency_median": round(statistics.median(latencies), 1) if latencies else 0.0,
        "latency_p95": round(_percentile(latencies, 0.95), 1),
        "ttft_mean": round(statistics.mean(ttfts), 1) if ttfts else None,
        "ttft_median": round(statistics.median(ttfts), 1) if ttfts else None,
    }


def to_csv(results: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["question", "should_answer", "passed", "answer_ok", "source_ok", "latency_s", "ttft_s", "sources", "answer"]
    )
    for r in results:
        writer.writerow(
            [
                r["question"],
                r["should_answer"],
                r["passed"],
                r["answer_ok"],
                "" if r["source_ok"] is None else r["source_ok"],
                round(r["latency"], 2),
                "" if not r.get("ttft") else round(r["ttft"], 2),
                "; ".join(r.get("sources", [])),
                r["answer"].replace("\n", " "),
            ]
        )
    return buf.getvalue()


def to_markdown(summary: dict, results: list[dict], model: str = "", when: str = "") -> str:
    s = summary
    lines = ["# Rapport d'évaluation DocAssist", ""]
    if model or when:
        lines += [f"Modèle : `{model}` — {when}", ""]
    lines += [
        "| Indicateur | Résultat |",
        "|---|---|",
        f"| Score global | {s['passed']}/{s['total']} ({s['accuracy_pct']} %) |",
        f"| Questions avec réponse dans les documents | {s['answerable_correct']}/{s['answerable_total']} ({s['answerable_pct']} %) |",
        f"| Questions hors sujet correctement refusées | {s['out_of_scope_declined']}/{s['out_of_scope_total']} ({s['out_of_scope_pct']} %) |",
        f"| Bonne source citée | {s['source_hits']}/{s['source_total']} ({s['source_pct']} %) |",
        f"| Temps de réponse complet (moyenne / médiane / p95) | {s['latency_mean']} s / {s['latency_median']} s / {s['latency_p95']} s |",
    ]
    if s["ttft_mean"] is not None:
        lines.append(f"| Temps avant le premier mot (moyenne / médiane) | {s['ttft_mean']} s / {s['ttft_median']} s |")
    lines += ["", "## Détail", "", "| # | Résultat | Question | Temps |", "|---|---|---|---|"]
    for i, r in enumerate(results, start=1):
        lines.append(f"| {i} | {'✅' if r['passed'] else '❌'} | {r['question']} | {r['latency']:.1f} s |")
    return "\n".join(lines) + "\n"
