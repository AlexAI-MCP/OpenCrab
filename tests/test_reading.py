import json

import pytest
from click.testing import CliRunner

from opencrab.cli import main
from opencrab.reading import PassageGraph


def test_one_hop_phrase_bridge_and_determinism():
    texts = ["Orion used the sunset ledger."] + ["unrelated"] * 8
    texts += ["The sunset ledger records the transfer."]
    graph = PassageGraph(texts)
    first = graph.read("Orion", limit=4)
    assert first.ids == (0, 1, 2, 9)
    assert first == graph.read("Orion", limit=4)
    assert first.passages == tuple(texts[i] for i in first.ids)
    assert graph.read("missing", limit=2).ids == ()


def test_retry_is_local_and_preserves_initial_hits():
    graph = PassageGraph(["Amber wax", "The seal broke.", "Amber box", "Sealed again."])
    first = graph.read("Amber", limit=1)
    assert graph.retry("Amber", first, f"P{first.ids[0]}|The wax.") is None
    more = graph.retry("Amber", first, "NONE|Not stated.", limit=4)
    assert more is not None
    assert set(first.ids) < set(more.ids)
    assert graph.retry("Amber", more, "NONE|Not stated.", limit=4) is None
    other = PassageGraph(["private"] * 4)
    with pytest.raises(ValueError):
        other.retry("Amber", first, "NONE|Not stated.")


@pytest.mark.parametrize("seed", [-1, 2, True, "0", 1.5])
def test_invalid_seeds(seed):
    with pytest.raises(ValueError):
        PassageGraph(["x", "y"]).read("test", seeds=[seed])


@pytest.mark.parametrize("docs", [[], "abc", ["one", ""], ["a", None]])
def test_invalid_input(docs):
    with pytest.raises(ValueError):
        PassageGraph(docs)


@pytest.mark.parametrize(
    "response",
    ["P2|False", "P1,P1|Repeated", "NONE|Claim", "P0|", "P0|x|y", "P1|a\nP0|b", ""],
)
def test_unavailable_or_ambiguous_citations(response):
    selection = PassageGraph(["red", "green", "blue"]).read("red", limit=2)
    with pytest.raises(ValueError):
        selection.parse(response)


def test_input_order_unicode_and_retained_evidence():
    graph = PassageGraph(["기록", "공사 계약", "계약 변경", "내역"])
    reading = graph.read("계약", retain=[3, 3], limit=2)
    assert reading.ids == (1, 3)
    assert reading.parse("P3, P1|답변") == ("답변", (3, 1))
    assert graph.read("notfound", seeds=[2], limit=1).ids == (2,)
    with pytest.raises(ValueError):
        graph.read("계약", retain=[0, 1], limit=1)


def test_cli_retry_and_check(tmp_path):
    runner = CliRunner()
    src = tmp_path / "doc.json"
    answer = tmp_path / "answer.txt"
    src.write_text(json.dumps(["Copper", "Steel", "Bronze"]))
    args = ["read-evidence", str(src), "Copper", "--limit", "1", "--mode", "fact"]
    result = runner.invoke(main, args)
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["request"]["passages"] == [{"id": "P0", "text": "Copper"}]
    answer.write_text("NONE|Not stated.")
    args += ["--response-file", str(answer)]
    retry = json.loads(runner.invoke(main, args).output)
    assert retry["status"] == "retry"
    assert len(retry["request"]["passages"]) == 3
    answer.write_text("P2|Bronze")
    assert runner.invoke(main, args).exit_code != 0
    answer.write_text("P0|Copper")
    assert json.loads(runner.invoke(main, args).output)["status"] == "citations_checked"
    src.write_text('{"passage":"not an array"}')
    assert runner.invoke(main, args).exit_code != 0


def test_many_questions_exclude_labels_and_keep_documents_separate():
    from scripts.prepare_readings import packets

    doc = {"left": ["Orange juice"], "right": ["Orange peel"]}
    item = {
        "uid": "a",
        "question": "Orange",
        "question_type": "Fact Retrieval",
        "source": "left",
        "answer": "hidden",
        "evidence": "hidden",
    }
    rows = list(packets(doc, [item, dict(item, uid="b", source="right")], {}))
    assert "hidden" not in json.dumps(rows)
    assert rows[0]["passages"] == [{"id": "P0", "text": "Orange juice"}]
    assert rows[1]["passages"] == [{"id": "P0", "text": "Orange peel"}]
    with pytest.raises(ValueError):
        list(packets(doc, [item, item], {}))
    with pytest.raises(ValueError):
        list(packets(doc, [item], {"a": [20]}))
