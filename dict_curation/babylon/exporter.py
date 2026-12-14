"""Thin Python shell over `dict_curation._core` for exporting Babylon files."""

import os

from dict_curation import _core
from dict_curation.babylon.definitions_helper import get_definitions_map


def dump_headwords_file(in_path, out_path):
  _core.babylon_dump_headwords_file(str(in_path), str(out_path))


def dump_definitions_file(in_path, out_path):
  _core.babylon_dump_definitions_file(str(in_path), str(out_path))


def to_slob(in_path, out_path):
  from dict_curation import slob

  definitions = get_definitions_map(in_path=in_path)
  os.makedirs(os.path.dirname(out_path), exist_ok=True)
  if os.path.exists(out_path):
    os.remove(out_path)
  with slob.create(out_path) as w:
    for definition in set(definitions.values()):
      w.add(
        definition.meaning.encode("utf-8"),
        *(definition.headwords_tuple),
        content_type=slob.MIME_HTML,
      )
