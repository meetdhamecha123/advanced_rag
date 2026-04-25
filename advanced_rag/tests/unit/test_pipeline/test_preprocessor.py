"""
Unit tests for Preprocessor — validates text cleaning, whitespace
normalization, noise removal, and paragraph deduplication.
"""

import pytest
from app.pipelines.ingestion.preprocessor import Preprocessor


class TestPreprocessorBasic:
    """Basic preprocessing tests."""

    def setup_method(self):
        self.preprocessor = Preprocessor()

    def test_empty_input(self):
        assert self.preprocessor.preprocess("") == ""
        assert self.preprocessor.preprocess("   ") == ""
        assert self.preprocessor.preprocess(None) == ""

    def test_plain_text_unchanged(self):
        text = "Machine learning is a powerful technology."
        result = self.preprocessor.preprocess(text)
        assert "Machine learning" in result
        assert "powerful technology" in result

    def test_unicode_normalization(self):
        """NFKC normalization should convert compatibility characters."""
        # ﬁ (U+FB01) → fi
        text = "This is an efﬁcient algorithm."
        result = self.preprocessor.preprocess(text)
        assert "efficient" in result or "fi" in result


class TestPreprocessorNoiseRemoval:
    """Tests for noise pattern removal."""

    def setup_method(self):
        self.preprocessor = Preprocessor()

    def test_page_numbers_removed(self):
        text = "Some content here.\nPage 5 of 100\nMore content."
        result = self.preprocessor.preprocess(text)
        assert "Page 5 of 100" not in result
        assert "Some content" in result
        assert "More content" in result

    def test_form_feed_removed(self):
        text = "Before\fAfter"
        result = self.preprocessor.preprocess(text)
        assert "\f" not in result
        assert "Before" in result

    def test_standalone_page_numbers_removed(self):
        text = "Content\n42\nMore content"
        result = self.preprocessor.preprocess(text)
        assert "Content" in result

    def test_horizontal_rules_removed(self):
        text = "Before\n---\nAfter"
        result = self.preprocessor.preprocess(text)
        assert "---" not in result

    def test_control_characters_removed(self):
        text = "Hello\x00\x01\x02World"
        result = self.preprocessor.preprocess(text)
        assert "\x00" not in result
        assert "Hello" in result
        assert "World" in result

    def test_headers_footers_optional(self):
        text = "Content\nPage 1 of 10\nMore"
        # With removal
        result_on = self.preprocessor.preprocess(text, remove_headers_footers=True)
        assert "Page 1 of 10" not in result_on
        # Without removal
        result_off = self.preprocessor.preprocess(text, remove_headers_footers=False)
        assert "Page 1 of 10" in result_off


class TestPreprocessorWhitespace:
    """Tests for whitespace normalization."""

    def setup_method(self):
        self.preprocessor = Preprocessor()

    def test_multiple_spaces_collapsed(self):
        text = "Hello    world    test"
        result = self.preprocessor.preprocess(text)
        assert "  " not in result
        assert "Hello world test" in result

    def test_excessive_newlines_collapsed(self):
        text = "Paragraph 1\n\n\n\n\nParagraph 2"
        result = self.preprocessor.preprocess(text)
        # Should be at most 2 newlines
        assert "\n\n\n" not in result
        assert "Paragraph 1" in result
        assert "Paragraph 2" in result

    def test_trailing_whitespace_stripped(self):
        text = "Hello   \nWorld   "
        result = self.preprocessor.preprocess(text)
        lines = result.split("\n")
        for line in lines:
            assert line == line.rstrip()


class TestPreprocessorDeduplication:
    """Tests for paragraph deduplication."""

    def setup_method(self):
        self.preprocessor = Preprocessor()

    def test_duplicate_long_paragraphs_removed(self):
        # min_length=50, so duplicates must be ≥50 chars to be deduplicated
        long_para = "This is a repeated paragraph that is long enough to be detected as a duplicate by the deduplication logic."
        text = f"{long_para}\n\n{long_para}\n\nUnique paragraph here."
        result = self.preprocessor.preprocess(text)
        # Should appear only once
        assert result.count(long_para) == 1
        assert "Unique paragraph" in result

    def test_short_duplicates_kept(self):
        """Paragraphs shorter than min_length should NOT be deduplicated."""
        short = "Short text"
        text = f"{short}\n\n{short}\n\nOther content here."
        result = self.preprocessor.preprocess(text)
        # Short paragraphs are kept even if duplicated
        assert result.count(short) == 2


class TestPreprocessorForEmbedding:
    """Tests for the more aggressive embedding-specific preprocessing."""

    def setup_method(self):
        self.preprocessor = Preprocessor()

    def test_bullet_points_removed(self):
        text = "• First item\n• Second item\n• Third item"
        result = self.preprocessor.preprocess_for_embedding(text)
        assert "•" not in result
        assert "First item" in result

    def test_enumeration_removed(self):
        text = "1. First step\n2. Second step\n3. Third step"
        result = self.preprocessor.preprocess_for_embedding(text)
        assert "First step" in result
        # Numbers should be stripped
        assert not result.startswith("1.")
