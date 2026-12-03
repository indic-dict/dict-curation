"""Build ``av-padasvara`` Babylon lexicon from Śaunaka Atharvaveda padapāṭha."""

from __future__ import annotations

from collections import Counter, defaultdict
import glob
import logging
import os
import regex

from dict_curation import Definition, babylon
from dict_curation.babylon import header_helper
from indic_transliteration.sanscript.schemes.brahmic import accent

from doc_curation.sanskrit.accent.reconciler import find_js_include_spans
from doc_curation.sanskrit.accent.samhita_splitter import parse_top_level_details

from .padasvara_common import build_visvara_headwords

BASE_DIR = "/home/vvasuki/gitland/vishvAsa/vedAH/content/atharva/shaunakam/rUDha-saMhitA/sarva-prastutiH"
STATIC_BASE_DIR = "/home/vvasuki/gitland/vishvAsa/vedAH/static/atharva/shaunakam/rUDha-saMhitA/sarvASh_TIkAH"
VISHVASA_ROOT = "/home/vvasuki/gitland/vishvAsa"
DEFAULT_DEST_DIRS = (
    "/home/vvasuki/gitland/indic-dict/dicts/stardict-sanskrit-kAvya/av-padasvara",
)

_PP_RE = regex.compile(r"<details><summary>पद-?पाठः</summary>\s*(.*?)\s*</details>", regex.S)
_PP_SHAUNAKA_RE = regex.compile(r"<details><summary>पद-?पाठः\s*-\s*शौनकः</summary>\s*(.*?)\s*</details>", regex.S)
_MULA_RE = regex.compile(r"<details><summary>मूलम्[^<]*</summary>\s*(.*?)\s*</details>", regex.S)
_SECTION_HEADING_RE = regex.compile(r"(?m)^##\s+([०-९0-9]+)[^\n]*\n")
_URL_ATTR_RE = regex.compile(r"""url=["']([^"']+)["']""")
_DEVA_TO_ASCII_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _extract_pp_words(body: str) -> list[str]:
  detail = regex.sub(r"[\d\.०-९\u200c,]", "", body)
  return [w.strip() for w in regex.split(r"[।॥\s]+", detail) if w.strip()]


def _resolve_vishvasa_url(url: str, *, vishvasa_root: str = VISHVASA_ROOT) -> str:
  parts = url.lstrip("/").split("/", 1)
  if len(parts) != 2:
    return ""
  return os.path.join(vishvasa_root, parts[0], "static", parts[1])


def _walk_details_blocks(txt: str) -> list[tuple[str, str]]:
  out: list[tuple[str, str]] = []
  for _, _, ttl, inner in parse_top_level_details(txt):
    out.append((ttl.strip(), inner))
    out.extend(_walk_details_blocks(inner))
  return out


def _select_shaunaka_pp_body(sec_text: str, *, vishvasa_root: str = VISHVASA_ROOT) -> str:
  """Extract Śaunaka padapāṭha body from one ``sarva-prastutiH`` mantra section."""
  parts: list[str] = []
  cur = 0
  for a, b in find_js_include_spans(sec_text):
    parts.append(sec_text[cur:a])
    chunk = sec_text[a:b]
    m_url = _URL_ATTR_RE.search(chunk)
    resolved = False
    if m_url:
      url = m_url.group(1)
      if "/vishvAsa-prastutiH/" not in url:
        fp = _resolve_vishvasa_url(url, vishvasa_root=vishvasa_root)
        if fp and os.path.isfile(fp):
          with open(fp, encoding="utf-8") as f:
            parts.append(f.read())
          resolved = True
    if not resolved:
      parts.append(chunk)
    cur = b
  parts.append(sec_text[cur:])
  blocks = _walk_details_blocks("\n".join(parts))

  for h, body in blocks:
    if h in ("पदपाठः - शौनकः", "पद-पाठः - शौनकः"):
      return body
  for h, body in blocks:
    if h in ("पदपाठः", "पद-पाठः"):
      return body
  return ""


def get_file_dict(file_path: str) -> tuple[list[str], str]:
  with open(file_path, encoding="utf-8") as f:
    content = f.read()
  m = _PP_SHAUNAKA_RE.search(content) or _PP_RE.search(content)
  if not m:
    return [], ""
  words = _extract_pp_words(m.group(1))

  mula_path = file_path.replace("sarvASh_TIkAH", "mUlam")
  muula = ""
  if os.path.isfile(mula_path):
    with open(mula_path, encoding="utf-8") as mf:
      m_content = mf.read()
    mm = _MULA_RE.search(m_content)
    if mm:
      muula = regex.sub(r"\s+", " ", mm.group(1)).strip()
  return words, muula


