# Third-party material

The MIT licence in `LICENSE` covers this project's original code, tests, scripts, configuration
and documentation. It does **not** cover the material below, which keeps its own terms.

## Python documentation (excerpts)

Some files contain short excerpts of the official Python documentation, each with its section and
a link to the original page:

- `site/data/recorded.json` (retrieved passages shown in the demo)
- `benchmarks/*.jsonl` (the verbatim quotation that marks each benchmark answer)
- `reports/answers/*.jsonl` (passages and quoted sentences in recorded runs)

| | |
|---|---|
| Source | https://github.com/python/cpython, `Doc/`, tags `v3.11.18` (commit `26badd80b6dc7786cd8fb63c3608a31f04754219`) and `v3.13.18` (commit `0d4bd512fc429e3d4eacdd113c975e161f21644d`) |
| Copyright | © 2001-2024 Python Software Foundation. All rights reserved. Also © 2000 BeOpen.com, © 1995-2000 Corporation for National Research Initiatives, © 1991-1995 Stichting Mathematisch Centrum (from `Doc/copyright.rst` at those tags) |
| Licence | PSF License Version 2 for the documentation text; code examples in it are also available under the Zero-Clause BSD licence (https://docs.python.org/3/license.html) |
| Licence text | `third_party/PYTHON-LICENSE.txt`, the `LICENSE` file of CPython at tag `v3.13.18` |
| Changes | Text is parsed from reStructuredText, split into passages, and cross-reference markup is reduced to its label. See `docs/data_provenance.md` |

The documentation is **not** redistributed in full. `data/raw/` is not part of the repository.
`scripts/fetch_corpus.py` downloads it from the pinned commits and checks every file against the
SHA-256 values in `data/manifest.json`.

This project is not affiliated with or endorsed by the Python Software Foundation.

## Models (not redistributed)

No model weights are included. `scripts/fetch_models.py` downloads the retrieval models at pinned
revisions and checks their SHA-256 values (`data/models_manifest.json`).

| Model | Revision | Licence | Use |
|---|---|---|---|
| BAAI/bge-small-en-v1.5 | `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` | MIT | Dense retrieval |
| cross-encoder/ms-marco-MiniLM-L6-v2 | `233902d25c440f23af6f7d6e94d2946bac0bee0a` | Apache-2.0 | Reranking and evidence gate |
| Phi-3 mini 4k instruct (`phi3:latest` in Ollama, digest `4f2222927938`) | n/a | MIT | Historical language-model recordings only. Not installed, not required |

The licences of the first two were read again from the Hugging Face model metadata on 2026-12-12
and match the pinned revisions. The reranker's training data (MS MARCO) is published for
non-commercial research, so check that before any commercial use. Recorded outputs of the Phi-3
model appear in the demo as historical recordings and are labelled as such.

## Python packages

Packages are installed from PyPI and not redistributed. Their licences, read from installed
package metadata on 2026-12-12, are permissive (MIT, BSD, Apache-2.0, PSF-2.0) with two
Mozilla Public License 2.0 packages (`certifi`, `tqdm`) used unmodified as dependencies. The full
list with versions is in `docs/data_provenance.md`.
