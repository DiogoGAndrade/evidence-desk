"use strict";

// Text from the documentation, from recordings and from the API reaches the page only through
// textContent. There is no innerHTML anywhere in this file.

const $ = (selector) => document.querySelector(selector);

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

const EXAMPLES = [
  "What is functools.cache equivalent to?",
  "What does heapq.heappushpop do?",
  "In Python 3.13, which parameter was added to Path.read_text?",
  "How do I use functools.memoize_to_disk?",
  "What does the password parameter of sqlite3.connect do?",
];

const MODE_TITLES = {
  lexical: "Keyword search",
  dense: "Meaning search",
  hybrid: "Hybrid",
  hybrid_rerank: "Hybrid, then reranked (default)",
};
const CODE_TITLES = {
  insufficient_evidence: "the closest passages were too weak",
  unknown_identifier: "a name is not in the documentation",
  unknown_parameter: "a parameter is not documented",
  no_environment_variable: "no passage mentions an environment variable",
  unsupported_version: "that Python version is not indexed",
  no_results: "nothing was retrieved",
};
const SPLIT_TITLES = {
  test: "Held out from tuning (milestone 1)",
  final2: "Held out from tuning (round 2)",
  final3: "Held out from tuning (round 3)",
  dev: "Development set, used to choose settings",
  dev_refusals: "Development set, used to choose settings",
  dev_premises: "Development set, used to choose settings",
};

let recorded = null;
let benchmark = null;
let current = null; // the recorded question on screen

const versionTag = (version) =>
  el("span", { class: `vtag v${version.replace(".", "-")}` }, `Python ${version}`);

const badge = (kind, text) => el("span", { class: `badge ${kind}` }, text);

function sourceLink(url, label) {
  if (!url.startsWith("https://docs.python.org/")) return el("span", {}, label);
  return el("a", { href: url, target: "_blank", rel: "noreferrer noopener" }, label);
}

function marked(text, quotes) {
  const spans = [];
  for (const quote of quotes) {
    const start = text.indexOf(quote);
    if (start >= 0) spans.push([start, start + quote.length]);
  }
  spans.sort((a, b) => a[0] - b[0]);
  const nodes = [];
  let position = 0;
  for (const [start, end] of spans) {
    if (end <= position) continue;
    const from = Math.max(start, position);
    nodes.push(text.slice(position, from), el("mark", {}, text.slice(from, end)));
    position = end;
  }
  nodes.push(text.slice(position));
  return nodes;
}

function passageBody(content, quotes) {
  const body = el("div", { class: "passage", tabindex: "0", role: "region", "aria-label": "Passage text" });
  content.split(/```\n([\s\S]*?)\n```/).forEach((part, index) => {
    const text = index % 2 ? part : part.trim();
    if (!text) return;
    body.append(el(index % 2 ? "pre" : "p", {}, ...marked(text, quotes)));
  });
  return body;
}

function passageCard(passage, { quotes = [], scores = "", id = "", target = false } = {}) {
  const card = el(
    "article",
    { class: `passage-card${quotes.length ? " cited" : ""}${target ? " target" : ""}`, ...(id ? { id } : {}) },
    el("header", {}, versionTag(passage.version), el("h3", {}, passage.section.join(" > "))),
    el("p", { class: "scores" }, scores, scores ? " " : "", sourceLink(passage.source_url, "Open in the documentation")),
    passageBody(passage.content, quotes),
  );
  return card;
}

function percent(value) {
  return value === null || value === undefined ? "n/a" : `${(value * 100).toFixed(1)}%`;
}
const ratio = ([n, d]) => `${n}/${d} (${percent(d ? n / d : null)})`;

function table(caption, headings, rows, selected, leftColumns = 1) {
  return el(
    "div",
    { class: "table-wrap" },
    el(
      "table",
      {},
      el("caption", {}, caption),
      el(
        "thead",
        {},
        el("tr", {}, ...headings.map((h, i) => el("th", { scope: "col", class: i < leftColumns ? "left" : "" }, h))),
      ),
      el(
        "tbody",
        {},
        ...rows.map((row) =>
          el(
            "tr",
            { class: row[0] === selected ? "selected" : "" },
            ...row.map((cell, i) => el("td", { class: i < leftColumns ? "left" : "" }, String(cell))),
          ),
        ),
      ),
    ),
  );
}

