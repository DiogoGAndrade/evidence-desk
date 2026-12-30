# Evidence Desk

[![CI](https://github.com/DiogoGAndrade/evidence-desk/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/DiogoGAndrade/evidence-desk/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-5c5a54)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11+-5c5a54)

**Answers that quote the Python documentation, or say that they cannot.**

**[Recorded demo](https://evidence-desk.dcsgandrade.workers.dev)** · [Case study](https://diogo-andrade-portfolio.dcsgandrade.workers.dev/projects/evidence-desk/) · [Full evaluation](reports/EVALUATION.md)

| | |
|---|---|
| **Problem** | A question-answering system can sound right when its sources do not support the answer. |
| **Solution** | Retrieve passages, check the question and the evidence, then quote the source or refuse with a reason. |
| **Result** | Mean Recall@5 of 89.2% with hybrid retrieval and reranking, on 51 questions kept apart from tuning. In round 3, premise checks raised correct refusals from 21 to 28 of 30. |
| **Data** | Real Python documentation. The questions and labels were written by an AI assistant and **not validated by a person**. |
| **Demo** | A recording of 47 questions. It is not a live backend and runs no model ([details](docs/hosting.md)). |

Evidence Desk is a local question-answering system over two pinned versions of the official Python
documentation (3.11.18 and 3.13.18). For each question it retrieves passages, checks whether the
question's premises and the evidence hold up, and then either quotes the sentences that answer it,
with citations, or refuses and says why. It runs on a laptop CPU. It uses no paid service, no hosted
model and no vector database.

The project is as much about **measuring** this behaviour as about building it: every figure below
comes from a script in `scripts/`, the benchmarks are frozen, and the weaknesses are reported next
to the strengths.

![The recorded-question explorer showing a refusal, the checks that ran and the retrieved passages](docs/images/explorer.png)

## What works without a language model

The application does not need Ollama or any generative model, and it starts without one.

- Search over the documentation with four retrieval modes: BM25, dense vectors, rank fusion, and
  fusion followed by a cross-encoder reranker.
- **Quoted answers**: sentences copied word for word from the cited sections, each with a citation
  that opens the source passage and a link to docs.python.org.
- **Abstention with a reason**, from a fixed sequence of checks: unsupported version, unknown
  function or class name, a parameter the question assumes but the documentation does not list,
  an environment variable that no retrieved passage mentions, and a reranker evidence gate.
- Version selection (3.11, 3.13), and differences reported when a cited section changed between
  versions.
- Retrieval diagnostics for every answer: per-passage lexical rank, dense rank and reranker score.
- Benchmark views that compare retrieval modes, abstention gates and rounds.

An optional local language model can write claims instead of quoting. It was used for the
historical results below and is **not installed now**. When it is unavailable the application says
so and keeps working. See [the optional model](#the-optional-local-model).

## Try it without installing anything

The [live demo](https://evidence-desk.dcsgandrade.workers.dev) serves the `site/` directory as a static demonstration. It is a **recording, not a running system**: it
shows 47 representative questions with their retrieved passages, the four retrieval modes side by
side, the checks that ran, what earlier settings did with the same question, and the benchmark
results. Several questions are included because the system gets them wrong. Serve it with any
static file server, for example `python -m http.server --directory site`.

![The benchmark view](docs/images/benchmark.png)

## How it works

```mermaid
flowchart LR
    A[Pinned .rst sources] --> B[Parser and section-aware chunks]
    B --> C[(SQLite FTS5 BM25)]
    B --> D[(bge-small vectors)]
    Q[Question] --> V[Validate and pick version]
    V --> R[Retrieve: lexical, dense, fusion, rerank]
    C --> R
    D --> R
    R --> K{Checks}
    K -->|name, parameter or variable not documented| X[Refuse with reason]
    K -->|reranker score below 3.0| X
    K -->|pass| U[Citable sentences]
    U --> S[Quote sources]
    U -.->|optional| M[Local model, no tools]
    S --> O[Answer, citations, version differences]
    M --> O
```

- **Corpus.** 36 documentation pages per version: 26 library references, 6 tutorial chapters and
  4 HOWTOs from `python/cpython` at tags `v3.11.18` and `v3.13.18`. Every source file is
  fingerprinted with SHA-256 in `data/manifest.json`; a changed file stops the build.
- **Chunks.** Section-aware: split at headings and API entries, up to about 1,200 characters, with
  deterministic ids and an anchor into the original page. 1,969 chunks for 3.11 and 2,127 for 3.13.
- **Retrieval.** SQLite FTS5 (BM25), `BAAI/bge-small-en-v1.5` through ONNX Runtime with an exact
  dot product, reciprocal rank fusion (k=60), and `cross-encoder/ms-marco-MiniLM-L6-v2` as a
  reranker over the 20 best fused candidates.
- **Retrieved text is untrusted data.** Instruction-like passages are flagged and excluded, and
  the optional model gets no tools. See [docs/security.md](docs/security.md).

Design notes: [docs/architecture.md](docs/architecture.md).

## Results

Every number is copied from a file in `reports/` and pinned by `tests/test_reported_numbers.py`.
The questions, the passages the benchmark marks as correct and the required facts were **written by
an AI assistant and checked against the source text by script. No person has validated them.**
The benchmarks are frozen (`benchmarks/FROZEN.json`), and settings were chosen on development sets
only.

### A. Retrieval

51 answerable questions kept apart from tuning, section chunks, one laptop CPU (Ryzen 7 7730U).

| Mode | Recall@1 | Recall@5 | Recall@10 | MRR@10 | Mean time |
|---|---|---|---|---|---|
| BM25 | 57.8% | 81.4% | 90.2% | 0.704 | 1 ms |
| Dense | 60.8% | 76.5% | 90.2% | 0.698 | 9 ms |
| Hybrid | 67.6% | 84.3% | 94.1% | 0.771 | 17 ms |
| Hybrid + rerank (used) | 69.6% | 89.2% | 91.2% | 0.805 | 1.1 s |

### B, C, D. Answers and abstention, in three rounds

Each round has its own question set, written after the previous round's settings were fixed. The
sets differ in size, mix and difficulty, so **the percentages are not comparable across rounds**.

| Round 1: 65 questions (51 answerable, 14 not) | Quoted | Local model |
|---|---|---|
| Unanswerable questions refused | 7/14 | 8/14 |
| Answerable questions wrongly refused | 5/51 | 5/51 |
| Answerable with every required fact | 40/51 | 36/51 |

| Round 2: 64 questions (32 and 32) | Quoted, round 1 gate | Quoted, round 2 gate | Model, round 1 gate | Model, round 2 gate |
|---|---|---|---|---|
| Unanswerable questions refused | 19/32 | 27/32 | 24/32 | 30/32 |
| Answerable questions wrongly refused | 5/32 | 7/32 | 6/32 | 8/32 |
| Answerable with every required fact | 24/32 | 22/32 | 21/32 | 19/32 |

| Round 3: 53 questions (23 answerable, 30 not), quoted only | Round 1 gate | Round 2 gate | Round 2 gate + premise checks |
|---|---|---|---|
| Unanswerable questions refused | 13/30 | 21/30 | 28/30 |
| Answerable questions wrongly refused | 0/23 | 2/23 | 2/23 |
| Answerable with every required fact | 22/23 | 20/23 | 20/23 |

Round 2 replaced the similarity and coverage thresholds with a single reranker-score threshold,
chosen by leave-one-out validation on development questions. Round 3 added checks for questions
that assume a parameter or environment variable the documentation does not mention.
[reports/EVALUATION.md](reports/EVALUATION.md) has every table, the failures and the caveats.

### E. Citations

In every committed run, every statement carries a mechanically valid citation (the cited sentence
exists in the cited passage) and no citation points at the wrong Python version. That is a check on
the plumbing. It does not show that a model's claim follows from its source (see F).

### How to read these numbers

| | Measures | Does not show |
|---|---|---|
| A. Retrieval | The benchmark passage is among the top results | That the answer is right |
| B. Quoted answers | The quoted sentences contain the required facts | Anything about wording |
| C. Historical model results | What the local model wrote when it was installed | Anything reproducible today |
| D. Abstention | Refusing when the docs have no answer, and wrongly refusing when they do | General answer accuracy |
| E. Citation validity | The cited sentence exists in the cited passage | That the claim is supported |
| F. Semantic support | Whether a model-written claim follows from its source | Reviewed once, by an AI assistant, for round 1 only: 62 of 86 claims supported, 6 partly, 18 not |

## Abstention and false premises

Some questions assume something false: "What does the password parameter of `sqlite3.connect` do?"
Retrieval finds plenty of related text, and a relevance score cannot tell that a premise is untrue.
Three mechanisms are measured separately:

1. **Evidence gate** (rounds 1 and 2): refuse when the best reranker score is below 3.0.
2. **Name check**: refuse when the question names a function or class that is not in the
   documentation of any searched version. Module-qualified names such as `heapq.heapify` are
   recognised when the module's own page documents `heapify`.
3. **Premise checks** (round 3): refuse when a named parameter is not in that function's documented
   entry, or when the question asks for an environment variable and no retrieved passage mentions
   one.

On the round 3 set, the checks refused every false-parameter question (14/14) and every
environment-variable question (4/4). Of 12 other false premises, 10 were refused and 2 still got
answers.

## Limitations

- **Judgments are AI-written and not validated by a person.**
- **The round 3 false-parameter questions share one wording**, which the parameter check was
  written to read. Ten differently worded probes also did well (6 of 6 false premises refused,
  4 of 4 true questions answered), but ten questions are not an independent benchmark.
- **A second change is mixed into the round 3 comparison.** A fix to how module-qualified names are
  recognised was made at the same time and changed the outcome of two questions.
- **Rounds are not comparable**, and abstention rates are not answer accuracy.
- **Wrong refusals remain a real usability problem**: 7 of 32 answerable questions in round 2
  with quoted answers.
- **Some on-topic false premises are not detected.** A relevance score cannot establish that a
  premise is true. Two round 3 false premises still received an answer.
- **The model-written results are historical.** The local model was removed before release. The
  round 2 model claims were never reviewed for semantic support, the round 3 changes were never
  evaluated with the model, and none of these runs was reproduced for this release.
- **Latency anomalies.** Two questions in the first round 2 model run took 16,187 s and 46,971 s
  because the laptop went to sleep. They were re-run with identical answers, and the reported
  figures use the re-run.
- **Scope.** Two Python versions, 36 pages each, English only, no other libraries.
- **Security.** Eight hand-written prompt-injection attacks were tried against the model, and one
  succeeded. The system is not claimed to be hallucination-free or immune to prompt injection.

## The optional local model

`configs/default.toml` can point at a local [Ollama](https://ollama.com) server. The historical runs
used `phi3:latest` (Phi-3 mini, MIT licence) at temperature 0 with a JSON schema that makes each
claim cite numbered source sentences, which are then checked mechanically.

The model is **not installed on the machine that produced this release**, so none of that is
exercised now. `/api/health` reports `llm.available: false` with the reason, the interface marks the
option as unavailable, and a request for a model answer returns `503 model_unavailable`. Recorded
model outputs appear in the demo only as labelled historical recordings. To use the option, install
Ollama, run `ollama pull phi3`, and choose "Write with the local model".

## Reproducibility

| What | Needs | Status in this release |
|---|---|---|
| Tests and lint | Python packages only | Run in CI and locally |
| All quoted-answer evaluations | Corpus, index, two ONNX models | **Reproduced**: 6 runs, every per-question decision identical (`scripts/reproduce_quoted.py`, `reports/reproduction_quoted.json`) |
| Retrieval evaluation | Corpus, index, two ONNX models | Not re-run for the release; results are as committed |
| Local-model evaluations | Ollama and `phi3` | **Not reproduced**; recorded results only |
| Static demo data | Corpus, index, two ONNX models | `scripts/export_site.py`; no language model needed |

## Run it

Tested on Windows 11 with Python 3.11. CI runs the tests and lint on Linux. About 1 GB of disk.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.lock
.venv\Scripts\python -m pip install --no-deps -e .
.venv\Scripts\python scripts\fetch_corpus.py     # pinned commits, SHA-256 checked
.venv\Scripts\python scripts\fetch_models.py     # two retrieval models, pinned revisions
.venv\Scripts\python scripts\build_index.py --strategies section
.venv\Scripts\python -m evidence_desk.api        # http://127.0.0.1:8000
```

If the retrieval models are missing, the application still starts. It offers lexical search only
and shows passages without giving answers, because the evidence gate needs the reranker.

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
.venv\Scripts\python scripts\validate_benchmark.py      # needs the fetched corpus
.venv\Scripts\python scripts\reproduce_quoted.py        # needs corpus, index and models
```

## Repository

| Path | Contents |
|---|---|
| `src/evidence_desk/` | Parser, chunking, indexes, retrieval, checks, service, API |
| `tests/` | Unit, integration, security and reported-figure tests (synthetic fixtures, no models) |
| `scripts/` | Fetch, build, evaluate, reproduce, export |
| `benchmarks/` | Frozen question sets and `FROZEN.json` hashes |
| `reports/` | Evaluation report, calibration, every recorded run |
| `site/` | Static demo |
| `docs/` | Architecture, evaluation protocol, data provenance, security |

## Licence and attribution

The original code, tests and documentation are under the [MIT licence](LICENSE), © 2026 Diogo
Andrade. That licence does not cover third-party material:

- **Python documentation** excerpts: © Python Software Foundation, PSF License Version 2. Each
  excerpt keeps its source link. The full documentation is not redistributed; the scripts fetch it.
- **Models** are downloaded, not redistributed: bge-small-en-v1.5 (MIT), ms-marco-MiniLM-L6-v2
  (Apache-2.0; its training data is for non-commercial research), Phi-3 mini (MIT).

Details: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and
[docs/data_provenance.md](docs/data_provenance.md). This project is not affiliated with or
endorsed by the Python Software Foundation.
