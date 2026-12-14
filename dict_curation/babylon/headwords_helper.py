"""Thin Python shell over `dict_curation._core` for Babylon headword extraction."""

from dict_curation import _core


def get_headwords(in_path):
  return _core.babylon_get_headwords(str(in_path))
