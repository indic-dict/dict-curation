"""Thin Python shell over `dict_curation._core` for Babylon language-tag deduction."""

from dict_curation import _core

language_code_map = {"ayurveda": "sa", "prakrit": "pali", "test": "en"}


def get_main_language(file_path):
  return _core.babylon_get_main_language(str(file_path))


def set_languages(file_path, src_language=None, dest_language=None):
  _core.babylon_set_languages(str(file_path), src_language=src_language, dest_language=dest_language)


def get_language_pair_string(file_path, dest_language=None, src_language=None):
  return _core.babylon_get_language_pair_string(
    str(file_path), dest_language=dest_language, src_language=src_language
  )


def deduce_entry_language(file_path):
  return _core.babylon_deduce_entry_language(str(file_path))


def deduce_source_language(file_path):
  return _core.babylon_deduce_source_language(str(file_path))