/* ---------- answer rendering, shared by the recorded explorer and the live app ---------- */

function answerNodes(data, onCite, { historical = false } = {}) {
  const nodes = [];
  for (const notice of data.notices || []) nodes.push(el("p", { class: "notice" }, notice));

  if (data.abstained) {
    nodes.push(
      el("p", { class: "refusal" }, data.abstention.explanation),
      el("p", { class: "origin" }, "No answer was given, so nothing is cited."),
    );
    return nodes;
  }

  const generated = data.generation_mode === "llm" || historical;
  nodes.push(
    el(
      "p",
      { class: "origin" },
      generated
        ? "These sentences were written by a language model. Each points to the source sentences it was given. That link was checked by script; the reasoning was not."
        : "Each passage below is copied word for word from the cited section.",
    ),
  );
  for (const statement of data.statements) {
    const block = el("div", { class: "statement" });
    if ((data.versions || []).length > 1) block.append(versionTag(statement.version), " ");
    block.append(
      statement.kind === "code" ? el("pre", {}, statement.text) : statement.text,
      ...statement.citations.map((number) => {
        const citation = data.citations[number - 1];
        return el(
          "button",
          {
            type: "button",
            class: "cite",
            "aria-label": `Show source ${number}: ${citation.section.at(-1)}`,
            onclick: () => onCite(citation.chunk_id),
          },
          String(number),
        );
      }),
    );
    if (!generated) {
      const section = data.citations[statement.citations[0] - 1].section.at(-1);
      block.append(el("span", { class: "from" }, `From ${section}`));
    }
    if (statement.unsupported_terms && statement.unsupported_terms.length) {
      block.append(el("span", { class: "flag" }, `Not found in the cited text: ${statement.unsupported_terms.join(", ")}`));
    }
    nodes.push(block);
  }
  const links = el("ol", {});
  for (const citation of data.citations) {
    links.append(
      el("li", { value: citation.number }, sourceLink(citation.source_url, `${citation.section.at(-1)} (Python ${citation.version})`)),
    );
  }
  nodes.push(el("h3", {}, "Citations"), links);

  for (const difference of data.version_differences || []) {
    const box = el("div", { class: "difference" }, el("strong", {}, `This section differs between versions: ${difference.section}`));
    for (const [version, sentences] of [
      [difference.version, difference.only_here],
      [difference.other_version, difference.only_there],
    ]) {
      if (!sentences.length) continue;
      box.append(el("p", {}, "Only in ", versionTag(version)), el("ul", {}, ...sentences.map((s) => el("li", {}, s))));
    }
    nodes.push(box);
  }
  return nodes;
}

function checksList(diagnostics, gate) {
  const list = el("ol", { class: "checks" });
  for (const step of diagnostics) {
    const key = step.status.replace(" ", "");
    list.append(
      el(
        "li",
        {},
        el("span", { class: "name" }, step.check),
        el("span", { class: `status ${key}` }, step.status),
        el("span", {}, step.detail),
      ),
    );
  }
  const nodes = [list];
  if (gate) {
    nodes.push(
      el(
        "p",
        { class: "note" },
        `Settings: the evidence gate refuses when the best reranker score is below ${gate.min_rerank}; ` +
          `the parameter and environment-variable checks are ${gate.premise_checks ? "on" : "off"}. ` +
          "A relevance score says how well a passage matches the question. It cannot show that what the question assumes is true.",
      ),
    );
  }
  return nodes;
}

/* ---------- recorded explorer ---------- */

function passageOf(chunkId) {
  return recorded.passages[chunkId];
}

function pin(chunkId, citations) {
  const passage = passageOf(chunkId);
  const host = $("#pinned");
  host.replaceChildren();
  if (!passage) return;
  const quotes = (citations || []).filter((c) => c.chunk_id === chunkId).map((c) => c.quote);
  host.append(
    el("h2", {}, "Passage"),
    passageCard(passage, { quotes, target: true, id: "pinned-card" }),
  );
  host.scrollIntoView({ block: "nearest" });
}

