"""Stream evidence packets for a collection of local reading questions.

Run with an installed LocalCrab or use python -m scripts.prepare_readings.
Only explicitly selected fields are copied from each question.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from pathlib import Path

from opencrab.excerpts import ExcerptReader
from opencrab.reading import PassageGraph

TASKS = {
    "Fact Retrieval": "fact",
    "Complex Reasoning": "reason",
    "Contextual Summarize": "summary",
    "Creative Generation": "creative",
}


def packets(
    corpus: dict,
    questions: list,
    seeds: dict,
    limit: int = 12,
    *,
    excerpt_pool: int | None = None,
    excerpt_modes: list[str] | None = None,
    rankings: dict | None = None,
) -> Iterator[dict]:
    """Use whole passages by default. Optionally excerpt all or selected task types."""
    if excerpt_pool is None and (excerpt_modes is not None or rankings is not None):
        raise ValueError("excerpt modes and rankings require an excerpt pool")
    if excerpt_pool is not None and (
        type(excerpt_pool) is not int or type(limit) is not int or not 1 <= limit <= excerpt_pool
    ):
        raise ValueError("expected 1 <= limit <= excerpt pool")
    if rankings is not None and not isinstance(rankings, dict):
        raise ValueError("expected a ranking map")
    modes = set(TASKS.values())
    if excerpt_modes is not None:
        if (
            not isinstance(excerpt_modes, list)
            or not excerpt_modes
            or any(not isinstance(m, str) or m not in modes for m in excerpt_modes)
        ):
            raise ValueError("expected a nonempty list of supported excerpt modes")
        modes = set(excerpt_modes)
    if (
        not isinstance(corpus, dict)
        or not isinstance(questions, list)
        or not isinstance(seeds, dict)
    ):
        raise ValueError("expected a document map, question list and optional seed map")
    graphs: dict[str, PassageGraph] = {}
    readers: dict[str, ExcerptReader] = {}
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
        if excerpt_pool is not None and mode in modes:
            if source not in readers:
                readers[source] = ExcerptReader(graphs[source])
            order = None
            if rankings is not None and uid in rankings:
                order = rankings[uid]
                if not isinstance(order, list):
                    raise ValueError("ranking must contain document-local passage numbers")
            reading = readers[source].read(
                row["question"],
                mode=mode,
                seeds=hits,
                limit=limit,
                pool=excerpt_pool,
                ranking=order,
            )
        else:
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
    parser.add_argument("--excerpt-pool", type=int, help="Candidate count for excerpt reads.")
    parser.add_argument(
        "--excerpt-mode",
        action="append",
        choices=list(TASKS.values()),
        help="Repeat to restrict excerpts to these modes. Other modes use full passages.",
    )
    parser.add_argument("--rankings", type=Path, help="Optional ranking map for excerpt reads.")
    args = parser.parse_args()
    try:
        corpus = json.loads(args.corpus.read_text(encoding="utf-8-sig"))
        questions = json.loads(args.questions.read_text(encoding="utf-8-sig"))
        seeds = json.loads(args.seeds.read_text(encoding="utf-8-sig")) if args.seeds else {}
        rankings = (
            json.loads(args.rankings.read_text(encoding="utf-8-sig")) if args.rankings else None
        )
        if args.rankings and not isinstance(rankings, dict):
            raise ValueError("expected a ranking map")
        for packet in packets(
            corpus,
            questions,
            seeds,
            args.limit,
            excerpt_pool=args.excerpt_pool,
            excerpt_modes=args.excerpt_mode,
            rankings=rankings,
        ):
            print(json.dumps(packet, ensure_ascii=False))
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
