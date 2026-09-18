"""Simple RAG evaluation script for the provisional Week 3 corpus."""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.infrastructure.corpus import SimpleCorpusRetriever

QUESTIONS = [
    {"question": "What is the capital of Uganda?", "type": "answerable", "expected": ["kampala"]},
    {"question": "Which river flows through Uganda?", "type": "answerable", "expected": ["nile"]},
    {"question": "When did Uganda gain independence?", "type": "answerable", "expected": ["1962"]},
    {"question": "What are the main drivers of Uganda's economy?", "type": "answerable", "expected": ["agriculture", "services"]},
    {"question": "What is Kampala's role in government?", "type": "answerable", "expected": ["government"]},
    {"question": "What is Uganda's population size in recent years?", "type": "partially_answerable", "expected": ["45", "million"]},
    {"question": "How many people live in Kampala?", "type": "partially_answerable", "expected": ["kampala"]},
    {"question": "Which countries share borders with Uganda?", "type": "partially_answerable", "expected": ["kenya", "south", "sudan", "tanzania", "rwanda"]},
    {"question": "What water resources are important to Uganda?", "type": "partially_answerable", "expected": ["lake", "victoria", "nile"]},
    {"question": "What are the main sources of Uganda's income?", "type": "partially_answerable", "expected": ["agriculture", "services", "oil"]},
    {"question": "What was Uganda's exact inflation rate in 2027?", "type": "unanswerable", "expected": []},
    {"question": "Which Ugandan football club won the 2025 league?", "type": "unanswerable", "expected": []},
    {"question": "What is the exact GDP of Uganda for 2026?", "type": "unanswerable", "expected": []},
    {"question": "Which airline is the national carrier of Uganda?", "type": "unanswerable", "expected": []},
    {"question": "What is the exact number of lakes in Uganda?", "type": "unanswerable", "expected": []},
]


def evaluate() -> list[dict[str, object]]:
    retriever = SimpleCorpusRetriever()
    rows: list[dict[str, object]] = []
    for item in QUESTIONS:
        hits = retriever.search(item["question"], top_k=3)
        text = "\n".join(result["text"] for result in hits)
        passed = False
        if item["expected"]:
            passed = any(term.lower() in text.lower() for term in item["expected"])
        else:
            passed = not hits
        rows.append(
            {
                "question": item["question"],
                "type": item["type"],
                "expected": item["expected"],
                "matches": [result["title"] for result in hits],
                "passed": passed,
            }
        )
    return rows


if __name__ == "__main__":
    rows = evaluate()
    print(json.dumps(rows, indent=2))
