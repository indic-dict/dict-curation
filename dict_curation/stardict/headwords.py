"""Fast streaming headword expansion for Babylon dictionaries.

Ports ``sanskritnlp.dictionary.babylonTools`` and ``headwordTransformers`` from
the legacy Scala ``dict-tools`` project using compiled regexes built directly
from ``indic_transliteration.sanscript`` (with an optional ``vidyut.lipi``
fast-path for unaccented Devanagari -> IAST/ISO).
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

log = logging.getLogger(__name__)

# Exact 6-regex non-anusvara expansion from indic_transliteration_scala's
# transliterator.getNonAnusvaaraVariant.
_NON_ANUSVARA_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"ं(\s*[क-ङ])"), r"ङ्\1"),
    (re.compile(r"ं(\s*[च-ञ])"), r"ञ्\1"),
    (re.compile(r"ं(\s*[त-न])"), r"न्\1"),
    (re.compile(r"ं(\s*[ट-ण])"), r"ण्\1"),
    (re.compile(r"ं(\s*[प-म])"), r"म्\1"),
    (re.compile(r"ं$"), "म्"),
)

# Tie-break order matches Scala's:
# Seq(gurmukhi, oriya, kannada, telugu, malayalam, gujarati, devanaagarii, bengali, assamese, sinhala)
_SCRIPT_PRIORITY: dict[str, int] = {
    "gurmukhi": 0,
    "oriya": 1,
    "kannada": 2,
    "telugu": 3,
    "malayalam": 4,
    "gujarati": 5,
    "devanagari": 6,
    "bengali": 7,
    "assamese": 8,
    "sinhala": 9,
}

# 128-codepoint Unicode block index relative to U+0900 -> sanscript scheme name
_BLOCK_TO_SCHEME: dict[int, str] = {
    0: "devanagari",  # 0900-097F
    1: "bengali",     # 0980-09FF (Assamese distinguished by ৰ/ৱ)
    2: "gurmukhi",    # 0A00-0A7F
    3: "gujarati",    # 0A80-0AFF
    4: "oriya",       # 0B00-0B7F
    6: "telugu",      # 0C00-0C7F
    7: "kannada",     # 0C80-0CFF
    8: "malayalam",   # 0D00-0D7F
    9: "sinhala",     # 0D80-0DFF
}

_ASSAMESE_MARKERS = frozenset(("\u09f0", "\u09f1"))  # ৰ, ৱ
_VEDIC_ACCENT_RE = re.compile(r"[\u0951-\u0954\u1cd0-\u1cff]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")

_LATIN_PATH_MARKERS = ("sa-head", "sanskrit-kAvya", "sanskrit-vyAkaraNa")


try:
    from vidyut import lipi as _vidyut_lipi  # type: ignore
except Exception:  # pragma: no cover - optional accelerator
    _vidyut_lipi = None


def detect_indic_script(word: str) -> Optional[str]:
    """Detect the dominant Indic script among the 10 supported Brahmic scripts.

    Returns a ``sanscript`` scheme name (e.g. ``"devanagari"``, ``"telugu"``),
    or ``None`` if no characters from those scripts appear in ``word``.
    """
    if not word or word.isascii():
        return None
    counts: dict[str, int] = {}
    has_assamese_marker = False
    for ch in word:
        o = ord(ch)
        if o < 0x0900 or o > 0x0DFF:
            continue
        block = (o - 0x0900) >> 7
        scheme = _BLOCK_TO_SCHEME.get(block)
        if scheme is None:
            continue
        if ch in _ASSAMESE_MARKERS:
            has_assamese_marker = True
        counts[scheme] = counts.get(scheme, 0) + 1
    if not counts:
        return None
    if has_assamese_marker and "bengali" in counts:
        counts["assamese"] = counts.pop("bengali")
    if len(counts) == 1:
        return next(iter(counts))
    # Highest count wins; tie-break by Scala's script order.
    return max(counts.items(), key=lambda kv: (kv[1], -_SCRIPT_PRIORITY[kv[0]]))[0]


def get_non_anusvara_variant(text: str) -> str:
    """Replace Devanagari anusvara ``ं`` with homorganic nasal before varga consonants or word-end."""
    if "ं" not in text:
        return text
    out = text
    for pat, repl in _NON_ANUSVARA_RULES:
        out = pat.sub(repl, out)
    return out


@lru_cache(maxsize=32)
def _build_dev_to_roman_fn(dest_scheme_name: str) -> Callable[[str], str]:
    """Compile a fast regex transliterator from Devanagari to a Roman scheme.

    Matches ``indic_transliteration.sanscript.transliterate(s, DEVANAGARI, dest)``
    while running ~10x faster on large batches.
    """
    from indic_transliteration import sanscript

    from_scheme = sanscript.SCHEMES[sanscript.DEVANAGARI]
    to_scheme = sanscript.SCHEMES[dest_scheme_name]
    sm = sanscript.SchemeMap(from_scheme, to_scheme)

    virama = next(iter(sm.virama.keys()))
    inherent_a = to_scheme["vowels"]["अ"]
    cons = {k: v for k, v in sm.consonants.items() if k}
    marks = {k: (v or "") for k, v in sm.vowel_marks.items() if k}
    other = {
        k: (v or "")
        for k, v in sm.non_marks_viraama.items()
        if k and k not in cons and k != virama and k not in marks
    }

    cons_pat = "|".join(sorted((re.escape(k) for k in cons), key=len, reverse=True))
    mark_pat = "|".join(sorted((re.escape(k) for k in marks), key=len, reverse=True))
    other_pat = "|".join(sorted((re.escape(k) for k in other), key=len, reverse=True))
    pattern = re.compile(
        f"(?:{cons_pat})(?:{re.escape(virama)}|{mark_pat})?|(?:{other_pat})"
    )

    lut: dict[str, str] = {}
    for ck, cv in cons.items():
        lut[ck] = cv + inherent_a
        lut[ck + virama] = cv
        for mk, mv in marks.items():
            lut[ck + mk] = cv + mv
    for ok, ov in other.items():
        lut[ok] = ov

    accent_swap_re: Optional[re.Pattern[str]] = None
    if sm.accents:
        yogavaahas = "".join(from_scheme.get("yogavaahas", ()))
        accents = "".join(sm.accents.keys())
        if yogavaahas and accents:
            accent_swap_re = re.compile(f"([{re.escape(yogavaahas)}])([{re.escape(accents)}])")

    def translit(text: str) -> str:
        s = from_scheme.unapply_shortcuts(data_in=text)
        if accent_swap_re is not None and _VEDIC_ACCENT_RE.search(s):
            s = accent_swap_re.sub(r"\2\1", s)
        s = pattern.sub(lambda m: lut[m.group(0)], s)
        return to_scheme.apply_shortcuts(data_in=s)

    return translit


@lru_cache(maxsize=32)
def _build_brahmic_to_dev_fn(src_scheme_name: str) -> Callable[[str], str]:
    """Compile a fast regex transliterator from another Brahmic script to Devanagari."""
    from indic_transliteration import sanscript
    from indic_transliteration.sanscript.schemes import brahmic

    from_scheme = sanscript.SCHEMES[src_scheme_name]
    to_scheme = sanscript.SCHEMES[sanscript.DEVANAGARI]
    sm = sanscript.SchemeMap(from_scheme, to_scheme)

    mapping: dict[str, str] = {}
    mapping.update({k: (v or "") for k, v in sm.non_marks_viraama.items() if k})
    mapping.update({k: (v or "") for k, v in sm.vowel_marks.items() if k})
    mapping.update({k: (v or "") for k, v in sm.virama.items() if k})

    pattern = re.compile("|".join(sorted((re.escape(k) for k in mapping), key=len, reverse=True)))

    pre_fn: Optional[Callable[..., str]] = None
    if from_scheme.name == brahmic.GURMUKHI:
        pre_fn = brahmic.GurmukhiScheme.replace_addak
    elif from_scheme.name == brahmic.BENGALI:
        pre_fn = brahmic.BengaliScheme.replace_khanda
    elif from_scheme.name == brahmic.TELUGU:
        pre_fn = brahmic.TeluguScheme.replace_n
    elif from_scheme.name == brahmic.KANNADA:
        pre_fn = brahmic.KannadaScheme.replace_n

    def translit(text: str) -> str:
        s = from_scheme.unapply_shortcuts(data_in=text)
        if pre_fn is not None:
            s = pre_fn(text=s)
        s = pattern.sub(lambda m: mapping[m.group(0)], s)
        return to_scheme.apply_shortcuts(data_in=s)

    return translit


def _dev_to_iast_batch(joined: str) -> str:
    if _vidyut_lipi is not None and not _VEDIC_ACCENT_RE.search(joined):
        return _vidyut_lipi.transliterate(
            joined, _vidyut_lipi.Scheme.Devanagari, _vidyut_lipi.Scheme.Iast
        )
    return _build_dev_to_roman_fn("iast")(joined)


def _dev_to_iso_batch(joined: str) -> str:
    if _vidyut_lipi is not None and not _VEDIC_ACCENT_RE.search(joined):
        return _vidyut_lipi.transliterate(
            joined, _vidyut_lipi.Scheme.Devanagari, _vidyut_lipi.Scheme.Iso15919
        )
    return _build_dev_to_roman_fn("iso")(joined)


def headword_sort_key(word: str) -> tuple[int, str]:
    """Sort key matching ``headwordTransformers.headwordSorter``.

    Higher scores come first: Devanagari (+1000), Kannada (+70), Telugu (+69),
    underscore penalty (-1000), plus length; ties broken lexicographically.
    """
    score = len(word)
    if "_" in word:
        score -= 1000
    script = detect_indic_script(word)
    if script == "devanagari":
        score += 1000
    elif script == "kannada":
        score += 70
    elif script == "telugu":
        score += 69
    return (-score, word)


def transform_standard_headwords(
    headwords: Sequence[str], *, add_latin: bool = False, sort: bool = True
) -> list[str]:
    """Expand a single entry's headword list with Devanagari, non-anusvara, OPTITRANS, and optional IAST/ISO."""
    seen: set[str] = set()
    words: list[str] = []
    dev_words: list[str] = []

    def add_w(w: str) -> None:
        if w and w not in seen:
            seen.add(w)
            words.append(w)

    for w in headwords:
        if not w:
            continue
        add_w(w)
        sc = detect_indic_script(w)
        if sc == "devanagari":
            dev_words.append(w)
        elif sc is not None:
            dw = _build_brahmic_to_dev_fn(sc)(w)
            add_w(dw)
            if _DEVANAGARI_RE.search(dw):
                dev_words.append(dw)
        elif _DEVANAGARI_RE.search(w):
            dev_words.append(w)

    extra_dev: list[str] = []
    for w in dev_words:
        if "ं" in w:
            nw = get_non_anusvara_variant(w)
            if nw and nw not in seen:
                add_w(nw)
                extra_dev.append(nw)
    if extra_dev:
        dev_words.extend(extra_dev)

    if dev_words:
        joined = "\x01".join(dev_words)
        for w in _build_dev_to_roman_fn("optitrans")(joined).split("\x01"):
            add_w(w)
        if add_latin:
            for w in _dev_to_iast_batch(joined).split("\x01"):
                add_w(w)
            for w in _dev_to_iso_batch(joined).split("\x01"):
                add_w(w)

    if sort:
        words.sort(key=headword_sort_key)
    return words


