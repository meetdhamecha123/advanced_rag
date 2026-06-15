"""Unit tests for the deterministic RAG-eval scorers."""

from app.eval.rag_eval import context_precision, context_recall


def test_recall_full_and_partial():
    assert context_recall(["a", "b"], ["a", "b", "c"]) == 1.0
    assert context_recall(["a", "b"], ["a", "x"]) == 0.5
    assert context_recall([], ["a"]) == 1.0  # nothing expected -> trivially satisfied


def test_precision_signal_vs_noise():
    assert context_precision(["a", "b"], ["a", "b"]) == 1.0
    assert context_precision(["a"], []) == 0.0


def test_precision_exact_third():
    assert abs(context_precision(["a"], ["a", "x", "y"]) - (1 / 3)) < 1e-9
