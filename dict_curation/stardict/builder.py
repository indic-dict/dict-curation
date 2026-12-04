"""End-to-end StarDict build, packaging, release upload, and Markdown export pipeline.

Ports ``stardict_sanskrit.BatchProcessor``, ``batchProcessor``,
``DictionaryFolder``, ``BabylonDictionary.dumpPerHeadwordMarkdownFiles``, and
``sanskritnlp.dictionary.mdTools``.
"""

from __future__ import annotations

import logging
import re
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional, Sequence

from dict_curation.stardict.github_repo import GithubRepo, ReleaseAsset
from dict_curation.stardict.headwords import add_standard_headwords
from dict_curation.stardict.tar_utils import (
    FILE_PATTERN_TO_TAR,
    create_stardict_tar,
    get_timestamp_from_name,
    write_files_list_md,
    write_release_files_list_md,
)

log = logging.getLogger(__name__)

MAX_INTERMEDIATE_BABYLON_FINAL_BYTES = 99_000_000


class DictionaryFolder:
    """Represents a single dictionary directory containing ``<name>.babylon`` and build outputs."""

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
        bab = self.dir_path / f"{self.dir_name}.babylon"
        self.babylon_file = bab if bab.is_file() else None

        bab_final = self.dir_path / f"{self.dir_name}.babylon_final"
        self.babylon_final_file = bab_final if bab_final.is_file() else None

        self.ifo_file = None
        self.dict_file = None
        self.dict_dz_file = None
        if self.dir_path.is_dir():
            for child in self.dir_path.iterdir():
                if not child.is_file():
                    continue
                if child.name.endswith(".ifo") and self.ifo_file is None:
                    self.ifo_file = child
                elif child.name == f"{self.dir_name}.dict":
                    self.dict_file = child
                elif child.name.endswith(".dict.dz") and self.dict_dz_file is None:
                    self.dict_dz_file = child

        tar_dir = self.get_output_dir("tar")
        self.tar_file = None
        if tar_dir.is_dir():
            tar_re = re.compile(rf"^{re.escape(self.dir_name)}.*\.tar\.gz$")
            for child in sorted(tar_dir.iterdir()):
                if child.is_file() and tar_re.match(child.name):
                    self.tar_file = child
                    break

    def babylon_final_newer_than_babylon(self) -> bool:
        bab_final = self.dir_path / f"{self.dir_name}.babylon_final"
        if bab_final.is_file():
            self.babylon_final_file = bab_final
        return (
            self.babylon_final_file is not None
            and self.babylon_file is not None
            and self.babylon_final_file.stat().st_mtime >= self.babylon_file.stat().st_mtime
        )

    def get_final_babylon_file(self) -> Optional[Path]:
        bab_final = self.dir_path / f"{self.dir_name}.babylon_final"
        if bab_final.is_file():
            self.babylon_final_file = bab_final
            return bab_final
        return self.babylon_file

    def get_output_dir(self, output_type: str = "tar") -> Path:
        return self.dir_path.parent / f"{output_type}s"

    def get_output_list_file(self, output_type: str = "tar") -> Path:
        return self.get_output_dir(output_type) / f"{output_type}s.MD"

    def get_local_timestamp_string(self) -> str:
        ref = self.get_final_babylon_file() or self.ifo_file
        if ref is None:
            return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        return datetime.fromtimestamp(ref.stat().st_mtime).strftime("%Y-%m-%d_%H-%M-%S")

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
        log.debug(
            "source_ts=%s, remote_ts=%s, source_file=%s", source_ts, remote_ts, src
        )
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
        proc = subprocess.run(
            [babylon_binary, str(bab_file)],
            cwd=str(self.dir_path),
            capture_output=True,
            text=True,
        )
        if proc.stdout:
            log.info("stdout excerpt:\n%s", proc.stdout[:2000])
        if proc.stderr:
            log.info("stderr excerpt:\n%s", proc.stderr[:2000])
        if proc.returncode != 0:
            log.warning(
                "%s exited with code %d on %s", babylon_binary, proc.returncode, bab_file
            )

        dict_path = self.dir_path / f"{self.dir_name}.dict"
        if dict_path.is_file():
            subprocess.run(["dictzip", str(dict_path)], check=False)

        self.update_file_vars()

    def make_tar(
        self,
        file_pattern: re.Pattern[str] = FILE_PATTERN_TO_TAR,
        timestamp: Optional[str] = None,
    ) -> Optional[Path]:
        tar_dir = self.get_output_dir("tar")
        if tar_dir.is_dir():
            old_re = re.compile(rf"^{re.escape(self.dir_name)}__.*\.tar\.gz$")
            for child in tar_dir.iterdir():
                if child.is_file() and old_re.match(child.name):
                    log.info("Deleting %s", child)
                    child.unlink()

        files_to_compress = [
            p
            for p in sorted(self.dir_path.iterdir())
            if p.is_file() and file_pattern.fullmatch(str(p))
        ]
        if not files_to_compress:
            log.warning("No StarDict files matching pattern in %s", self.dir_path)
            return None

        target_tar = tar_dir / self.get_expected_final_file_name(
            size_mb_str="unk", timestamp=timestamp, ext="tar.gz"
        )
        log.info("Creating tarball %s (%d files)", target_tar, len(files_to_compress))
        create_stardict_tar(files_to_compress, target_tar)

        size_mb = target_tar.stat().st_size // (1024 * 1024)
        final_tar = tar_dir / self.get_expected_final_file_name(
            size_mb_str=str(size_mb), timestamp=timestamp, ext="tar.gz"
        )
        target_tar.rename(final_tar)
        log.info("Renamed %s -> %s", target_tar.name, final_tar.name)
        self.update_file_vars()
        return final_tar

    def delete_large_intermediate_files(
        self, max_bytes: int = MAX_INTERMEDIATE_BABYLON_FINAL_BYTES
    ) -> None:
        bab_file = self.get_final_babylon_file()
        if (
            bab_file is not None
            and bab_file.name.endswith("babylon_final")
            and bab_file.stat().st_size > max_bytes
        ):
            size = bab_file.stat().st_size
            bab_file.unlink()
            log.warning("Deleted large final babylon file %s (%d bytes)", bab_file, size)
            self.babylon_final_file = None


