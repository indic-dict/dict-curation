"""Self-contained Devanagari accent, js_include, and Vidyut-Kosha helpers for Vedic svara dict builders.

Replaces legacy imports from ``doc_curation.sanskrit.accent`` after ``doc_curation`` was migrated
to a pure-Rust crate with no Python package.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
from typing import Optional

from indic_transliteration import sanscript
from md_curation.content_processor.details.common import (
    get_js_include_spans as find_js_include_spans,
    parse_details,
)
from md_curation.content_processor.details.common import (
    parse_top_level_details as _md_parse_top_level_details,
)

US_UDATTA = "\u1cd3"  # ᳓
US_SVARITA = "\u1cd9"  # ᳙

_DEVA_CONSONANTS: frozenset[str] = frozenset(
    [chr(c) for c in range(0x0915, 0x093A)] + ["ळ"]
)
_DEVA_IND_VOWELS: frozenset[str] = frozenset("अआइईउऊऋॠऌॡएऐओऔ")
_DEVA_MATRAS: frozenset[str] = frozenset(
    "ािीुूृॄॢॣेैोौ"
)
_DEVA_TAIL_MODS: frozenset[str] = frozenset(
    "ंःँ\u0951\u0952\u1cd3\u1cd9\u1ce1\u1cd8\u1cdf\u0957"
)
_SCAN_ACCENT_CHARS: frozenset[str] = frozenset("\u0951\u0952\u1cd3\u1cd9\u1ce1")
_ALL_ACCENTS_RE = re.compile(r"[\u0951-\u0957\u1cd0-\u1cf4\u1cf7-\u1cff]")
_PARASAVARNA_RE = re.compile(
    r"ङ्(?=[कखगघ])|ञ्(?=[चछजझ])|ण्(?=[टठडढ])|न्(?=[तथदध])|म्(?=[पफबभ])"
)
_VIRAMA_VOWEL_RE = re.compile(r"्([अआइईउऊऋॠऌॡएऐओऔ])")
_VOWEL_TO_MATRA = {
    "अ": "", "आ": "ा", "इ": "ि", "ई": "ी", "उ": "ु", "ऊ": "ू",
    "ऋ": "ृ", "ॠ": "ॄ", "ऌ": "ॢ", "ॡ": "ॣ", "ए": "े", "ऐ": "ै",
    "ओ": "ो", "औ": "ौ",
}

_DUAL_ACCENT_STEMS: tuple[str, ...] = (
    "बृहस्पति", "बृहस्पत", "ब्रह्मणस्पति", "ब्रह्मणस्पत", "वाचस्पति", "वाचस्पत",
    "शचीपति", "शचीपत", "वनस्पति", "वनस्पत", "सदसस्पति", "जगतस्पति", "रायस्पोष",
    "नराशंस", "तनूनपात्", "द्यावा", "मित्रावरुण", "इन्द्रावरुण", "इन्द्राग्नी",
    "इन्द्राविष्णू", "इन्द्राबृहस्पती", "इन्द्रासोमा", "अग्नीषोम", "सोमारुद्र",
    "अहोरात्र", "परिधातवै", "उषासानक्ता", "नक्तोषासा", "नाभानेदिष्ठ",
    "शुनश्शेप", "शुनासीर", "यातवै", "वोढवे", "हन्तवै", "अनुएतवै", "अन्वेतवै",
    "अभिचरितवै", "अग्नाविष्णू", "अग्नीवरुण", "शण्डामर्क", "शुक्रामन्थिन",
    "बम्बाविश्ववयस", "अङ्गापरूंषि", "इध्माबर्हि", "सत्यराजान्",
)

_URL_ATTR_RE = re.compile(r"""\burl\s*=\s*["']([^"']+)["']""")
_FRONTMATTER_RE = re.compile(r"\A(?:\+\+\+.*?\+\+\+|---.*?---)\s*", re.S)
_TAG_STRIP_RE = re.compile(r"</?(?:div|details|summary)[^>]*>")


def _fast_scan_deva_syllables(word: str) -> list[tuple[str, bool]]:
  """Scan Devanagari word into ``[(accent_marks_str, is_jatya_glide), ...]`` per syllable."""
  n = len(word)
  syls: list[tuple[str, bool]] = []
  i = 0
  cons_cluster: list[str] = []
  while i < n:
    ch = word[i]
    if ch in _DEVA_CONSONANTS:
      cons_cluster.append(ch)
      if i + 1 < n and word[i + 1] == "्":
        i += 2
        continue
      is_jatya = len(cons_cluster) >= 2 and cons_cluster[-1] in ("य", "व")
      cons_cluster.clear()
      i += 1
      if i < n and word[i] in _DEVA_MATRAS:
        i += 1
      mks = []
      while i < n and word[i] in _DEVA_TAIL_MODS:
        if word[i] in _SCAN_ACCENT_CHARS:
          mks.append(word[i])
        i += 1
      syls.append(("".join(mks), is_jatya))
    elif ch in _DEVA_IND_VOWELS:
      is_jatya = len(cons_cluster) >= 2 and cons_cluster[-1] in ("य", "व")
      cons_cluster.clear()
      i += 1
      mks = []
      while i < n and word[i] in _DEVA_TAIL_MODS:
        if word[i] in _SCAN_ACCENT_CHARS:
          mks.append(word[i])
        i += 1
      syls.append(("".join(mks), is_jatya))
    else:
      if ch not in ("्", "\u093c", "\u200c", "\u200d"):
        cons_cluster.clear()
      i += 1
  return syls


def _fast_syllable_count(word: str) -> int:
  return len(_fast_scan_deva_syllables(word))


def _fast_apply_us_marks(tok: str, marks: tuple[str, ...] | list[str]) -> str:
  """Attach US marks (``'U'`` -> ᳓, ``'S'`` -> ᳙, ``''`` -> none) to each syllable of ``tok``."""
  n = len(tok)
  spans: list[tuple[int, int]] = []
  i = 0
  while i < n:
    ch = tok[i]
    if ch in _DEVA_IND_VOWELS:
      j = i + 1
      while j < n and tok[j] in _DEVA_TAIL_MODS:
        j += 1
      spans.append((i, j))
      i = j
    elif ch in _DEVA_CONSONANTS:
      if i + 1 < n and tok[i + 1] == "्":
        i += 2
        continue
      j = i + 1
      if j < n and tok[j] in _DEVA_MATRAS:
        j += 1
      while j < n and tok[j] in _DEVA_TAIL_MODS:
        j += 1
      spans.append((i, j))
      i = j
    else:
      i += 1
  if not spans:
    return tok
  out: list[str] = []
  prev_end = 0
  for si, (start, end) in enumerate(spans):
    out.append(tok[prev_end:start])
    seg = tok[start:end].replace(US_UDATTA, "").replace(US_SVARITA, "")
    out.append(seg)
    m = marks[si] if si < len(marks) else ""
    if m == "U":
      out.append(US_UDATTA)
    elif m == "S":
      out.append(US_SVARITA)
    prev_end = end
  out.append(tok[prev_end:])
  return "".join(out)


def _normalize_lookup_key(word_deva: str) -> str:
  w = _ALL_ACCENTS_RE.sub("", word_deva).replace("-", "").replace("ऽ", "").strip()
  w = _VIRAMA_VOWEL_RE.sub(lambda m: _VOWEL_TO_MATRA.get(m.group(1), m.group(1)), w)
  for src, dst in (
      ("ᳵ", "ः"), ("ᳶ", "ः"), ("ᳫँ᳭", "ं"), ("ᳫं᳭", "ं"), ("ᳫँ", "ं"), ("ᳫं", "ं"),
      ("ᳫ", "ं"), ("\ua8f3", "ं"), ("᳭", ""), ("ᳮ", ""), ("᳟", ""),
      ("व्ँ", "ं"), ("य्ँ", "ं"), ("ल्ँ", "ं"), ("ँ", "ं"),
  ):
    if src in w:
      w = w.replace(src, dst)
  w = _PARASAVARNA_RE.sub("ं", w)
  if w.endswith("ं") and len(w) >= 2:
    w = w[:-1] + "म्"
  return w


_NORM_DUAL_STEMS: tuple[str, ...] = tuple(_normalize_lookup_key(s) for s in _DUAL_ACCENT_STEMS)


def _is_dual_accent_word(bare: str) -> bool:
  norm = _normalize_lookup_key(bare)
  if norm == "वाव":
    return True
  return any(st in norm for st in _NORM_DUAL_STEMS)


def _deva_to_slp(s: str) -> str:
  return sanscript.transliterate(s, sanscript.DEVANAGARI, sanscript.SLP1)


def parse_top_level_details(text: str) -> list[tuple[int, int, str, str]]:
  """Return ``[(start, end, title, body), ...]`` for top-level ``<details>`` blocks."""
  res = _md_parse_top_level_details(text, skip_js_includes=False)
  out: list[tuple[int, int, str, str]] = []
  for item in res:
    if isinstance(item, tuple) and len(item) >= 4:
      out.append((item[0], item[1], item[2], item[3]))
    else:
      out.append((item.start, item.end, item.title, item.body_raw))
  return out


def extract_js_include_url(tag: str) -> Optional[str]:
  m = _URL_ATTR_RE.search(tag)
  return m.group(1).strip() if m else None


def _resolve_veda_static_path(url: str, hugo_base_dir: str = "/home/vvasuki/gitland/vishvAsa") -> Optional[Path]:
  u = url.strip().lstrip("/")
  if not u:
    return None
  parts = u.split("/", 1)
  if len(parts) < 2:
    return None
  repo, rel = parts[0], parts[1]
  for sub in ("static", "content"):
    p = Path(hugo_base_dir) / repo / sub / rel
    if p.is_file():
      return p
  return None


def _collect_include_leaf_blocks(
    url: str,
    hugo_base_dir: str = "/home/vvasuki/gitland/vishvAsa",
    depth: int = 0,
) -> list[tuple[str, str, str]]:
  if depth > 2:
    return []
  fp = _resolve_veda_static_path(url, hugo_base_dir)
  if fp is None:
    return []
  try:
    raw = fp.read_text(encoding="utf-8")
  except OSError:
    return []
  body = _FRONTMATTER_RE.sub("", raw)
  inc_spans = find_js_include_spans(body)
  out: list[tuple[str, str, str]] = []
  leafs = parse_details(body, skip_js_includes=True, leaf_only=True) or []
  if leafs:
    for m in leafs:
      title = m.title if hasattr(m, "title") else m[2]
      braw = m.body_raw if hasattr(m, "body_raw") else m[3]
      out.append((title, braw, url))
  elif not inc_spans and "/vishvAsa-prastutiH/" in url:
    clean = _TAG_STRIP_RE.sub("", body).strip()
    if clean:
      out.append(("विश्वास-प्रस्तुतिः", clean, url))
  for a, _ in inc_spans:
    gt = body.find(">", a)
    if gt != -1:
      u = extract_js_include_url(body[a : gt + 1])
      if u:
        out.extend(_collect_include_leaf_blocks(u, hugo_base_dir, depth + 1))
  return out


_KOSHA_CACHE = None


def get_vidyut_kosha():
  """Load and cache local ``vidyut.kosha.Kosha``."""
  global _KOSHA_CACHE
  if _KOSHA_CACHE is not None:
    return _KOSHA_CACHE
  from vidyut.kosha import Kosha

  candidates = [
      os.environ.get("VIDYUT_DATA_DIR"),
      os.path.expanduser("~/gitland/ambuda-org/vidyut-latest/kosha"),
      os.path.expanduser("~/.cache/vidyut/data-0.4.0/kosha"),
      os.path.expanduser("~/.cache/vidyut/kosha"),
      os.path.expanduser("~/gitland/sanskrit-coders/vidyut/vidyut-data/data/kosha"),
      os.path.expanduser("~/gitland/sanskrit/vidyut-data/kosha"),
  ]
  for cand in candidates:
    if not cand:
      continue
    p = Path(cand)
    if p.is_dir() and (p / "padas.fst").is_file():
      _KOSHA_CACHE = Kosha(str(p))
      return _KOSHA_CACHE
    if (p / "kosha" / "padas.fst").is_file():
      _KOSHA_CACHE = Kosha(str(p / "kosha"))
      return _KOSHA_CACHE
  raise FileNotFoundError("Could not locate vidyut kosha directory (padas.fst)")
