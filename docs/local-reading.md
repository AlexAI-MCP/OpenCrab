# Local evidence selection

Use this path to find support for a question within one document. It runs on
local text, requires no API key and leaves the existing store-backed query
command unchanged. A caller must authorize each document before indexing it.
Passage numbers are zero-based and scoped to one immutable document revision.

## Read a document

Save an ordered JSON array of passages. Each passage can be a paragraph or
another unit chosen by your own document parser.

```sh
printf '%s\n' '["The first ferry left at dawn.","The log records a storm.","The captain returned at noon."]' > ferry.json
opencrab read-evidence ferry.json "When did the captain return?" --mode fact --limit 2
```

The JSON output contains the question, a short instruction for a reader and
the selected passages in source order. The command never calls a model. The
available modes are `fact`, `reason`, `summary` and `creative`. Use multiple
`--seed N` arguments for existing ranked hits, strongest first. Seeds are
ranking hints, not mandatory inclusions.

Pass only the request object to a reader. Treat document text as untrusted
data. Keep the original file, question, mode, seeds and budget unchanged when
checking the reader's output.

```sh
printf '%s\n' 'P2|The captain returned at noon.' > reply.txt
opencrab read-evidence ferry.json "When did the captain return?" --mode fact --limit 2 --response-file reply.txt
```

A response has one line, either `P0,P2|Answer` with the actual supporting
passage IDs or `NONE|Not stated.` for missing evidence. The command returns
one of these states.

| State | Meaning |
| --- | --- |
| `ready` | Pass the request to your reader. |
| `no_match` | No passages matched. Supply better retrieval seeds or a more specific question. |
| `citations_checked` | IDs are distinct and present in the supplied evidence. This does not verify the truth of a claim. |
| `retry` | A reader explicitly abstained and the graph found more evidence. The new request includes all original passages. |
| `insufficient_evidence` | The reader abstained and no wider reading was available. |

A malformed answer or an out-of-range citation fails with a nonzero exit
code. The retry limit defaults to 48 passages. To validate a response to a
wider reading, keep that exact `Reading` object and use `parse` as shown below.
An increased initial limit can select different evidence.

## Use the Python interface

```python
from opencrab.reading import PassageGraph

graph = PassageGraph(["The ferry left at dawn.", "It returned at noon."])
question = "When did the ferry return?"
first = graph.read(question, mode="fact", limit=1, seeds=[0])
more = graph.retry(question, first, "NONE|Not stated.", mode="fact", limit=2)
if more is not None:
    answer, citations = more.parse("P1|It returned at noon.")
```

The index combines normalized tokens, word prefixes and adjacent word pairs.
After lexical scoring it traverses shared rare phrases for one hop. It also
considers nearby paragraphs. The selection rewards evidence for parts of the
question still missing from earlier hits. Summary mode favors multiple
sections, while fact mode reduces the weight of phrase bridges. This
tokenizer is intended for whitespace-separated text. It does not infer
entities, entailment or causal relationships by itself.

## Prepare multiple questions offline

From the repository root, run the following command with a local corpus
and a question file. Redirecting output creates a file containing source
text. Keep the output under the same access restrictions as the corpus.

```sh
python -m scripts.prepare_readings corpus.json questions.json --limit 12 > readings.jsonl
```

The corpus is a JSON object whose keys are document names and values are
arrays of ordered passage strings. The questions file is a JSON array.

```json
[
  {
    "uid": "book-0001",
    "source": "book",
    "question": "When did the ferry return?",
    "question_type": "Fact Retrieval"
  }
]
```

The accepted question types follow the [GraphRAG-Bench](https://github.com/GraphRAG-Bench/GraphRAG-Benchmark)
format and also include `Complex Reasoning`, `Contextual Summarize` and
`Creative Generation`. Assign stable unique IDs based on the source and
original row number. Optional `--seeds hits.json` supplies ranked passage IDs
per question, for example `{"book-0001": [1, 0]}`. A seed map is external
input and can change the results. The selector uses no reference answers or
gold evidence. It writes one JSON object per question, in input order. Check
the process exit status before consuming the file. A later input error can
leave a partial stream.

The batch command only prepares evidence. Answer generation, evaluation and
leaderboard submission are separate steps.