def _is_header_line(line: str) -> bool:
    return line.startswith("#") or not line.strip()


def fix_headwords(
    infile_str: str | Path,
    output_ext: str = "babylon_final",
    headword_transformer: Optional[Callable[[list[str]], Iterable[str]]] = None,
    sort: bool = True,
) -> Path:
    """Stream-process a ``.babylon`` file, transforming each entry's headwords line."""
    infile = str(infile_str)
    outfile = Path(re.sub(r"\.[^.]+$", "." + output_ext, infile))
    outfile.parent.mkdir(parents=True, exist_ok=True)
    log.info("Processing %s -> %s", infile, outfile)

    with open(infile, "r", encoding="utf-8") as fin, open(
        outfile, "w", encoding="utf-8", buffering=1 << 20
    ) as fout:
        first_body: Optional[str] = None
        for raw_line in fin:
            line = raw_line.rstrip("\r\n")
            if _is_header_line(line):
                fout.write(line + "\n")
            else:
                first_body = line
                break

        def emit_entry(hw_line: str, def_line: str) -> None:
            orig = hw_line.split("|")
            if headword_transformer is not None:
                fixed = list(dict.fromkeys(w for w in headword_transformer(orig) if w))
            else:
                fixed = list(dict.fromkeys(w for w in orig if w))
            if sort:
                fixed.sort(key=headword_sort_key)
            fout.write("|".join(fixed) + "\n" + def_line + "\n\n")

        if first_body is not None:
            def_raw = fin.readline()
            fin.readline()  # blank separator
            emit_entry(first_body, def_raw.rstrip("\r\n"))

        while True:
            hw_raw = fin.readline()
            if not hw_raw:
                break
            def_raw = fin.readline()
            fin.readline()
            hw_s = hw_raw.rstrip("\r\n")
            def_s = def_raw.rstrip("\r\n")
            if not hw_s and not def_s:
                log.warning("Got empty lines - probably end of file. Skipping.")
                continue
            emit_entry(hw_s, def_s)

    log.info("Produced %s", outfile)
    return outfile


