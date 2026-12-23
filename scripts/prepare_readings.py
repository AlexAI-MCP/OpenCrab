"""Stream evidence packets for a collection of local reading questions.

Run with an installed LocalCrab or use python -m scripts.prepare_readings.
Only explicitly selected fields are copied from each question.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from pathlib import Path

from opencrab.reading import PassageGraph

TASKS = {
    "Fact Retrieval": "fact",
    "Complex Reasoning": "reason",
    "Contextual Summarize": "summary",
    "Creative Generation": "creative",
}


def packets(corpus: dict, questions: list, seeds: dict, limit: int = 12) -> Iterator[dict]:
    if (
        not isinstance(corpus, dict)
        or not isinstance(questions, list)
        or not isinstance(seeds, dict)
    ):
        raise ValueError("expected a document map, question list and optional seed map")
    graphs: dict[str, PassageGraph] = {}
    seen = set()
    for row in questions:
        if not isinstance(row, dict):
            raise ValueError("expected a question object")
        uid, source = row["uid"], row["source"]
        if not isinstance(uid, str) or not uid or uid in seen:
            raise ValueError("each question requires a distinct nonempty uid")
        seen.add(uid)
        if not isinstance(source, str) or not isinstance(corpus.get(source), list):
            raise ValueError("unknown source or invalid passage list")
        if source not in graphs:
            graphs[source] = PassageGraph(corpus[source])
        mode = TASKS[row["question_type"]]
        hits = seeds.get(uid, [])
        if not isinstance(hits, list):
            raise ValueError("seed list must contain document-local passage numbers")
        reading = graphs[source].read(row["question"], mode=mode, seeds=hits, limit=limit)
        yield {
            "uid": uid,
            "source": source,
            "mode": mode,
            "question": row["question"],
            "passages": [
                {"id": f"P{i}", "text": text}
                for i, text in zip(reading.ids, reading.passages, strict=True)
            ],
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("questions", type=Path)
    parser.add_argument("--seeds", type=Path)
    parser.add_argument("--limit", type=int, default=12)
    args = parser.parse_args()
    try:
        corpus = json.loads(args.corpus.read_text(encoding="utf-8-sig"))
        questions = json.loads(args.questions.read_text(encoding="utf-8-sig"))
        seeds = json.loads(args.seeds.read_text(encoding="utf-8-sig")) if args.seeds else {}
        for packet in packets(corpus, questions, seeds, args.limit):
            print(json.dumps(packet, ensure_ascii=False))
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