def get_dict(
    dir_path: str = BASE_DIR,
    *,
    vishvasa_root: str = VISHVASA_ROOT,
) -> tuple[Counter, dict[str, list[str]]]:
  counts: Counter = Counter()
  dict_out: dict[str, list[str]] = defaultdict(list)

  # Content-tree mode (`sarva-prastutiH/<kanda>/<sukta>_*.md`): resolves both AV-native and RV-merged mantras.
  sukta_files = sorted(glob.glob(os.path.join(dir_path, "[0-9][0-9]", "[0-9][0-9][0-9]*.md")))
  if sukta_files:
    for fp in sukta_files:
      kanda = os.path.basename(os.path.dirname(fp))
      sukta = os.path.splitext(os.path.basename(fp))[0].split("_")[0]
      with open(fp, encoding="utf-8") as f:
        text = f.read()
      matches = list(_SECTION_HEADING_RE.finditer(text))
      for idx, hm in enumerate(matches):
        mnum = int(hm.group(1).translate(_DEVA_TO_ASCII_DIGITS))
        sec_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        sec_text = text[hm.end():sec_end]
        pp_body = _select_shaunaka_pp_body(sec_text, vishvasa_root=vishvasa_root)
        if not pp_body:
          continue
        words_sasvara = _extract_pp_words(pp_body)
        if not words_sasvara:
          continue
        locus_id = f"/{kanda}/{sukta}/{mnum:02d}"
        seen_in_file: set[str] = set()
        for word in words_sasvara:
          counts[word] += 1
          if word in seen_in_file:
            continue
          seen_in_file.add(word)
          dict_out[word].append(locus_id)
    return counts, dict_out

  # Legacy static per-mantra mode (`static/.../sarvASh_TIkAH/<kanda>/<sukta>/<mantra>_*.md`).
  md_files = sorted(glob.glob(os.path.join(dir_path, "**", "[0-9][0-9]*.md"), recursive=True))
  for file_path in md_files:
    words_sasvara, _ = get_file_dict(file_path=file_path)
    if not words_sasvara:
      continue
    locus_id = file_path.replace(dir_path, "").replace(".md", "")
    locus_id = regex.sub(r"_.+?(?=/|$)", "", locus_id)
    seen_in_file: set[str] = set()
    for word in words_sasvara:
      counts[word] += 1
      if word in seen_in_file:
        continue
      seen_in_file.add(word)
      dict_out[word].append(locus_id)
  return counts, dict_out


def dump_babylon(dest_dir: str, counts: Counter | None = None, sasvara_word_dict: dict[str, list[str]] | None = None) -> None:
  if counts is None or sasvara_word_dict is None:
    counts, sasvara_word_dict = get_dict(dir_path=BASE_DIR)
  visvara_to_sasvara: dict[str, list[str]] = defaultdict(list)
  for word in sasvara_word_dict:
    visvara_word = regex.sub(fr"{accent.ACCENTS_PATTERN}|ऽ", "", word).strip()
    if visvara_word:
      visvara_to_sasvara[visvara_word].append(word)

  definitions: list[Definition] = []
  for visvara_word in sorted(visvara_to_sasvara.keys()):
    variants = sorted(visvara_to_sasvara[visvara_word], key=lambda w: (-counts[w], w))
    headwords = build_visvara_headwords(visvara_word, include_optitrans=False)
    for sasvara_word in variants:
      citations = "<br>".join(sasvara_word_dict[sasvara_word])
      meaning = f"{sasvara_word} ({counts[sasvara_word]})<br><br>{citations}"
      definitions.append(Definition(headwords_tuple=headwords, meaning=meaning))

  logging.info("Got %d AV definitions.", len(definitions))
  dict_name = os.path.basename(os.path.normpath(dest_dir))
  file_path = os.path.join(dest_dir, f"{dict_name}.babylon")
  headers = {
      "bookname": f"{dict_name} (sa-sa)",
      "sametypesequence": "h",
      "stripmethod": "keep",
  }
  babylon.dump(dest_path=file_path, definitions=definitions, headers=headers)


def dump_all(dest_dirs: tuple[str, ...] = DEFAULT_DEST_DIRS, *, include_meanings: bool = True) -> None:
  import logging

  from .padasvara_common import (
      build_compound_extra_headwords,
      convert_counts_and_loci_to_us,
      dump_padasvara_babylon,
  )
  from .taittiriya import _join_compound_sandhi
  from . import vedic_meanings

  raw_counts, raw_loci = get_dict(dir_path=BASE_DIR)
  counts, loci, fallback_count = convert_counts_and_loci_to_us(raw_counts, raw_loci, already_us=False)
  extra_headwords = build_compound_extra_headwords(counts.keys(), _join_compound_sandhi)
  meanings = (
      vedic_meanings.build_meaning_lookup_map(
          "av", counts, already_us=True, source_dir=BASE_DIR, use_cache=True
      )
      if include_meanings
      else None
  )
  logging.info(
      "Converted AV padasvara to US notation (%d unique padas, %d fallbacks, %d extra headwords, %d meanings)",
      len(counts),
      fallback_count,
      len(extra_headwords),
      len(meanings or {}),
  )
  readme_text = (
      "## av-padasvara\n"
      "- Atharvaveda Śaunakīya padapāṭha (US accent notation).\n"
      "- Built by `dict_curation_projects.conversion.babylon.dict_specific.veda.atharva`.\n"
  )
  from .padasvara_common import collect_corpus_svara_derivations

  derivations = collect_corpus_svara_derivations("av")
  for dest_dir in dest_dirs:
    if os.path.isdir(os.path.dirname(dest_dir)):
      dump_padasvara_babylon(
          counts,
          loci,
          dest_dir=dest_dir,
          write_final=False,
          citation_sep=", ",
          extra_headwords=extra_headwords,
          meanings=meanings,
          derivations=derivations,
      )
      readme_path = os.path.join(dest_dir, "README.md")
      if not os.path.exists(readme_path):
        with open(readme_path, "w", encoding="utf-8") as f:
          f.write(readme_text)


if __name__ == "__main__":
  dump_all()
