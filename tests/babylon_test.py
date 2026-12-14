import logging
import os
from pathlib import Path

from dict_curation import Definition, babylon, csv_importer
from dict_curation.babylon import (
    cleaner,
    definitions_helper,
    exporter,
    header_helper,
    headwords_helper,
    language,
    lipi,
)

test_babylon = os.path.join(os.path.dirname(__file__), "test.babylon")


def test_get_existing_definitions():
  definitions = definitions_helper.get_definitions_map(test_babylon)
  headword = "આપોશાન"
  assert headword in definitions
  logging.info(definitions[headword])


def test_babylon_dump_lang_and_export(tmp_path: Path):
  bab_path = (
      tmp_path / "stardict-sanskrit" / "sa-head" / "en-entries" / "demo" / "demo.babylon"
  )
  headers = {"bookname": "demo"}
  header_helper.set_html_headers(headers)
  defs = [
      Definition(headwords_tuple=("राम", "rAma"), meaning="Rama"),
      Definition(headwords_tuple=("कृष्ण",), meaning="Krishna"),
  ]
  babylon.dump(str(bab_path), defs, headers=headers)

  got_headers = header_helper.get_headers(str(bab_path))
  assert got_headers["bookname"] == "demo"
  assert got_headers["sametypesequence"] == "h"
  assert header_helper.get_non_header_line_1_index(str(bab_path)) == 5

  assert language.get_language_pair_string(str(bab_path)) == "(sa-en)"
  language.set_languages(str(bab_path))
  assert header_helper.get_headers(str(bab_path))["bookname"] == "demo (sa-en)"

  assert headwords_helper.get_headwords(str(bab_path)) == ["rAma", "कृष्ण", "राम"]

  hw_out = tmp_path / "hw.txt"
  exporter.dump_headwords_file(str(bab_path), str(hw_out))
  assert hw_out.read_text(encoding="utf-8").splitlines() == ["rAma", "कृष्ण", "राम"]

  def_out = tmp_path / "defs.txt"
  exporter.dump_definitions_file(str(bab_path), str(def_out))
  assert "Rama" in def_out.read_text(encoding="utf-8")

  babylon.transform(
      str(bab_path),
      lambda headwords, definition: ([hw.upper() if hw == "rAma" else hw for hw in headwords], definition),
  )
  assert "RAMA" in headwords_helper.get_headwords(str(bab_path))


def test_cleaner_lipi_and_csv_importer(tmp_path: Path):
  fixed = cleaner.fix_newlines(["a\n", "line1\n", "line2\n", "\n"])
  assert fixed == ["a\n", "line1<br>line2\n", "\n"]

  hws, defn = lipi.transliterate_headword_with_sanscript(
      ["rāma"], "meaning", source_script="iast", dest_script="devanagari"
  )
  assert hws == ["राम"]
  assert defn == "meaning"

  filtered, _ = lipi.remove_devanagari_headwords(["राम", "rAma"], "meaning")
  assert filtered == ["rAma"]

  lazy, _ = lipi.add_lazy_anusvaara_headwords(["सङ्कल्प"], "meaning", "devanagari")
  assert "संकल्प" in lazy

  csv_path = tmp_path / "sample.csv"
  csv_path.write_text("# comment\nsaMkalpa,\"meaning 1\nline 2\"\n", encoding="utf-8")
  bab_out = tmp_path / "imported" / "out.babylon"
  csv_importer.import_2col_dict(str(csv_path), str(bab_out))
  out_text = bab_out.read_text(encoding="utf-8")
  assert "saMkalpa|संकल्प|सङ्कल्प\nmeaning 1<br>line 2\n" in out_text
