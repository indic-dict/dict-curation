"""Shared Babylon dictionary writer and US accent normalizers for Vedic padasvara lexicons."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import re
import struct
from typing import Callable, Iterable, Sequence
import zlib

from dict_curation import Definition, babylon
from doc_curation.sanskrit.accent import shatapatha_solver as ss
from indic_transliteration import sanscript
from indic_transliteration.sanscript.schemes.brahmic import accent
import regex

US_UDATTA = "\u1cd3"  # ᳓
US_SVARITA = "\u1cd9"  # ᳙
_CL_SVARITA = "\u0951"  # ॑
_CL_ANUDATTA = "\u0952"  # ॒
ALL_ACCENTS_RE = regex.compile(r"[\u0951\u0952\u1cd0-\u1cff]")

ENCLITIC_PARTICLES: frozenset[str] = frozenset({
    "च", "वा", "इव", "मे", "नः", "वः", "स्म", "घ", "ह", "सीम्", "ईम्", "अह", "त्व", "स्व",
})

DEVATA_DVANDVA_PREFIXES: tuple[str, ...] = (
    "इन्द्रावरुण", "इंद्रावरुण", "इन्द्राविष्णु", "इन्द्रवायु", "इन्द्राग्नी", "इंद्राग्नी",
    "इन्द्रासोम", "इन्द्राबृहस्पती", "इन्द्रापूषन्", "इन्द्रापूष", "इन्द्रापूषा", "इन्द्रापर्जन्य",
    "मित्रावरुण", "मित्रवरुण", "द्यावापृथिवी", "द्यावाक्षामा", "द्यावाभूमी", "दिवःपृथि", "दिवापृथि",
    "उषसानक्ता", "उषासानक्ता", "सोमारुद्र", "सोमापूष", "अग्नीषोम", "अग्नीवरुण",
    "सूर्याचन्द्रमस", "वातापर्य्य", "शण्डामर्क", "शुक्रामन्थिन",
    "होतापोतार", "मातापितर", "मातरापितर", "अर्णाचित्ररथ", "पर्जन्यवात", "नक्तोषासा",
)


@dataclass(frozen=True)
class NormalizedPada:
  """One normalized US-accented padapāṭha word."""

  us_form: str
  hyph_bare: str
  clean_bare: str
  marks: tuple[str, ...]
  is_unaccented: bool


def _is_devanagari(s: str) -> bool:
  return any("\u0900" <= c <= "\u097f" for c in s)


def strip_all_accents(s: str) -> str:
  return ALL_ACCENTS_RE.sub("", s)


def apply_us_marks_to_hyph(hyph_bare: str, flat_marks: Sequence[str]) -> str:
  """Render flat syllable US marks back onto a hyphenated Devanagari word cleanly."""
  if not flat_marks or all(m == "" for m in flat_marks):
    return hyph_bare
  parts = hyph_bare.split("-")
  rendered: list[str] = []
  idx = 0
  for p in parts:
    if not p:
      continue
    k = ss._fast_syllable_count(p)
    sub_marks = flat_marks[idx:idx + k]
    idx += k
    rendered.append(ss._fast_apply_us_marks(p, sub_marks))
  return "-".join(rendered)


_ITI_MATRA_TO_VOWEL: dict[str, str] = {
    "ा": "आ", "ि": "इ", "ी": "ई", "ु": "उ", "ू": "ऊ",
    "ृ": "ऋ", "ॄ": "ॠ", "े": "ए", "ै": "ऐ", "ो": "ओ", "ौ": "औ",
}
_ITI_INIT_VOWELS = ("अ", "आ", "इ", "ई", "उ", "ऊ", "ऋ", "ॠ", "ए", "ऐ", "ओ", "औ")


def _restore_iti_merged_vowel(conn: str, right: str, acc: str) -> str:
  """Restore initial vowel merged into ``इत्य``/``इती``/``इत्यु`` without vowel+mātrā glitches."""
  right_bare = strip_all_accents(right)
  if conn == "इत्य" and right_bare.startswith(("आ", "ा")):
    return ("आ" + acc + right[1:]) if right.startswith("ा") else right
  if conn in ("इत्य", "इती", "इत्यु") and not right_bare.startswith(_ITI_INIT_VOWELS):
    if right_bare and right_bare[0] in _ITI_MATRA_TO_VOWEL:
      v = ("आ" if conn == "इत्य" else "इ") if right_bare[0] == "ा" else _ITI_MATRA_TO_VOWEL[right_bare[0]]
      return v + acc + right[1:]
    init_v = {"इति": "", "इत्य": "अ", "इती": "इ", "इत्यु": "उ"}[conn]
    return init_v + acc + right
  return right


def _strip_leftover_iti_gloss(raw: str) -> str:
  """Strip unremoved ``XइतिY`` / ``Xऽइति`` padapāṭha glosses while preserving real ``इति`` compounds."""
  s = raw.strip()
  bare = strip_all_accents(s)

  if re.search(r"ऽ(?:इति|इत्य|इती)$", bare):
    left_part = regex.split(r"ऽइत[\u093f\u0940\u092f\u0951\u0952\u1cd0-\u1cff]*$", s)[0]
    if _is_devanagari(left_part):
      return left_part.rstrip("ऽ-")

  # "X इ॒वेत्य॒क्षीऽइ॑व" / "X इ॒वेति दम्पतीऽइव" / "उ॒प॒धी इ॒वेत्यु॑प॒धीऽइ॑व"
  m_iva = regex.search(
      r"\s+इ[\u0951\u0952\u1cd0-\u1cff]*वे[\u0951\u0952\u1cd0-\u1cff]*(ति|त्यु|त्य)([\u0951\u0952\u1cd0-\u1cff]*)(.+)$",
      s,
  )
  if m_iva and "ऽ" in m_iva.group(3):
    conn_iva = {"ति": "इति", "त्य": "इत्य", "त्यु": "इत्यु"}[m_iva.group(1)]
    return _restore_iti_merged_vowel(conn_iva, m_iva.group(3).strip(), m_iva.group(2))

  # "X इत्य॑द्रिऽसानो" / "Xइती॑न्द्रा॒ग्नी" / "अक॒रित्यकः॑" / "प्रणी॒तीति॒ प्र-नी॒ती॒"
  conn_re = regex.compile(
      r"(?:(इति|इत्यु|इत्य|इती)|([\u093f\u0940])([\u0951\u0952\u1cd0-\u1cff]*)(ति|त्यु|त्य|ती))([\u0902\u0901\u0903\u0951\u0952\u1cd0-\u1cff]*)"
  )
  for m in conn_re.finditer(s):
    left = s[:m.start()]
    right = s[m.end():].strip()
    if not left.strip() or not right:
      continue
    if left.rstrip(" \t\r\n").endswith(("ऽ", "-")):
      continue
    is_explicit_iti = bool(m.group(1))
    if not is_explicit_iti and strip_all_accents(right).startswith(("ऽ", "-", "ःऽ")):
      continue
    if is_explicit_iti:
      conn = m.group(1)
    else:
      left = left + ("\u094d" if m.group(2) in ("\u093f", "\u0940") else "")
      conn = {"ति": "इति", "त्य": "इत्य", "ती": "इती", "त्यु": "इत्यु"}[m.group(4)]
    conn_acc = m.group(5)
    left_bare = strip_all_accents(left.replace(" ", ""))
    if "ऽ" in left_bare:
      continue
    cand = _restore_iti_merged_vowel(conn, right, conn_acc)

    cand = regex.sub(r"^[ंँःऽ\u094d]+", "", cand.strip())
    if not cand:
      continue
    cand_bare = (
        strip_all_accents(cand.replace("ऽ", "").replace("-", ""))
        .replace("\u094d", "")
        .replace("ण", "न")
        .replace("ष", "स")
    )
    lclean = left_bare.replace("ऽ", "").replace("-", "").replace("\u094d", "").replace("ण", "न").replace("ष", "स")
    if not lclean or not cand_bare:
      continue
    has_prefix_match = (
        (len(lclean) >= 2 and len(cand_bare) >= 2 and (lclean[:2] == cand_bare[:2] or lclean.endswith(cand_bare[-2:])))
        or (len(lclean) >= 4 and len(cand_bare) >= 2 and cand_bare[:2] in lclean and lclean[0] == cand_bare[0])
    )
    if (" " in left and lclean[0] == cand_bare[0]) or has_prefix_match:
      return cand

  if bare == "अन्विति":
    return re.sub(r"न्विति.*$", "नु", s)

  return s


def _normalize_clean_token_chars(raw: str) -> str:
  """Normalize glyphs, pluta numerals, and Vedic accent marks before parsing syllables."""
  s = raw.strip()
  s = s.replace("\u200d", "").replace("\u200c", "")
  s = s.replace("᳡", _CL_SVARITA)
  s = s.replace("\u1cd6", _CL_SVARITA)  # Mādhyandina aggr. svarita
  s = s.replace("ᳫँ", "ँ").replace("ᳫं", "ं")
  s = re.sub(r"\([०-९0-9]+\)", "", s)
  s = re.sub(r"[१२३123\[\]:]", "", s)
  s = s.replace("।", "").replace("॥", "").strip()
  s = s.replace("ऽ", "-")
  s = re.sub(r"-{2,}", "-", s).strip("-")
  return s


def is_dual_accent_candidate(hyph_bare: str, clean_bare: str, marks: Sequence[str]) -> bool:
  """Check if multiple U/S accents are valid dual-accent Vedic compounds or ``-तवै`` infinitives."""
  if sum(1 for m in marks if m) != 2:
    return False
  norm_clean = clean_bare.replace("ँ", "ं")
  if ss._is_dual_accent_word(ss._normalize_lookup_key(norm_clean)):
    return True
  for pref in DEVATA_DVANDVA_PREFIXES:
    if norm_clean.startswith(pref):
      return True
  if norm_clean.endswith(("तवै", "तवा")) and marks[0] and marks[-1]:
    return True
  if "-" in hyph_bare:
    parts = [p for p in hyph_bare.split("-") if p]
    if len(parts) >= 2:
      n_pre = ss._fast_syllable_count(parts[0])
      idx_list = [i for i, m in enumerate(marks) if m]
      if len(idx_list) == 2 and idx_list[0] < n_pre <= idx_list[1]:
        return True
  return False


def _classical_syls_to_marks(
    syls: list[tuple[str, bool]],
    hyph_bare: str,
    clean_bare: str,
) -> tuple[tuple[str, ...] | None, bool]:
  """Convert scanned classical syllables to US marks ``('U'|'S'|'', ...)`` + ``is_unaccented`` flag."""
  n_syl = len(syls)
  if n_syl == 0:
    return None, False

  raw_marks: list[str] = []
  for mks, _ in syls:
    has_l = _CL_ANUDATTA in mks
    has_s = _CL_SVARITA in mks
    raw_marks.append("LS" if (has_l and has_s) else ("L" if has_l else ("S" if has_s else "")))

  if all(m == "" for m in raw_marks):
    if n_syl == 1:
      if clean_bare in ENCLITIC_PARTICLES:
        return ("",), False
      return ("U",), False
    return tuple("" for _ in range(n_syl)), True

  if all(m == "L" for m in raw_marks):
    return tuple("" for _ in range(n_syl)), False

  if n_syl == 1:
    m0 = raw_marks[0]
    if m0 in ("S", "LS"):
      return (("S",) if syls[0][1] else ("U",)), False
    return ("U",), False

  def _decode_standard(rms: list[str]) -> list[str] | None:
    us: list[str] = []
    in_pracaya = False
    for idx, mk in enumerate(rms):
      if mk == "L":
        us.append("")
        in_pracaya = False
      elif mk in ("S", "LS"):
        if idx > 0 and us[idx - 1] == "U":
          us.append("")
        elif syls[idx][1]:
          us.append("S")
        else:
          return None
        in_pracaya = True
      else:
        us.append("" if in_pracaya else "U")
    return us

  std = _decode_standard(raw_marks)
  if std is not None:
    n_acc = sum(1 for m in std if m)
    if n_acc == 1:
      return tuple(std), False
    if n_acc == 2:
      # Guard against Mādhyandina-style missing leading `॒` before `L` on non-dual compounds
      # (`सुऽप्र॒जाः`, `पुष्टि॒ऽवर्ध॑नः`, `वसुऽधे॑यस्य`): when `raw_marks[0] == ""` and no `S`/`LS`
      # precedes the first `L`, only canonical dual-accent compounds / `-तवै` infinitives keep 2 accents;
      # all other compounds fall through to Pattern 1 to repair the missing leading `॒`.
      has_unmarked_before_first_l = (
          raw_marks[0] == ""
          and "L" in raw_marks
          and not any(m in ("S", "LS") for m in raw_marks[:raw_marks.index("L")])
      )
      norm_c = clean_bare.replace("ँ", "ं")
      is_known_dual = (
          ss._is_dual_accent_word(ss._normalize_lookup_key(norm_c))
          or any(norm_c.startswith(p) for p in DEVATA_DVANDVA_PREFIXES)
          or (norm_c.endswith(("तवै", "तवा")) and bool(std[0]) and bool(std[-1]))
      )
      if is_known_dual or (
          not has_unmarked_before_first_l and is_dual_accent_candidate(hyph_bare, clean_bare, std)
      ):
        return tuple(std), False

  # Pattern 1: Leading unmarked syllable(s) missing ॒ before L (अच॒क्रे, अनू॒ची, एत॒वै, सु॒ऽउक्तस्य॑)
  if "" in raw_marks and raw_marks[0] == "" and "L" in raw_marks:
    if clean_bare.endswith(("तवै", "तवा")) and raw_marks[-1] == "":
      return tuple(["U"] + ["" for _ in range(n_syl - 2)] + ["U"]), False
    first_l = raw_marks.index("L")
    if first_l >= 1 and all(m == "" for m in raw_marks[:first_l]):
      repaired = ["L"] * first_l + raw_marks[first_l:]
      std2 = _decode_standard(repaired)
      if std2 is not None and sum(1 for m in std2 if m) == 1:
        return tuple(std2), False
      last_l = max(i for i, m in enumerate(repaired) if m == "L")
      if "S" not in repaired[last_l + 1:] and last_l + 1 < n_syl and all(m == "" for m in repaired[last_l + 1:]):
        out = [""] * n_syl
        out[last_l + 1] = "U"
        return tuple(out), False

  # Pattern 2: Initial non-jātya ॑ (AV Book 20 & MS iti-residual 'इत्य॑...')
  if raw_marks[0] in ("S", "LS") and not syls[0][1]:
    rest = raw_marks[1:]
    has_later_s = any(m in ("S", "LS") for m in rest)
    last_l_rest = max((i for i, m in enumerate(rest) if m == "L"), default=-1)
    has_l_then_final_u = (last_l_rest >= 0 and last_l_rest == len(rest) - 2 and rest[-1] == "")
    if has_later_s or has_l_then_final_u:
      repaired = ["L" if "L" in rest else ""] + rest
      if "L" in rest:
        first_l = rest.index("L") + 1
        repaired[:first_l] = ["L"] * first_l
      std2 = _decode_standard(repaired)
      if std2 is not None and sum(1 for m in std2 if m) == 1:
        return tuple(std2), False
      if "L" in repaired and "S" not in repaired:
        last_l = max(i for i, m in enumerate(repaired) if m == "L")
        if last_l + 1 < n_syl:
          out = [""] * n_syl
          out[last_l + 1] = "U"
          return tuple(out), False
    else:
      return tuple(["U"] + [""] * (n_syl - 1)), False

  # Pattern 3: L+ run followed by unmarked syllables (अ॒स्माकम्, उ॒क्थेभिः)
  if raw_marks[0] == "L" and "S" not in raw_marks:
    last_l = max(i for i, m in enumerate(raw_marks) if m == "L")
    if last_l + 1 < n_syl and all(m == "" for m in raw_marks[last_l + 1:]):
      out = [""] * n_syl
      out[last_l + 1] = "U"
      return tuple(out), False

  # Pattern 3b: Single L immediately followed by non-jātya S (अ॒मृ॑ताः, आ॒ऽवृ॑तः, वा॒जि॑ना, सु॒ऽउक्तस्य॑)
  s_only_idx = [i for i, m in enumerate(raw_marks) if m == "S"]
  if len(s_only_idx) == 1 and "LS" not in raw_marks and "L" in raw_marks:
    si = s_only_idx[0]
    last_l = max(i for i, m in enumerate(raw_marks) if m == "L")
    if last_l == si - 1 and all(m in ("", "L") for m in raw_marks[:last_l]) and all(m == "" for m in raw_marks[si + 1:]):
      out = [""] * n_syl
      out[si] = "S" if syls[si][1] else "U"
      return tuple(out), False
    if last_l < si - 1 and all(m in ("", "L") for m in raw_marks[:si]) and all(m == "" for m in raw_marks[si + 1:]):
      out = [""] * n_syl
      if syls[si][1]:
        out[si] = "S"
      else:
        out[si - 1] = "U"
      return tuple(out), False

  # Pattern 3c: Single non-jātya S at >= 1 with NO L anywhere (ग्नाःपत्नी॑भिः, सूरिऽभ्यः॑, अयज्योः॑, अतिक्राम॑न्ति)
  if len(s_only_idx) == 1 and "L" not in raw_marks and "LS" not in raw_marks:
    si = s_only_idx[0]
    if si >= 1:
      out = [""] * n_syl
      if syls[si][1]:
        out[si] = "S"
      else:
        out[si - 1] = "U"
      return tuple(out), False

  # Pattern 4: Multiple S (dual-accent compounds / devatā-dvandva / stray final S)
  if sum(1 for m in raw_marks if m in ("S", "LS")) >= 2:
    s_indices = [i for i, m in enumerate(raw_marks) if m in ("S", "LS")]
    if len(s_indices) == 2 and "-" in hyph_bare:
      p0_cnt = ss._fast_syllable_count(hyph_bare.split("-")[0])
      if s_indices[0] < p0_cnt <= s_indices[1]:
        u0 = 0 if (s_indices[0] == 0 and not syls[0][1]) else max(0, s_indices[0] - 1)
        u1 = max(p0_cnt, s_indices[1] - 1) if not syls[s_indices[1]][1] else s_indices[1]
        out = [""] * n_syl
        out[u0] = "U"
        out[u1] = "S" if (syls[s_indices[1]][1] and u1 == s_indices[1]) else "U"
        return tuple(out), False
    if len(s_indices) == 2:
      norm_c = clean_bare.replace("ँ", "ं")
      if any(norm_c.startswith(p) for p in DEVATA_DVANDVA_PREFIXES) or ss._is_dual_accent_word(ss._normalize_lookup_key(norm_c)):
        out = [""] * n_syl
        for si in s_indices:
          if si == 0 or syls[si][1]:
            out[si] = "S" if syls[si][1] else "U"
          else:
            out[si - 1] = "U"
        return tuple(out), False
    if raw_marks[-1] in ("S", "LS") and not syls[-1][1]:
      trimmed = raw_marks[:-1] + [""]
      std3 = _decode_standard(trimmed)
      if std3 is not None and sum(1 for m in std3 if m) == 1:
        return tuple(std3), False

  # Pattern 5: LS on final syllable after L+ run (ज॒ना॒सः॒॑)
  if raw_marks[-1] in ("S", "LS") and not syls[-1][1] and raw_marks.count("S") + raw_marks.count("LS") == 1:
    if all(m == "L" for m in raw_marks[:-1]):
      return tuple("" for _ in range(n_syl)), True
    idx_u = n_syl - 2 if (n_syl >= 2 and raw_marks[-2] == "") else n_syl - 1
    out = [""] * n_syl
    out[idx_u] = "U"
    return tuple(out), False

  return None, False


def normalize_raw_form_to_us(raw_form: str, *, already_us: bool = False) -> NormalizedPada | None:
  """Normalize one raw Babylon padapāṭha form (TS US or RV/AV/MS classical/mixed) to US marks."""
  if not raw_form or not _is_devanagari(raw_form):
    return None
  s = _strip_leftover_iti_gloss(raw_form)
  s = _normalize_clean_token_chars(s)
  if not s or not _is_devanagari(s):
    return None

  has_us = US_UDATTA in s or US_SVARITA in s
  has_cl = _CL_SVARITA in s or _CL_ANUDATTA in s

  hyph_bare = strip_all_accents(s)
  parts = [p for p in hyph_bare.split("-") if p]
  if not parts:
    return None
  hyph_bare = "-".join(parts)
  clean_bare = "".join(parts)

  clean_with_marks = s.replace("-", "")
  if has_us:
    clean_us_only = regex.sub(r"[\u0951\u0952]", "", clean_with_marks)
    syls = ss._fast_scan_deva_syllables(clean_us_only)
    if not syls:
      return None
    marks = tuple(
        "S" if US_SVARITA in mks else ("U" if US_UDATTA in mks else "")
        for mks, _ in syls
    )
    us_form = apply_us_marks_to_hyph(hyph_bare, marks)
    is_unacc = all(m == "" for m in marks)
    return NormalizedPada(us_form=us_form, hyph_bare=hyph_bare, clean_bare=clean_bare, marks=marks, is_unaccented=is_unacc)

  if already_us and not has_cl:
    n_syl = ss._fast_syllable_count(clean_bare)
    if n_syl == 0:
      return None
    marks = tuple("" for _ in range(n_syl))
    is_unacc = n_syl > 1 or clean_bare not in ENCLITIC_PARTICLES
    return NormalizedPada(us_form=hyph_bare, hyph_bare=hyph_bare, clean_bare=clean_bare, marks=marks, is_unaccented=is_unacc)

  syls = ss._fast_scan_deva_syllables(clean_with_marks)
  marks_opt, is_unacc = _classical_syls_to_marks(syls, hyph_bare, clean_bare)
  if marks_opt is None:
    return None
  us_form = apply_us_marks_to_hyph(hyph_bare, marks_opt)
  return NormalizedPada(
      us_form=us_form,
      hyph_bare=hyph_bare,
      clean_bare=clean_bare,
      marks=marks_opt,
      is_unaccented=is_unacc,
  )


def build_compound_extra_headwords(
    forms: Iterable[str],
    join_sandhi: Callable[[str], str],
) -> dict[str, set[str]]:
  """Build sandhi-joined compound headword aliases keyed by hyphenless bare form."""
  extras: dict[str, set[str]] = defaultdict(set)
  for form in forms:
    if "-" not in form:
      continue
    hyph_bare = strip_all_accents(form).strip("-")
    if "-" not in hyph_bare:
      continue
    no_hyph = hyph_bare.replace("-", "")
    joined = join_sandhi(hyph_bare)
    if joined and joined != no_hyph:
      extras[no_hyph].add(joined)
  return extras


def convert_counts_and_loci_to_us(
    raw_counts: dict[str, int],
    raw_loci: dict[str, Sequence[str]],
    *,
    already_us: bool = False,
) -> tuple[Counter[str], dict[str, list[str]], int]:
  """Convert a ``counts`` + ``loci`` dictionary of padapāṭha forms to clean US notation.

  Unrecoverable corrupt classical markings fall back to unaccented clean Devanagari so zero
  classical accent marks remain anywhere in the output.
  """
  us_counts: Counter[str] = Counter()
  us_loci: dict[str, dict[str, None]] = defaultdict(dict)
  fallback_count = 0

  for raw_form, cnt in raw_counts.items():
    npada = normalize_raw_form_to_us(raw_form, already_us=already_us)
    if npada is not None:
      us_form = npada.us_form
    else:
      fallback = _normalize_clean_token_chars(strip_all_accents(_strip_leftover_iti_gloss(raw_form)))
      if not fallback or not _is_devanagari(fallback):
        continue
      us_form = fallback
      fallback_count += 1
    us_counts[us_form] += cnt
    for loc in raw_loci.get(raw_form, ()):
      if loc:
        us_loci[us_form].setdefault(loc, None)

  loci_out = {w: list(loc_map.keys()) for w, loc_map in us_loci.items()}
  return us_counts, loci_out, fallback_count

_SYLLABLE_RE = regex.compile(
    r"[\u0905-\u0914\u0960\u0961][\u0901-\u0903]?"
    r"|(?:[\u0915-\u0939\u0958-\u095f\u0979-\u097f]\u094d)*"
    r"[\u0915-\u0939\u0958-\u095f\u0979-\u097f]"
    r"(?:[\u093e-\u094c\u0962\u0963])?"
    r"(?:[\u0901-\u0903]|(?:[\u0915-\u0939]\u094d)+)?"
)


def us_to_dependent_pada(us_word: str) -> str:
  """Convert a single US-accented Devanagari pada (with optional ``ऽ``) to dependent (``॒``/``॑``) notation."""
  if "\u1cd3" not in us_word and "\u1cd9" not in us_word:
    # Sarvānudātta pada: mark every syllable's vowel nucleus / visarga with anudātta ॒
    def _mark_syl(m: regex.Match) -> str:
      s = m.group(0)
      # Place ॒ right before trailing halant cluster / anusvāra / visarga? In Śākala/TS:
      # after vowel matra (before anusvāra/candrabindu/final consonant cluster), or after ः if final visarga?
      # Wait: in Śākala/TS padapāṭha: अ॒भ॒वः॒ (after ः), ध॒त्त॒म् (before म्), श्र॒य॒न्ता॒म् (before म्), इ॒न्दो॒.
      hm = regex.search(r"(?:[\u0915-\u0939]\u094d)+$", s)
      if hm:
        return s[:hm.start()] + "॒" + s[hm.start():]
      return s + "॒"

    parts = us_word.split("ऽ")
    return "ऽ".join(_SYLLABLE_RE.sub(_mark_syl, p) for p in parts)

  dep = accent.add_dependent_accents(us_word)
  dep = dep.replace("\u1cd3", "").replace("\u1cdc", "॑").replace("\u1cd9", "॑")
  return dep


def build_visvara_headwords(visvara_word: str, *, include_optitrans: bool = False) -> tuple[str, ...]:
  """Build deduplicated Devanagari (and optionally OPTITRANS) lookup headwords."""
  base_hws: list[str] = [visvara_word]
  if visvara_word.endswith("ः") and len(visvara_word) > 2:
    base_hws.append(visvara_word[:-1])
  elif visvara_word.endswith("म्") and len(visvara_word) > 3:
    base_hws.append(visvara_word[:-2])

  expanded: list[str] = []
  for hw in base_hws:
    expanded.append(hw)
    if "ँ" in hw:
      expanded.append(hw.replace("ँ", "ं"))

  if include_optitrans:
    with_roman: list[str] = []
    for hw in expanded:
      with_roman.append(hw)
      rom = sanscript.transliterate(hw, sanscript.DEVANAGARI, sanscript.OPTITRANS)
      if rom and rom != hw:
        with_roman.append(rom)
    expanded = with_roman

  return tuple(dict.fromkeys(h for h in expanded if h))


def _merge_headwords(
    visvara_word: str,
    extras: set[str] | list[str] | tuple[str, ...] | None,
    *,
    include_optitrans: bool,
) -> tuple[str, ...]:
  """Combine canonical ``visvara_word`` headwords with any optional extra bare aliases."""
  merged = list(build_visvara_headwords(visvara_word, include_optitrans=include_optitrans))
  if extras:
    for extra in sorted(extras):
      if extra and extra != visvara_word:
        merged.extend(build_visvara_headwords(extra, include_optitrans=include_optitrans))
  return tuple(dict.fromkeys(h for h in merged if h))


_READONLY_DICT_PATH_MARKERS: tuple[str, ...] = (
    "raw_etexts/koshaH/indic-dict",
)


def assert_writable_dict_dest(dest_path: str) -> None:
  """Refuse writes to read-only dictionary mirrors (e.g. ``raw_etexts/koshaH/indic-dict``)."""
  norm = os.path.realpath(os.path.abspath(dest_path)).replace("\\", "/")
  for marker in _READONLY_DICT_PATH_MARKERS:
    if marker in norm or marker in dest_path.replace("\\", "/"):
      raise PermissionError(
          f"Refusing to write dictionary output to read-only mirror path: {dest_path}"
      )


DERIVATION_PREFIX = "<i>व्युत्पत्तिः:</i> "

_VYUT_BLOCK_RE = re.compile(
    r"<details[^>]*>\s*<summary>\s*(स्वर-व्युत्पत्तिः[^<]*|पद-पाठः\s*\(यान्त्रिकः[^<]*)\s*</summary>(.*?)</details>",
    re.S,
)
_CORPUS_TAG_STRIP_RE = re.compile(
    r",?\s*\*(?:TS|RV|TB|TK|AV|SB-M|SB-K|ŚB|VS-M|VS-K|VS|KS|MS|MW|AV-P|TA|EK)\*(?:-[0-9]+(?:/[0-9]+)?|\s+[०-९0-9.\-]+\s+[^\s,;)]+)?"
)
_SUTRA_MARKER_RE = re.compile(r"(?:पा[॰०]|फि[॰०]|उणा(?:दि)?[॰०]|वा[॰०])")
_JS_INCLUDE_URL_RE = re.compile(r"""<div[^>]+class=["']js_include["'][^>]+url=["']([^"']+)["']""", re.I)

# Canonical corpus key -> (content_or_static_dirs, preferred_vyut_qualifiers)
_CORPUS_DERIV_SOURCES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "rv": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_Rk/static/shAkalam/saMhitA/sarvASh_TIkAH",),
        ("स्वर-व्युत्पत्तिः",),
    ),
    "av": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH/content/atharva/shaunakam/rUDha-saMhitA/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः - शौनकः", "स्वर-व्युत्पत्तिः"),
    ),
    "ts": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_yajuH/content/taittirIyam/sArasvata-vibhAgaH/saMhitA/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः - तैत्तिरीयः", "स्वर-व्युत्पत्तिः"),
    ),
    "vs-m": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_yajuH/content/vAjasaneyam/mAdhyandinam/saMhitA/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः - दयानन्दादि", "स्वर-व्युत्पत्तिः"),
    ),
    "vs-k": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_yajuH/content/vAjasaneyam/kANvam/saMhitA/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः - काण्वः", "स्वर-व्युत्पत्तिः - दयानन्दादि", "स्वर-व्युत्पत्तिः"),
    ),
    "tb": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_yajuH/content/taittirIyam/sArasvata-vibhAgaH/brAhmaNam/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः", "पद-पाठः (यान्त्रिकः"),
    ),
    "tk": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_yajuH/content/taittirIyam/sArasvata-vibhAgaH/kAThakam/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः", "पद-पाठः (यान्त्रिकः"),
    ),
    "ms": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_yajuH/content/maitrAyaNIyam/saMhitA/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः", "पद-पाठः (यान्त्रिकः"),
    ),
    "ks": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_yajuH/content/kAThakam/kaTha-kapiShTalAH/saMhitA/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः", "पद-पाठः (यान्त्रिकः"),
    ),
    "sb-m": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_yajuH/content/vAjasaneyam/mAdhyandinam/shatapatha-brAhmaNam/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः", "पद-पाठः (यान्त्रिकः"),
    ),
    "sb-k": (
        ("/home/vvasuki/gitland/vishvAsa/vedAH_yajuH/content/vAjasaneyam/kANvam/shatapatha-brAhmaNam/sarva-prastutiH",),
        ("स्वर-व्युत्पत्तिः", "पद-पाठः (यान्त्रिकः"),
    ),
}