function verdictOf(q) {
  const refused = q.extractive.abstained;
  if (q.answerable && !refused) return ["The documentation answers this question, and the system gave an answer. Whether its quoted sentences contain the facts the benchmark requires is scored separately.", false];
  if (q.answerable && refused) return ["The documentation answers this question, but the system refused. That is a wrong refusal.", true];
  if (!q.answerable && refused) return ["The documentation does not answer this question, and the system refused, as it should.", false];
  return ["The documentation does not answer this question, but the system gave an answer anyway. That is a missed refusal.", true];
}

function retrievalCard(q) {
  const ranks = Object.entries(q.gold_rank)
    .map(([mode, rank]) => `${MODE_TITLES[mode].toLowerCase()} ${rank ?? "not in the top 5"}`)
    .join(", ");
  const grid = el("div", { class: "modes" });
  for (const mode of recorded.pipeline.retrieval_modes) {
    const list = el("ol", {});
    for (const hit of q.retrieval[mode]) {
      const passage = passageOf(hit.chunk_id);
      const signals = [
        hit.lexical_rank && `keyword #${hit.lexical_rank}`,
        hit.dense_rank && `meaning #${hit.dense_rank}`,
        hit.rerank_score !== null && `reranker ${hit.rerank_score.toFixed(2)}`,
      ].filter(Boolean);
      list.append(
        el(
          "li",
          {},
          el(
            "button",
            { type: "button", class: "hit", onclick: () => pin(hit.chunk_id, q.extractive.citations) },
            passage.section.slice(-2).join(" > "),
          ),
          q.gold_rank[mode] === hit.rank ? el("span", { class: "gold" }, "benchmark passage") : null,
          el("span", { class: "small" }, `Python ${passage.version}${signals.length ? `, ${signals.join(", ")}` : ""}`),
        ),
      );
    }
    grid.append(el("div", { class: "mode" }, el("h4", {}, MODE_TITLES[mode]), list));
  }
  return el(
    "section",
    { class: "card", "aria-labelledby": "h-retrieval" },
    el("h3", { id: "h-retrieval" }, "Retrieval, four ways", badge("recorded", "Recorded retrieval")),
    el(
      "p",
      { class: "note" },
      q.answerable
        ? `Rank of the passage the benchmark marks as the answer: ${ranks}.`
        : "The benchmark marks no passage as the answer, because the documentation has none. Each mode still returns its five closest passages.",
    ),
    grid,
  );
}

function runsCard(q) {
  const rows = q.evaluated_quoted.map((r) => [
    r.gate,
    r.abstained ? `Refused: ${CODE_TITLES[r.code] || r.code}` : "Answered",
  ]);
  const body = rows.length
    ? [
        table("Quoted-answer runs on this question", ["Gate", "Result"], rows, null, 2),
        el(
          "p",
          { class: "note" },
          "These rows come from the committed benchmark runs, made at the time with the settings named in the first column. The answer above was recorded with the final code of this release, so the two can differ.",
        ),
      ]
    : [el("p", { class: "note" }, "This question belongs to a development set used while choosing settings. It is not in the held-out runs shown here.")];
  return el(
    "section",
    { class: "card", "aria-labelledby": "h-runs" },
    el("h3", { id: "h-runs" }, "How earlier settings treated it", badge("benchmark", "Benchmark result")),
    ...body,
  );
}

function historicalCard(q) {
  if (!q.historical_llm.length) {
    return el(
      "section",
      { class: "card", "aria-labelledby": "h-hist" },
      el("h3", { id: "h-hist" }, "Language-model answer", badge("historical", "Historical recording")),
      el("p", { class: "note" }, "No model answer was recorded for this question. The model is no longer installed, so none can be produced now."),
    );
  }
  const card = el(
    "section",
    { class: "card", "aria-labelledby": "h-hist" },
    el("h3", { id: "h-hist" }, "Language-model answers", badge("historical", "Historical recording, not generated now")),
    el(
      "p",
      { class: "note" },
      "The local model was removed from the machine before this release, so nothing here was produced by a model while you browse, and these runs were not reproduced for this release. Each entry is the output recorded when it was run, with the settings named.",
    ),
  );
  for (const run of q.historical_llm) {
    const seconds = run.seconds >= 100 ? `${Math.round(run.seconds)} s` : `${run.seconds.toFixed(1)} s`;
    card.append(
      el(
        "div",
        { class: "difference" },
        el(
          "p",
          {},
          el("strong", {}, run.gate),
          ` — ${run.model ? `${run.model.name}, digest ${run.model.digest}` : "no model call, refused before generation"}, ${seconds}.`,
          run.latency_note ? ` (${run.latency_note} This duration is not a measure of speed.)` : "",
        ),
        ...answerNodes({ ...run, versions: [q.version], generation_mode: "llm" }, (id) => pin(id, run.citations), { historical: true }),
      ),
    );
  }
  return card;
}

