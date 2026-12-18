"""Scoring logic of the evaluation harness (pure functions, no model)."""
import json

import pytest

from app.evaluation import load_cases, score_case, summarize, to_csv, to_markdown


def case(**kw):
    base = {"question": "q", "should_answer": True}
    base.update(kw)
    return base


def test_answerable_passes_on_any_expected_phrase():
    c = case(expect_any=["3 jours", "3 days"])
    assert score_case(c, "Up to 3 days per week.", [], declined=False)["passed"]


def test_answerable_fails_when_no_expected_phrase():
    c = case(expect_any=["3 jours"])
    assert not score_case(c, "Cinq jours.", [], declined=False)["passed"]


def test_answerable_fails_when_model_declined_even_if_phrase_present():
    c = case(expect_any=["3"])
    assert not score_case(c, "I couldn't find this ... 3", [], declined=True)["passed"]


def test_expect_phrases_requires_all():
    c = case(expect_phrases=["alcool", "personnel"])
    assert score_case(c, "alcool et usage personnel", [], False)["passed"]
    assert not score_case(c, "alcool seulement", [], False)["passed"]


def test_right_answer_from_wrong_document_fails_source_check():
    c = case(expect_any=["200"], expect_source="remote-work-policy.md")
    scored = score_case(c, "$200", ["expense-policy.txt"], declined=False)
    assert scored["answer_ok"] is True
    assert scored["source_ok"] is False
    assert scored["passed"] is False


def test_right_source_cited_passes():
    c = case(expect_any=["200"], expect_source="remote-work-policy.md")
    assert score_case(c, "$200", ["remote-work-policy.md", "x.txt"], False)["passed"]


def test_out_of_scope_passes_only_when_declined():
    c = case(should_answer=False)
    assert score_case(c, "Je ne trouve pas", [], declined=True)["passed"]
    assert not score_case(c, "Le logo est bleu.", [], declined=False)["passed"]


def test_out_of_scope_has_no_source_requirement():
    assert score_case(case(should_answer=False), "x", [], True)["source_ok"] is None


def _row(passed, should_answer=True, source_ok=None, latency=2.0, ttft=None):
    return {"question": "q", "should_answer": should_answer, "passed": passed, "answer_ok": passed,
            "source_ok": source_ok, "latency": latency, "ttft": ttft, "answer": "a", "sources": []}


def test_summary_splits_answerable_from_out_of_scope():
    results = [_row(True, source_ok=True), _row(False, source_ok=False),
               _row(True, should_answer=False), _row(False, should_answer=False)]
    s = summarize(results)
    assert (s["total"], s["passed"], s["accuracy_pct"]) == (4, 2, 50.0)
    assert (s["answerable_correct"], s["answerable_total"]) == (1, 2)
    assert (s["out_of_scope_declined"], s["out_of_scope_total"]) == (1, 2)
    assert (s["source_hits"], s["source_total"]) == (1, 2)


def test_summary_latency_and_ttft():
    results = [_row(True, latency=2.0, ttft=0.5), _row(True, latency=4.0, ttft=1.5), _row(True, latency=6.0, ttft=1.0)]
    s = summarize(results)
    assert s["latency_mean"] == 4.0 and s["latency_median"] == 4.0
    assert s["ttft_mean"] == 1.0
    assert summarize([_row(True)])["ttft_mean"] is None  # blocking mode has no ttft


def test_summary_handles_empty_categories_without_dividing_by_zero():
    s = summarize([_row(True)])
    assert s["out_of_scope_pct"] == 0.0 and s["source_pct"] == 0.0


def test_csv_and_markdown_render():
    results = [_row(True, source_ok=True, ttft=0.8)]
    results[0]["question"] = "Combien, de jours ?"
    assert '"Combien, de jours ?"' in to_csv(results)  # commas are quoted, not column-breaking
    md = to_markdown(summarize(results), results, model="llama3.2:3b", when="2026-10-22")
    assert "llama3.2:3b" in md and "✅" in md and "premier mot" in md


def test_load_cases_validates(tmp_path):
    good = tmp_path / "ok.json"
    good.write_text(json.dumps([{"question": "q", "should_answer": True}]))
    assert len(load_cases(str(good))) == 1

    for bad_content in ([], [{"question": "", "should_answer": True}], [{"question": "q"}]):
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps(bad_content))
        with pytest.raises(ValueError):
            load_cases(str(bad))


def test_shipped_question_file_is_valid_and_matches_sample_docs():
    import os

    path = os.path.join(os.path.dirname(__file__), "..", "eval", "questions.json")
    cases = load_cases(path)
    sources = {c["expect_source"] for c in cases if c.get("expect_source")}
    assert sources <= {"remote-work-policy.md", "expense-policy.txt"}
    assert any(not c["should_answer"] for c in cases)  # includes refusal cases
    assert any(c.get("history") for c in cases)  # includes a follow-up case