def add_standard_headwords(
    infile_str: str | Path,
    output_ext: str = "babylon_final",
    batch_size: int = 2000,
    sort: bool = True,
) -> Path:
    """Generate ``.babylon_final`` from ``.babylon`` with standard Indic/Roman headwords.

    Ports ``babylonTools.addStandardHeadwords`` using batched streaming
    transliteration so even ~1M-headword dictionaries finish in seconds.
    """
    infile = str(infile_str)
    outfile = Path(re.sub(r"\.[^.]+$", "." + output_ext, infile))
    outfile.parent.mkdir(parents=True, exist_ok=True)
    add_latin = any(marker in infile for marker in _LATIN_PATH_MARKERS)
    log.info("Processing %s -> %s (add_latin=%s)", infile, outfile, add_latin)

    opti_fn = _build_dev_to_roman_fn("optitrans")

    def flush_batch(entries: list[tuple[list[str], str]], fout) -> None:
        other_by_script: dict[str, list[str]] = {}
        entry_records = []

        for orig, def_line in entries:
            seen: set[str] = set()
            words: list[str] = []
            dev_words: list[str] = []
            other_refs: list[tuple[str, int]] = []
            for w in orig:
                if not w or w in seen:
                    continue
                seen.add(w)
                words.append(w)
                sc = detect_indic_script(w)
                if sc == "devanagari":
                    dev_words.append(w)
                elif sc is not None:
                    lst = other_by_script.setdefault(sc, [])
                    other_refs.append((sc, len(lst)))
                    lst.append(w)
                elif _DEVANAGARI_RE.search(w):
                    dev_words.append(w)
            entry_records.append((seen, words, dev_words, other_refs, def_line))

        other_converted: dict[str, list[str]] = {}
        for sc, wlist in other_by_script.items():
            conv = _build_brahmic_to_dev_fn(sc)("\x01".join(wlist))
            other_converted[sc] = conv.split("\x01")

        all_dev: list[str] = []
        dev_slices: list[tuple[int, int]] = []
        for seen, words, dev_words, other_refs, _ in entry_records:
            for sc, idx in other_refs:
                dw = other_converted[sc][idx]
                if dw and dw not in seen:
                    seen.add(dw)
                    words.append(dw)
                    if _DEVANAGARI_RE.search(dw):
                        dev_words.append(dw)
            extra: list[str] = []
            for w in dev_words:
                if "ं" in w:
                    nw = get_non_anusvara_variant(w)
                    if nw and nw not in seen:
                        seen.add(nw)
                        words.append(nw)
                        extra.append(nw)
            if extra:
                dev_words.extend(extra)
            start = len(all_dev)
            all_dev.extend(dev_words)
            dev_slices.append((start, len(all_dev)))

        if all_dev:
            joined = "\x01".join(all_dev)
            opti_all = opti_fn(joined).split("\x01")
            if add_latin:
                iast_all = _dev_to_iast_batch(joined).split("\x01")
                iso_all = _dev_to_iso_batch(joined).split("\x01")
            else:
                iast_all = iso_all = None
        else:
            opti_all = iast_all = iso_all = None

        out_chunks: list[str] = []
        for (seen, words, _, _, def_line), (s0, s1) in zip(entry_records, dev_slices):
            if s1 > s0 and opti_all is not None:
                for w in opti_all[s0:s1]:
                    if w and w not in seen:
                        seen.add(w)
                        words.append(w)
                if add_latin and iast_all is not None and iso_all is not None:
                    for w in iast_all[s0:s1]:
                        if w and w not in seen:
                            seen.add(w)
                            words.append(w)
                    for w in iso_all[s0:s1]:
                        if w and w not in seen:
                            seen.add(w)
                            words.append(w)
            if sort:
                words.sort(key=headword_sort_key)
            out_chunks.append("|".join(words) + "\n" + def_line + "\n\n")
        fout.write("".join(out_chunks))

    with open(infile, "r", encoding="utf-8") as fin, open(
        outfile, "w", encoding="utf-8", buffering=1 << 20
    ) as fout:
        first_body: Optional[str] = None
        for raw_line in fin:
            line = raw_line.rstrip("\r\n")
            if _is_header_line(line):
                fout.write(line + "\n")
            else:
                first_body = line
                break

        batch: list[tuple[list[str], str]] = []
        if first_body is not None:
            def_raw = fin.readline()
            fin.readline()
            batch.append((first_body.split("|"), def_raw.rstrip("\r\n")))

        while True:
            hw_raw = fin.readline()
            if not hw_raw:
                break
            def_raw = fin.readline()
            fin.readline()
            hw_s = hw_raw.rstrip("\r\n")
            def_s = def_raw.rstrip("\r\n")
            if not hw_s and not def_s:
                log.warning("Got empty lines - probably end of file. Skipping.")
                continue
            batch.append((hw_s.split("|"), def_s))
            if len(batch) >= batch_size:
                flush_batch(batch, fout)
                batch.clear()

        if batch:
            flush_batch(batch, fout)

    log.info("Produced %s", outfile)
    return outfile
