"""
Shared test fixtures for the RAG backend test suite.

These fixtures provide lightweight, isolated test instances that don't
require external services (Qdrant, Gemini, etc.) — pure unit tests.
"""

import os
import tempfile
from pathlib import Path

import pytest


# ── Ensure settings don't connect to real services during tests ──────────────
@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch, tmp_path):
    """
    Ensure tests never hit real services.
    Overrides key environment variables for full isolation.
    """
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key")
    monkeypatch.setenv("QDRANT_HOST", "")
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("PAGE_INDEX_DIR", str(tmp_path / "page_index"))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")


@pytest.fixture
def sample_text():
    """A realistic multi-paragraph text for testing chunking/preprocessing."""
    return (
        "Machine learning is a subset of artificial intelligence that focuses on "
        "building systems that learn from data. Unlike traditional programming where "
        "rules are explicitly coded, ML systems discover patterns automatically.\n\n"
        "Deep learning, a further subset, uses neural networks with many layers. "
        "These deep networks have achieved remarkable results in image recognition, "
        "natural language processing, and game playing.\n\n"
        "Reinforcement learning is another paradigm where agents learn by interacting "
        "with an environment and receiving rewards or penalties. This approach has been "
        "used to train game-playing agents and robotic systems.\n\n"
        "Transfer learning allows models trained on one task to be fine-tuned for "
        "another related task, dramatically reducing the amount of training data needed. "
        "This technique is widely used in NLP with models like BERT and GPT."
    )


@pytest.fixture
def sample_pages():
    """Multi-page document structure for testing page-aware processing."""
    return [
        {
            "content": (
                "Chapter 1: Introduction to Machine Learning\n\n"
                "Machine learning is a method of data analysis that automates "
                "analytical model building. It is a branch of artificial intelligence "
                "based on the idea that systems can learn from data."
            ),
            "page_number": 1,
            "metadata": {"section": "introduction"},
        },
        {
            "content": (
                "Chapter 2: Supervised Learning\n\n"
                "Supervised learning uses labeled training data to learn a mapping "
                "from inputs to outputs. Common algorithms include linear regression, "
                "decision trees, random forests, and neural networks."
            ),
            "page_number": 2,
            "metadata": {"section": "supervised"},
        },
        {
            "content": (
                "Chapter 3: Unsupervised Learning\n\n"
                "Unsupervised learning finds hidden patterns in data without labels. "
                "Clustering algorithms like K-means and DBSCAN group similar data points. "
                "Dimensionality reduction techniques like PCA simplify complex datasets."
            ),
            "page_number": 3,
            "metadata": {"section": "unsupervised"},
        },
    ]


@pytest.fixture
def tmp_page_store(tmp_path):
    """Temporary directory for PageStore tests."""
    store_dir = tmp_path / "page_index"
    store_dir.mkdir(parents=True, exist_ok=True)
    return str(store_dir)
