# Data provenance and licence register

## Corpus
| Field | Value |
|---|---|
| Source | https://github.com/python/cpython, `Doc/*.rst` |
| Python 3.11 | tag `v3.11.18`, commit `26badd80b6dc7786cd8fb63c3608a31f04754219` |
| Python 3.13 | tag `v3.13.18`, commit `0d4bd512fc429e3d4eacdd113c975e161f21644d` |
| Retrieval date | 2026-12-10 (per file in `data/manifest.json`) |
| Selection | 26 library references, 6 tutorial chapters, 4 HOWTOs per version (`configs/corpus.json`) |
| Fingerprints | SHA-256 per file in `data/manifest.json`; per index in its `meta.json` |
| Original links | Each chunk stores `source_url` on docs.python.org for its version, with an anchor |

## Transformation history
1. Download at the pinned commit (`scripts/fetch_corpus.py`); a changed hash stops the run.
2. Parse reStructuredText: keep headings, API entries, paragraphs, lists, code, tables,
   admonitions and version notes.
3. Remove authorship directives, index entries, tables of contents, test setup blocks, images,
   comments, link targets and "Source code" lines. Reduce cross-reference markup to its label.
4. Chunk (`section`: up to about 1,200 characters, never across an API entry except to absorb
   fragments under 80 characters; `window`: 1,200 characters with 200 overlap).
5. Drop exact duplicate chunks within one version.

Image files and other assets in the documentation tree are not downloaded.

## Licence register

| Component | Licence | How it is used | Notice |
|---|---|---|---|
| Python documentation text | PSF License Version 2 | Corpus; excerpts in `benchmarks/`, `reports/` and `site/data/recorded.json` | © 2001–2024 Python Software Foundation (as stated in `Doc/copyright.rst` at these tags). Licence text in `third_party/PYTHON-LICENSE.txt` |
| Code examples in that documentation | PSF-2.0 and Zero-Clause BSD | Same | Same |
| BAAI/bge-small-en-v1.5 @ `5c38ec7c` | MIT | Embeddings, downloaded, not redistributed | BAAI |
| cross-encoder/ms-marco-MiniLM-L6-v2 @ `233902d2` | Apache-2.0 (model card) | Reranking and evidence gate, not redistributed | Model card. Trained on MS MARCO, whose dataset terms are for non-commercial research |
| phi3:latest (Phi-3 mini 3.8B, Q4_0) via Ollama | MIT (`ollama show --license`) | Optional local generation, not redistributed | © Microsoft Corporation |
| Python packages | Their own open-source licences | See `requirements.lock` | |

**Excluded on licence grounds:** `qwen2.5:3b`, installed on this computer, is under the Qwen
Research License (non-commercial), so it is not used.

**To check before any commercial use:** the reranker's training data (MS MARCO) has
non-commercial dataset terms even though the published weights are labelled Apache-2.0. This is
acceptable for a portfolio project and should be revisited otherwise.

The Python licence text and copyright page are downloaded with the corpus
(`data/raw/<version>/LICENSE`, `Doc/license.rst`, `Doc/copyright.rst`).
No private files, employer documents, email or credentials are ingested.


## Release audit (2026-12-12)

### Licence checks
- **Project code:** MIT, © 2026 Diogo Andrade (`LICENSE`). The MIT licence does not extend to the
  documentation excerpts, model outputs or model weights below. `THIRD_PARTY_NOTICES.md` says so.
- **Embedding model and reranker:** licence and revision read again from the Hugging Face model
  metadata. bge-small-en-v1.5 is MIT at `5c38ec7c`; ms-marco-MiniLM-L6-v2 is Apache-2.0 at
  `233902d2`. Both match `data/models_manifest.json`. Weights are not redistributed.
- **Historical language model:** Phi-3 mini 4k instruct is MIT on its upstream model card. The
  Ollama build `phi3:latest` (digest `4f2222927938`) reported MIT through `ollama show --license`
  when it was used. Ollama has since been removed, so that check cannot be repeated. Weights are
  not redistributed. `qwen2.5:3b` was never used because of its non-commercial licence.
- **Documentation:** PSF License Version 2. Its terms require keeping the copyright notice and the
  licence agreement with copies or substantial portions. The repository does that for the excerpts
  it contains and does not include the full documentation source.

### What is published, and what is not
| Material | In the public repository? | Why |
|---|---|---|
| Original code, tests, scripts, configs, docs | Yes | MIT |
| `benchmarks/*.jsonl` | Yes | Questions are original. Each gold item holds a verbatim quotation from the documentation, so the PSF notice applies |
| `reports/*` and `reports/answers/*` | Yes | Recorded results. They quote retrieved passages and model output, both short excerpts |
| `site/` with `site/data/recorded.json` | Yes | 333 retrieved passages, each with its section, version and source link |
| `data/manifest.json`, `data/models_manifest.json` | Yes | Fingerprints and sources, needed to rebuild |
| `data/raw/` (documentation source) | **No** | Not needed to run the tests. `scripts/fetch_corpus.py` rebuilds it from the pinned commits and verifies hashes |
| `artifacts/index/` (built indexes) | **No** | Derived from the documentation. `scripts/build_index.py` rebuilds it |
| `models/` (weights) | **No** | Third-party weights. `scripts/fetch_models.py` downloads them at pinned revisions |
| `logs/` | **No** | Local request logs |

### Reconstruction workflow
`fetch_corpus.py` → `fetch_models.py` → `build_index.py` (see README). A changed upstream file stops
the run because its SHA-256 no longer matches the manifest.

### Python package licences
Read from installed package metadata. `certifi` and `tqdm` are MPL-2.0 and are used unmodified.

| Package | Version | Licence |
|---|---|---|
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| certifi | 2026.11.20 | MPL-2.0 |
| click | 8.5.1 | BSD-3-Clause |
| colorama | 0.4.6 | BSD License |
| fastapi | 0.167.0 | MIT |
| filelock | 4.5.0 | MIT |
| flatbuffers | 25.12.19 | Apache-2.0 |
| fsspec | 2026.9.0 | BSD-3-Clause |
| h11 | 0.16.0 | MIT |
| hf-xet | 1.8.2 | Apache-2.0 |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpcore2 | 2.18.1 | BSD-3-Clause |
| httpx | 0.29.0 | BSD-3-Clause |
| httpx2 | 2.18.1 | BSD-3-Clause |
| huggingface_hub | 2.7.0 | Apache-2.0 |
| idna | 3.22 | BSD-3-Clause |
| iniconfig | 2.3.1 | MIT |
| numpy | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| onnxruntime | 1.32.0 | MIT |
| opentelemetry-api | 1.46.1 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pluggy | 1.7.0 | MIT |
| protobuf | 7.37.0 | BSD-3-Clause |
| psutil | 7.2.2 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| pydantic_core | 2.50.5 | MIT |
| Pygments | 2.21.0 | BSD-2-Clause |
| pytest | 9.2.0 | MIT |
| PyYAML | 6.0.4 | MIT |
| ruff | 0.17.7 | MIT |
| starlette | 1.10.0 | BSD-3-Clause |
| tokenizers | 0.23.3 | Apache Software License |
| tqdm | 4.70.1 | MPL-2.0 AND MIT |
| truststore | 0.10.5 | MIT |
| typing-inspection | 0.4.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| uvicorn | 0.56.0 | BSD-3-Clause |
