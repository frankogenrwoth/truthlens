"""Unit tests for heading-aware and legislation subsection chunking."""

from __future__ import annotations

import unittest

from src.utils.chunking import chunk_markdown


SAMPLE_ACT = """\
# Uganda

# Employment Act

## Part I – Preliminary

### 1. Application of Act

**(1)** Except as otherwise provided in this Act, this Act applies to all employees employed by an employer under a contract of service.

**(2)** This Act does not apply to—

- **(a)** employers and their dependent relatives when dependant relatives are the only employees in a family undertaking; and
- **(b)** the Uganda Peoples' Defence Forces, other than their civilian employees.

**(3)** The Minister may, after consultation with the Board, by regulations exclude limited categories of employed persons.

### 2. Interpretation

In this Act, unless the context otherwise requires—

**"Board"** means the Labour Advisory Board established by section 20;

**"employee"** means any person who has entered into a contract of service.
"""


class ChunkingTests(unittest.TestCase):
    def test_subsection_boundaries_are_separate_chunks(self) -> None:
        chunks = chunk_markdown(SAMPLE_ACT)

        first = next(c for c in chunks if "**(1)**" in c and "**(2)**" not in c)
        second = next(c for c in chunks if "**(2)**" in c)
        third = next(c for c in chunks if "**(3)**" in c)

        self.assertNotIn("**(2)**", first)
        self.assertNotIn("**(3)**", first)
        self.assertNotIn("**(1)**", second)
        self.assertNotIn("**(3)**", second)
        self.assertNotIn("**(1)**", third)
        self.assertNotIn("**(2)**", third)
        self.assertIn("contract of service", first)

    def test_lettered_children_stay_with_parent_subsection(self) -> None:
        chunks = chunk_markdown(SAMPLE_ACT)
        second = next(c for c in chunks if "**(2)**" in c)

        self.assertIn("- **(a)**", second)
        self.assertIn("- **(b)**", second)
        self.assertNotIn("**(3)**", second)

    def test_heading_path_includes_part_and_section(self) -> None:
        chunks = chunk_markdown(SAMPLE_ACT)
        first = next(c for c in chunks if "**(1)**" in c and "**(2)**" not in c)

        self.assertIn("## Part I – Preliminary", first)
        self.assertIn("### 1. Application of Act", first)

    def test_sections_without_subsections_use_paragraph_packing(self) -> None:
        chunks = chunk_markdown(SAMPLE_ACT)
        interpretation = [c for c in chunks if "### 2. Interpretation" in c]

        self.assertTrue(interpretation)
        self.assertTrue(
            any('**"Board"**' in c and '**"employee"**' in c for c in interpretation)
        )

    def test_oversized_subsection_still_splits(self) -> None:
        words = " ".join(f"word{i}" for i in range(500))
        text = f"""\
## Part I – Preliminary

### 1. Long section

**(1)** {words}

**(2)** Short second subsection.
"""
        chunks = chunk_markdown(text)
        with_start = [c for c in chunks if "word0" in c]
        with_end = [c for c in chunks if "word499" in c]
        short = next(c for c in chunks if "**(2)**" in c)

        self.assertTrue(with_start)
        self.assertTrue(with_end)
        self.assertNotEqual(with_start[0], with_end[0])
        self.assertNotIn("**(2)**", with_start[0])
        self.assertIn("Short second subsection", short)
        self.assertIn("## Part I – Preliminary", short)


if __name__ == "__main__":
    unittest.main()
