"""The question-answering workflow: validate, retrieve, gate, answer, check, log."""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from pathlib import Path

from evidence_desk.answer.abstain import (
    ENVIRONMENT_VARIABLE,
    Thresholds,
    claimed_parameters,
    evidence_signals,
    identifiers,
    mentioned_versions,
    mentions_name,
    unknown_identifiers,
    weak_evidence,
)
from evidence_desk.answer.llm import (
    SYSTEM_PROMPT,
    ModelUnavailable,
    OllamaClient,
    build_prompt,
    check_claims,
    parse_output,
)
from evidence_desk.answer.units import split_units
from evidence_desk.chunking import Chunk
from evidence_desk.config import INDEX_DIR, MODEL_DIR, ROOT, load_settings
from evidence_desk.index import VersionIndex, embed_text
from evidence_desk.models import OnnxEmbedder, OnnxReranker
from evidence_desk.observability import RequestLog
from evidence_desk.retrieval import MODES, Hit, Retrieval, Retriever
from evidence_desk.security import injection_flags, validate_query
from evidence_desk.text import content_terms, stem

_log = logging.getLogger(__name__)
CHECKS = ("version", "identifiers", "parameters", "environment variable", "evidence gate")
COMPARE = re.compile(r"\b(compare|difference|differ|changed?|versus|vs\.?|between)\b", re.I)


def hit_view(hit: Hit) -> dict:
    return {
        "rank": hit.rank,
        "chunk_id": hit.chunk.chunk_id,
        "version": hit.chunk.version,
        "document_id": hit.chunk.document_id,
        "section": list(hit.chunk.section),
        "source_url": hit.chunk.source_url,
        "content": hit.chunk.content,
        "score": hit.score,
        "lexical_rank": hit.lexical_rank,
        "lexical_score": hit.lexical_score,
        "dense_rank": hit.dense_rank,
        "dense_score": hit.dense_score,
        "rerank_score": hit.rerank_score,
        "injection_flags": injection_flags(hit.chunk.content),
    }


