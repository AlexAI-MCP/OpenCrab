import json

import pytest
from click.testing import CliRunner

from opencrab.excerpts import ExcerptReader
from opencrab.reading import PassageGraph, Reading
from opencrab.reading_cli import read_evidence


def source(n=32):
    return [
        f"Entry {j} begins. "
        + ("Context about the northern site. " * 11)
        + f"The Orion permit was signed by inspector {j}. "
        + ("Other details follow. " * 18)
        for j in range(n)
    ]


@pytest.mark.parametrize("mode", ["reason", "summary", "creative", "fact"])
def test_budget_verbatim_scope_and_cache(mode):
    g = PassageGraph(source())
    reader = ExcerptReader(g)
    full = g.read("Orion permit", mode=mode, seeds=range(28))
    b = reader.read("Orion permit", mode=mode, seeds=iter(range(28)))
    assert b == reader.read("Orion permit", mode=mode, seeds=range(28))
    assert len(b.ids) > len(full.ids)
    assert tuple(sorted(set(b.ids))) == b.ids
    assert sum(map(len, b.passages)) <= sum(map(len, full.passages))
    for i, s in zip(b.ids, b.passages, strict=True):
        assert s in g.texts[i] and "Orion permit" in s
    for i in sorted(full.ids)[:4]:
        assert b.passages[b.ids.index(i)] == g.texts[i]
    assert reader.retry("Orion", b, f"P{b.ids[0]}|Signed.") is None
    expanded = reader.retry("Orion permit", b, "NONE|Not stated.", limit=len(b.ids))
    assert expanded and expanded.ids == b.ids
    assert expanded.passages == tuple(g.texts[i] for i in b.ids)
    assert reader.retry("Orion permit", expanded, "NONE|Not stated.", limit=len(b.ids)) is None
    with pytest.raises(ValueError):
        reader.retry("Orion", b, "NONE|Not stated.", limit=1)


def test_ranked_hits_and_unmatched_questions():
    g = PassageGraph(source())
    reader = ExcerptReader(g)
    seeds = list(range(30))
    ordinary = g.read("Orion", seeds=seeds)
    ranked = ordinary.ids[::-1]
    b = reader.read("Orion", seeds=seeds, ranking=iter(ranked))
    assert all(g.texts[i] in b.passages for i in ranked[:4])
    assert reader.read("Orion", seeds=seeds, pool=12) == ordinary
    missing = reader.read("Quasar")
    assert missing == Reading((), ())
    assert reader.retry("Quasar", missing, "NONE|Not stated.") is None


@pytest.mark.parametrize(
    "options", [{"pool": 3}, {"limit": True}, {"pool": True}, {"ranking": [-1]}, {"seeds": [False]}]
)
def test_bad_ranks_or_budget(options):
    with pytest.raises(ValueError):
        ExcerptReader(PassageGraph(source(2))).read("Orion", **options)


@pytest.mark.parametrize(
    "row",
    [
        Reading((0,), ("unrelated",)),
        Reading((0, 0), ("red", "red")),
        Reading((0,), ()),
        Reading((0,), ("",)),
        Reading((1,), ("red",)),
    ],
)
def test_retry_rejects_invalid_scope(row):
    with pytest.raises(ValueError):
        ExcerptReader(PassageGraph(["red", "blue"])).retry("red", row, "NONE|Not stated.")


def test_excerpts_cli(tmp_path):
    docs = source()
    src = tmp_path / "input.json"
    src.write_text(json.dumps(docs))
    args = [str(src), "Orion permit", "--excerpt-pool", "24"]
    runner = CliRunner()
    response = runner.invoke(read_evidence, args)
    assert response.exit_code == 0, response.output
    packets = json.loads(response.output)["request"]["passages"]
    assert len(packets) > 12
    assert all(item["text"] in docs[int(item["id"][1:])] for item in packets)
    answer = tmp_path / "answer.txt"
    args += ["--response-file", str(answer)]
    answer.write_text(packets[-1]["id"] + "|OK")
    assert json.loads(runner.invoke(read_evidence, args).output)["status"] == "citations_checked"
    answer.write_text("NONE|Not stated.")
    retry = json.loads(runner.invoke(read_evidence, args).output)
    assert retry["status"] == "retry"
    assert all(item["text"] == docs[int(item["id"][1:])] for item in retry["request"]["passages"])
