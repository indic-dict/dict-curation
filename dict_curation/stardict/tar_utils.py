"""Thin Python shell over `dict_curation._core` for StarDict tarballs and tars.MD lists."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Optional

from dict_curation import _core

if TYPE_CHECKING:
  from dict_curation.stardict.github_repo import GithubRepo

FILE_PATTERN_TO_TAR = re.compile(r".*\.ifo|.*\.idx|.*\.dz|.*\.syn|.*LICENSE.*")


def extract_tar_atomically(tar_path: str | Path, destination_path: str | Path) -> None:
  _core.extract_tar_atomically(str(tar_path), str(destination_path))


def create_stardict_tar(
  files: Iterable[str | Path],
  dest_tar_path: str | Path,
) -> Path:
  return Path(_core.create_stardict_tar([str(p) for p in files], str(dest_tar_path)))


get_timestamp_from_name = _core.get_timestamp_from_name
get_dict_id_from_name = _core.get_dict_id_from_name


def write_release_files_list_md(md_path: str | Path, urls: Iterable[str]) -> Path:
  return Path(_core.write_release_files_list_md(str(md_path), list(urls)))


def write_files_list_md(
  md_path: str | Path,
  url_base: str,
  github_repo: Optional["GithubRepo"] = None,
  ext: str = "tar.gz",
) -> Path:
  rust_repo = getattr(github_repo, "_rust", github_repo)
  return Path(_core.write_files_list_md(str(md_path), url_base, github_repo=rust_repo, ext=ext))
