import json
import sys

import pytest

from opencrab.excerpts import ExcerptReader
from opencrab.reading import PassageGraph
from scripts.prepare_readings import main, packets


def fixture_data():
    doc = [
        f"Record {i}. "
        + "The meeting continued. " * 24
        + "Orion was approved. "
        + "Discussion resumed. " * 30
        for i in range(32)
    ]
    tasks = ["Fact Retrieval", "Complex Reasoning", "Contextual Summarize", "Creative Generation"]
    questions = [
        dict(uid=str(i), source="a", question="Orion", question_type=k, answer="unused")
        for i, k in enumerate(tasks)
    ]
    return {"a": doc}, questions, {q["uid"]: list(range(28)) for q in questions}


def test_batch_cli_routes_and_ranks(tmp_path, monkeypatch, capsys):
    docs, qs, seeds = fixture_data()
    ranks = {"0": list(reversed(seeds["0"]))}
    paths = []
    for i, obj in enumerate((docs, qs, seeds, ranks)):
        p = tmp_path / f"{i}.json"
        p.write_text(json.dumps(obj))
        paths.append(str(p))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "prepare",
            *paths[:2],
            "--seeds",
            paths[2],
            "--rankings",
            paths[3],
            "--excerpt-pool",
            "24",
            "--excerpt-mode",
            "fact",
            "--excerpt-mode",
            "reason",
        ],
    )
    main()
    rows = [json.loads(s) for s in capsys.readouterr().out.splitlines()]
    default = list(packets(docs, qs, seeds))
    assert len(rows) == 4 and rows[2:] == default[2:]
    reader = ExcerptReader(PassageGraph(docs["a"]))
    for row in rows[:2]:
        uid = row["uid"]
        expected = reader.read("Orion", mode=row["mode"], seeds=seeds[uid], ranking=ranks.get(uid))
        assert row["passages"] == [
            {"id": f"P{i}", "text": text}
            for i, text in zip(expected.ids, expected.passages, strict=True)
        ]
        assert len(expected.ids) > 12 and "answer" not in row
    all_excerpts = list(packets(docs, qs, seeds, excerpt_pool=24))
    assert all_excerpts[0] != rows[0]
    assert all_excerpts[1] == rows[1]
    assert all(r != old for r, old in zip(all_excerpts, default, strict=True))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"excerpt_pool": 5},
        {"excerpt_pool": True},
        {"excerpt_modes": ["reason"]},
        {"rankings": {}},
        {"excerpt_pool": 24, "excerpt_modes": ["unknown"]},
        {"excerpt_pool": 24, "excerpt_modes": []},
        {"excerpt_pool": 24, "rankings": []},
        {"excerpt_pool": 24, "rankings": {"0": None}},
        {"excerpt_pool": 24, "rankings": {"0": [32]}},
    ],
)
def test_invalid_batch_options(kwargs):
    with pytest.raises(ValueError):
        list(packets(*fixture_data(), **kwargs))