def clean_svara_derivation_note(raw_note: str) -> str:
  """Normalize a single parenthetical svara derivation note, stripping corpus tags and noise."""
  s = raw_note.strip()
  if not s or any(bad in s for bad in ("→", "[[", "??", "!!", "+++", "<", ">")):
    return ""
  s = _CORPUS_TAG_STRIP_RE.sub("", s)
  # Strip trailing commentator attribution or editorial glosses without sūtras
  parts_out: list[str] = []
  for seg in s.split(";"):
    seg = re.sub(r"[—–]\s*(?:भास्कर|सायण|हरदत्त|भट्टभास्कर|रङ्गरामानुज|शङ्कर)[^,;]*$", "", seg).strip(" ,;।")
    seg = re.sub(r"\s{2,}", " ", seg).strip(" ,;।")
    if not seg:
      continue
    if not _SUTRA_MARKER_RE.search(seg):
      continue
    if any(skip in seg for skip in ("मूले ", "अनेकोदात्त", "स्वरव्यत्यय", "Non-differing", "मूल-पाठः")):
      continue
    seg = seg.replace("पा०", "पा॰").replace("फि०", "फि॰").replace("उणा०", "उणा॰").replace("वा०", "वा॰")
    parts_out.append(seg)
  cleaned = "; ".join(dict.fromkeys(parts_out))
  if not cleaned or len(cleaned) > 150:
    return ""
  return cleaned