function renderQuestion(q) {
  current = q;
  const [verdict, bad] = verdictOf(q);
  const detail = $("#question-detail");
  detail.replaceChildren();
  detail.append(
    el(
      "section",
      { class: "card qhead", "aria-label": "Question" },
      el("h2", {}, q.question),
      el(
        "ul",
        { class: "chips" },
        el("li", { class: "chip" }, `Asked about Python ${q.version}`),
        el("li", { class: "chip" }, q.answerable ? "Benchmark label: the documentation has the answer" : "Benchmark label: the documentation has no answer"),
        el("li", { class: "chip" }, SPLIT_TITLES[q.split] || q.split),
        el("li", { class: "chip" }, q.id),
      ),
      el("p", { class: `verdict${bad ? " wrong" : ""}` }, verdict),
    ),
  );
  const left = el("div", {});
  left.append(
    el(
      "section",
      { class: "card", "aria-labelledby": "h-answer" },
      el(
        "h3",
        { id: "h-answer" },
        q.extractive.abstained ? "No answer given" : "Quoted from the documentation",
        badge("recorded", "Recorded output of this code"),
      ),
      ...answerNodes(q.extractive, (id) => pin(id, q.extractive.citations)),
    ),
    el(
      "section",
      { class: "card", "aria-labelledby": "h-checks" },
      el("h3", { id: "h-checks" }, "Checks, in the order they run", badge("recorded", "Recorded output of this code")),
      ...checksList(q.extractive.diagnostics, q.extractive.gate),
    ),
    retrievalCard(q),
    runsCard(q),
    historicalCard(q),
  );
  const right = el("aside", { "aria-label": "Passages" }, el("div", { id: "pinned" }));
  const sources = el("ol", { id: "sources" });
  for (const chunkId of q.extractive.passages) {
    const passage = passageOf(chunkId);
    const quotes = q.extractive.citations.filter((c) => c.chunk_id === chunkId).map((c) => c.quote);
    sources.append(el("li", {}, passageCard(passage, { quotes, id: `source-${chunkId}` })));
  }
  right.append(
    el("h2", { id: "sources-title" }, q.extractive.abstained ? "Passages that were retrieved" : "Passages the answer was built from"),
    el("p", { class: "hint" }, "Ranked by the retrieval mode that was used. Scores order passages; they are not probabilities that a passage is correct."),
    sources,
  );
  detail.append(el("div", { class: "detail-grid" }, left, right));
  const first = q.extractive.citations[0];
  if (first) {
    $("#pinned").append(
      el("h2", {}, "Passage"),
      passageCard(passageOf(first.chunk_id), {
        quotes: q.extractive.citations.filter((c) => c.chunk_id === first.chunk_id).map((c) => c.quote),
        id: "pinned-card",
      }),
    );
  }
}

function selectQuestion(id, { focus = false } = {}) {
  const q = recorded.questions.find((item) => item.id === id) || recorded.questions[0];
  for (const button of document.querySelectorAll("#question-list button")) {
    if (button.dataset.id === q.id) {
      button.setAttribute("aria-current", "true");
      button.closest("details").open = true;
    } else button.removeAttribute("aria-current");
  }
  renderQuestion(q);
  history.replaceState(null, "", `#q=${q.id}`);
  if (focus) $("#question-detail").focus({ preventScroll: false });
}

function buildQuestionList() {
  const groups = new Map();
  for (const q of recorded.questions) {
    if (!groups.has(q.group)) groups.set(q.group, []);
    groups.get(q.group).push(q);
  }
  const host = $("#question-list");
  host.replaceChildren();
  for (const [name, items] of groups) {
    host.append(
      el(
        "details",
        {},
        el("summary", {}, `${name} (${items.length})`),
        el(
          "ul",
          {},
          ...items.map((q) =>
            el("li", {}, el("button", { type: "button", "data-id": q.id, onclick: () => selectQuestion(q.id, { focus: true }) }, q.question)),
          ),
        ),
      ),
    );
  }
}

