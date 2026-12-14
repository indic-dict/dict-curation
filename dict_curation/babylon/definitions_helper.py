"""Thin Python shell over `dict_curation._core` for Babylon definition parsing."""

import logging

from dict_curation import Definition, _core


def get_definitions_map(in_path, do_fix_newlines=False, definitions_list=None):
  logging.info("Getting definitions from %s", in_path)
  map_entries, list_entries = _core.babylon_get_definitions(
    str(in_path), do_fix_newlines=do_fix_newlines
  )
  definitions = {
    hw: Definition(headwords_tuple=tuple(hws), meaning=meaning)
    for hw, (hws, meaning) in map_entries
  }
  if definitions_list is not None:
    for hws, meaning in list_entries:
      definitions_list.append(Definition(headwords_tuple=tuple(hws), meaning=meaning))
  logging.info("Getting %d definitions for %d headwords from %s", len(list_entries), len(definitions), in_path)
  return definitions
