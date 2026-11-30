"""The synthetic corpus: every layout read exactly, no trap number read as a code, and every
change between versions found. A regression check: the corpus was written alongside the reader,
so real accuracy is measured on real lists by audit."""

from pawatch.evaluate import evaluate_corpus
from pawatch.synth import corpus


def test_corpus_scores(tmp_path):
    corpus.build(tmp_path, seed=7)
    r = evaluate_corpus(tmp_path)
    assert r["documents"] == 10
    assert r["recall"] >= 0.99 and r["precision"] >= 0.99
    assert r["accepted_precision"] == 1.0
    assert r["trap_numbers_read_as_codes"] == 0
    assert r["changes"]["recall"] == 1.0 and r["changes"]["precision"] == 1.0
    assert all(v["recall"] >= 0.99 for v in r["by_layout"].values())