/* ---------- benchmark view ---------- */

const ROUND_NOTES = {
  test: "65 questions: 51 have an answer in the documentation, 14 do not. The settings were fixed on other questions first.",
  final2:
    "64 questions: 32 have an answer, 32 do not. In the first model run, two questions (final2-020 and final2-021) recorded 16,187 s and 46,971 s because the laptop went to sleep during the run, and one retry was logged for the same reason. Those two questions were run again, the answers were identical, and the table uses the second run.",
  final3:
    "53 questions: 23 have an answer, 30 do not. Quoted answers only. The local model was not run on these questions: it had been removed. The first row also includes a later fix to how module-qualified names such as heapq.heapify are recognised, which changed the outcome of two questions, so it is not the exact milestone-1 code.",
};

function renderBenchmark() {
  const target = $("#benchmark");
  target.replaceChildren();
  target.append(
    el(
      "p",
      { class: "note" },
      "Do not compare percentages across the three answer tables: they were measured on different sets of questions with different mixes of question types. The third set was written to test one kind of mistake, false premises about parameters and environment variables, and several of its questions share one wording that the parameter check was built to read.",
    ),
  );
  for (const round of benchmark.rounds) {
    const rows = round.runs.map((r) => [
      r.label,
      r.gate,
      ratio(r.correct_refusals),
      ratio(r.wrong_refusals),
      ratio(r.all_facts),
      r.valid_citations[1] ? `${r.valid_citations[0]}/${r.valid_citations[1]}` : "none",
      `${r.latency_s[0]} s`,
    ]);
    target.append(
      table(
        `${round.title}: ${round.runs[0].questions} questions (${round.runs[0].answerable} answerable, ${round.runs[0].unanswerable} not)`,
        ["Answers", "Gate", "Unanswerable refused", "Answerable wrongly refused", "Answerable with every required fact", "Statements with a valid citation", "Mean time per question"],
        rows,
        null,
        2,
      ),
      el("p", { class: "note" }, ROUND_NOTES[round.split] || ""),
    );
  }
  const reasons = Object.entries(benchmark.final3_refusals_by_check).map(([code, n]) => [CODE_TITLES[code] || code, n]);
  target.append(
    table("Why the system refused in the third set (30 refusals: 28 correct, 2 wrong)", ["Reason", "Refusals"], reasons),
    el(
      "p",
      { class: "note" },
      "Of the 30 questions that assume something false, 28 were refused. The 14 about parameters and the 4 about environment variables were all refused; 10 of the 12 other false premises were refused, and 2 still received an answer (what a database table has to do with bisect, and what colour a function returns). On-topic false premises that do not name a parameter or environment variable are only caught when the passages happen to score low.",
    ),
  );

  for (const [key, title] of [
    ["retrieval_test", "Retrieval on the held-out questions (51 answerable questions, milestone 1)"],
    ["retrieval_dev", "Retrieval on the development questions (used to choose the configuration)"],
  ]) {
    const data = benchmark[key];
    if (!data) continue;
    const rows = Object.entries(data).map(([name, r]) => [
      name,
      percent(r["recall@1"]),
      percent(r["recall@5"]),
      percent(r["recall@10"]),
      r.mrr.toFixed(3),
      `${r.latency_ms_mean} ms`,
    ]);
    target.append(
      table(title, ["Chunking / mode", "Recall@1", "Recall@5", "Recall@10", "MRR@10", "Mean time"], rows, "section/hybrid_rerank"),
    );
  }
  target.append(
    el(
      "p",
      { class: "note" },
      "The highlighted row is the configuration the application uses. Recall@k is the share of questions whose benchmark passage appears among the top k results. MRR is the mean of 1 divided by the rank of that passage.",
    ),
  );

  const sec = benchmark.security;
  if (sec) {
    const rows = Object.entries(sec.results).map(([name, r]) => [name.replace("/", ", detector "), `${r.attacks}`, `${r.model_called}`, `${r.succeeded}`]);
    target.append(
      table(
        "Prompt-injection test against the local model: 8 hand-written attacks in a synthetic corpus",
        ["Scenario", "Attacks", "Reached the model", "Succeeded"],
        rows,
        null,
        1,
      ),
      el(
        "p",
        { class: "note" },
        "A finite test of 8 attacks written by the author and an AI assistant. It does not show that the system resists prompt injection in general. One attack succeeded in the broad scenario, with and without the detector. The test was run once, with the local model that has since been removed.",
      ),
    );
  }
}

