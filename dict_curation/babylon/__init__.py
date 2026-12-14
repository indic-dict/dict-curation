"""Thin Python shell over `dict_curation._core` for Babylon file operations."""

import logging
from pathlib import Path

from dict_curation import _core

logging.basicConfig(
  level=logging.DEBUG,
  format="%(levelname)s:%(asctime)s:%(module)s:%(lineno)d %(message)s",
)


def process_all(dir_path, transformer, *args, **kwargs):
  for babylon_file in _core.babylon_find_files(str(dir_path)):
    logging.info("Processing %s", babylon_file)
    transformer(Path(babylon_file), *args, **kwargs)


def dump(dest_path, definitions, headers=None):
  items = [
    (list(d.headwords_tuple) if hasattr(d, "headwords_tuple") else list(d[0]),
     d.meaning if hasattr(d, "meaning") else d[1])
    for d in definitions
  ]
  hdrs = {str(k): str(v) for k, v in headers.items()} if headers is not None else None
  _core.babylon_dump(str(dest_path), items, headers=hdrs)


def transform(file_path, transformer, dry_run=False, *args, **kwargs):
  logging.info("Transforming %s", file_path)
  _core.babylon_transform_file(
    str(file_path),
    lambda headwords, definition: transformer(headwords=headwords, definition=definition, *args, **kwargs),
    dry_run=dry_run,
  )
