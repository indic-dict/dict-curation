"""Thin Python shell over `dict_curation._core` for concurrent StarDict installation."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from dict_curation import _core

log = logging.getLogger(__name__)

CONNECT_READ_TIMEOUT_SEC = 20
DOWNLOAD_TIMEOUT_SEC = 180
DEFAULT_INDEX_URL = (
  "https://github.com/indic-dict/stardict-index/releases/download/current/dictionaryIndices.md"
)


@dataclass
class DictInfo:
  dict_tar_url: str
  destination_folder: str
  dict_name: str = field(init=False)
  tar_filename: str = field(init=False)
  timestamp: float = field(init=False, default=0.0)

  def __post_init__(self) -> None:
    self.tar_filename = self.dict_tar_url.rstrip("/").rsplit("/", 1)[-1]
    parts = self.tar_filename.split("__")
    if len(parts) == 1:
      self.dict_name = self.tar_filename.split(".", 1)[0]
    else:
      self.dict_name = parts[0]
    if len(parts) > 1:
      ts_str = parts[1].replace("Z", "")
      try:
        dt = datetime.strptime(ts_str, "%Y-%m-%d_%H-%M-%S").replace(tzinfo=timezone.utc)
        self.timestamp = dt.timestamp()
      except ValueError:
        self.timestamp = 0.0


def get_urls_from_index_md(url: str, timeout: int = CONNECT_READ_TIMEOUT_SEC) -> list[str]:
  return _core.get_urls_from_index_md(url, timeout=timeout)


@dataclass
class DictIndex:
  index_url: str
  download_path_prefix: str
  download_path: str = field(init=False)
  dict_tar_urls: list[str] = field(init=False)
  dictionaries: list[DictInfo] = field(init=False)

  def __post_init__(self) -> None:
    rel = (
      self.index_url.strip()
      .replace("https://raw.githubusercontent.com/", "")
      .replace("file://", "")
      .replace("master/", "")
      .replace("gh-pages/", "")
    )
    rel = re.sub(r"tars/tars.*\.MD", "", rel)
    self.download_path = os.path.normpath(
      os.path.join(self.download_path_prefix, rel.lstrip("/"))
    )
    self.dict_tar_urls = get_urls_from_index_md(self.index_url)
    self.dictionaries = [
      DictInfo(dict_tar_url=u.strip(), destination_folder=self.download_path)
      for u in self.dict_tar_urls
    ]


def _download_to_file(
  url: str, dest_path: Path, timeout: int = DOWNLOAD_TIMEOUT_SEC
) -> None:
  _core.download_to_file(url, str(dest_path), timeout=timeout)


def install(
  destination: str,
  index_of_indices_url: str = DEFAULT_INDEX_URL,
  dict_filter_regex: str = ".*",
  overwrite: bool = False,
  max_workers: int = 8,
) -> dict[str, list[str]]:
  summary = _core.install_stardict(
    destination,
    index_of_indices_url=index_of_indices_url,
    dict_filter_regex=dict_filter_regex,
    overwrite=overwrite,
    max_workers=max_workers,
  )
  log.info(
    "Install complete: %d installed, %d skipped, %d failed",
    len(summary["installed"]),
    len(summary["skipped"]),
    len(summary["failed"]),
  )
  return summary
