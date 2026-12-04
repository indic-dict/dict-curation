"""StarDict tarball creation, atomic extraction, and ``tars.MD`` list helpers.

Ports ``sanskritnlp.dictionary.StardictTar`` and ``stardict_sanskrit.tarProcessor``.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Optional

if TYPE_CHECKING:
    from dict_curation.stardict.github_repo import GithubRepo

log = logging.getLogger(__name__)

FILE_PATTERN_TO_TAR = re.compile(r".*\.ifo|.*\.idx|.*\.dz|.*\.syn|.*LICENSE.*")


def extract_tar_atomically(tar_path: str | Path, destination_path: str | Path) -> None:
    """Extract a ``.tar.gz`` archive into ``destination_path`` safely and atomically.

    - Guards against ZipSlip / path-traversal entries outside ``destination_path``.
    - Writes each extracted file to a sibling temp file and replaces the target
      via ``os.replace`` so already-open file descriptors (e.g. a running
      GoldenDict process) are never truncated in place.
    """
    tar_path = Path(tar_path)
    dest_dir = Path(destination_path).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    log.info("Extracting %s to %s", tar_path, dest_dir)

    with tarfile.open(tar_path, "r:*") as tf:
        for member in tf.getmembers():
            target = (dest_dir / member.name).resolve()
            if target != dest_dir and dest_dir not in target.parents:
                raise OSError(f"Entry is outside of the target dir: {member.name}")

            if member.isdir():
                if target.exists() and not target.is_dir():
                    target.unlink()
                target.mkdir(parents=True, exist_ok=True)
                continue

            if not member.isfile():
                log.warning("Skipping non-regular tar entry: %s", member.name)
                continue

            parent = target.parent
            if parent.exists() and not parent.is_dir():
                parent.unlink()
            parent.mkdir(parents=True, exist_ok=True)

            if target.exists() and target.is_dir():
                shutil.rmtree(target)

            src_stream = tf.extractfile(member)
            if src_stream is None:
                log.warning("Cannot read entry data: %s", member.name)
                continue

            tmp_path: Optional[Path] = None
            try:
                with tempfile.NamedTemporaryFile(
                    dir=parent,
                    prefix=f".{target.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as tmp_f:
                    tmp_path = Path(tmp_f.name)
                    shutil.copyfileobj(src_stream, tmp_f, length=1 << 16)
                file_mode = (member.mode & 0o777) or 0o644
                os.chmod(tmp_path, file_mode)
                os.replace(tmp_path, target)
                tmp_path = None
            finally:
                src_stream.close()
                if tmp_path is not None and tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass


def create_stardict_tar(
    files: Iterable[str | Path],
    dest_tar_path: str | Path,
) -> Path:
    """Create a gzip-compressed tarball with flat basenames (matching ``tar --transform``)."""
    dest = Path(dest_tar_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(dest, "w:gz") as tf:
        for file_path in sorted(Path(p) for p in files):
            tf.add(file_path, arcname=file_path.name)
    return dest


def get_timestamp_from_name(file_name: str) -> Optional[str]:
    """Extract the timestamp segment from ``<dict>__<ts>__<size>MB.tar.gz``."""
    base = file_name.rsplit("/", 1)[-1].split(".", 1)[0]
    parts = base.split("__")
    return parts[1] if len(parts) > 1 else None


def get_dict_id_from_name(file_name: str) -> str:
    """Extract the dictionary ID prefix from ``<dict>__<ts>__<size>MB.tar.gz``."""
    base = file_name.rsplit("/", 1)[-1].split(".", 1)[0]
    return base.split("__")[0]


def write_release_files_list_md(md_path: str | Path, urls: Iterable[str]) -> Path:
    """Write sorted, unique release download URLs with two trailing spaces (Markdown line breaks)."""
    out_path = Path(md_path)
    log.info("Updating release files list at %s", out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    unique_sorted = sorted(set(urls))
    with open(out_path, "w", encoding="utf-8") as fout:
        for url in unique_sorted:
            fout.write(f"{url}  \n")
    return out_path


def write_files_list_md(
    md_path: str | Path,
    url_base: str,
    github_repo: Optional["GithubRepo"] = None,
    ext: str = "tar.gz",
) -> Path:
    """Write ``tars.MD`` combining local archives with already-uploaded GitHub Release assets."""
    from dict_curation.stardict.github_repo import GithubRepo as _GithubRepo

    out_path = Path(md_path)
    log.info("Updating files list at %s", url_base)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    url_base_final = url_base.rstrip("/")

    local_archives = (
        sorted(p.resolve() for p in out_path.parent.iterdir() if p.is_file() and p.name.endswith(ext))
        if out_path.parent.exists()
        else []
    )
    local_dict_ids = {get_dict_id_from_name(p.name) for p in local_archives}

    uploaded_archives: list[str] = []
    if github_repo is not None:
        if ext == "tar.gz":
            uploaded_archives = [
                asset.browser_download_url
                for asset in github_repo.get_release_assets("current")
                if asset.name.endswith(ext)
                and get_dict_id_from_name(asset.name) not in local_dict_ids
            ]
        else:
            uploaded_archives = [
                item["download_url"]
                for item in github_repo.get_content_list(
                    str(out_path.parent.resolve()), extension=ext
                )
                if item.get("download_url")
                and get_dict_id_from_name(item["name"]) not in local_dict_ids
            ]

    if ext == "tar.gz" and "/raw/" in url_base_final:
        org, repo, _ = _GithubRepo.get_github_org_repo_branch(url_base_final + "/")
        local_base = f"https://github.com/{org}/{repo}/releases/download/current"
    else:
        local_base = url_base_final

    local_urls = [f"{local_base}/{p.name}" for p in local_archives]
    return write_release_files_list_md(out_path, local_urls + uploaded_archives)
