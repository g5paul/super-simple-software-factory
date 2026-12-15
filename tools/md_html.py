#!/usr/bin/env python3
"""A small Markdown-to-HTML converter, stdlib only.

Run as `python3 -I tools/md_html.py <in.md> [<out.html>]` (stdout without an
output path). It handles what docs/moving-machines.md uses: headings,
paragraphs, bullet and numbered lists, pipe tables, fenced code blocks, inline
code, bold and links. A list item may hold paragraphs, fenced code blocks and
nested lists: indent them under the item's text. The page has inline CSS only,
in light and dark colours that follow prefers-color-scheme.
"""

from __future__ import annotations

import html
import re
import sys

STYLE = """\
:root { color-scheme: light dark; --bg: #ffffff; --fg: #222222; --muted: #555555; --rule: #cccccc;
  --code-bg: #f4f4f4; --link: #0b5cad; --th-bg: #f0f0f0; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #16181c; --fg: #e4e6ea; --muted: #a0a6b0; --rule: #3a3f47;
    --code-bg: #23272e; --link: #6cb2ff; --th-bg: #262b33; }
}
body { font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; max-width: 46rem;
  margin: 2rem auto; padding: 0 1rem; line-height: 1.6; color: var(--fg); background: var(--bg); }
h1, h2, h3, h4, h5, h6 { line-height: 1.25; margin-top: 2rem; }
h2 { border-top: 1px solid var(--rule); padding-top: 1.2rem; margin-top: 2.5rem; }
.table-wrap { overflow-x: auto; margin: 1rem 0; }
table { border-collapse: collapse; }
th, td { border: 1px solid var(--rule); padding: 0.4rem 0.7rem; text-align: left; vertical-align: top; }
th { background: var(--th-bg); }
code, pre { background: var(--code-bg); border-radius: 3px; }
code { padding: 0.1rem 0.3rem; font-size: 0.92em; overflow-wrap: anywhere; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; padding: 0.8rem 1rem; }
pre code { padding: 0; background: none; }
li { margin: 0.25rem 0; }
li > p { margin: 0.4rem 0; }
li > pre { margin: 0.5rem 0; }
a { color: var(--link); }
"""

FENCE = re.compile(r"^\s*```\s*([\w+-]*)\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
BULLET = re.compile(r"^[-*]\s+(.*)$")
NUMBER = re.compile(r"^(\d+)[.)]\s+(.*)$")
SEP_CELL = re.compile(r"^:?-{1,}:?$")


def slug(text: str) -> str:
    s = re.sub(r"[`*]", "", text).lower()
    s = re.sub(r"[^\w\s-]", "", s)
    return re.sub(r"\s+", "-", s.strip())


def inline(text: str) -> str:
    """Escape, then apply bold and links. Code spans are kept apart, so bold may wrap one."""
    codes: list[str] = []

    def keep(m):
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    s = re.sub(r"`([^`]+)`", keep, text.replace("\x00", ""))
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)\)",
        lambda m: f'<a href="{html.escape(html.unescape(m.group(2)), quote=True)}">{m.group(1)}</a>',
        s,
    )
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], s)


