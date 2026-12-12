# Evaluation protocol

## Benchmark
- `benchmarks/dev.jsonl` (43 questions) and `benchmarks/test.jsonl` (65 questions).
- Categories: direct, conceptual, API usage, multi-section, exact identifier, paraphrase,
  version-dependent, insufficient evidence, out of corpus.
- **Dev and test share no source document**, which limits near-duplicate contamination.
- A gold judgment is *(document, version, verbatim quote)*. A chunk is relevant when it is that
  document and version and contains the quote, so judgments do not depend on chunking.
- Required facts are regular expressions with accepted alternatives.
- `scripts/validate_benchmark.py` checks that every quote exists under both chunking strategies,
  that questions are unique and that no document is shared between splits.
- Frozen by SHA-256 (`benchmarks/FROZEN.json`) before any retrieval or answer run.

## Who made the judgments
An AI assistant (Claude) wrote the questions, selected the quotes and wrote the fact patterns by
reading the parsed source text, not system output. **No human has validated them.** The same
assistant wrote the system, so the questions may favour its design. Treat the numbers as a
regression baseline and not as an independent benchmark.

## Procedure
1. Build indexes for both chunking strategies.
2. `eval_retrieval.py dev`: pick strategy and mode by Recall@5, then MRR.
3. `calibrate_abstention.py`: pick evidence-gate thresholds on dev.
4. Write the choices to `configs/default.toml`.
5. `eval_retrieval.py test` and `eval_answers.py test …`: report once. No tuning on test.

## Departures from the procedure
- Before the final run, one test question (splitting an iterable into tuples) was typed into the
  interface as a UI check and returned a poor answer. No retrieval or threshold setting was
  changed in response. The one change that followed removes identical repeated sentences from
  quoted answers.

## Second round: refusals
Milestone 1 refused only half of its unanswerable final questions, so the evidence gate was
revisited with new questions.

- `benchmarks/dev_refusals.jsonl` (53 questions, 32 unanswerable) for tuning, together with `dev`.
- `benchmarks/final2.jsonl` (64 questions, 32 unanswerable) for reporting. The two new sets
  share no gold document.
- Both were written and committed before the gate was changed. The author had already seen which
  `test` questions the old gate got wrong, so `test` is no longer an unseen set. Its new numbers
  are reported as a secondary check only.
- Rule, fixed before the candidates were compared: highest leave-one-out balanced accuracy on
  `dev` + `dev_refusals`; candidates within 0.02 count as tied and the fewest parameters wins.
- `eval_answers.py final2 … ` was run once per mode with the new gate and once with the old one
  (`--previous-gate`).
- Balanced accuracy weighs a wrong refusal the same as a wrong answer. That is a choice about
  the product, not a fact about the data.

## Third round: false premises
- `benchmarks/dev_premises.jsonl` (44 questions) for debugging the checks and
  `benchmarks/final3.jsonl` (53) for reporting; no shared gold document; written and frozen before
  the checks existed. `final3` was measured once per configuration (`--no-premise-checks` and
  `--previous-gate` give the comparison runs).
- The question wording for parameter premises follows one template ("the P parameter of F"),
  which is also what the parser handles. That inflates the result and is reported as a caveat.
- The local model could not be run this round (Ollama is no longer installed).

## Metrics
- **Recall@k:** fraction of a question's gold passages in the top k, averaged over answerable
  questions. **MRR@10:** reciprocal rank of the first relevant passage.
- nDCG is not reported: judgments are binary and mostly one passage per question.
- **Correct / incorrect abstention:** over unanswerable and answerable questions separately,
  with 95% Wilson intervals.
- **Fact coverage:** fraction of required facts matched in the answer text.
- **Citation validity:** every cited quote is present in a passage retrieved for that request.
  This is mechanical. It says nothing about whether a generated claim follows from the quote.
- **Semantic support:** judged separately by an AI assistant reading each generated claim
  against its cited sentences (`reports/llm_support_review.json`). Not human validated.

## Release freeze
For release 1.0 no further benchmark round, threshold tuning or heuristic was added. The figures
quoted in the README were re-read from the committed summaries by a test, and the quoted-answer
runs were re-run to confirm they reproduce. See "Release audit" in `reports/EVALUATION.md`.
