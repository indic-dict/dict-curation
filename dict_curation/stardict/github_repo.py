"""Lightweight stdlib GitHub API client for dictionary Releases and commit timestamps.

Ports ``stardict_sanskrit.GithubRepo`` without external HTTP/JSON libraries,
streams release asset uploads without double-buffering in RAM, and reuses
cached asset listings to avoid redundant GitHub API calls.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from dict_curation.stardict.tar_utils import get_timestamp_from_name

log = logging.getLogger(__name__)

_RAW_URL_RE = re.compile(r".+github\.com/(.+?)/(.+?)/raw/(.+?)/.*")
_RELEASE_URL_RE = re.compile(r".+github\.com/(.+?)/(.+?)/releases/download/([^/]+).*")


@dataclass
class ReleaseAsset:
    id: int
    name: str
    browser_download_url: str
    size: int


class GithubRepo:
    """GitHub Releases, Contents, and Commits API client for a single repository."""

    def __init__(
        self,
        github_org: str,
        github_repo: str,
        github_token: Optional[str] = None,
        branch: Optional[str] = None,
        timeout: int = 300,
    ) -> None:
        self.github_org = github_org
        self.github_repo = github_repo
        self.github_token = github_token if github_token and github_token != "NONE" else None
        self.branch = branch
        self.timeout = timeout
        self._commit_time_cache: dict[tuple[str, Optional[str]], Optional[str]] = {}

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
        m = _RAW_URL_RE.match(url) or _RELEASE_URL_RE.match(url)
        if not m:
            raise ValueError(f"Unrecognized GitHub repo URL format: {url}")
        return m.group(1), m.group(2), m.group(3)

    def release_base_download_url(self, tag: str = "current") -> str:
        return f"https://github.com/{self.github_org}/{self.github_repo}/releases/download/{tag}"

    def _headers(self, content_type: Optional[str] = None) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "dict-curation/1.0",
        }
        if self.github_token:
            headers["Authorization"] = f"Bearer {self.github_token}"
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def _api_request(
        self,
        method: str,
        url: str,
        body: Optional[bytes] = None,
        content_type: str = "application/json",
    ) -> tuple[int, str]:
        headers = self._headers(content_type if body is not None else None)
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            return e.code, err_body

    def _stream_upload(self, url: str, file_path: Path, content_type: str = "application/gzip") -> tuple[int, str]:
        parsed = urllib.parse.urlsplit(url)
        conn_cls = (
            http.client.HTTPSConnection
            if parsed.scheme == "https"
            else http.client.HTTPConnection
        )
        file_size = file_path.stat().st_size
        headers = self._headers(content_type)
        headers["Content-Length"] = str(file_size)
        path_with_query = parsed.path + (f"?{parsed.query}" if parsed.query else "")

        conn = conn_cls(parsed.netloc, timeout=self.timeout)
        try:
            conn.putrequest("POST", path_with_query)
            for k, v in headers.items():
                conn.putheader(k, v)
            conn.endheaders()
            with open(file_path, "rb") as fin:
                while True:
                    chunk = fin.read(1 << 18)
                    if not chunk:
                        break
                    conn.send(chunk)
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, body
        finally:
            conn.close()

    def get_release_by_tag(self, tag: str = "current") -> Optional[tuple[int, str]]:
        encoded_tag = urllib.parse.quote(tag, safe="")
        status, body = self._api_request(
            "GET",
            f"https://api.github.com/repos/{self.github_org}/{self.github_repo}/releases/tags/{encoded_tag}",
        )
        if status == 200:
            data = json.loads(body)
            upload_url = re.sub(r"\{.*", "", data["upload_url"])
            return int(data["id"]), upload_url
        if status == 404:
            return None
        log.error(
            "Failed to fetch release %s for %s/%s (%d): %s",
            tag,
            self.github_org,
            self.github_repo,
            status,
            body,
        )
        return None

    def ensure_release(self, tag: str = "current") -> tuple[int, str]:
        existing = self.get_release_by_tag(tag)
        if existing is not None:
            return existing
        payload = json.dumps(
            {
                "tag_name": tag,
                "name": "Current release",
                "body": "StarDict dictionary tarballs (GitHub Releases)",
                "draft": False,
                "prerelease": False,
            }
        ).encode("utf-8")
        status, body = self._api_request(
            "POST",
            f"https://api.github.com/repos/{self.github_org}/{self.github_repo}/releases",
            body=payload,
        )
        if 200 <= status < 300:
            data = json.loads(body)
            upload_url = re.sub(r"\{.*", "", data["upload_url"])
            return int(data["id"]), upload_url
        raise RuntimeError(
            f"Failed to create release '{tag}' in {self.github_org}/{self.github_repo} ({status}): {body}"
        )

    def get_release_assets(self, tag: str = "current") -> list[ReleaseAsset]:
        release = self.get_release_by_tag(tag)
        if release is None:
            return []
        release_id, _ = release
        assets: list[ReleaseAsset] = []
        page = 1
        while True:
            status, body = self._api_request(
                "GET",
                f"https://api.github.com/repos/{self.github_org}/{self.github_repo}"
                f"/releases/{release_id}/assets?per_page=100&page={page}",
            )
            if status != 200:
                log.error("Failed listing release assets (%d): %s", status, body)
                break
            items = json.loads(body)
            for item in items:
                assets.append(
                    ReleaseAsset(
                        id=int(item["id"]),
                        name=item["name"],
                        browser_download_url=item["browser_download_url"],
                        size=int(item["size"]),
                    )
                )
            if len(items) < 100:
                break
            page += 1
        return assets

    def get_file_name_timestamp_from_github_release(
        self, file_name_prefix: str, tag: str = "current"
    ) -> Optional[str]:
        for asset in self.get_release_assets(tag):
            if asset.name.startswith(file_name_prefix + "__"):
                return get_timestamp_from_name(asset.name)
        return None

    def upload_release_asset(
        self,
        file_path: str | Path,
        file_name_prefix: str,
        tag: str = "current",
        existing_assets: Optional[list[ReleaseAsset]] = None,
        release_info: Optional[tuple[int, str]] = None,
    ) -> str:
        path = Path(file_path)
        _, upload_url_base = release_info if release_info is not None else self.ensure_release(tag)
        assets = existing_assets if existing_assets is not None else self.get_release_assets(tag)
        stale = [
            a
            for a in assets
            if a.name.startswith(file_name_prefix + "__") or a.name == path.name
        ]
        for asset in stale:
            del_status, del_body = self._api_request(
                "DELETE",
                f"https://api.github.com/repos/{self.github_org}/{self.github_repo}"
                f"/releases/assets/{asset.id}",
            )
            if 200 <= del_status < 300:
                log.info("Deleted previous release asset %s (id=%d)", asset.name, asset.id)
                if existing_assets is not None and asset in existing_assets:
                    existing_assets.remove(asset)
            else:
                log.warning(
                    "Could not delete asset %s (%d): %s", asset.name, del_status, del_body
                )

        encoded_name = urllib.parse.quote(path.name, safe="")
        status, body = self._stream_upload(
            f"{upload_url_base}?name={encoded_name}", path, content_type="application/gzip"
        )
        if 200 <= status < 300:
            data = json.loads(body)
            dl_url = data["browser_download_url"]
            if existing_assets is not None:
                existing_assets.append(
                    ReleaseAsset(
                        id=int(data["id"]),
                        name=data["name"],
                        browser_download_url=dl_url,
                        size=int(data.get("size", path.stat().st_size)),
                    )
                )
            log.info("Uploaded release asset %s -> %s", path.name, dl_url)
            return dl_url
        raise RuntimeError(
            f"Failed to upload release asset {path.name} ({status}): {body}"
        )

    def get_git_path(self, file_path: str) -> str:
        normalized = os.path.abspath(file_path).replace("\\", "/")
        return re.sub(rf"^.+/{re.escape(self.github_repo)}/", "", normalized)

    def get_dir_contents(self, dir_path: str) -> list[dict[str, Any]]:
        rel_path = urllib.parse.quote(self.get_git_path(dir_path), safe="/")
        url = (
            f"https://api.github.com/repos/{self.github_org}/{self.github_repo}"
            f"/contents/{rel_path}"
        )
        if self.branch:
            url += f"?ref={urllib.parse.quote(self.branch, safe='')}"
        status, body = self._api_request("GET", url)
        if status == 200:
            data = json.loads(body)
            return data if isinstance(data, list) else [data]
        log.error("Failed getting dir contents for %s (%d): %s", rel_path, status, body)
        return []

    def get_content_list(
        self, tar_dir_file_path: str, extension: str = "tar.gz"
    ) -> list[dict[str, Any]]:
        return [
            item
            for item in self.get_dir_contents(tar_dir_file_path)
            if str(item.get("name", "")).endswith(extension)
        ]

    def get_github_update_time(
        self, file_path: str, branch: Optional[str] = None
    ) -> Optional[str]:
        """Return latest commit author timestamp formatted as ``YYYY-MM-DD_HH-MM-SSZ``.

        Matches ``github4s.domain.Commit.date`` (``commit.author.date``) used
        by the legacy Scala ``GithubRepo.getGithubUpdateTime``.
        """
        rel_path = self.get_git_path(file_path)
        cache_key = (rel_path, branch)
        if cache_key in self._commit_time_cache:
            return self._commit_time_cache[cache_key]

        params = {"path": rel_path, "per_page": "1"}
        if branch:
            params["sha"] = branch
        query = urllib.parse.urlencode(params)
        url = (
            f"https://api.github.com/repos/{self.github_org}/{self.github_repo}"
            f"/commits?{query}"
        )
        status, body = self._api_request("GET", url)
        if status != 200:
            log.error("Failed listing commits for %s (%d): %s", rel_path, status, body)
            self._commit_time_cache[cache_key] = None
            return None
        commits = json.loads(body)
        if not commits:
            self._commit_time_cache[cache_key] = None
            return None
        date_str = commits[0].get("commit", {}).get("author", {}).get("date")
        result = date_str.replace("T", "_").replace(":", "-") if date_str else None
        self._commit_time_cache[cache_key] = result
        return result
