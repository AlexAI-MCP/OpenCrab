"""Passage graph for source-scoped, model-independent reading tasks."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

_STOP = frozenset(
    "a an and are as at be by did do does for from had has have he her his how in is it "
    "of on or she that the their there they this to was were what when where which who why "
    "will with would you your about based text passage given using describe explain write".split()
)
_MODES = {"fact", "reason", "summary", "creative"}


def _terms(text: str) -> list[str]:
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())
    return [word for word in words if word not in _STOP]


def _features(text: str) -> set[str]:
    terms = _terms(text)
    return (
        set(terms)
        | {word[:5] + "*" for word in terms if len(word) >= 6}
        | {" ".join(pair) for pair in zip(terms, terms[1:], strict=False)}
    )


def _indices(values: Iterable[int], size: int) -> list[int]:
    result = list(values)
    if any(type(i) is not int or not 0 <= i < size for i in result):
        raise ValueError("passage index outside this source")
    return list(dict.fromkeys(result))


@dataclass(frozen=True)
class Reading:
    """One document, in source order. Every ID is local to that document."""

    ids: tuple[int, ...]
    passages: tuple[str, ...]

    def parse(self, output: str) -> tuple[str, tuple[int, ...]]:
        """Check citation syntax and scope. Entailment requires separate evaluation."""
        if not isinstance(output, str) or len(output.strip().splitlines()) != 1:
            raise ValueError("expected a single response line")
        fields, sep, answer = output.strip().partition("|")
        fields, answer = fields.strip(), answer.strip()
        if not sep or not answer or "|" in answer:
            raise ValueError("expected citations followed by a single answer")
        if fields == "NONE" and answer.casefold().removesuffix(".") == "not stated":
            return answer, ()
        if not re.fullmatch(r"P[0-9]+(?:\s*,\s*P[0-9]+)*", fields):
            raise ValueError("invalid citations")
        refs = tuple(int(s) for s in re.findall(r"[0-9]+", fields))
        if len(set(refs)) != len(refs) or not set(refs).issubset(self.ids):
            raise ValueError("duplicate or unavailable citation")
        if answer.casefold().removesuffix(".") == "not stated":
            raise ValueError("use NONE for abstentions")
        return answer, refs


class PassageGraph:
    """Build once per authorized document. No shared index, model or network."""

    def __init__(self, paragraphs: Sequence[str]):
        if isinstance(paragraphs, (str, bytes)) or not paragraphs:
            raise ValueError("expected a nonempty sequence of passages")
        if any(not isinstance(t, str) or not t.strip() for t in paragraphs):
            raise ValueError("expected nonempty text passages")
        self.texts = tuple(paragraphs)
        self.features = [_features(text) for text in self.texts]
        self.postings: dict[str, list[int]] = defaultdict(list)
        for i, terms in enumerate(self.features):
            for term in terms:
                self.postings[term].append(i)
        self.weights = {
            term: math.log((len(self.texts) + 1) / (len(ids) + 0.5))
            * (0.36 if term.endswith("*") else 1.35 if " " in term else 1.0)
            for term, ids in self.postings.items()
        }

    def _bridges(self, anchors: list[int], query: set[str]) -> Counter[int]:
        # Traverse rare shared phrases one hop, limiting high-degree terms.
        votes: Counter[int] = Counter()
        for rank, i in enumerate(anchors):
            terms = [
                t for t in self.features[i] - query if " " in t and 2 <= len(self.postings[t]) <= 8
            ]
            for t in sorted(terms, key=lambda x: (-self.weights[x], x))[:12]:
                for j in self.postings[t]:
                    if j != i:
                        votes[j] += 1 / (rank + 2)
        return votes

    def read(
        self,
        question: str,
        *,
        mode: str = "reason",
        seeds: Iterable[int] = (),
        limit: int = 12,
        retain: Iterable[int] = (),
    ) -> Reading:
        """Fuse optional ranked hits, lexical matches, phrase links and local context."""
        if not isinstance(question, str) or not question.strip():
            raise ValueError("expected a question")
        if mode not in _MODES or type(limit) is not int or limit < 1:
            raise ValueError("invalid mode or passage budget")
        n = len(self.texts)
        supplied = _indices(seeds, n)
        chosen = _indices(retain, n)
        if len(chosen) > limit:
            raise ValueError("retained evidence exceeds budget")
        query = _features(question)
        scores: Counter[int] = Counter()
        for term in sorted(query):
            for i in self.postings.get(term, ()):
                scores[i] += self.weights[term]
        lexical = sorted(scores, key=lambda i: (-scores[i], i))
        if not lexical and not supplied:
            return self._reading(chosen)
        scale = max(scores.values(), default=1.0)
        prior = {i: 1 / (1 + j / 4) for j, i in enumerate(supplied)}
        anchors = list(dict.fromkeys(supplied[:3] + lexical[:3]))
        bridge = self._bridges(anchors, query)
        candidates = set(lexical) | set(supplied) | set(bridge)
        for i in anchors:
            candidates.update(range(max(0, i - 2), min(n, i + 3)))
        candidates.difference_update(chosen)
        strength = {
            i: scores[i] / scale
            + 0.85 * prior.get(i, 0)
            + (0.12 if mode == "fact" else 0.33) * min(bridge[i], 1)
            for i in candidates
        }
        covered = {t for i in chosen for t in query.intersection(self.features[i])}
        while candidates and len(chosen) < limit:

            def priority(i: int) -> tuple[float, int]:
                fresh = sorted(query.intersection(self.features[i]) - covered)
                gain = sum(self.weights[t] for t in fresh) / scale
                bonus = 0.8 if mode in {"summary", "reason"} else 0.4
                return (strength[i] + bonus * gain, -i)

            best = max(candidates, key=priority)
            # Leave space for independent events when summarizing across sections.
            window = [best]
            if len(chosen) < (3 if mode == "summary" else 6):
                window.extend((best - 1, best + 1))
            for i in window:
                if i in candidates and len(chosen) < limit:
                    chosen.append(i)
                    candidates.remove(i)
                    covered.update(query.intersection(self.features[i]))
        return self._reading(chosen)

    def _reading(self, chosen: Sequence[int]) -> Reading:
        ids = tuple(sorted(chosen))
        return Reading(ids, tuple(self.texts[i] for i in ids))

    def retry(
        self, question: str, first: Reading, response: str, *, mode: str = "reason", limit: int = 48
    ) -> Reading | None:
        """Widen only for an explicit abstention. Never displace the initial evidence."""
        ids = _indices(first.ids, len(self.texts))
        if self._reading(ids) != first:
            raise ValueError("initial reading does not match this source")
        _, refs = first.parse(response)
        if refs:
            return None
        expanded = self.read(question, mode=mode, limit=limit, retain=ids, seeds=ids)
        return expanded if len(expanded.ids) > len(ids) else None
