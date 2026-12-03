"""Unit tests for dict_curation_projects.dump.cstt_bharatavani."""

from __future__ import annotations

from dict_curation_projects.dump.cstt_bharatavani import (
    GlossaryEntry,
    build_babylon_entries,
    parse_page_entries,
    parse_ttext_value,
)


def test_parse_ttext_value_skips_header_and_parses_multiline():
  assert parse_ttext_value("<p align='left'><b>English</b></p><p align='left'>Hindi</p>") is None
  parsed = parse_ttext_value(
      "<p align='left'><b>Abscissa</b></p>"
      "<p align='left'>भुज\n\n</p>"
      "<p align='left'>1. क्रमित युग्म का पहला अवयव</p>"
  )
  assert parsed == ("Abscissa", ("भुज", "1. क्रमित युग्म का पहला अवयव"))


def test_parse_page_entries_extracts_total_pages_and_entries():
  html = """
  <html><body>
    <a href="?pageno=871&amp;letter=1&amp;did=104&amp;language=English">&gt;&gt; Last &gt;&gt;</a>
    <input name="ttext1" type="hidden" value="<p><b>English</b></p><p>Hindi</p>"/>
    <input name="ttext2" type="hidden" value="<p><b>Array</b></p><p>सरणी</p>"/>
  </body></html>
  """
  total_pages, entries = parse_page_entries(
      html, did=104, glossary_name="Computer Science Glossary (English-Hindi)"
  )
  assert total_pages == 871
  assert len(entries) == 1
  assert entries[0].headword == "Array"
  assert entries[0].definition_lines == ("सरणी",)


def test_build_babylon_entries_merges_and_escapes_angle_brackets():
  entries = [
      GlossaryEntry(104, "Computer Science Glossary (English-Hindi)", "Variance", ("प्रसरण",)),
      GlossaryEntry(
          341,
          "Paribhasha Kosh (English-Hindi)",
          "variance",
          ("प्रसरण", "यदि x < ∞ हो।"),
      ),
  ]
  pairs = build_babylon_entries(entries)
  assert len(pairs) == 1
  heads, defn = pairs[0]
  assert heads == "Variance|variance"
  assert "&lt;" in defn
  assert "यदि x &lt; ∞ हो।" in defn
  assert "[Computer Science Glossary] प्रसरण" in defn
  assert "[Paribhasha Kosh] प्रसरण<BR>यदि x &lt; ∞ हो।" in defn
