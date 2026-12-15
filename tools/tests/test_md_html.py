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
