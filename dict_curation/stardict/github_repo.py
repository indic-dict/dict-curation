"""Thin Python shell over `dict_curation._core` for GitHub Releases and Commits API."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from dict_curation import _core

ReleaseAsset = _core.ReleaseAsset


class GithubRepo:
  """GitHub Releases, Contents, and Commits API client backed by `dict_curation._core.GithubRepo`."""

  def __init__(
    self,
    github_org: str,
    github_repo: str,
    github_token: Optional[str] = None,
    branch: Optional[str] = None,
    timeout: int = 300,
  ) -> None:
    self._rust = _core.GithubRepo(
      github_org,
      github_repo,
      github_token=github_token,
      branch=branch,
      timeout=timeout,
    )

  @property
  def github_org(self) -> str:
    return self._rust.github_org

  @property
  def github_repo(self) -> str:
    return self._rust.github_repo

  @property
  def github_token(self) -> Optional[str]:
    return self._rust.github_token

  @property
  def branch(self) -> Optional[str]:
    return self._rust.branch

  @property
  def timeout(self) -> int:
    return self._rust.timeout

  @classmethod
  def from_url(cls, url: str, github_token: Optional[str] = None) -> "GithubRepo":
    org, repo, branch = cls.get_github_org_repo_branch(url)
    return cls(
      github_org=org,
      github_repo=repo,
      branch=branch,
      github_token=github_token,
    )

  @staticmethod
  def get_github_org_repo_branch(url: str) -> tuple[str, str, str]:
    return _core.GithubRepo.get_github_org_repo_branch(url)

  def release_base_download_url(self, tag: str = "current") -> str:
    return self._rust.release_base_download_url(tag)

  def get_release_by_tag(self, tag: str = "current") -> Optional[tuple[int, str]]:
    return self._rust.get_release_by_tag(tag)

  def ensure_release(self, tag: str = "current") -> tuple[int, str]:
    return self._rust.ensure_release(tag)

  def get_release_assets(self, tag: str = "current") -> list[ReleaseAsset]:
    return self._rust.get_release_assets(tag)

  def get_file_name_timestamp_from_github_release(
    self, file_name_prefix: str, tag: str = "current"
  ) -> Optional[str]:
    return self._rust.get_file_name_timestamp_from_github_release(file_name_prefix, tag)

  def upload_release_asset(
    self,
    file_path: str | Path,
    file_name_prefix: str,
    tag: str = "current",
    existing_assets: Optional[list[ReleaseAsset]] = None,
    release_info: Optional[tuple[int, str]] = None,
  ) -> str:
    return self._rust.upload_release_asset(
      str(file_path),
      file_name_prefix,
      tag=tag,
      existing_assets=existing_assets,
      release_info=release_info,
    )

  def get_git_path(self, file_path: str) -> str:
    return self._rust.get_git_path(file_path)

  def get_dir_contents(self, dir_path: str) -> list[dict[str, Any]]:
    return json.loads(self._rust.get_dir_contents_json(dir_path))

  def get_content_list(
    self, tar_dir_file_path: str, extension: str = "tar.gz"
  ) -> list[dict[str, Any]]:
    return json.loads(self._rust.get_content_list_json(tar_dir_file_path, extension))

  def get_github_update_time(
    self, file_path: str, branch: Optional[str] = None
  ) -> Optional[str]:
    return self._rust.get_github_update_time(file_path, branch=branch)