def extract_svara_derivations_from_text(
    text: str,
    *,
    allowed_prefixes: Sequence[str] | None = None,
) -> list[tuple[str, str]]:
  """Extract ``(us_pada, cleaned_derivation)`` pairs from ``स्वर-व्युत्पत्तिः`` and mechanical blocks."""
  out: list[tuple[str, str]] = []
  for m in _VYUT_BLOCK_RE.finditer(text):
    summ = m.group(1).strip()
    if allowed_prefixes is not None:
      if not any(summ == ap or summ.startswith(ap) for ap in allowed_prefixes):
        continue
    body = m.group(2)
    for line in body.splitlines():
      ln = line.strip()
      if not ln.startswith("- ") or "→" in ln or "[[" in ln:
        continue
      rest = ln[2:].strip()
      if "(" not in rest or not rest.endswith(")"):
        continue
      lparen = rest.find("(")
      pada = rest[:lparen].strip()
      note = rest[lparen + 1 : -1].strip()
      if not pada or not note or any(c in pada for c in "*[]?!="):
        continue
      if "\u0951" in pada or "\u0952" in pada or "\u1cd6" in pada:
        continue
      pada = pada.replace("\u200d", "").replace("\u200c", "").replace("ᳫँ", "ँ").replace("ᳫं", "ं").strip("।॥, ;:")
      if not pada or not _is_devanagari(pada):
        continue
      cleaned = clean_svara_derivation_note(note)
      if cleaned:
        out.append((pada, cleaned))
  return out


