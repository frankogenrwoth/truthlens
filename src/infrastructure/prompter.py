"""Console metadata prompter for the indexing pipeline.

`InteractiveMetadataPrompter` implements the `MetadataPrompter` port for
terminal runs of `scripts/index_corpus.py`: it asks on stdin for a missing
metadata value and returns what the user typed. When stdin is not an
interactive terminal (piped runs, CI) it returns an empty string so indexing
proceeds with the key left empty.
"""

from __future__ import annotations

import sys


class InteractiveMetadataPrompter:
    """Prompts the user on the console for a missing metadata value."""

    def prompt(self, source: str, key: str, hint: str = "") -> str:
        if not sys.stdin.isatty():
            return ""
        hint_text = f' (e.g. "{hint}")' if hint else ""
        try:
            value = input(
                f'[{source}] metadata key "{key}" is missing{hint_text}. '
                "Enter a value (leave empty to skip): "
            )
        except EOFError:
            return ""
        return value.strip()
