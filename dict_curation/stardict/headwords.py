"""Thin Python shell over `dict_curation._core` for streaming Babylon headword expansion."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

from dict_curation import _core

detect_indic_script = _core.detect_indic_script
get_non_anusvara_variant = _core.get_non_anusvara_variant
headword_sort_key = _core.headword_sort_key


def _build_dev_to_roman_fn(dest_scheme_name: str) -> Callable[[str], str]:
  return lambda text: _core.transliterate_dev_to_roman(text, dest_scheme_name)


def _build_brahmic_to_dev_fn(src_scheme_name: str) -> Callable[[str], str]:
  return lambda text: _core.transliterate_brahmic_to_dev(text, src_scheme_name)


def transform_standard_headwords(
  headwords: Sequence[str], *, add_latin: bool = False, sort: bool = True
) -> list[str]:
  return _core.transform_standard_headwords(list(headwords), add_latin=add_latin, sort=sort)


def fix_headwords(
  infile_str: str | Path,
  output_ext: str = "babylon_final",
  headword_transformer: Optional[Callable[[list[str]], Iterable[str]]] = None,
  sort: bool = True,
) -> Path:
  wrapped_fn = (
    (lambda orig: list(headword_transformer(orig)))
    if headword_transformer is not None
    else None
  )
  return Path(
    _core.fix_headwords(
      str(infile_str), output_ext=output_ext, headword_transformer=wrapped_fn, sort=sort
    )
  )


def add_standard_headwords(
  infile_str: str | Path,
  output_ext: str = "babylon_final",
  batch_size: int = 2000,
  sort: bool = True,
) -> Path:
  return Path(
    _core.add_standard_headwords(
      str(infile_str), output_ext=output_ext, batch_size=batch_size, sort=sort
    )
  )
