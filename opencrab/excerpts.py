"""Optional, document-local evidence windows with a fixed source-character budget."""

from __future__ import annotations

import re
from collections.abc import Iterable

from opencrab.reading import PassageGraph, Reading, _features, _indices

_BOUNDARY = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9“"‘(])')


class ExcerptReader:
    """Keep leading passages intact and choose one contiguous span from each additional hit.

    A reader is bound to one graph. The sentence cache belongs to that reader
    and is discarded with it. Passage identifiers always refer to the original
    document, even when the returned passage is shorter.
    """

    def __init__(self, graph: PassageGraph):
        self.graph = graph
        self._parts: dict[int, list[tuple[int, int, set[str]]]] = {}

    def _sentences(self, index: int) -> list[tuple[int, int, set[str]]]:
        if index not in self._parts:
            text = self.graph.texts[index]
            bounds = [0, *(m.end() for m in _BOUNDARY.finditer(text)), len(text)]
            self._parts[index] = [
                (a, b, _features(text[a:b])) for a, b in zip(bounds, bounds[1:], strict=False)
            ]
        return self._parts[index]

    def _window(self, index: int, weights: dict[str, float], target: int) -> tuple[str, float]:
        parts = self._sentences(index)
        hits = [sum(weights[t] for t in sorted(f & weights.keys())) for _, _, f in parts]
        best = max(range(len(parts)), key=lambda j: (hits[j], -j))
        lo = hi = best
        while parts[hi][1] - parts[lo][0] < target and (lo > 0 or hi + 1 < len(parts)):
            if lo > 0 and (hi == len(parts) - 1 or hits[lo - 1] >= hits[hi + 1]):
                lo -= 1
            else:
                hi += 1
        text = self.graph.texts[index][parts[lo][0] : parts[hi][1]].strip()
        return text, hits[best]

    def read(
        self,
        question: str,
        *,
        mode: str = "reason",
        seeds: Iterable[int] = (),
        limit: int = 12,
        pool: int = 24,
        ranking: Iterable[int] | None = None,
    ) -> Reading:
        """Use at most as many text characters as the corresponding full-passage read.

        Seeds steer graph retrieval. A separate ranking can prioritize the
        full passages when retrieval combines several different rankings.
        """
        if type(limit) is not int or type(pool) is not int or not 1 <= limit <= pool:
            raise ValueError("expected 1 <= limit <= pool")
        graph = self.graph
        ranked_seeds = _indices(seeds, len(graph.texts))
        order = ranked_seeds if ranking is None else _indices(ranking, len(graph.texts))
        initial = graph.read(question, mode=mode, seeds=ranked_seeds, limit=limit)
        if not initial.ids or pool == limit or len(initial.ids) == len(graph.texts):
            return initial
        wider = graph.read(question, mode=mode, seeds=ranked_seeds, retain=initial.ids, limit=pool)
        if wider.ids == initial.ids:
            return initial
        weights = {w: graph.weights.get(w, 0.0) for w in _features(question)}
        rank = {v: i for i, v in enumerate(order)}
        first = sorted(initial.ids, key=lambda j: (rank.get(j, len(order)), j))
        # Retain local context around the four highest-ranked initial passages.
        picked = {i: graph.texts[i] for i in first[:4]}
        spare = sum(map(len, initial.passages)) - sum(map(len, picked.values()))
        candidates = []
        for i in wider.ids:
            if i in picked:
                continue
            original = i in initial.ids
            text, peak = self._window(i, weights, 360 if original else 280)
            gain = sum(weights[w] for w in sorted(graph.features[i] & weights.keys()))
            # Prefer initial hits, high ranks and concentrated query matches.
            priority = 1.2 * original + 1.4 / (1 + rank.get(i, 70) / 4) + peak / (gain + 5) * 0.6
            candidates.append((priority, i, text))
        for _, i, text in sorted(candidates, key=lambda row: (-row[0], row[1])):
            if text and len(text) <= spare:
                picked[i] = text
                spare -= len(text)
        for i in first:
            if i in picked and len(graph.texts[i]) - len(picked[i]) <= spare:
                spare -= len(graph.texts[i]) - len(picked[i])
                picked[i] = graph.texts[i]
        ids = tuple(sorted(picked))
        return Reading(ids, tuple(picked[i] for i in ids))

    def retry(
        self, question: str, first: Reading, response: str, *, mode: str = "reason", limit: int = 48
    ) -> Reading | None:
        """Restore the original paragraphs and expand only on an explicit abstention."""
        ids = _indices(first.ids, len(self.graph.texts))
        if tuple(sorted(ids)) != first.ids or len(ids) != len(first.passages):
            raise ValueError("malformed excerpts")
        if any(
            not text.strip() or text not in self.graph.texts[i]
            for i, text in zip(ids, first.passages, strict=True)
        ):
            raise ValueError("excerpt does not match this source")
        _, refs = first.parse(response)
        if refs or not ids:
            return None
        if type(limit) is not int or limit < len(ids):
            raise ValueError("retry limit cannot discard excerpt sources")
        restored = self.graph.read(question, mode=mode, limit=limit, seeds=ids, retain=ids)
        return restored if restored != first else None
