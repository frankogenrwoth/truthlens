"""PromptLoader — loads the versioned prompt registry from YAML.

Reads `prompts/prompts.yml` with PyYAML, requires and exposes the
top-level `VERSION` key, and serves prompt text by name. The loader is
the single source of truth other infrastructure/application code uses
to obtain prompt templates.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from src.config import ROOT_DIR

DEFAULT_PROMPTS_FILE = ROOT_DIR / "prompts" / "prompts.yml"


class PromptLoader:
    """Load and serve versioned prompts from a YAML registry.

    The file must open with a `VERSION:` key; the loader acknowledges it
    by validating it exists and exposing it as `.version`.
    """

    def __init__(
        self,
        *,
        path: Path | str | None = None,
        required_version: str | None = None,
    ) -> None:
        self.path = Path(path) if path else DEFAULT_PROMPTS_FILE
        self.required_version = required_version
        self.raw: dict = self._load()
        self._acknowledge_version()

    def _load(self) -> dict:
        if not self.path.exists():
            raise FileNotFoundError(
                f"Prompt registry not found: {self.path}"
            )
        with self.path.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
        if not isinstance(data, dict):
            raise ValueError(
                f"Prompt registry must be a YAML mapping, got "
                f"{type(data).__name__} from {self.path}"
            )
        return data

    def _acknowledge_version(self) -> None:
        if "VERSION" not in self.raw:
            raise ValueError(
                f"Prompt registry {self.path} is missing the required "
                f"top-level 'VERSION' key"
            )
        self.version = str(self.raw["VERSION"])
        if self.required_version is not None and self.version != self.required_version:
            raise ValueError(
                f"Prompt registry version mismatch: expected "
                f"{self.required_version!r}, found {self.version!r} in {self.path}"
            )

    @property
    def prompts(self) -> dict:
        return self.raw.get("prompts", {})

    def names(self) -> list[str]:
        """Return the names of all registered prompts, in file order."""
        return list(self.prompts.keys())

    def get_prompt(self, name: str) -> str:
        """Return the prompt text for `name`.

        Raises `KeyError` when `name` is not registered.
        """
        return self.get(name)

    def get(self, name: str) -> str:
        entry = self.prompts.get(name)
        if entry is None:
            raise KeyError(
                f"Unknown prompt {name!r} — registered prompts: "
                f"{', '.join(self.names()) or '(none)'}"
            )
        if not isinstance(entry, dict) or "content" not in entry:
            raise ValueError(
                f"Prompt {name!r} in {self.path} must be a mapping with "
                f"a 'content' field"
            )
        return str(entry["content"]).strip()