def get_matching_directories(
    file_pattern: str = ".*", base_dir: str | Path = "."
) -> list[Path]:
    base = Path(base_dir).resolve()
    pat = re.compile(rf"(?:.*/)?{file_pattern}")
    dirs = [
        d
        for d in sorted(base.iterdir())
        if d.is_dir() and pat.fullmatch(d.name) and d.name != "tars"
    ]
    log.info("Got %d directories in %s matching %r", len(dirs), base, file_pattern)
    return dirs


def get_matching_dictionaries(
    file_pattern: str = ".*", base_dir: str | Path = "."
) -> list[DictionaryFolder]:
    return [DictionaryFolder(d) for d in get_matching_directories(file_pattern, base_dir)]


def get_recursive_dict_dirs(base_paths: Sequence[str | Path]) -> list[DictionaryFolder]:
    seen: set[Path] = set()
    folders: list[DictionaryFolder] = []
    for base in base_paths:
        for p in sorted(Path(base).rglob("*")):
            if p.is_file() and (
                p.name.endswith(".babylon") or p.name.endswith(".babylon_final")
            ):
                parent = p.parent.resolve()
                if parent not in seen:
                    seen.add(parent)
                    folders.append(DictionaryFolder(parent))
    return folders


def make_indic_stardict_tar(
    dict_pattern: str = ".*",
    babylon_binary: str = "/usr/lib/stardict-tools/babylon",
    tar_base_url: str = "",
    github_token: Optional[str] = None,
    overwrite: bool = False,
    base_dir: str | Path = ".",
    release_tag: str = "current",
) -> None:
    """Full build from ``.babylon`` (or ``.ifo``) -> StarDict -> ``.tar.gz`` -> GitHub Release + ``tars.MD``."""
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
    """Prefix-tree Markdown path matching ``sanskritnlp.dictionary.mdTools.getFilePath``."""
    out = Path(dest_path)
    for i in range(prefix_path_depth):
        if len(word) > i:
            out = out / word[: i + 1]
    truncated = word[:51] if len(word) > 50 else word
    return out / f"{truncated}.md"


