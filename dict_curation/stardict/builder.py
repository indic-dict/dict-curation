"""Thin Python shell over `dict_curation._core` for StarDict build, packaging, and Markdown export."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Iterable, Optional, Sequence

from dict_curation import _core
from dict_curation.stardict.github_repo import GithubRepo, ReleaseAsset
from dict_curation.stardict.headwords import add_standard_headwords
from dict_curation.stardict.tar_utils import (
  FILE_PATTERN_TO_TAR,
  get_timestamp_from_name,
  write_files_list_md,
  write_release_files_list_md,
)

log = logging.getLogger(__name__)

MAX_INTERMEDIATE_BABYLON_FINAL_BYTES = 99_000_000


class DictionaryFolder:
  """Represents a single dictionary directory containing `<name>.babylon` and build outputs."""

  def __init__(self, dir_path: str | Path) -> None:
    self.dir_path = Path(dir_path).resolve()
    self.name = self.dir_path.name
    self.dir_name = self.name
    self.babylon_file: Optional[Path] = None
    self.babylon_final_file: Optional[Path] = None
    self.ifo_file: Optional[Path] = None
    self.dict_file: Optional[Path] = None
    self.dict_dz_file: Optional[Path] = None
    self.tar_file: Optional[Path] = None
    self.update_file_vars()

  def update_file_vars(self) -> None:
    resolved, name, bab, bab_final, ifo, d, dz, tar = _core.dict_folder_inspect(
      str(self.dir_path)
    )
    self.dir_path = Path(resolved)
    self.name = name
    self.dir_name = name
    self.babylon_file = Path(bab) if bab else None
    self.babylon_final_file = Path(bab_final) if bab_final else None
    self.ifo_file = Path(ifo) if ifo else None
    self.dict_file = Path(d) if d else None
    self.dict_dz_file = Path(dz) if dz else None
    self.tar_file = Path(tar) if tar else None

  def babylon_final_newer_than_babylon(self) -> bool:
    self.update_file_vars()
    return _core.dict_folder_babylon_final_newer(str(self.dir_path))

  def get_final_babylon_file(self) -> Optional[Path]:
    self.update_file_vars()
    return self.babylon_final_file if self.babylon_final_file is not None else self.babylon_file

  def get_output_dir(self, output_type: str = "tar") -> Path:
    return self.dir_path.parent / f"{output_type}s"

  def get_output_list_file(self, output_type: str = "tar") -> Path:
    return self.get_output_dir(output_type) / f"{output_type}s.MD"

  def get_local_timestamp_string(self) -> str:
    return _core.dict_folder_local_timestamp(str(self.dir_path))

  def get_expected_final_file_name(
    self,
    size_mb_str: str = "unk",
    timestamp: Optional[str] = None,
    ext: str = "tar.gz",
  ) -> str:
    ts = timestamp if timestamp is not None else self.get_local_timestamp_string()
    return f"{self.dir_name}__{ts}__{size_mb_str}MB.{ext}"

  def git_dict_file_matches_source(
    self,
    github_repo: GithubRepo,
    source_file: Optional[Path] = None,
    release_assets: Optional[Sequence[ReleaseAsset]] = None,
    release_tag: str = "current",
  ) -> bool:
    src = source_file if source_file is not None else self.babylon_file
    if src is None:
      return False
    source_ts = github_repo.get_github_update_time(str(src))
    if source_ts is None:
      return False
    if release_assets is not None:
      matching = next(
        (a for a in release_assets if a.name.startswith(self.name + "__")),
        None,
      )
      remote_ts = get_timestamp_from_name(matching.name) if matching else None
    else:
      remote_ts = github_repo.get_file_name_timestamp_from_github_release(
        self.name, tag=release_tag
      )
    log.debug("source_ts=%s, remote_ts=%s, source_file=%s", source_ts, remote_ts, src)
    return source_ts == remote_ts

  def make_stardict_from_babylon_file(self, babylon_binary: str) -> None:
    if (
      self.babylon_file is not None
      and "spokensanskrit" not in self.name
      and not self.babylon_final_newer_than_babylon()
    ):
      add_standard_headwords(self.babylon_file)

    bab_file = self.get_final_babylon_file()
    if bab_file is None:
      raise FileNotFoundError(f"No babylon file found in {self.dir_path}")

    log.info("Making stardict from: %s", bab_file)
    _core.dict_folder_run_compiler(str(self.dir_path), babylon_binary)
    self.update_file_vars()

  def make_tar(
    self,
    file_pattern: re.Pattern[str] = FILE_PATTERN_TO_TAR,
    timestamp: Optional[str] = None,
  ) -> Optional[Path]:
    pat_str = file_pattern.pattern if hasattr(file_pattern, "pattern") else str(file_pattern)
    res = _core.dict_folder_make_tar(str(self.dir_path), file_pattern=pat_str, timestamp=timestamp)
    self.update_file_vars()
    return Path(res) if res else None

  def delete_large_intermediate_files(
    self, max_bytes: int = MAX_INTERMEDIATE_BABYLON_FINAL_BYTES
  ) -> None:
    _core.dict_folder_delete_large_intermediate_files(str(self.dir_path), max_bytes=max_bytes)
    self.update_file_vars()


def get_matching_directories(
  file_pattern: str = ".*", base_dir: str | Path = "."
) -> list[Path]:
  dirs = [Path(p) for p in _core.get_matching_directories(file_pattern=file_pattern, base_dir=str(base_dir))]
  log.info("Got %d directories in %s matching %r", len(dirs), Path(base_dir).resolve(), file_pattern)
  return dirs


def get_matching_dictionaries(
  file_pattern: str = ".*", base_dir: str | Path = "."
) -> list[DictionaryFolder]:
  return [DictionaryFolder(d) for d in get_matching_directories(file_pattern, base_dir)]


def get_recursive_dict_dirs(base_paths: Sequence[str | Path]) -> list[DictionaryFolder]:
  return [
    DictionaryFolder(p)
    for p in _core.get_recursive_dict_dir_paths([str(b) for b in base_paths])
  ]


def make_indic_stardict_tar(
  dict_pattern: str = ".*",
  babylon_binary: str = "/usr/lib/stardict-tools/babylon",
  tar_base_url: str = "",
  github_token: Optional[str] = None,
  overwrite: bool = False,
  base_dir: str | Path = ".",
  release_tag: str = "current",
) -> None:
  """Full build from `.babylon` (or `.ifo`) -> StarDict -> `.tar.gz` -> GitHub Release + `tars.MD`."""
  all_dictionaries = get_matching_dictionaries(".*", base_dir=base_dir)
  dictionaries = get_matching_dictionaries(dict_pattern, base_dir=base_dir)
  token = github_token if github_token and github_token != "NONE" else None
  github_repo = GithubRepo.from_url(tar_base_url, github_token=token)
  release_download_base = github_repo.release_base_download_url(release_tag)
  existing_release_assets = github_repo.get_release_assets(release_tag)
  release_info: Optional[tuple[int, str]] = None

  asset_urls_by_dict: dict[str, str] = {}
  for d in all_dictionaries:
    for asset in existing_release_assets:
      if asset.name.startswith(d.name + "__"):
        asset_urls_by_dict[d.name] = asset.browser_download_url
        break

  log.info("=======================Full build from source to stardict tar (GitHub Releases).")
  list_md_path: Optional[Path] = None

  def _publish_tar(dictionary: DictionaryFolder) -> None:
    nonlocal release_info
    if dictionary.tar_file is None:
      return
    tar_path = dictionary.tar_file
    if token:
      if release_info is None:
        release_info = github_repo.ensure_release(release_tag)
      dl_url = github_repo.upload_release_asset(
        file_path=tar_path,
        file_name_prefix=dictionary.name,
        tag=release_tag,
        existing_assets=existing_release_assets,
        release_info=release_info,
      )
      asset_urls_by_dict[dictionary.name] = dl_url
      tar_path.unlink(missing_ok=True)
    else:
      asset_urls_by_dict[dictionary.name] = f"{release_download_base}/{tar_path.name}"

  for dictionary in dictionaries:
    log.info("Want to make tar file for %s.", dictionary.name)
    if dictionary.babylon_file is not None:
      list_md_path = dictionary.get_output_list_file("tar")
      matches = dictionary.git_dict_file_matches_source(
        github_repo=github_repo,
        source_file=dictionary.babylon_file,
        release_assets=existing_release_assets,
        release_tag=release_tag,
      )
      if not matches or overwrite:
        if "spokensanskrit" not in dictionary.name:
          add_standard_headwords(dictionary.babylon_file)
          dictionary.update_file_vars()
        dictionary.make_stardict_from_babylon_file(babylon_binary)
        ts = github_repo.get_github_update_time(str(dictionary.babylon_file))
        dictionary.make_tar(timestamp=ts)
        _publish_tar(dictionary)
        dictionary.delete_large_intermediate_files()
      else:
        log.info(
          "Tar file for %s in release '%s' is not outdated. Not overwriting.",
          dictionary.name,
          release_tag,
        )
    elif dictionary.ifo_file is not None:
      log.info("No babylon file in %s; using existing .ifo.", dictionary.dir_name)
      list_md_path = dictionary.get_output_list_file("tar")
      matches = dictionary.git_dict_file_matches_source(
        github_repo=github_repo,
        source_file=dictionary.ifo_file,
        release_assets=existing_release_assets,
        release_tag=release_tag,
      )
      if not matches or overwrite:
        ts = github_repo.get_github_update_time(str(dictionary.ifo_file))
        dictionary.make_tar(timestamp=ts)
        _publish_tar(dictionary)
      else:
        log.info(
          "Tar file for %s in release '%s' is not outdated. Not overwriting.",
          dictionary.name,
          release_tag,
        )
    else:
      log.info("No babylon or ifo file in %s - skipping.", dictionary.dir_name)

  if list_md_path is not None:
    write_release_files_list_md(list_md_path, asset_urls_by_dict.values())


def get_per_headword_md_path(
  dest_path: str | Path, word: str, prefix_path_depth: int = 4
) -> Path:
  return Path(
    _core.get_per_headword_md_path(
      str(dest_path), word, prefix_path_depth=prefix_path_depth
    )
  )


def dump_per_headword_markdown_files(
  babylon_path: str | Path,
  dict_name: str,
  dest_path: str | Path,
  headword_pattern: str = ".+",
  prefix_path_depth: int = 4,
  entry_separator: str = "----------",
) -> None:
  _core.dump_per_headword_markdown_files(
    str(babylon_path),
    dict_name,
    str(dest_path),
    headword_pattern=headword_pattern,
    prefix_path_depth=prefix_path_depth,
    entry_separator=entry_separator,
  )


def make_per_headword_md_files(
  source_dir: str | Path = ".", dest_dir: str | Path = "."
) -> None:
  _core.make_per_headword_md_files(source_dir=str(source_dir), dest_dir=str(dest_dir))


def add_standard_headwords_batch(
  dict_pattern: str = ".*",
  overwrite: bool = False,
  base_dir: str | Path = ".",
) -> None:
  _core.add_standard_headwords_batch(
    dict_pattern=dict_pattern, overwrite=overwrite, base_dir=str(base_dir)
  )


def make_stardict_batch(
  dict_pattern: str = ".*",
  babylon_binary: str = "/usr/lib/stardict-tools/babylon",
  overwrite: bool = False,
  base_dir: str | Path = ".",
) -> None:
  _core.make_stardict_batch(
    dict_pattern=dict_pattern,
    babylon_binary=babylon_binary,
    overwrite=overwrite,
    base_dir=str(base_dir),
  )


def make_tars_batch(
  dict_pattern: str = ".*",
  tar_base_url: str = "",
  overwrite: bool = False,
  base_dir: str | Path = ".",
) -> None:
  _core.make_tars_batch(
    dict_pattern=dict_pattern,
    tar_base_url=tar_base_url,
    overwrite=overwrite,
    base_dir=str(base_dir),
  )


def write_tars_list(destination_path: str | Path, url_base: str) -> Path:
  return Path(_core.write_tars_list(str(destination_path), url_base))


def compress_all_dicts(
  input_paths: Iterable[str | Path], destination_path: str | Path
) -> Path:
  return Path(
    _core.compress_all_dicts(
      [str(p) for p in input_paths], str(destination_path)
    )
  )