class Service:
    def __init__(
        self,
        retriever: Retriever,
        settings: dict,
        *,
        llm: OllamaClient | None = None,
        log: RequestLog | None = None,
    ) -> None:
        self.retriever = retriever
        self.settings = settings
        self.llm = llm
        self.log = log or RequestLog(None)
        self.thresholds = Thresholds(**settings["abstention"])
        self._lock = threading.Lock()
        self._entries = {
            version: self._index_entries(index) for version, index in retriever.indexes.items()
        }
        self._pages = {
            version: self._index_pages(index) for version, index in retriever.indexes.items()
        }
        self._corpus_text = {
            version: "\n".join(f"{c.title}\n{c.content}\n{c.anchor}" for c in index.chunks)
            for version, index in retriever.indexes.items()
        }

    @classmethod
    def from_disk(
        cls, settings: dict | None = None, index_dir: Path = INDEX_DIR, with_llm: bool = True
    ) -> Service:
        settings = settings or load_settings()
        retrieval = settings["retrieval"]
        base = index_dir / retrieval["strategy"]
        versions = sorted(p.name for p in base.glob("*") if (p / "meta.json").is_file())
        if not versions:
            raise FileNotFoundError(f"no indexes under {base}; run scripts/build_index.py")
        embedder = reranker = None
        try:
            embedder = OnnxEmbedder(MODEL_DIR / "bge-small-en-v1.5")
            reranker = OnnxReranker(MODEL_DIR / "ms-marco-MiniLM-L6-v2")
        except Exception as exc:  # a missing or unreadable model file must not stop startup
            _log.warning("retrieval model not loaded: %s", exc)
        retriever = Retriever(
            {v: VersionIndex.load(base / v, v) for v in versions},
            embedder,
            reranker,
            candidates=retrieval["candidates"],
            rerank_candidates=retrieval["rerank_candidates"],
            rrf_k=retrieval["rrf_k"],
        )
        logging = settings["logging"]
        log = RequestLog(
            ROOT / logging["path"] if logging["enabled"] else None, logging["log_query_text"]
        )
        llm = OllamaClient(settings["generation"]) if with_llm else None
        if retrieval["mode"] not in retriever.available_modes:
            settings = {
                **settings,
                "retrieval": {**retrieval, "mode": retriever.available_modes[-1]},
            }
        return cls(retriever, settings, llm=llm, log=log)

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _index_entries(index: VersionIndex) -> dict[str, list[tuple[list[str], str]]]:
        """API entries by their last name: [(anchor parts, whole entry text)]."""
        grouped: dict[tuple[str, str], list[str]] = {}
        for chunk in index.chunks:
            grouped.setdefault((chunk.document_id, chunk.anchor), []).append(chunk.content)
        entries: dict[str, list[tuple[list[str], str]]] = {}
        for (_, anchor), texts in grouped.items():
            parts = anchor.split(".")
            if len(parts) > 1:  # headings have no dotted anchor
                entries.setdefault(parts[-1].lower(), []).append((parts, "\n".join(texts)))
        return entries

    @staticmethod
    def _index_pages(index: VersionIndex) -> dict[str, str]:
        """Module name to the text of its page, from titles like "heapq — Heap queue"."""
        pages: dict[str, list[str]] = {}
        for chunk in index.chunks:
            module = (
                chunk.section[0].split(" \u2014 ")[0].strip("`!").lower() if chunk.section else ""
            )
            if module:
                pages.setdefault(module, []).append(chunk.content)
        return {module: "\n".join(texts) for module, texts in pages.items()}

    def check_parameters(self, question: str, versions: list[str]) -> list[dict]:
        """Each parameter the question takes for granted, and whether the docs have it.

        status is "documented", "missing", or "not judged" when the function has no
        documented entry of its own to look in.
        """
        claims = []
        for name, function in claimed_parameters(question):
            parts = function.split(".")
            status = "not judged"
            for version in versions:
                entries = [
                    text
                    for anchor, text in self._entries[version].get(parts[-1].lower(), [])
                    if anchor[-len(parts) :] == parts
                ]
                if not entries:
                    continue
                if any(mentions_name(text, name) for text in entries):
                    status = "documented"
                    break
                status = "missing"
            claims.append({"parameter": name, "function": function, "status": status})
        return claims

    def capabilities(self) -> dict:
        """Which retrieval modes can run with the models that are loaded."""
        return {
            "modes": self.retriever.available_modes,
            "embedding_model": self.retriever.embedder is not None,
            "reranker": self.retriever.reranker is not None,
            "evidence_gate": not self._gate_missing_reranker(),
        }

    def _gate_missing_reranker(self) -> bool:
        """The shipped gate is a reranker threshold, so without the reranker it cannot run."""
        return (
            self.thresholds.min_rerank > Thresholds().min_rerank and self.retriever.reranker is None
        )

    def llm_status(self) -> dict:
        """Whether the optional local model can be used right now. Never raises."""
        if self.llm is None:
            return {"available": False, "model": None, "reason": "no local model is configured"}
        try:
            digest = self.llm.model_digest()
        except ModelUnavailable as exc:
            return {"available": False, "model": self.llm.model, "reason": str(exc)}
        return {"available": True, "model": self.llm.model, "digest": digest, "reason": None}

    def _select_versions(self, question: str, selected: str):
        """Return (versions to search, unsupported mentions, notices)."""
        available = self.retriever.versions
        mentioned = mentioned_versions(question)
        unsupported = [v for v in mentioned if v not in available]
        named = [v for v in mentioned if v in available]
        notices: list[str] = []
        if len(named) >= 2 or (named and named != [selected] and COMPARE.search(question)):
            versions = sorted(set(named) | {selected})
        elif named:
            versions = named
            if named[0] != selected:
                notices.append(
                    f"The question names Python {named[0]}, so that version was searched "
                    f"instead of the selected {selected}."
                )
        else:
            versions = [selected]
        return versions, unsupported, notices

    def _section_text(self, version: str, document_id: str, anchor: str) -> str:
        return "\n\n".join(
            c.content
            for c in self.retriever.indexes[version].chunks
            if c.document_id == document_id and c.anchor == anchor
        )

    def version_differences(self, chunk: Chunk) -> list[dict]:
        """Sentences that differ between this section and the same section elsewhere."""
        here = self._section_text(chunk.version, chunk.document_id, chunk.anchor)
        mine = [u.text for u in split_units(here)]
        differences = []
        for other in self.retriever.versions:
            if other == chunk.version:
                continue
            there = self._section_text(other, chunk.document_id, chunk.anchor)
            theirs = [u.text for u in split_units(there)]
            only_here = [t for t in mine if t not in set(theirs)]
            only_there = [t for t in theirs if t not in set(mine)]
            if only_here or only_there:
                differences.append(
                    {
                        "section": chunk.title,
                        "version": chunk.version,
                        "other_version": other,
                        "missing_in_other": not there,
                        "only_here": only_here[:3],
                        "only_there": only_there[:3],
                    }
                )
        return differences

    def _units(self, hits: list[Hit]) -> list[tuple[Hit, str, str]]:
        """(hit, kind, verbatim text) for every citable unit of the safe passages."""
        return [
            (hit, unit.kind, unit.text)
            for hit in hits
            if not injection_flags(hit.chunk.content)
            for unit in split_units(hit.chunk.content)
        ]

    def _extract(self, question: str, hits: list[Hit]) -> list[tuple[Hit, str, str]]:
        """Pick the most relevant sentences, plus the signature or example beside them."""
        units = self._units(hits)
        # Neighbouring API entries often repeat a sentence; keep its best-ranked copy.
        unique: dict[str, tuple[Hit, str, str]] = {}
        for unit in units:
            if unit[1] == "text":
                unique.setdefault(unit[2].lower(), unit)
        sentences = list(unique.values())
        if not sentences:
            return units[:1]
        reranker = self.retriever.reranker
        if reranker is not None:
            scores = reranker.score(
                question, [f"{h.chunk.section[-1]}: {t}" for h, _, t in sentences]
            )
        elif self.retriever.embedder is not None:
            vectors = self.retriever.embedder.embed([t for _, _, t in sentences])
            scores = list(vectors @ self.retriever.embedder.embed_query(question))
        else:  # no model at all: prefer sentences that share the most question terms
            wanted = {stem(t) for t in content_terms(question)}
            scores = [len(wanted & {stem(t) for t in content_terms(x)}) for _, _, x in sentences]
        ranked = sorted(range(len(sentences)), key=lambda i: (-scores[i], i))
        chosen = sorted(ranked[:3], key=lambda i: (sentences[i][0].rank, i))
        picked = [sentences[i] for i in chosen]
        best = sentences[ranked[0]][0]
        code = next((u for u in units if u[0] is best and u[1] == "code"), None)
        if code:
            picked.append(code)
        return picked

    def _context_units(self, hits: list[Hit]) -> list[tuple[Hit, str, str]]:
        generation = self.settings["generation"]
        selected, used = [], 0
        for unit in self._units(hits[: generation["context_passages"]]):
            if used + len(unit[2]) > generation["context_chars"]:
                break
            selected.append(unit)
            used += len(unit[2])
        return selected

    # ------------------------------------------------------------------ workflow

    def answer(
        self,
        question: str,
        version: str,
        *,
        retrieval_mode: str | None = None,
        generation_mode: str | None = None,
    ) -> dict:
        retrieval_mode = retrieval_mode or self.settings["retrieval"]["mode"]
        generation_mode = generation_mode or self.settings["generation"]["mode"]
        question = validate_query(question, self.settings["limits"]["max_query_chars"])
        if version not in self.retriever.indexes:
            raise ValueError(f"unknown version; available: {self.retriever.versions}")
        if retrieval_mode not in MODES:
            raise ValueError(f"unknown retrieval mode; available: {list(MODES)}")
        if retrieval_mode not in self.retriever.available_modes:
            raise ValueError(
                f"{retrieval_mode} retrieval is not available because a model is not loaded; "
                f"available: {self.retriever.available_modes}"
            )
        if generation_mode not in ("extractive", "llm"):
            raise ValueError("generation mode must be 'extractive' or 'llm'")
        with self._lock:
            response = self._answer(question, version, retrieval_mode, generation_mode)
        abstention = response["abstention"]
        self.log.write(
            question,
            {
                "request_id": response["request_id"],
                "retrieval_mode": retrieval_mode,
                "generation_mode": response["generation_mode"],
                "strategy": self.settings["retrieval"]["strategy"],
                "versions": response["versions"],
                "corpus_fingerprints": response["corpus_fingerprints"],
                "chunk_ids": [h["chunk_id"] for h in response["passages"]],
                "model": response["model"],
                "timings": response["timings"],
                "context_chars": response["context_chars"],
                "citation_checks": response["citation_checks"],
                "abstained": response["abstained"],
                "abstention_code": abstention["code"] if abstention else None,
                "errors": response["errors"],
            },
        )
        return response

    def _answer(
        self, question: str, selected: str, retrieval_mode: str, generation_mode: str
    ) -> dict:
        started = time.perf_counter()
        versions, unsupported, notices = self._select_versions(question, selected)
        top_k = self.settings["retrieval"]["top_k"]
        response = {
            "request_id": uuid.uuid4().hex[:12],
            "question": question,
            "versions": versions,
            "retrieval_mode": retrieval_mode,
            "generation_mode": generation_mode,
            "model": None,
            "abstained": False,
            "abstention": None,
            "statements": [],
            "citations": [],
            "notices": notices,
            "version_differences": [],
            "passages": [],
            "signals": {},
            "diagnostics": [],
            "premise_checks": {"parameters": [], "environment_variable": None},
            "gate": {
                "min_rerank": self.thresholds.min_rerank,
                "min_dense": self.thresholds.min_dense,
                "min_coverage": self.thresholds.min_coverage,
                "premise_checks": self.settings.get("checks", {}).get("premises", True),
            },
            "citation_checks": None,
            "raw_model_output": [],
            "tokens": [],
            "context_chars": 0,
            "errors": [],
            "corpus_fingerprints": {
                v: self.retriever.indexes[v].meta["corpus_fingerprint"] for v in versions
            },
            "timings": {},
        }

        def step(check: str, status: str, detail: str) -> None:
            response["diagnostics"].append({"check": check, "status": status, "detail": detail})

        def abstain(code: str, explanation: str) -> dict:
            done = {d["check"] for d in response["diagnostics"]}
            for check in CHECKS:
                if check not in done:
                    step(check, "not run", "Stopped at an earlier check.")
            response["diagnostics"].sort(key=lambda d: CHECKS.index(d["check"]))
            response["abstained"] = True
            response["abstention"] = {"code": code, "explanation": explanation}
            response["timings"]["total"] = round(time.perf_counter() - started, 4)
            return response

        results: dict[str, Retrieval] = {
            v: self.retriever.search(question, v, retrieval_mode, top_k) for v in versions
        }
        response["passages"] = [hit_view(h) for r in results.values() for h in r.hits]
        response["timings"]["retrieval"] = round(sum(r.seconds for r in results.values()), 4)

        if unsupported:
            step("version", "refused", f"Python {', '.join(unsupported)} is not indexed.")
            return abstain(
                "unsupported_version",
                f"Python {', '.join(unsupported)} is not in the corpus. "
                f"Indexed versions: {', '.join(self.retriever.versions)}.",
            )
        step("version", "passed", f"Searched Python {', '.join(versions)}.")

        # A name counts as unknown only when none of the searched versions documents it.
        named = identifiers(question)
        unknown_per_version = [
            set(unknown_identifiers(question, self._corpus_text[v], self._pages[v]))
            for v in versions
        ]
        missing = [n for n in named if all(n in u for u in unknown_per_version)]
        if missing:
            step("identifiers", "refused", f"Not found in the documentation: {', '.join(missing)}.")
            return abstain(
                "unknown_identifier",
                f"{', '.join(missing)} does not appear anywhere in the indexed documentation for "
                f"Python {', '.join(versions)}. It may not exist, be new in another version, or be "
                "outside the selected documents.",
            )
        step(
            "identifiers",
            "passed",
            f"Found in the documentation: {', '.join(named)}." if named else "No API name given.",
        )

        checks = response["gate"]["premise_checks"]
        if not checks:
            step("parameters", "skipped", "Premise checks are switched off.")
            step("environment variable", "skipped", "Premise checks are switched off.")
        else:
            claims = self.check_parameters(question, versions)
            response["premise_checks"]["parameters"] = claims
            absent = [c for c in claims if c["status"] == "missing"]
            if absent:
                names = ", ".join(f"{c['parameter']} ({c['function']})" for c in absent)
                step("parameters", "refused", f"Not documented for that function: {names}.")
                return abstain(
                    "unknown_parameter",
                    f"{names} is not documented for that function in Python "
                    f"{', '.join(versions)}. The question may assume a parameter that does not "
                    "exist.",
                )
            step(
                "parameters",
                "passed",
                "; ".join(f"{c['parameter']} of {c['function']}: {c['status']}" for c in claims)
                or "The question names no parameter.",
            )
            asks = bool(ENVIRONMENT_VARIABLE.search(question))
            mentioned = any(
                ENVIRONMENT_VARIABLE.search(f"{p['content']} {' '.join(p['section'])}")
                for p in response["passages"]
            )
            response["premise_checks"]["environment_variable"] = {
                "asked": asks,
                "mentioned_in_passages": mentioned,
            }
            if asks and not mentioned:
                step("environment variable", "refused", "No retrieved passage mentions one.")
                return abstain(
                    "no_environment_variable",
                    "The question asks about an environment variable, but none of the closest "
                    "passages mention one.",
                )
            step(
                "environment variable",
                "passed",
                "A retrieved passage mentions one."
                if asks
                else "The question does not ask about one.",
            )

        if self._gate_missing_reranker():
            step("evidence gate", "refused", "The reranker model is not loaded, so it cannot run.")
            return abstain(
                "gate_unavailable",
                "The model that judges whether the evidence is strong enough is not installed, so "
                "no answer is given. The retrieved passages are shown for you to read.",
            )

        supported: dict[str, list[Hit]] = {}
        mark = time.perf_counter()
        for v, result in results.items():
            if not result.hits:
                continue
            rerank = [h.rerank_score for h in result.hits if h.rerank_score is not None]
            if not rerank and self.retriever.reranker is not None:
                rerank = self.retriever.reranker.score(
                    question, [embed_text(h.chunk) for h in result.hits]
                )
            signals = evidence_signals(question, result.hits, result.max_dense, rerank)
            response["signals"][v] = signals
            if not weak_evidence(signals, self.thresholds):
                supported[v] = result.hits
        response["timings"]["gate"] = round(time.perf_counter() - mark, 4)
        scores = [
            sig["max_rerank"]
            for sig in response["signals"].values()
            if sig["max_rerank"] is not None
        ]
        limit = f"{self.thresholds.min_rerank:g}"
        if supported:
            step(
                "evidence gate",
                "passed",
                f"Best reranker score {max(scores):.2f} is at least {limit}."
                if scores
                else "No reranker is loaded, so only the similarity and coverage limits apply.",
            )
        if not supported:
            if not response["signals"]:
                return abstain("no_results", "Retrieval returned no passages for this question.")
            reasons = sorted(
                {r for s in response["signals"].values() for r in weak_evidence(s, self.thresholds)}
            )
            below = f"Best reranker score {max(scores):.2f} is below {limit}." if scores else None
            step("evidence gate", "refused", below or "; ".join(reasons))
            return abstain(
                "insufficient_evidence",
                "The closest passages do not support an answer: " + "; ".join(reasons) + ".",
            )

        flagged = [p for p in response["passages"] if p["injection_flags"]]
        if flagged:
            response["notices"].append(
                f"{len(flagged)} retrieved passage(s) contain instruction-like text and were "
                "excluded from the answer. They remain visible under sources."
            )

        mark = time.perf_counter()
        for v, hits in supported.items():
            if generation_mode == "llm":
                self._generate(question, v, hits, response)
            else:
                self._quote(question, hits, response)
        response["timings"]["generation"] = round(time.perf_counter() - mark, 4)

        for v in versions:
            if v not in supported:
                response["notices"].append(f"No sufficient evidence was found for Python {v}.")
        if not response["statements"]:
            return abstain(
                "model_declined" if response["generation_mode"] == "llm" else "no_citable_text",
                "The retrieved passages do not contain a citable answer to this question.",
            )

        cited = {c["chunk_id"] for c in response["citations"]}
        seen: set[tuple[str, str, str]] = set()
        for hits in supported.values():
            for hit in hits:
                key = (hit.chunk.version, hit.chunk.document_id, hit.chunk.anchor)
                if hit.chunk.chunk_id in cited and key not in seen:
                    seen.add(key)
                    response["version_differences"] += self.version_differences(hit.chunk)
        response["timings"]["total"] = round(time.perf_counter() - started, 4)
        return response

    @staticmethod
    def _cite(response: dict, hit: Hit, quote: str) -> int:
        for citation in response["citations"]:
            if citation["chunk_id"] == hit.chunk.chunk_id and citation["quote"] == quote:
                return citation["number"]
        number = len(response["citations"]) + 1
        response["citations"].append(
            {
                "number": number,
                "chunk_id": hit.chunk.chunk_id,
                "version": hit.chunk.version,
                "document_id": hit.chunk.document_id,
                "section": list(hit.chunk.section),
                "source_url": hit.chunk.source_url,
                "quote": quote,
            }
        )
        return number

    def _quote(self, question: str, hits: list[Hit], response: dict) -> None:
        for hit, kind, text in self._extract(question, hits):
            response["statements"].append(
                {
                    "origin": "source_quote",
                    "kind": kind,
                    "version": hit.chunk.version,
                    "text": text,
                    "citations": [self._cite(response, hit, text)],
                    "unsupported_terms": [],
                }
            )
        response["context_chars"] += sum(len(h.chunk.content) for h in hits)

    def _generate(self, question: str, version: str, hits: list[Hit], response: dict) -> None:
        units = self._context_units(hits)
        if not units:
            return
        sources = [(hit.chunk.section[-1], text) for hit, _, text in units]
        prompt = build_prompt(question, sources)
        try:
            if self.llm is None:
                raise ModelUnavailable("local generation is disabled")
            response["model"] = {
                "name": self.llm.model,
                "digest": self.llm.model_digest(),
                "options": self.llm.options,
            }
            output = self.llm.generate(SYSTEM_PROMPT.format(version=version), prompt)
        except ModelUnavailable as exc:
            response["errors"].append(str(exc))
            response["notices"].append(
                "The local model was unavailable, so quoted source evidence is shown instead."
            )
            response["generation_mode"] = "extractive"
            self._quote(question, hits, response)
            return
        response["context_chars"] += len(prompt)
        response["raw_model_output"].append(output["text"])
        response["tokens"].append({k: output[k] for k in ("prompt_tokens", "output_tokens")})
        answerable, claims = parse_output(output["text"])
        kept, report = check_claims(claims, sources, question)
        report["model_answerable"] = answerable
        previous = response["citation_checks"]
        if previous:  # two versions: sum the counters
            report = {k: previous[k] + report[k] for k in report}
        response["citation_checks"] = report
        if not answerable:
            return
        for claim in kept:
            numbers = [
                self._cite(response, units[i - 1][0], units[i - 1][2]) for i in claim["sources"]
            ]
            response["statements"].append(
                {
                    "origin": "model_generated",
                    "kind": "text",
                    "version": version,
                    "text": claim["text"],
                    "citations": numbers,
                    "unsupported_terms": claim["unsupported_terms"],
                }
            )