def dump_per_headword_markdown_files(
    babylon_path: str | Path,
    dict_name: str,
    dest_path: str | Path,
    headword_pattern: str = ".+",
    prefix_path_depth: int = 4,
    entry_separator: str = "----------",
) -> None:
    """Dump per-headword Markdown files + ``_index.md`` for a Babylon dictionary."""
    pat = re.compile(headword_pattern)
    word_to_meanings: dict[str, list[str]] = defaultdict(list)

    with open(babylon_path, "r", encoding="utf-8") as fin:
        lines_iter = (line.rstrip("\r\n") for line in fin)
        # Skip header lines
        first_body: Optional[str] = None
        for line in lines_iter:
            if not (line.startswith("#") or not line.strip()):
                first_body = line
                break

        def consume(hw_line: str) -> bool:
            if not hw_line.strip():
                return False
            meaning = next(lines_iter, None)
            if meaning is None:
                return False
            next(lines_iter, None)  # blank separator
            for hw in hw_line.split("|"):
                if hw and pat.fullmatch(hw):
                    word_to_meanings[hw].append(meaning)
            return True

        if first_body is not None and consume(first_body):
            for hw_line in lines_iter:
                if not consume(hw_line):
                    break

    dest_root = Path(dest_path)
    dest_root.mkdir(parents=True, exist_ok=True)
    for word, meanings in word_to_meanings.items():
        md_file = get_per_headword_md_path(dest_root, word, prefix_path_depth)
        md_file.parent.mkdir(parents=True, exist_ok=True)
        with open(md_file, "w", encoding="utf-8") as fout:
            fout.write(f'---\nheadword: "{word}"\n---\n\n\n')
            for meaning in meanings:
                fout.write(f"{meaning}\n{entry_separator}\n")

    index_file = dest_root / "_index.md"
    index_file.write_text(
        f"dictName={dict_name}\n\nstringsDefined = {len(word_to_meanings)}\n",
        encoding="utf-8",
    )


def make_per_headword_md_files(
    source_dir: str | Path = ".", dest_dir: str | Path = "."
) -> None:
    src_root = Path(source_dir).resolve()
    dst_root = Path(dest_dir).resolve()
    for dictionary in get_recursive_dict_dirs([src_root]):
        if dictionary.babylon_file is None:
            log.info("No babylon file in %s - skipping.", dictionary.dir_name)
            continue
        rel = dictionary.dir_path.relative_to(src_root)
        dump_per_headword_markdown_files(
            babylon_path=dictionary.babylon_file,
            dict_name=dictionary.name,
            dest_path=dst_root / rel,
        )


def add_standard_headwords_batch(
    dict_pattern: str = ".*",
    overwrite: bool = False,
    base_dir: str | Path = ".",
) -> None:
    for dictionary in get_matching_dictionaries(dict_pattern, base_dir=base_dir):
        if dictionary.babylon_file is None:
            continue
        if "spokensanskrit" in dictionary.name:
            log.info("Skipping spokensanskrit dictionary %s", dictionary.name)
            continue
        if overwrite or not dictionary.babylon_final_newer_than_babylon():
            add_standard_headwords(dictionary.babylon_file)


def make_stardict_batch(
    dict_pattern: str = ".*",
    babylon_binary: str = "/usr/lib/stardict-tools/babylon",
    overwrite: bool = False,
    base_dir: str | Path = ".",
) -> None:
    for dictionary in get_matching_dictionaries(dict_pattern, base_dir=base_dir):
        if dictionary.babylon_file is None:
            continue
        if overwrite or dictionary.ifo_file is None:
            dictionary.make_stardict_from_babylon_file(babylon_binary)


def make_tars_batch(
    dict_pattern: str = ".*",
    tar_base_url: str = "",
    overwrite: bool = False,
    base_dir: str | Path = ".",
) -> None:
    list_md_path: Optional[Path] = None
    for dictionary in get_matching_dictionaries(dict_pattern, base_dir=base_dir):
        if dictionary.ifo_file is None:
            continue
        list_md_path = dictionary.get_output_list_file("tar")
        if overwrite or dictionary.tar_file is None:
            dictionary.make_tar()
    if list_md_path is not None and tar_base_url:
        write_files_list_md(list_md_path, url_base=tar_base_url, ext="tar.gz")


def write_tars_list(destination_path: str | Path, url_base: str) -> Path:
    return write_files_list_md(destination_path, url_base=url_base, ext="tar.gz")


def compress_all_dicts(
    input_paths: Iterable[str | Path], destination_path: str | Path
) -> Path:
    """Create a single archive containing all ``.tar.gz`` or StarDict files under ``input_paths``."""
    import tarfile

    dest = Path(destination_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(dest, "w:gz") as tf:
        for base in input_paths:
            base_path = Path(base).resolve()
            for p in sorted(base_path.rglob("*")):
                if p.is_file() and (
                    p.name.endswith(".tar.gz") or FILE_PATTERN_TO_TAR.fullmatch(str(p))
                ):
                    if p.resolve() == dest.resolve():
                        continue
                    tf.add(p, arcname=str(p.relative_to(base_path)))
    return dest
