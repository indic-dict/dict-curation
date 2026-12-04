"""Command-line interface porting ``stardict_sanskrit.commandInterface``.

Supports all legacy subcommands and camelCase flags so existing shell wrappers,
makefiles, and user invocations work directly without Java/Scala.
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Optional, Sequence

from dict_curation.stardict import builder, installer


def _str_to_bool(value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in ("1", "true", "t", "yes", "y"):
        return True
    if lowered in ("0", "false", "f", "no", "n"):
        return False
    raise argparse.ArgumentTypeError(f"Expected boolean value, got: {value!r}")


def _clean_token(value: Optional[str]) -> Optional[str]:
    if not value or value == "NONE":
        return None
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dict-tools",
        description="Build, package, and install Indic StarDict dictionaries.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_install = sub.add_parser("install", help="Install/update StarDict dictionaries.")
    p_install.add_argument("--destinationPath", "--destination-path", required=True)
    p_install.add_argument(
        "--dictRepoIndexUrl",
        "--dict-repo-index-url",
        default=installer.DEFAULT_INDEX_URL,
    )
    p_install.add_argument("--dictPattern", "--dict-pattern", default=".*")
    p_install.add_argument("--overwrite", type=_str_to_bool, default=False)
    p_install.add_argument("--workers", type=int, default=8)

    p_full = sub.add_parser(
        "makeIndicStardictTar",
        help="Full build: .babylon -> .babylon_final -> StarDict -> .tar.gz -> GitHub Release + tars.MD.",
    )
    p_full.add_argument("--urlBase", "--url-base", required=True)
    p_full.add_argument("--dictPattern", "--dict-pattern", default=".*")
    p_full.add_argument("--babylonBinary", "--babylon-binary", required=True)
    p_full.add_argument("--githubToken", "--github-token", default=None)
    p_full.add_argument("--overwrite", type=_str_to_bool, default=False)
    p_full.add_argument("--baseDir", "--base-dir", default=".")

    p_hw = sub.add_parser(
        "addStandardHeadwords",
        help="Add Devanagari, non-anusvara, OPTITRANS (and IAST/ISO for Sanskrit) headwords.",
    )
    p_hw.add_argument("--dictPattern", "--dict-pattern", default=".*")
    p_hw.add_argument("--overwrite", type=_str_to_bool, default=False)
    p_hw.add_argument("--baseDir", "--base-dir", default=".")

    p_md = sub.add_parser(
        "makePerHeadwordMdFiles", help="Generate per-headword Markdown files."
    )
    p_md.add_argument("--destinationPath", "--destination-path", required=True)
    p_md.add_argument("--sourcePath", "--source-path", required=True)
    p_md.add_argument("--overwrite", type=_str_to_bool, default=False)

    p_tars = sub.add_parser("makeTars", help="Package StarDict directories into .tar.gz.")
    p_tars.add_argument("--urlBase", "--url-base", required=True)
    p_tars.add_argument("--dictPattern", "--dict-pattern", default=".*")
    p_tars.add_argument("--overwrite", type=_str_to_bool, default=False)
    p_tars.add_argument("--baseDir", "--base-dir", default=".")

    p_sd = sub.add_parser("makeStardict", help="Compile .babylon/.babylon_final to StarDict.")
    p_sd.add_argument("--babylonBinary", "--babylon-binary", required=True)
    p_sd.add_argument("--dictPattern", "--dict-pattern", default=".*")
    p_sd.add_argument("--overwrite", type=_str_to_bool, default=False)
    p_sd.add_argument("--baseDir", "--base-dir", default=".")

    p_list = sub.add_parser("writeTarsList", help="Write tars.MD from local/remote archives.")
    p_list.add_argument("--destinationPath", "--destination-path", required=True)
    p_list.add_argument("--urlBase", "--url-base", required=True)
    p_list.add_argument("--overwrite", type=_str_to_bool, default=False)

    p_all = sub.add_parser("compressAllDicts", help="Compress multiple dict directories into one tarball.")
    p_all.add_argument("--destinationPath", "--destination-path", required=True)
    p_all.add_argument("--inputPaths", "--input-paths", required=True)
    p_all.add_argument("--overwrite", type=_str_to_bool, default=False)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    log = logging.getLogger(__name__)
    log.info("Running command: %s", " ".join(sys.argv[1:] if argv is None else argv))

    cmd = args.command
    if cmd == "install":
        summary = installer.install(
            destination=args.destinationPath,
            index_of_indices_url=args.dictRepoIndexUrl,
            dict_filter_regex=args.dictPattern,
            overwrite=args.overwrite,
            max_workers=args.workers,
        )
        return 1 if summary["failed"] and not summary["installed"] and not summary["skipped"] else 0
    if cmd == "makeIndicStardictTar":
        builder.make_indic_stardict_tar(
            dict_pattern=args.dictPattern,
            babylon_binary=args.babylonBinary,
            tar_base_url=args.urlBase,
            github_token=_clean_token(args.githubToken),
            overwrite=args.overwrite,
            base_dir=args.baseDir,
        )
        return 0
    if cmd == "addStandardHeadwords":
        builder.add_standard_headwords_batch(
            dict_pattern=args.dictPattern,
            overwrite=args.overwrite,
            base_dir=args.baseDir,
        )
        return 0
    if cmd == "makePerHeadwordMdFiles":
        builder.make_per_headword_md_files(
            source_dir=args.sourcePath,
            dest_dir=args.destinationPath,
        )
        return 0
    if cmd == "makeTars":
        builder.make_tars_batch(
            dict_pattern=args.dictPattern,
            tar_base_url=args.urlBase,
            overwrite=args.overwrite,
            base_dir=args.baseDir,
        )
        return 0
    if cmd == "makeStardict":
        builder.make_stardict_batch(
            dict_pattern=args.dictPattern,
            babylon_binary=args.babylonBinary,
            overwrite=args.overwrite,
            base_dir=args.baseDir,
        )
        return 0
    if cmd == "writeTarsList":
        builder.write_tars_list(
            destination_path=args.destinationPath,
            url_base=args.urlBase,
        )
        return 0
    if cmd == "compressAllDicts":
        paths = [p.strip() for p in args.inputPaths.split(",") if p.strip()]
        builder.compress_all_dicts(paths, args.destinationPath)
        return 0

    parser.error(f"Unknown command: {cmd}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