def collect_corpus_svara_derivations(
    corpus_key: str,
    *,
    source_dirs: Sequence[str] | None = None,
    vishvasa_root: str = "/home/vvasuki/gitland/vishvAsa",
) -> dict[str, list[str]]:
  """Collect all unique grammatical svara derivations per US-accented pada for ``corpus_key``.

  Follows ``js_include`` URLs (caching parsed static files in memory) so shared RV/AV/TS/VS-M
  mantras contribute their verified derivations cleanly to every recension's dictionary.
  """
  from doc_curation.md.content_processor.include.seeker import resolve_include_file_path

  key = corpus_key.lower()
  if key == "sb":
    key = "sb-m"
  default_dirs, allowed_prefixes = _CORPUS_DERIV_SOURCES.get(
      key, ((), ("स्वर-व्युत्पत्तिः", "पद-पाठः (यान्त्रिकः"))
  )
  scan_dirs = tuple(source_dirs) if source_dirs is not None else default_dirs
  counts_by_pada: dict[str, Counter[str]] = defaultdict(Counter)
  static_cache: dict[str, list[tuple[str, str]]] = {}

  def _ingest(pairs: Sequence[tuple[str, str]]) -> None:
    for pada, deriv in pairs:
      counts_by_pada[pada][deriv] += 1
      # Also index anusvāra / non-hyphenated alias when present
      if "ँ" in pada:
        counts_by_pada[pada.replace("ँ", "ं")][deriv] += 1

  for d_str in scan_dirs:
    root = Path(d_str)
    if not root.is_dir():
      continue
    for fp in sorted(root.rglob("*.md")):
      if not fp.is_file() or fp.name in ("_index.md", "file_list.md"):
        continue
      txt = fp.read_text(encoding="utf-8")
      if "स्वर-व्युत्पत्तिः" in txt or "यान्त्रिकः" in txt:
        _ingest(extract_svara_derivations_from_text(txt, allowed_prefixes=allowed_prefixes))
      if "js_include" in txt:
        for m_inc in _JS_INCLUDE_URL_RE.finditer(txt):
          url = m_inc.group(1)
          if not url.startswith("/vedAH"):
            continue
          resolved = resolve_include_file_path(url=url, hugo_base_dir=vishvasa_root, current_file_path=str(fp))
          if not resolved or not os.path.isfile(resolved):
            continue
          cached = static_cache.get(resolved)
          if cached is None:
            stxt = Path(resolved).read_text(encoding="utf-8")
            cached = extract_svara_derivations_from_text(stxt, allowed_prefixes=allowed_prefixes)
            static_cache[resolved] = cached
          if cached:
            _ingest(cached)

  out: dict[str, list[str]] = {}
  for pada, ctr in counts_by_pada.items():
    # Sort unique derivations by descending frequency, then alphabetically
    out[pada] = [d for d, _ in sorted(ctr.items(), key=lambda kv: (-kv[1], kv[0]))]
  logging.info("Collected svara derivations for %d unique %s padas", len(out), key.upper())
  return out


