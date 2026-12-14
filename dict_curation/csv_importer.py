"""Thin Python shell over `dict_curation._core` for 2-column CSV/TSV Babylon import."""

import logging

from dict_curation import _core

logging.basicConfig(
  level=logging.DEBUG,
  format="%(levelname)s:%(asctime)s:%(module)s:%(lineno)d %(message)s",
)


def decomment(csvfile):
  for row in csvfile:
    raw = row.split("#")[0].strip()
    if raw and row != "":
      yield row


def import_2col_dict(source_file_path, dest_file_path, delimiter=","):
  logging.info("Importing %s to %s", source_file_path, dest_file_path)
  _core.import_2col_dict(str(source_file_path), str(dest_file_path), delimiter=delimiter)
