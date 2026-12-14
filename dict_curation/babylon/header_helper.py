"""Thin Python shell over `dict_curation._core` for Babylon header helpers."""

from collections import defaultdict

from dict_curation import _core


def get_headers(file_path):
  return defaultdict(None, _core.babylon_get_headers(str(file_path)))


def set_headers(file_path, headers):
  _core.babylon_set_headers(str(file_path), {str(k): str(v) for k, v in headers.items()})


def set_html_headers(headers=None):
  return _core.babylon_set_html_headers(headers)


def get_default_headers(file_path):
  return _core.babylon_get_default_headers(str(file_path))


def get_non_header_line_1_index(file_path):
  return _core.babylon_get_non_header_line_1_index(str(file_path))
