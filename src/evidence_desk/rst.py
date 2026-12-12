"""Section-aware parser for the subset of reStructuredText used by the Python docs.

It is deliberately not a full docutils/Sphinx renderer. It keeps headings, API
entries, paragraphs, lists, code and tables, and records where each block lives
so that every passage can be traced to a page anchor.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

ADORNMENTS = set("=-~^\"'`*+#:._")

API_DIRECTIVES = {
    "function",
    "class",
    "method",
    "attribute",
    "data",
    "exception",
    "decorator",
    "classmethod",
    "staticmethod",
    "decoratormethod",
    "awaitablefunction",
    "coroutinemethod",
    "coroutinefunction",
    "property",
    "option",
    "describe",
}
SKIP_DIRECTIVES = {
    "index",
    "moduleauthor",
    "sectionauthor",
    "testsetup",
    "testcleanup",
    "highlight",
    "toctree",
    "contents",
    "Contents",
    "image",
    "figure",
    "raw",
    "include",
    "literalinclude",
    "tabularcolumns",
    "audit-event",
    "program",
    "sidebar",
}
CODE_DIRECTIVES = {"code-block", "doctest", "testcode", "testoutput", "code"}
CHANGE_DIRECTIVES = {
    "versionadded": "Added in version",
    "versionchanged": "Changed in version",
    "deprecated": "Deprecated since version",
    "deprecated-removed": "Deprecated since version",
}
ADMONITIONS = {"note", "warning", "important", "tip", "caution", "seealso"}

DIRECTIVE = re.compile(r"^\.\.\s+([\w-]+)::(?:\s+(.*))?$")
LABEL = re.compile(r"^\.\.\s+_([^:]+):\s*$")
ROLE = re.compile(r":(?:[a-zA-Z]+:)?[a-zA-Z-]+:`([^`]+)`")
LIST_ITEM = re.compile(r"^(\s*)([-*+•]|\d+\.|#\.)\s+")


@dataclass
class Block:
    kind: str  # "text" | "code" | "table"
    text: str


@dataclass
class Section:
    path: list[str]
    anchor: str
    symbol: str = ""
    blocks: list[Block] = field(default_factory=list)


def _role_text(match: re.Match[str]) -> str:
    body = match.group(1)
    explicit = re.match(r"^(.*?)\s*<[^<>]+>$", body, re.S)
    if explicit and explicit.group(1):
        return explicit.group(1)
    body = body.lstrip("!")
    if body.startswith("~"):
        return body[1:].rsplit(".", 1)[-1]
    return body


def inline(text: str) -> str:
    """Render inline markup as plain text while keeping identifiers intact."""
    text = ROLE.sub(_role_text, text)
    text = re.sub(r"``(.+?)``", r"`\1`", text, flags=re.S)
    text = re.sub(r"`([^`<]+?)\s*<(https?://[^>]+)>`__?", r"\1 (\2)", text, flags=re.S)
    text = re.sub(r"`([^`]+)`__?", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<![\w`])\*([A-Za-z_][^*\n]*?)\*(?![\w`])", r"\1", text)
    text = re.sub(r"\|(version|release)\|", "this version", text)
    return text.replace("\\ ", "").replace("\\*", "*")


def make_anchor(title: str) -> str:
    """Approximate docutils' id generation for a section title."""
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower())
    return slug.strip("-").lstrip("0123456789-")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_adornment(line: str) -> bool:
    stripped = line.rstrip()
    return len(stripped) >= 3 and stripped[0] in ADORNMENTS and set(stripped) == {stripped[0]}


def _take_indented(lines: list[str], start: int, base: int) -> tuple[list[str], int]:
    """Return the lines indented deeper than ``base`` starting at ``start``."""
    end = start
    while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > base):
        end += 1
    body = lines[start:end]
    while body and not body[-1].strip():
        body.pop()
    width = min((_indent(x) for x in body if x.strip()), default=0)
    return [x[width:] for x in body], end


def _strip_options(body: list[str]) -> list[str]:
    i = 0
    while i < len(body) and re.match(r"^:[\w-]+:", body[i]):
        i += 1
    while i < len(body) and not body[i].strip():
        i += 1
    return body[i:]