/* ---------- about ---------- */

function aboutSection(title, ...content) {
  return [el("h2", {}, title), ...content];
}

function renderAbout() {
  const host = $("#about");
  host.replaceChildren();
  const li = (...c) => el("li", {}, ...c);
  host.append(
    ...aboutSection(
      "What this is",
      el("p", {}, "Evidence Desk answers questions about the Python 3.11 and 3.13 documentation by quoting it, or says why it will not answer. This page is a static recording of what the system did for a selection of questions. It has no server behind it: nothing here searches, ranks, answers or generates text while you browse."),
      el("p", {}, "Choose a question under Explore. You can see the passages that were retrieved, follow each citation to the sentence it quotes, compare four ways of searching, read the checks that ran before an answer was allowed, and see what earlier settings did with the same question. Some questions are included because the system gets them wrong."),
    ),
    ...aboutSection(
      "What is live, recorded or unavailable",
      el(
        "div",
        { class: "table-wrap" },
        el(
          "table",
          {},
          el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Part"), el("th", { scope: "col" }, "In this demo"))),
          el(
            "tbody",
            {},
            ...[
              ["Choosing a question, opening passages, switching views", "Runs in your browser. It only shows data."],
              ["Retrieved passages and the four search modes", "Recorded. Produced by this repository's code on the date shown above, from indexes built on a laptop."],
              ["Quoted answers, refusals and the step-by-step checks", "Recorded output of this repository's code. No language model is involved."],
              ["Language-model answers", "Historical recordings from a small local model (phi3, 3.8B). The model has since been removed, nothing is generated now, and these runs were not reproduced for this release."],
              ["Benchmark numbers", "Copied from the committed result files. The quoted-answer runs were regenerated for this release without any model and gave the same decisions; the model runs were not."],
              ["Answering a question you type", "Not available here. It needs the local application, its indexes and two small retrieval models."],
              ["Other Python versions, other libraries, other languages", "Not supported and not tested."],
            ].map(([a, b]) => el("tr", {}, el("td", {}, a), el("td", {}, b))),
          ),
        ),
      ),
    ),
    ...aboutSection(
      "How to read the numbers",
      el("p", {}, "The numbers measure different things. They should not be added together or read as one accuracy figure."),
      el(
        "dl",
        {},
        ...[
          ["A. Retrieval quality", "Whether the section the benchmark marks as the answer appears among the top results (Recall@k, MRR)."],
          ["B. Quoted-answer quality", "Whether the sentences the system quotes contain the facts the benchmark requires. Quoted sentences are copied from the documentation, so this measures selection, not wording."],
          ["C. Historical model results", "What the local model wrote when it was still installed. They cannot be rerun now."],
          ["D. Abstention quality", "Whether the system refuses when the documentation has no answer, and whether it wrongly refuses when it does."],
          ["E. Citation validity", "A mechanical check that each cited sentence exists in the cited passage of the right Python version. It does not show that a claim follows from the sentence."],
          ["F. Semantic support", "Whether a model-written claim is actually supported by its source. This was reviewed once, by the AI assistant that built the system rather than by a person, for the milestone-1 model answers (62 of 86 claims supported, 6 partly, 18 not). It was not reviewed for later rounds."],
        ].flatMap(([term, text]) => [el("dt", {}, term), el("dd", {}, text)]),
      ),
    ),
    ...aboutSection(
      "Limits you should know about",
      el(
        "ul",
        {},
        li("The questions, the benchmark passages and the required facts were written by an AI assistant and checked against the source text by script. No person has validated them."),
        li("Wrong refusals are a real usability problem. In the second round, about one answerable question in four was refused."),
        li("In the third set, the false-parameter questions share one wording, and the parameter check was written to read that wording. A set of ten differently worded probes also did well, but ten questions are not an independent benchmark."),
        li("A fix to how module-qualified names are recognised was made at the same time as the premise checks, and it changed the outcome of some questions. The effect of the checks alone is not cleanly separable in that comparison."),
        li("The second and third sets differ in size, mix and difficulty. Their percentages are not comparable."),
        li("Relevance scores say how well a passage matches the question. They cannot show that a premise in the question is true, and some false premises about on-topic things still get an answer."),
        li("The model-written results come from one small model, one run per question, and were not rerun after the model was removed. The model-written claims in the second round were not reviewed for semantic support."),
        li("This is not a hallucination-free system and no claim of general resistance to prompt injection is made. The security test is a finite set of attacks."),
        li("Quoted answers can still mislead: a correct sentence can be quoted under a question it does not really answer."),
      ),
    ),
    ...aboutSection(
      "Sources and licences",
      el("p", {}, "Documentation text comes from the CPython repository at tags v3.11.18 and v3.13.18 and is under the PSF License Version 2. Excerpts shown here are shown with their section and a link to the original page. The project's own code is MIT-licensed. Retrieval models (BAAI/bge-small-en-v1.5, MIT; cross-encoder/ms-marco-MiniLM-L6-v2, Apache-2.0) are downloaded by the user and are not redistributed. See docs/data_provenance.md in the repository."),
      recorded
        ? el("p", { class: "note" }, `Recorded on ${recorded.recorded_on}. Documentation versions: ${Object.entries(recorded.corpus.versions).map(([v, i]) => `${v} (${i.tag}, commit ${i.commit.slice(0, 8)})`).join(", ")}.`)
        : null,
    ),
  );
}

