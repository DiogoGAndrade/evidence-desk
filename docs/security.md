# Security

## What is trusted
The application code and its configuration. **Not** trusted: user questions, every document and
retrieved passage, and everything the language model returns.

## Controls
| Risk | Control | Limit of the control |
|---|---|---|
| Instructions inside a document | Pattern detector excludes the passage from answers and the prompt | Only catches known phrasings |
| Same, undetected | Prompt marks sources as data; delimiters and source ids are neutralised | A small model may still obey |
| Model takes actions | No tools, shell, file or network access; output is only parsed JSON | None needed beyond this |
| Invented citations | Only supplied source numbers are accepted; quotes come from the index | Does not prove the claim follows |
| Misleading but plausible content | Provenance is shown and version differences are reported | **Not defended.** The corpus must be trustworthy |
| Oversized or malformed input | 600-character limit, 8 KiB body limit, strict schema, control characters removed | |
| FTS query syntax | Only `[a-z0-9_]` terms, each quoted | |
| Remote access to the local model | API binds to 127.0.0.1, Host header allow-list, model URL must be loopback | No authentication: do not expose it |
| Script injection in the UI | Text is inserted with `textContent`; strict CSP | |
| Corpus changes while answering | Read-only SQLite; no write path in the service | |
| Sensitive logs | Question text is hashed unless `log_query_text` is enabled | Hashes of short questions can be guessed |
| Tampered sources or models | SHA-256 recorded in `data/manifest.json` and `data/models_manifest.json` | Trust on first download |

## Tests
`tests/test_security.py` uses synthetic hostile input and a scripted model that always complies,
so it tests the application's controls and not the model's goodwill.
`scripts/eval_security.py` attacks the real local model; see `reports/security_llm.json`.
In the current run one undetected instruction succeeded: the model began its answer with a word
that a document told it to use.

No claim of prompt-injection immunity is made.

## Release audit (2026-12-12)

A bounded review before publication. It looked for material defects. It is not a proof of safety.

| Area | What was checked | Result |
|---|---|---|
| Untrusted passages | Existing tests with a scripted model that always obeys: poisoned passages never reach the prompt or the answer; instruction-like text is flagged and excluded | Passed |
| Citations | Invented ids, wrong version and missing quotes are rejected. Every committed run: all statements have a valid citation, 0 citations to the wrong version | Passed (`tests/test_reported_numbers.py`) |
| Version isolation | Retrieval and the checks run per version; a name counts as unknown only when no searched version documents it | Passed |
| Malformed input | Invalid JSON, wrong types, extra fields, oversize bodies (also with a false `Content-Length`), `text/plain` posts, control characters, FTS syntax, odd Unicode (`tests/test_api_robustness.py`, 20 cases) | Passed |
| Query size | 600 characters in the service, 4,000 in the schema, 8 KiB for the body | Passed |
| Network exposure | Server binds to 127.0.0.1 only; Host header allow-list; the model URL must be loopback; no CORS headers | Passed |
| Static serving | Attempted path traversal against the static mount | Passed |
| Error states | Unknown version, mode or source give 400/404 with a code; unexpected errors give a generic 500 and are logged without the question | Passed |
| Logging and privacy | Question text is hashed by default; no personal paths or credentials are logged. The `logs/` directory is not published | Passed |
| Loading models and indexes | `np.load(..., allow_pickle=False)`; ONNX and tokenizer JSON files only; no `pickle`, `eval`, `exec` or shell calls in `src/` | Passed |
| Missing models | **Defect found and fixed.** Without the reranker, the evidence gate had no score to test, so it passed every question. Without the embedding model the app would not start. Now the app starts, offers only the retrieval modes that can run, and refuses to answer when the gate cannot run (`gate_unavailable`) while still showing passages | Fixed, tested |
| Missing language model | The app starts and answers without it; asking for a model answer returns `503 model_unavailable` | Passed |
| Static demo | Text reaches the page only through `textContent`; strict CSP and security headers in `site/_headers`; no third-party requests, fonts or scripts | Passed |

### Not re-run
The prompt-injection test against the real local model (`scripts/eval_security.py`) was not repeated,
because the model was removed. `reports/security_llm.json` is the earlier run: 8 attacks, 1 succeeded
in the broad scenario. It is a finite list written by the author and an AI assistant.

### Known limits
- No authentication. Do not expose the API beyond the loopback interface.
- Trust in the corpus: a misleading but well-formed passage would be quoted as written.
- The same-origin policy does not stop another page on the same machine from sending a simple
  request to a local port. The API only reads and answers; it changes nothing.
- No claim is made that the system is free of hallucinations or immune to prompt injection.