def dump_padasvara_babylon(
    counts: dict[str, int],
    loci: dict[str, list[str]],
    dest_dir: str,
    *,
    write_final: bool = False,
    citation_sep: str = ", ",
    max_citations: int | None = None,
    extra_headwords: dict[str, set[str] | list[str] | tuple[str, ...]] | None = None,
    meanings: dict[str, str] | None = None,
    derivations: dict[str, Sequence[str]] | None = None,
) -> tuple[str, str | None]:
  """Write ``<name>.babylon`` (and optionally ``<name>.babylon_final``) with frequencies.

  Multi-variant headwords are ordered by descending frequency ``(-count, sasvara_word)``
  so the most attested accentuation always appears first.
  """
  assert_writable_dict_dest(dest_dir)
  visvara_to_sasvara: dict[str, list[str]] = defaultdict(list)
  for sasvara_word in counts:
    visvara_word = regex.sub(fr"{accent.ACCENTS_PATTERN}|[ऽ\-]", "", sasvara_word).strip()
    visvara_word = regex.sub(r"[१२३123]", "", visvara_word)
    if not visvara_word:
      continue
    visvara_to_sasvara[visvara_word].append(sasvara_word)

  defs_dev: list[Definition] = []
  defs_final: list[Definition] = []

  for visvara_word in sorted(visvara_to_sasvara.keys()):
    variants = sorted(
        visvara_to_sasvara[visvara_word],
        key=lambda w: (-counts[w], w),
    )
    extras = extra_headwords.get(visvara_word) if extra_headwords else None
    hws_dev = _merge_headwords(visvara_word, extras, include_optitrans=False)
    hws_final = _merge_headwords(visvara_word, extras, include_optitrans=True) if write_final else ()

    for sasvara_word in variants:
      freq = counts[sasvara_word]
      word_loci = loci.get(sasvara_word, [])
      if max_citations is not None and len(word_loci) > max_citations:
        shown = citation_sep.join(word_loci[:max_citations]) + f"{citation_sep}… (+{len(word_loci) - max_citations})"
      else:
        shown = citation_sep.join(word_loci)
      brief = ""
      if meanings:
        raw_brief = meanings.get(sasvara_word, "")
        if raw_brief:
          brief = " ".join(raw_brief.replace("<br>", " ").splitlines()).strip()
      deriv_line = ""
      if derivations:
        raw_derivs = (
            derivations.get(sasvara_word)
            or derivations.get(sasvara_word.replace("ँ", "ं"))
            or ()
        )
        uniq_d = list(dict.fromkeys(d.strip() for d in raw_derivs if d and d.strip()))
        if uniq_d:
          deriv_line = DERIVATION_PREFIX + " · ".join(uniq_d)
      body_parts = [f"{sasvara_word} ({freq})"]
      if brief:
        body_parts.append(brief)
      if deriv_line:
        body_parts.append(deriv_line)
      if shown:
        body_parts.append(shown)
      meaning = "<br>".join(body_parts)
      defs_dev.append(Definition(headwords_tuple=hws_dev, meaning=meaning))
      if write_final:
        defs_final.append(Definition(headwords_tuple=hws_final, meaning=meaning))

  dict_name = os.path.basename(os.path.normpath(dest_dir))
  bab_path = os.path.join(dest_dir, f"{dict_name}.babylon")
  headers = {
      "bookname": f"{dict_name} (sa-sa)",
      "sametypesequence": "h",
      "stripmethod": "keep",
  }
  babylon.dump(dest_path=bab_path, definitions=defs_dev, headers=headers)
  logging.info("Wrote %d definitions to %s", len(defs_dev), bab_path)

  final_path = None
  if write_final:
    final_path = os.path.join(dest_dir, f"{dict_name}.babylon_final")
    babylon.dump(dest_path=final_path, definitions=defs_final, headers=dict(headers))
    logging.info("Wrote %d definitions to %s", len(defs_final), final_path)

  return bab_path, final_path