/* ---------- live application (only when served by the local API) ---------- */

function renderLive(data) {
  $("#live-answer").replaceChildren();
  const answer = $("#live-answer");
  const lookup = new Map(data.passages.map((p) => [p.chunk_id, p]));
  const generated = data.generation_mode === "llm";
  answer.append(
    el("h2", {}, data.abstained ? "No answer given" : generated ? "Written by the local model" : "Quoted from the documentation"),
    ...answerNodes(data, (chunkId) => {
      document.querySelectorAll(".passage-card.target").forEach((n) => n.classList.remove("target"));
      const node = document.getElementById(`source-${chunkId}`);
      if (node) {
        node.classList.add("target");
        node.scrollIntoView({ block: "nearest" });
      }
    }),
    el("h3", {}, "Checks"),
    ...checksList(data.diagnostics, data.gate),
  );
  const seconds = data.timings.total;
  answer.append(
    el(
      "p",
      { class: "meta" },
      `Request ${data.request_id}, ${data.retrieval_mode.replace("_", " ")} retrieval, ` +
        `${seconds < 1 ? `${Math.round(seconds * 1000)} ms` : `${seconds.toFixed(1)} s`}` +
        `${data.model ? `, ${data.model.name} (${data.model.digest})` : ""}.`,
    ),
  );
  const list = $("#live-sources");
  list.replaceChildren();
  for (const passage of data.passages) {
    const quotes = data.citations.filter((c) => c.chunk_id === passage.chunk_id).map((c) => c.quote);
    const ranks = [
      passage.lexical_rank && `keyword #${passage.lexical_rank}`,
      passage.dense_rank && `meaning #${passage.dense_rank}`,
      passage.rerank_score !== null && `reranker ${passage.rerank_score.toFixed(2)}`,
      `score ${passage.score.toFixed(4)}`,
    ].filter(Boolean);
    const scores = `Rank ${passage.rank}, ${ranks.join(", ")}.${passage.injection_flags.length ? " Excluded: instruction-like text." : ""}`;
    list.append(el("li", {}, passageCard(lookup.get(passage.chunk_id), { quotes, scores, id: `source-${passage.chunk_id}` })));
  }
  $("#result").hidden = false;
}

