"""Thin Python shell over `dict_curation._core` for Babylon cleanup and splitting."""

from dict_curation import _core


def fix_newlines(lines):
  return _core.babylon_fix_newlines(list(lines))


def join_babylon_segments_in_dir(out_path_dir, glob_pattern="**/*.babylon"):
  _core.babylon_join_segments_in_dir(str(out_path_dir), glob_pattern=glob_pattern)


def split_to_chunks(input_path, num_chunks):
  _core.babylon_split_to_chunks(str(input_path), num_chunks)


def split_to_per_headword_babylon_segements(file_path, out_path_dir=None):
  _core.babylon_split_to_per_headword_segments(
    str(file_path), out_path_dir=str(out_path_dir) if out_path_dir is not None else None
  )