class _Parser:
    def __init__(self, document_id: str) -> None:
        self.sections: list[Section] = []
        self.module = document_id.split("/")[-1] if document_id.startswith("library/") else ""
        self.levels: list[tuple[str, bool]] = []
        self.headings: list[str] = []
        self.heading_anchor = ""
        self.anchors: dict[str, int] = {}
        self.current: Section | None = None

    def open_section(self, path: list[str], anchor: str, symbol: str = "") -> Section:
        section = Section(path=path, anchor=anchor, symbol=symbol)
        self.sections.append(section)
        self.current = section
        return section

    def emit(self, kind: str, text: str) -> None:
        text = text.strip("\n")
        if not text.strip():
            return
        if self.current is None:
            self.open_section(list(self.headings) or ["Introduction"], self.heading_anchor)
        assert self.current is not None
        self.current.blocks.append(Block(kind, text))

    def heading(self, title: str, style: tuple[str, bool]) -> None:
        if style not in self.levels:
            self.levels.append(style)
        level = self.levels.index(style)
        title = inline(title.strip())
        title = title.replace(" --- ", " — ")
        del self.headings[level:]
        self.headings.append(title)
        anchor = make_anchor(title)
        seen = self.anchors.get(anchor, 0)
        self.anchors[anchor] = seen + 1
        if seen:
            anchor = f"id{seen}"
        self.heading_anchor = anchor if level else ""
        self.open_section(list(self.headings), self.heading_anchor)

    def parse(self, lines: list[str], owner: str = "") -> None:
        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()
            if not stripped:
                i += 1
                continue
            indent = _indent(line)

            # Overlined or underlined headings only occur at column zero.
            if indent == 0 and not owner:
                if (
                    _is_adornment(line)
                    and i + 2 < len(lines)
                    and _is_adornment(lines[i + 2])
                    and lines[i + 1].strip()
                ):
                    self.heading(lines[i + 1], (line[0], True))
                    i += 3
                    continue
                if (
                    i + 1 < len(lines)
                    and _is_adornment(lines[i + 1])
                    and not _is_adornment(line)
                    and not line.startswith("..")
                    and len(lines[i + 1].rstrip()) >= min(len(line.rstrip()), 4)
                ):
                    self.heading(line, (lines[i + 1][0], False))
                    i += 2
                    continue
                if _is_adornment(line):  # transition
                    i += 1
                    continue

            if stripped.startswith(".."):
                i = self.explicit_markup(lines, i, owner)
                continue

            if re.match(r"^(\+[-=+]+\+|=+( +=+)+)\s*$", stripped):
                i = self.table(lines, i)
                continue

            if stripped.startswith(">>>"):
                end = i
                while end < len(lines) and lines[end].strip():
                    end += 1
                width = indent
                self.emit("code", "\n".join(x[width:] for x in lines[i:end]))
                i = end
                continue

            # Paragraph: consecutive non-blank lines at the same or deeper indent.
            end = i
            while (
                end < len(lines)
                and lines[end].strip()
                and not lines[end].strip().startswith(".. ")
                and _indent(lines[end]) >= indent
                and not (end > i and indent == 0 and _is_adornment(lines[end]))
            ):
                end += 1
            paragraph = [x[indent:] for x in lines[i:end]]
            literal = paragraph[-1].rstrip().endswith("::")
            if literal:
                paragraph[-1] = paragraph[-1].rstrip()[:-2].rstrip() + ":"
            empty = len(paragraph) == 1 and paragraph[0] in {":", ""}
            if not empty and not paragraph[0].startswith("**Source code:**"):
                keep_lines = LIST_ITEM.match(paragraph[0]) is not None
                joined = ("\n" if keep_lines else " ").join(
                    x.rstrip() if keep_lines else x.strip() for x in paragraph
                )
                self.emit("text", inline(joined))
            i = end
            if literal:
                body, i = _take_indented(lines, i, indent)
                while body and not body[0].strip():
                    body.pop(0)
                self.emit("code", "\n".join(body))

    def table(self, lines: list[str], i: int) -> int:
        end = i
        while end < len(lines) and lines[end].strip():
            end += 1
        # Simple tables may contain blank lines before their closing border.
        border = lines[i].strip()
        if border.startswith("="):
            closing = [k for k in range(i + 1, len(lines)) if lines[k].strip() == border]
            if len(closing) >= 2:
                end = closing[1] + 1
        width = _indent(lines[i])
        self.emit("table", inline("\n".join(x[width:] for x in lines[i:end])))
        return end

    def explicit_markup(self, lines: list[str], i: int, owner: str) -> int:
        line = lines[i]
        stripped = line.strip()
        indent = _indent(line)
        if LABEL.match(stripped):
            return i + 1
        match = DIRECTIVE.match(stripped)
        if not match:  # comment, substitution or link target
            _, end = _take_indented(lines, i + 1, indent)
            return end
        name, argument = match.group(1), (match.group(2) or "").strip()
        if name in ("module", "currentmodule"):
            self.module = "" if argument == "None" else argument
            _, end = _take_indented(lines, i + 1, indent)
            return end
        if name in API_DIRECTIVES:
            return self.api_entry(lines, i, name, argument, owner)
        body, end = _take_indented(lines, i + 1, indent)
        if name in SKIP_DIRECTIVES:
            return end
        if name in CODE_DIRECTIVES:
            self.emit("code", "\n".join(_strip_options(body)))
            return end
        if name in CHANGE_DIRECTIVES:
            words = argument.split(maxsplit=1)
            version = words[0] if words else ""
            if name == "deprecated-removed" and len(words) > 1:
                parts = words[1].split(maxsplit=1)
                note = f"{version}, removed in version {parts[0]}"
                rest = parts[1] if len(parts) > 1 else ""
            else:
                note, rest = version, words[1] if len(words) > 1 else ""
            detail = " ".join([rest, *(x.strip() for x in _strip_options(body) if x.strip())])
            text = f"{CHANGE_DIRECTIVES[name]} {note}"
            self.emit("text", inline(f"{text}: {detail.strip()}" if detail.strip() else f"{text}."))
            return end
        body = _strip_options(body)
        if name in ADMONITIONS:
            label = "See also" if name == "seealso" else name.capitalize()
            if argument:
                body = [argument, *body]
            self.emit("text", f"{label}:")
        elif name == "rubric":
            self.emit("text", inline(argument))
        elif name == "list-table":
            self.emit("table", inline("\n".join(body)))
            return end
        self.parse(body, owner)
        return end

    def api_entry(self, lines: list[str], i: int, kind: str, argument: str, owner: str) -> int:
        indent = _indent(lines[i])
        raw_end = i + 1
        signatures = [argument]
        # Extra signatures sit directly under the first, before any blank line.
        while raw_end < len(lines) and lines[raw_end].strip() and _indent(lines[raw_end]) > indent:
            candidate = lines[raw_end].strip()
            if candidate.startswith(":"):
                raw_end += 1
                continue
            signatures.append(candidate)
            raw_end += 1
        body, end = _take_indented(lines, raw_end, indent)
        name = re.split(r"[(\[=:\s]", signatures[0], maxsplit=1)[0] if signatures[0] else kind
        if kind in ("option", "describe"):
            symbol = signatures[0]
            anchor = self.heading_anchor
        else:
            if owner and "." not in name:
                name = f"{owner}.{name}"
            symbol = name
            if self.module and not name.startswith(self.module + "."):
                symbol = f"{self.module}.{name}"
            anchor = symbol
        outer = self.current
        outer_path = list(outer.path) if outer and outer.symbol == "" else list(self.headings)
        self.open_section([*outer_path, symbol], anchor, symbol=symbol)
        prefix = {
            "class": "class ",
            "exception": "exception ",
            "decorator": "@",
            "decoratormethod": "@",
            "classmethod": "classmethod ",
            "staticmethod": "staticmethod ",
            "coroutinemethod": "async ",
            "coroutinefunction": "async ",
        }.get(kind, "")
        self.emit("code", "\n".join(prefix + s for s in signatures if s))
        child_owner = name if kind in ("class", "exception") else owner
        self.parse(body, child_owner or name)
        # Text after the entry belongs to the enclosing heading again.
        if outer is not None and outer.symbol == "" or outer is not None:
            self.current = outer
        else:
            self.current = None
        return end


def parse(source: str, document_id: str) -> list[Section]:
    """Parse one document into ordered sections, dropping empty ones."""
    parser = _Parser(document_id)
    parser.parse(source.replace("\t", " " * 8).splitlines())
    return [s for s in parser.sections if s.blocks]