VEDA_SVARA_DICT_NAMES: tuple[str, ...] = (
    "av-padasvara",
    "av-prakRti-svara",
    "kyv-ks-pada-svara",
    "kyv-ks-prakRti-svara",
    "kyv-ms-pada-svara",
    "kyv-ms-prakRti-svara",
    "kyv-tb-pada-svara",
    "kyv-tb-prakRti-svara",
    "kyv-tk-pada-svara",
    "kyv-tk-prakRti-svara",
    "kyv-ts-padasvara",
    "kyv-ts-prakRti-svara",
    "rv-padasvara-dev",
    "rv-prakRti-svara-dev",
    "syv-sb-k-pada-svara",
    "syv-sb-k-prakRti-svara",
    "syv-sb-m-pada-svara",
    "syv-sb-m-prakRti-svara",
    "syv-vs-k-padasvara",
    "syv-vs-k-prakRti-svara",
    "syv-vs-m-padasvara",
    "syv-vs-m-prakRti-svara",
)

_CITE_END_RE = re.compile(r"\([^()]{2,}\)\s*$")
_LOCUS_TOKEN_RE = r"(?:/?[0-9०-९]+(?:[./\-][A-Za-z0-9०-९_\-]+)*|…\s*\(\+[0-9]+\))"
_LOCI_ONLY_RE = re.compile(rf"^{_LOCUS_TOKEN_RE}(?:\s*,\s*{_LOCUS_TOKEN_RE})*$")


