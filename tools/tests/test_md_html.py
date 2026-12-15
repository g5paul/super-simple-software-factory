"""Tests for tools/md_html.py.

Run: uv run --with pytest pytest tools/tests -q -p no:cacheprovider
"""

import importlib.util
import re
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("md_html", TOOLS / "md_html.py")
md = importlib.util.module_from_spec(spec)
spec.loader.exec_module(md)


def body(src):
    return md.convert(src).split("<body>")[1]


def test_headings_and_title():
    page = md.convert("# One\n\n## Two\n\n###### Six\n")
    assert "<h1" in page and "<h2" in page and "<h6" in page
    assert "<title>One</title>" in page
    assert "<title>Given</title>" in md.convert("# One\n", title="Given")
    assert "<title>Document</title>" in md.convert("text\n")


def test_paragraph_and_lists():
    b = body("line one\nline two\n\n- a\n- b\n\n1. x\n2. y\n   more\n")
    assert "<p>line one line two</p>" in b
    assert "<ul>" in b and "<li>a</li>" in b
    assert "<ol>" in b and "<li>y more</li>" in b


def test_table_with_pipe_in_code():
    b = body("| A | B |\n|---|---|\n| `<pc|mac>` | **x** |\n")
    assert "<table>" in b and "<thead>" in b and "<tbody>" in b
    assert b.count("<td>") == 2
    assert "<code>&lt;pc|mac&gt;</code>" in b


def test_fenced_block_is_literal():
    b = body("```bash\necho **a** | <b>\n```\n")
    assert "<pre><code" in b and "**a** | &lt;b&gt;" in b and "<strong>" not in b


def test_inline():
    b = body("Use `code` and **bold** and [a link](http://x.example/p).\n")
    assert "<code>code</code>" in b and "<strong>bold</strong>" in b
    assert '<a href="http://x.example/p">a link</a>' in b


def test_real_guide():
    page = md.convert((TOOLS.parent / "docs" / "moving-machines.md").read_text())
    assert "<table>" in page and "<pre>" in page
    assert "```" not in page
    outside = re.sub(r"<(pre|code)\b.*?</\1>", "", page, flags=re.S)
    assert "**" not in outside


GUIDE = TOOLS.parent / "docs" / "moving-machines.md"
HEADINGS = [
    "# Move between machines",
    "## When you leave a machine",
    "## When you arrive at a machine",
    "## If something goes wrong",
    "## See the moves",
    "## The first time on a machine",
]


def guide_lines():
    """(line, in_fence) for every line of the guide."""
    res, fenced = [], False
    for ln in GUIDE.read_text().split("\n"):
        if ln.strip().startswith("```"):
            fenced = not fenced
            res.append((ln, True))
        else:
            res.append((ln, fenced))
    return res


def test_style():
    page = md.convert("# T\n")
    assert "@media (prefers-color-scheme: dark)" in page
    assert re.search(r"h2\s*\{[^}]*border-top", page)
    assert re.search(r"pre\s*\{[^}]*white-space:\s*pre-wrap", page)
    assert "max-width: 46rem" in page and "system-ui" in page
    for bad in ("<script", "<link", "@import", "url("):
        assert bad not in page


def test_table_wrapper():
    page = md.convert("| A |\n|---|\n| 1 |\n")
    assert '<div class="table-wrap">\n<table>' in page and "</table>\n</div>" in page
    assert re.search(r"\.table-wrap\s*\{[^}]*overflow-x:\s*auto", page)


def test_nested_list():
    b = body("- a\n  - b\n  - c\n- d\n")
    assert "<li>a\n<ul>\n<li>b</li>" in b and b.count("<ul>") == 2
    b = body("1. one\n   1. sub\n2. two\n")
    assert b.count("<ol") == 2 and re.search(r"<li>one\n<ol>", b)


def test_step_with_code_and_check():
    b = body("1. first\n\n   ```text\n   hello\n   ```\n\n   Check: ok\n2. next\n")
    assert b.count("<ol") == 1 and "start=" not in b
    assert b.index('<pre><code class="language-text">') < b.index("</li>")
    assert "<p>Check: ok</p>" in b


def test_ol_start():
    assert '<ol start="3">' in body("3. x\n4. y\n")


def test_guide_sections():
    heads = [ln for ln, fenced in guide_lines() if not fenced and ln.startswith(("# ", "## "))]
    assert heads == HEADINGS


def test_guide_prompts():
    blocks, cur, fenced = [], [], None
    for ln, _ in guide_lines():
        t = ln.strip()
        if t.startswith("```"):
            if fenced is None:
                fenced, cur = t[3:].strip(), []
            else:
                if fenced == "text":
                    blocks.extend(x.strip() for x in cur)
                fenced = None
        elif fenced is not None:
            cur.append(ln)
    assert "Commit what is done, then run ./sssf-bundle.sh make and tell me what to copy." in blocks
    assert "Run ./sssf-bundle.sh receive and show me what comes in. Do not merge before I say yes." in blocks


def test_guide_style():
    assert "\u2014" not in GUIDE.read_text()
    sections, name = {}, None
    for ln, fenced in guide_lines():
        if not fenced and ln.startswith("## "):
            name = ln[3:]
            sections[name] = []
        elif name:
            sections[name].append((ln, fenced))
    for name, count in (("When you leave a machine", 3), ("When you arrive at a machine", 8)):
        steps, expect = [], 1
        for ln, fenced in sections[name]:
            if fenced:
                steps and steps[-1].append(ln)
                continue
            m = re.match(r"^(\d+)\. ", ln)
            if m:
                assert int(m.group(1)) == expect, (name, ln)
                expect += 1
                steps.append([ln])
            elif ln.strip():
                assert ln.startswith(" "), (name, ln)
                steps[-1].append(ln)
        assert len(steps) == count, name
        for st in steps:
            assert any(x.strip().startswith("Check:") for x in st), (name, st[0])


def test_guide_renders_steps():
    page = md.convert(GUIDE.read_text())
    part = page.split('id="when-you-arrive-at-a-machine"')[1].split("<h2")[0]
    assert "<ol start=" not in part
    assert '<div class="table-wrap">' in page
