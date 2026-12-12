# Architecture

```
pinned .rst sources ──> parser ──> section-aware chunks ──> SQLite FTS5 (BM25)  ┐
 (data/manifest.json)                 (deterministic ids)└> bge-small vectors   ┤ per version
                                                                                │
question ─> validate ─> pick version(s) ─> retrieve (lexical | dense | RRF | rerank)
                                              │
                                     evidence gate ──> abstain, with a reason
                                              │
                          injection filter ──> citable units (sentences, code blocks)
                                              │
                      quote sources  ◄────────┴────────►  local LLM (Ollama, no tools)
                                              │                 │ JSON claims + source numbers
                                     mechanical citation checks ┘
                                              │
                              answer + citations + version differences + request log
```

## Modules (`src/evidence_desk/`)
| File | Responsibility |
|---|---|
| `rst.py` | Headings, API entries, code, tables, version notes, page anchors |
| `chunking.py` | `section` and `window` strategies, deterministic identifiers |
| `ingest.py` | Records per version, in-version deduplication, change report |
| `index.py` | Full rebuild into a staging directory, then swap; per-version load |
| `retrieval.py` | Four modes; every hit keeps its lexical, dense and rerank rank/score |
| `answer/` | Evidence gate, citable units, Ollama client and claim checks |
| `service.py` | The request workflow |
| `api.py` | FastAPI, loopback only, serves `site/` |

## Decisions
- **No vector database.** About 2,000 vectors of 384 floats per version; an exact dot product
  takes well under the time of embedding the query.
- **SQLite FTS5** ships with Python. `_` is a token character so `lru_cache` matches exactly,
  and split parts are indexed in a lower-weighted column.
- **Reciprocal rank fusion** (k=60, top 50 from each list) needs no score normalisation.
- **ONNX Runtime directly**, not PyTorch: far smaller install on a machine short of disk.
- **Citations by source number.** Source sentences are numbered in the prompt; the model returns
  numbers, and the quoted text shown to the user is always copied from the index, never from
  the model. This makes a fabricated quotation impossible. It does not make a claim true.
- **The evidence gate is rules plus one score.** Unsupported versions and unknown identifiers are
  refused by rule. Otherwise the reranker must rate one retrieved passage at least 3.0. Similarity
  and word-coverage thresholds remain available but are off: they added nothing on the tuning
  questions. Without a reranker the score check cannot run.
- **Premise checks.** A parameter named in a question must occur in the documented entry of that
  function; an environment-variable question needs one in the retrieved passages. Both are
  deterministic rules that refuse before generation. They apply where entries are anchored.
- **One index per version.** Versions cannot mix by accident; comparison is an explicit path.

## Known limits
- The parser covers the markup used by the selected pages, not all of Sphinx. Anchors for
  headings are approximated from titles and may miss for unusual ones.
- Cross-references show their label or target name, which can differ slightly from the site.
- Generation is single-turn; there is no conversation memory.