def validate_veda_babylon_text(text: str) -> dict[str, int]:
  """Validate Babylon schema and citation invariants on a Vedic svara ``.babylon`` string.

  Returns counts for ``entries``, ``with_meaning``, ``with_derivation``, ``bad_format``, and ``uncited``.
  """
  stats = {"entries": 0, "with_meaning": 0, "with_derivation": 0, "bad_format": 0, "uncited": 0}
  blocks = [b for b in text.strip().split("\n\n") if b.strip()]
  for blk in blocks:
    lines = blk.splitlines()
    if lines[0].startswith("#"):
      continue
    stats["entries"] += 1
    if len(lines) != 2 or not lines[0].strip() or not lines[1].strip():
      stats["bad_format"] += 1
      continue
    raw_parts = [p.strip() for p in lines[1].split("<br>")]
    is_dhatu = "[धातुः]" in raw_parts[0]
    parts: list[str] = []
    deriv_parts: list[str] = []
    for p in raw_parts:
      if p.startswith(DERIVATION_PREFIX):
        deriv_parts.append(p[len(DERIVATION_PREFIX):].strip())
      else:
        parts.append(p)
    if len(deriv_parts) > 1 or any(not d for d in deriv_parts):
      stats["bad_format"] += 1
      continue
    if deriv_parts:
      stats["with_derivation"] += 1

    meaning_str: str | None = None
    if is_dhatu:
      if len(parts) not in (3, 4):
        stats["bad_format"] += 1
        continue
      if len(parts) == 4:
        meaning_str = parts[1]
    else:
      if len(parts) not in (2, 3):
        stats["bad_format"] += 1
        continue
      if len(parts) == 3:
        meaning_str = parts[1]
      elif not _LOCI_ONLY_RE.match(parts[1]):
        meaning_str = parts[1]

    if meaning_str is not None:
      if not meaning_str:
        stats["bad_format"] += 1
        continue
      stats["with_meaning"] += 1
      segs = [s.strip() for s in meaning_str.split(" · ") if s.strip()]
      if not segs or not all(_CITE_END_RE.search(s) for s in segs):
        stats["uncited"] += 1
  return stats