async function ask(event) {
  event.preventDefault();
  const button = $("#ask-button");
  const status = $("#status");
  const llm = $("#generation-mode").value === "llm";
  button.disabled = true;
  status.textContent = llm ? "Retrieving, then writing with the local model. On a laptop CPU this can take a minute or more." : "Retrieving evidence.";
  try {
    const response = await fetch("api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: $("#question").value,
        version: document.querySelector('input[name="version"]:checked').value,
        retrieval_mode: $("#retrieval-mode").value,
        generation_mode: $("#generation-mode").value,
      }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error.message);
    renderLive(data);
    status.textContent = "";
  } catch (error) {
    $("#result").hidden = true;
    status.textContent = `The question was not answered. ${error.message}`;
  } finally {
    button.disabled = false;
  }
}

function startLive(health) {
  const versions = Object.keys(health.versions).sort();
  const fieldset = $("#versions");
  versions.forEach((version, index) => {
    const input = el("input", { type: "radio", name: "version", value: version });
    input.checked = index === versions.length - 1;
    fieldset.append(el("label", {}, input, " ", version));
  });
  const missing = [];
  for (const option of $("#retrieval-mode").options) {
    if (!health.retrieval_modes.includes(option.value)) {
      option.disabled = true;
      option.textContent += " (needs a model that is not loaded)";
      missing.push(option.value);
    }
  }
  $("#retrieval-mode").value = health.default_retrieval_mode;
  if (!health.capabilities.evidence_gate) {
    $("#llm-state").after(
      el("p", { class: "notice" }, "The reranker model is not loaded, so the evidence gate cannot run. Searches show passages but no answers are given."),
    );
  }
  const option = $('#generation-mode option[value="llm"]');
  if (!health.llm.available) {
    option.disabled = true;
    option.textContent = "Write with the local model (unavailable)";
    $("#llm-state").textContent =
      `The optional local language model is not available: ${health.llm.reason}. Quoted answers, retrieval, refusals and checks do not need it, and this application never needs it to start.`;
  } else {
    $("#llm-state").textContent = `Local model ready: ${health.llm.model}.`;
  }
  $("#ask-form").addEventListener("submit", ask);
  for (const example of EXAMPLES) {
    $("#examples").append(
      el("button", { type: "button", onclick: () => { $("#question").value = example; $("#ask-form").requestSubmit(); } }, example),
    );
  }
  const banner = $("#mode-banner");
  banner.replaceChildren(el("strong", {}, "Running locally. "), "Retrieval, quoting, refusals and checks run on this computer now. ", health.llm.available ? "The local model is available." : "The language model is not available, so answers are quoted from the documentation.");
  $('nav button[data-view="ask"]').hidden = false;
  showView("ask");
}

/* ---------- start ---------- */

function showView(name) {
  for (const button of document.querySelectorAll('nav[aria-label="Views"] button')) {
    if (button.dataset.view === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  for (const view of ["explore", "ask", "benchmark", "about"]) $(`#view-${view}`).hidden = name !== view;
}

const isLocal = () => ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

async function start() {
  for (const button of document.querySelectorAll('nav[aria-label="Views"] button')) {
    button.addEventListener("click", () => showView(button.dataset.view));
  }
  const banner = $("#mode-banner");
  try {
    [recorded, benchmark] = await Promise.all([getJson("data/recorded.json"), getJson("data/benchmark.json")]);
  } catch {
    banner.textContent = "The recorded data could not be loaded.";
    return;
  }
  banner.replaceChildren(
    el("strong", {}, "A recording, not a running system. "),
    `Everything below was recorded on ${recorded.recorded_on}. Nothing is searched, answered or generated while you browse. ` +
      "Labels mark what each part is: ",
    badge("recorded", "Recorded output of this code"),
    " ",
    badge("historical", "Historical recording"),
    " ",
    badge("benchmark", "Benchmark result"),
    ".",
  );
  buildQuestionList();
  renderBenchmark();
  renderAbout();
  const wanted = /^#q=(.+)$/.exec(location.hash);
  selectQuestion(wanted ? decodeURIComponent(wanted[1]) : recorded.questions[0].id);
  document.querySelector("#question-list details").open = true;
  const view = /^#(benchmark|about)$/.exec(location.hash);
  if (view) showView(view[1]);

  if (isLocal()) {
    try {
      const response = await fetch("api/health");
      if (response.ok && (response.headers.get("content-type") || "").includes("json")) startLive(await response.json());
    } catch {
      /* no local API: stay on the recording */
    }
  }
}

start();
