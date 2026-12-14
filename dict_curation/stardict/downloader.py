"""Legacy StarDict downloader delegating HTTP/tar operations to `dict_curation._core`."""

import logging
import os
import re
import shutil

from dict_curation import _core

logging.basicConfig(
  level=logging.DEBUG,
  format="%(levelname)s:%(asctime)s:%(module)s:%(lineno)d %(message)s",
)

index_indexorum = "https://raw.githubusercontent.com/indic-dict/stardict-index/master/dictionaryIndices.md"


def dlfile(url, dir, overwrite=True):
  os.makedirs(dir, exist_ok=True)
  logging.info("Downloading %s to %s", url, dir)
  localpath = os.path.join(dir, os.path.basename(url))
  if not overwrite and os.path.isfile(localpath):
    logging.info("skipped %s as it already exists", localpath)
    return localpath
  try:
    _core.download_to_file(url, localpath)
  except Exception as e:
    logging.info("Download error for %s: %s", url, e)
  return localpath


def get_url_list(indexURL, verbose=False):
  if verbose:
    logging.info("Processing index %s", indexURL)
  return _core.get_urls_from_index_md(indexURL)


def download_extract(dict_URL, tgz_download_directory, dict_dest_dir, overwrite):
  try:
    localpath = dlfile(dict_URL, tgz_download_directory, overwrite)
    dictfilename = os.path.basename(dict_URL)
    sub_dirname = dictfilename[:-8].split("__")[0]
    full_path = os.path.join(dict_dest_dir, sub_dirname)
    if os.path.exists(os.path.join(full_path, f"{sub_dirname}.ifo")) and not overwrite:
      logging.info("Skipping extract %s to %s", dict_URL, full_path)
      return
    logging.info("extract %s to %s", dict_URL, full_path)
    _core.extract_tar_atomically(localpath, full_path)
  except Exception as e:
    logging.error("Failed with %s - %s.", dict_URL, e)


def download_dictionaries(
  tgz_download_directory,
  dict_extract_dir,
  indexes=None,
  maxcount=1,
  overwrite=False,
  verbose=False,
):
  if indexes is None:
    logging.info("Getting index_indexorum")
    indexes = get_url_list(index_indexorum)
  count = 0
  for index in indexes:
    if verbose:
      logging.info("============================================")
      logging.info("Processing index %s", index)
    dictlist = get_url_list(index, verbose=True)
    for adict in dictlist:
      final_dir = re.sub(r"https?://[^/]+/", f"{dict_extract_dir}/", adict)
      final_dir = re.sub(r"/raw/gh-pages/", "/", final_dir)
      final_dir = re.sub(r"/tars/", "/", final_dir)
      final_dir = os.path.dirname(final_dir)
      download_extract(adict, tgz_download_directory, final_dir, overwrite)
      count += 1
      if count == -1:
        continue
      if count == maxcount:
        return
    if verbose:
      logging.info("============================================")


def get_dict_list(base, listOfIndexes, verbose=False):
  masterlist = []
  for indexUrl in listOfIndexes:
    fullIndexPath = base + indexUrl
    if verbose:
      logging.info("============================================")
      logging.info("Processing index %s", fullIndexPath)
    dictlist = get_url_list(fullIndexPath, verbose=True)
    masterlist.extend(dictlist)
    return masterlist


def set_dir():
  tmp_dir = "./sdcard/Download/dicttars"
  dict_dir = "./sdcard/dictdata/"
  return (tmp_dir, dict_dir)


if __name__ == "__main__":
  import argparse

  parser = argparse.ArgumentParser()
  parser.add_argument("--remove_old", help="Remove all old dicts - including obsolete ones.")
  parser.add_argument("--overwrite", help="overwrite existing dicts")
  args = parser.parse_args()

  dict_dir = "/opt/dicts/stardict"
  tmp_dir = os.path.join(dict_dir, "tmp")
  if os.path.exists(dict_dir) and args.remove_old:
    logging.warning("Removing preexisting files in destination. Press any key to continue, or Ctrl C to exit.")
    input()
    shutil.rmtree(dict_dir, ignore_errors=True)
  download_dictionaries(
    tmp_dir, dict_dir, indexes=None, maxcount=-1, overwrite=bool(args.overwrite), verbose=True
  )
