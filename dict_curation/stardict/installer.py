"""Concurrent StarDict dictionary installer.

Ports ``stardict_sanskrit.installer`` with bounded concurrency via
``ThreadPoolExecutor``, HTTP timeouts, timestamp staleness checks, regex
filtering, and atomic tar extraction safe for running GoldenDict instances.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dict_curation.stardict.tar_utils import extract_tar_atomically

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
                dt = datetime.strptime(ts_str, "%Y-%m-%d_%H-%M-%S").replace(
                    tzinfo=timezone.utc
                )
                self.timestamp = dt.timestamp()
            except ValueError:
                self.timestamp = 0.0


def _read_text_with_timeouts(url: str, timeout: int = CONNECT_READ_TIMEOUT_SEC) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme == "file":
        local_path = urllib.request.url2pathname(parsed.path)
        return Path(local_path).read_text(encoding="utf-8")
    if not parsed.scheme:
        return Path(url).read_text(encoding="utf-8")

    req = urllib.request.Request(url, headers={"User-Agent": "dict-curation/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def get_urls_from_index_md(url: str, timeout: int = CONNECT_READ_TIMEOUT_SEC) -> list[str]:
    """Fetch a ``dictionaryIndices.md`` or ``tars.MD`` file and return active URLs."""
    try:
        text = _read_text_with_timeouts(url, timeout=timeout)
    except (OSError, urllib.error.URLError) as exc:
        log.error("Could not get %s: %s", url, exc)
        return []

    urls: list[str] = []
    for raw_line in text.splitlines():
        if raw_line.startswith(("<", "http", "ftp", "file:")):
            cleaned = raw_line.replace("<", "").replace(">", "").strip()
            if cleaned:
                urls.append(cleaned)
    return urls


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


def _recursive_list_files(folder: Path) -> list[Path]:
    if not folder.exists():
        return []
    return [p for p in folder.rglob("*") if p.is_file()]


def _download_to_file(
    url: str, dest_path: Path, timeout: int = DOWNLOAD_TIMEOUT_SEC
) -> None:
    parsed = urllib.parse.urlsplit(url)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if parsed.scheme == "file":
        shutil.copyfile(urllib.request.url2pathname(parsed.path), dest_path)
        return
    if not parsed.scheme:
        shutil.copyfile(url, dest_path)
        return

    req = urllib.request.Request(url, headers={"User-Agent": "dict-curation/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(
        dest_path, "wb"
    ) as fout:
        shutil.copyfileobj(resp, fout, length=1 << 16)


def _install_one(dict_info: DictInfo, overwrite: bool) -> tuple[str, str]:
    dict_folder = Path(dict_info.destination_folder) / dict_info.dict_name
    local_files = _recursive_list_files(dict_folder)
    dict_ifo = next((f for f in local_files if f.name.endswith("ifo")), None)
    does_dict_exist = (
        dict_folder.exists() and len(local_files) >= 3 and dict_ifo is not None
    )
    local_newer = does_dict_exist and (
        dict_info.timestamp == 0.0
        or (dict_ifo is not None and dict_ifo.stat().st_mtime > dict_info.timestamp)
    )
    if not overwrite and local_newer:
        log.info("Skipping pre-existing seemingly newer %s", dict_info.dict_name)
        return ("skipped", dict_info.dict_name)

    tar_dest = dict_folder / dict_info.tar_filename
    dict_folder.mkdir(parents=True, exist_ok=True)
    log.info("Downloading %s", dict_info.dict_tar_url)
    try:
        _download_to_file(dict_info.dict_tar_url, tar_dest)
        extract_tar_atomically(tar_dest, dict_folder)
        return ("installed", dict_info.dict_name)
    except Exception as exc:
        log.error("Failed installing %s from %s: %s", dict_info.dict_name, dict_info.dict_tar_url, exc)
        return ("failed", f"{dict_info.dict_name}: {exc}")
    finally:
        if tar_dest.exists():
            try:
                tar_dest.unlink()
            except OSError:
                pass


def install(
    destination: str,
    index_of_indices_url: str = DEFAULT_INDEX_URL,
    dict_filter_regex: str = ".*",
    overwrite: bool = False,
    max_workers: int = 8,
) -> dict[str, list[str]]:
    """Install/update StarDict dictionaries from an index of ``tars.MD`` feeds."""
    indices = get_urls_from_index_md(index_of_indices_url)
    pattern = re.compile(dict_filter_regex)

    dictionaries: list[DictInfo] = []
    if indices:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(indices))) as pool:
            futures = [pool.submit(DictIndex, idx_url, destination) for idx_url in indices]
            for fut in as_completed(futures):
                dict_index = fut.result()
                for d in dict_index.dictionaries:
                    if pattern.fullmatch(d.dict_name):
                        dictionaries.append(d)

    summary: dict[str, list[str]] = {"installed": [], "skipped": [], "failed": []}
    if not dictionaries:
        log.info("No dictionaries matched pattern %r", dict_filter_regex)
        return summary

    with ThreadPoolExecutor(max_workers=min(max_workers, len(dictionaries))) as pool:
        future_map = {
            pool.submit(_install_one, d, overwrite): d for d in dictionaries
        }
        for fut in as_completed(future_map):
            status, detail = fut.result()
            summary[status].append(detail)

    log.info(
        "Install complete: %d installed, %d skipped, %d failed",
        len(summary["installed"]),
        len(summary["skipped"]),
        len(summary["failed"]),
    )
    if summary["installed"]:
        log.info("Updated dicts: %s", ", ".join(sorted(summary["installed"])))
    if summary["failed"]:
        log.error("Failed dicts: %s", "; ".join(summary["failed"]))
    return summary