def split_row(line: str) -> list[str]:
    """Split a table row on pipes outside code spans; `\\|` is a literal pipe."""
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    cells, cur, in_code, i = [], [], False, 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line) and line[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if c == "`":
            in_code = not in_code
        if c == "|" and not in_code:
            cells.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    tail = "".join(cur).strip()
    if tail or not line.endswith("|"):
        cells.append(tail)
    return cells


def is_sep(line: str) -> bool:
    if "|" not in line:
        return False
    cells = split_row(line)
    return bool(cells) and all(SEP_CELL.match(c) for c in cells)


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def expand_indent(line: str) -> str:
    """Turn the tabs in a line's leading whitespace into 4 spaces each."""
    body = line.lstrip(" \t")
    return line[: len(line) - len(body)].expandtabs(4) + body


def list_items(lines: list[str], i: int, rx) -> tuple[list[list[str]], int, int]:
    """Read one list starting at lines[i]. Returns (items, next index, first number)."""
    n = len(lines)
    items: list[list[str]] = []
    first = 1
    while i < n:
        m = rx.match(lines[i])
        if not m:
            break
        if not items and rx is NUMBER:
            first = int(m.group(1))
        col = m.start(m.lastindex)
        own = [lines[i][col:]]
        i += 1
        while i < n:
            ln = lines[i]
            if not ln.strip():
                j = i
                while j < n and not lines[j].strip():
                    j += 1
                if j < n and indent_of(lines[j]) > 0:
                    own.extend(lines[i:j])
                    i = j
                    continue
                break
            if indent_of(ln) > 0:
                own.append(ln[min(col, indent_of(ln)):])
                i += 1
                continue
            break
        items.append(own)
        j = i
        while j < n and not lines[j].strip():
            j += 1
        if j < n and rx.match(lines[j]):
            i = j
            continue
        break
    return items, i, first


def blocks(lines: list[str], state: dict) -> list[str]:
    body: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        m = FENCE.match(line)
        if m:
            lang = m.group(1)
            i += 1
            block = []
            while i < n and not FENCE.match(lines[i]):
                block.append(lines[i])
                i += 1
            i += 1
            cls = f' class="language-{html.escape(lang)}"' if lang else ""
            body.append(f"<pre><code{cls}>{html.escape(chr(10).join(block))}</code></pre>")
            continue
        if not line.strip():
            i += 1
            continue
        m = HEADING.match(line)
        if m:
            level, text = len(m.group(1)), m.group(2)
            if level == 1 and state.get("h1") is None:
                state["h1"] = re.sub(r"[`*]", "", text)
            body.append(f'<h{level} id="{html.escape(slug(text))}">{inline(text)}</h{level}>')
            i += 1
            continue
        if "|" in line and i + 1 < n and is_sep(lines[i + 1]):
            head = split_row(line)
            i += 2
            rows = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append(split_row(lines[i]))
                i += 1
            out = [
                '<div class="table-wrap">',
                "<table>",
                "<thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead>",
                "<tbody>",
            ]
            for r in rows:
                r = (r + [""] * len(head))[: max(len(head), len(r))]
                out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>")
            out += ["</tbody>", "</table>", "</div>"]
            body.append("\n".join(out))
            continue
        rx = BULLET if BULLET.match(line) else NUMBER if NUMBER.match(line) else None
        if rx:
            tag = "ul" if rx is BULLET else "ol"
            items, i, first = list_items(lines, i, rx)
            lis = []
            for own in items:
                parts = blocks(own, state)
                if parts and parts[0].startswith("<p>") and parts[0].endswith("</p>"):
                    parts[0] = parts[0][3:-4]
                lis.append("<li>" + "\n".join(parts) + "</li>")
            start = f' start="{first}"' if tag == "ol" and first != 1 else ""
            body.append(f"<{tag}{start}>\n" + "\n".join(lis) + f"\n</{tag}>")
            continue
        para = [line.strip()]
        i += 1
        while i < n and lines[i].strip() and not (
            FENCE.match(lines[i]) or HEADING.match(lines[i]) or BULLET.match(lines[i]) or NUMBER.match(lines[i])
            or ("|" in lines[i] and i + 1 < n and is_sep(lines[i + 1]))
        ):
            para.append(lines[i].strip())
            i += 1
        body.append(f"<p>{inline(' '.join(para))}</p>")
    return body


def convert(markdown: str, title: str | None = None) -> str:
    lines = [expand_indent(x) for x in markdown.replace("\r\n", "\n").split("\n")]
    state: dict = {}
    body = blocks(lines, state)
    page_title = title or state.get("h1") or "Document"
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>{html.escape(page_title)}</title>\n<style>\n{STYLE}</style>\n</head>\n<body>\n"
        + "\n".join(body)
        + "\n</body>\n</html>\n"
    )


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or len(argv) > 2:
        print("usage: md_html.py <in.md> [<out.html>]", file=sys.stderr)
        return 2
    try:
        with open(argv[0], encoding="utf-8") as f:
            page = convert(f.read())
        if len(argv) == 2:
            with open(argv[1], "w", encoding="utf-8") as f:
                f.write(page)
        else:
            sys.stdout.write(page)
    except OSError as e:
        print(f"md_html.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