def validate_veda_babylon_dir(dict_dir: str | os.PathLike[str]) -> dict[str, int]:
  """Validate a Vedic svara dictionary directory (single ``.babylon``, zero ``.babylon_final``)."""
  dpath = Path(dict_dir)
  bab_path = dpath / f"{dpath.name}.babylon"
  if not bab_path.is_file():
    raise FileNotFoundError(f"Missing Babylon file: {bab_path}")
  stats = validate_veda_babylon_text(bab_path.read_text(encoding="utf-8"))
  stats["final_files"] = len(list(dpath.glob("*.babylon_final")))
  return stats


def _parse_dictzip_chunks(raw: bytes) -> tuple[int, list[tuple[int, int]]]:
  """Parse a DICTZIP header and return ``(chunk_length, [(offset, size), ...])``."""
  if len(raw) < 12 or raw[0] != 0x1F or raw[1] != 0x8B or raw[2] != 8:
    raise ValueError("Invalid gzip/dictzip header")
  flg = raw[3]
  if not (flg & 4):
    raise ValueError("Missing FEXTRA flag in dictzip header")
  xlen = struct.unpack("<H", raw[10:12])[0]
  ext = raw[12 : 12 + xlen]
  pos = 0
  chlen = 0
  chunks: tuple[int, ...] = ()
  while pos + 4 <= len(ext):
    si1, si2, slen = struct.unpack("<BBH", ext[pos : pos + 4])
    sub = ext[pos + 4 : pos + 4 + slen]
    pos += 4 + slen
    if si1 == ord("R") and si2 == ord("A"):
      if len(sub) < 6:
        raise ValueError("Truncated RA subfield in dictzip header")
      ver, chlen, chcnt = struct.unpack("<HHH", sub[:6])
      if ver != 1 or chlen <= 0 or len(sub) < 6 + 2 * chcnt:
        raise ValueError(f"Unsupported/corrupt RA header: ver={ver}, chlen={chlen}")
      chunks = struct.unpack(f"<{chcnt}H", sub[6 : 6 + 2 * chcnt])
      break
  if not chunks:
    raise ValueError("Missing RA chunk table in dictzip header")
  data_start = 12 + xlen
  if flg & 8:
    data_start = raw.index(b"\x00", data_start) + 1
  if flg & 16:
    data_start = raw.index(b"\x00", data_start) + 1
  if flg & 2:
    data_start += 2
  offsets: list[tuple[int, int]] = []
  co = data_start
  for cl in chunks:
    offsets.append((co, cl))
    co += cl
  if co > len(raw):
    raise ValueError(f"Truncated dictzip payload: expected >= {co}, got {len(raw)}")
  return chlen, offsets


def validate_stardict_dictzip(dict_dir: str | os.PathLike[str]) -> dict[str, int]:
  """Verify StarDict ``.ifo``, ``.idx``, and random-access DICTZIP ``.dict.dz`` integrity."""
  dpath = Path(dict_dir)
  ifo_path = dpath / f"{dpath.name}.ifo"
  if not ifo_path.is_file():
    ifo_path = next(dpath.glob("*.ifo"), ifo_path)
  if not ifo_path.is_file():
    raise FileNotFoundError(f"Missing .ifo file in {dpath}")
  stem = ifo_path.stem
  idx_path = dpath / f"{stem}.idx"
  dz_path = dpath / f"{stem}.dict.dz"
  if not idx_path.is_file() or not dz_path.is_file():
    raise FileNotFoundError(f"Missing .idx or .dict.dz for {stem} in {dpath}")

  ifo_meta: dict[str, str] = {}
  for line in ifo_path.read_text(encoding="utf-8").splitlines():
    if "=" in line:
      k, v = line.split("=", 1)
      ifo_meta[k.strip()] = v.strip()
  wordcount = int(ifo_meta.get("wordcount", "0"))
  idxfilesize = int(ifo_meta.get("idxfilesize", "0"))

  raw = dz_path.read_bytes()
  chlen, offsets = _parse_dictzip_chunks(raw)
  dec_chunks: list[bytes | None] = []
  bad_chunks = 0
  for i, (co, cl) in enumerate(offsets):
    try:
      out = zlib.decompressobj(-zlib.MAX_WBITS).decompress(raw[co : co + cl])
      if i < len(offsets) - 1 and len(out) != chlen:
        dec_chunks.append(None)
        bad_chunks += 1
      else:
        dec_chunks.append(out)
    except zlib.error:
      dec_chunks.append(None)
      bad_chunks += 1

  idx_bytes = idx_path.read_bytes()
  if idxfilesize and len(idx_bytes) != idxfilesize:
    raise ValueError(f"idx size mismatch for {stem}: expected {idxfilesize}, got {len(idx_bytes)}")

  pos = 0
  idx_entries = 0
  bad_entries = 0
  while pos < len(idx_bytes):
    nul = idx_bytes.index(0, pos)
    if nul + 9 > len(idx_bytes):
      bad_entries += 1
      break
    off, sz = struct.unpack(">II", idx_bytes[nul + 1 : nul + 9])
    pos = nul + 9
    idx_entries += 1
    if sz == 0:
      bad_entries += 1
      continue
    c0, c1 = off // chlen, (off + sz - 1) // chlen
    if c1 >= len(dec_chunks) or any(dec_chunks[c] is None for c in range(c0, c1 + 1)):
      bad_entries += 1
      continue
    buf = b"".join(dec_chunks[c] for c in range(c0, c1 + 1) if dec_chunks[c] is not None)
    rel = off - c0 * chlen
    val = buf[rel : rel + sz]
    try:
      if len(val) != sz or not val.decode("utf-8", "strict"):
        bad_entries += 1
    except UnicodeDecodeError:
      bad_entries += 1

  if wordcount and idx_entries != wordcount:
    bad_entries += abs(idx_entries - wordcount)
  return {
      "wordcount": wordcount,
      "idx_entries": idx_entries,
      "chunks": len(offsets),
      "bad_chunks": bad_chunks,
      "bad_entries": bad_entries,
  }
