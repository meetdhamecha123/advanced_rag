"""
Unit tests for SparseEncoder — validates deterministic hashing,
tokenization, and Qdrant-compatible output format.
"""

import pytest
from app.vectorstore.sparse_encoder import SparseEncoder


class TestSparseEncoderTokenization:
    """Tests for text tokenization."""

    def setup_method(self):
        self.encoder = SparseEncoder()

    def test_basic_tokenization(self):
        tokens = self.encoder.tokenize("Machine learning is great")
        assert "machine" in tokens
        assert "learning" in tokens
        assert "great" in tokens
        # "is" is a stop word
        assert "is" not in tokens

    def test_stop_words_removed(self):
        tokens = self.encoder.tokenize("the a an and or but in on at to for")
        assert tokens == []

    def test_short_tokens_removed(self):
        tokens = self.encoder.tokenize("I a x ML system")
        # "I", "a", "x" are ≤1 char and should be removed
        assert "ml" in tokens
        assert "system" in tokens
        assert len(tokens) == 2

    def test_empty_string(self):
        assert self.encoder.tokenize("") == []
        assert self.encoder.tokenize("   ") == []

    def test_special_characters_stripped(self):
        tokens = self.encoder.tokenize("hello-world! foo@bar.com #hashtag")
        assert "hello" in tokens
        assert "world" in tokens
        assert "foo" in tokens
        assert "bar" in tokens


class TestSparseEncoderDeterminism:
    """Tests that hashing is deterministic — the Fix #1 validation."""

    def setup_method(self):
        self.encoder = SparseEncoder()

    def test_same_input_produces_same_hash(self):
        """Critical: same token must always produce the same index."""
        result1 = self.encoder.encode("machine learning algorithms")
        result2 = self.encoder.encode("machine learning algorithms")
        assert result1 == result2

    def test_hash_consistency_across_instances(self):
        """Two different encoder instances must produce identical hashes."""
        encoder_a = SparseEncoder()
        encoder_b = SparseEncoder()
        result_a = encoder_a.encode("neural network training")
        result_b = encoder_b.encode("neural network training")
        assert result_a == result_b

    def test_known_hash_values_stable(self):
        """
        Verify that specific tokens produce consistent hash values.
        If this test breaks, it means the hashing algorithm changed —
        which would invalidate all stored sparse vectors in Qdrant.
        """
        import hashlib
        token = "machine"
        expected_hash = int(hashlib.sha256(token.encode()).hexdigest(), 16) % (2**31)
        result = self.encoder.encode(token)
        assert expected_hash in result

    def test_different_text_produces_different_hashes(self):
        result1 = self.encoder.encode("machine learning")
        result2 = self.encoder.encode("quantum computing")
        assert result1 != result2


class TestSparseEncoderEncode:
    """Tests for the encode method."""

    def setup_method(self):
        self.encoder = SparseEncoder()

    def test_empty_input_returns_empty(self):
        assert self.encoder.encode("") == {}
        assert self.encoder.encode("the a an") == {}  # all stop words

    def test_weights_in_valid_range(self):
        """All weights should be between 0.5 and 1.0 (augmented TF)."""
        result = self.encoder.encode("deep learning neural networks")
        for weight in result.values():
            assert 0.5 <= weight <= 1.0

    def test_repeated_token_gets_higher_weight(self):
        """A token repeated 3x should have a higher weight than a unique token."""
        result = self.encoder.encode("neural neural neural network")
        # "neural" appears 3x, "network" appears 1x
        tokens = self.encoder.tokenize("neural neural neural network")
        # The repeated token should get weight=1.0 (max freq)
        import hashlib
        neural_hash = int(hashlib.sha256(b"neural").hexdigest(), 16) % (2**31)
        network_hash = int(hashlib.sha256(b"network").hexdigest(), 16) % (2**31)
        assert result[neural_hash] > result[network_hash]

    def test_single_token_gets_max_weight(self):
        result = self.encoder.encode("singularity")
        assert len(result) == 1
        # Single token → freq/max_freq = 1.0 → weight = 0.5 + 0.5*1.0 = 1.0
        assert list(result.values())[0] == 1.0


class TestSparseEncoderQdrantFormat:
    """Tests for encode_for_qdrant output format."""

    def setup_method(self):
        self.encoder = SparseEncoder()

    def test_returns_tuple_of_lists(self):
        indices, values = self.encoder.encode_for_qdrant("hello world")
        assert isinstance(indices, list)
        assert isinstance(values, list)
        assert len(indices) == len(values)

    def test_indices_are_sorted(self):
        indices, _ = self.encoder.encode_for_qdrant("deep learning algorithms rock")
        assert indices == sorted(indices)

    def test_indices_are_positive_integers(self):
        indices, _ = self.encoder.encode_for_qdrant("test encoding")
        for idx in indices:
            assert isinstance(idx, int)
            assert idx >= 0

    def test_empty_input_returns_empty_lists(self):
        indices, values = self.encoder.encode_for_qdrant("")
        assert indices == []
        assert values == []

    def test_batch_encoding(self):
        texts = ["hello world", "machine learning", "deep networks"]
        results = self.encoder.encode_batch(texts)
        assert len(results) == 3
        assert all(isinstance(r, dict) for r in results)
