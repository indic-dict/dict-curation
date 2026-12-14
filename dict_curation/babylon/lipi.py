"""Thin Python shell over `dict_curation._core` (plus lazy aksharamukha helpers)."""

import logging
import os
import shutil

from indic_transliteration import sanscript

import dict_curation.babylon
from dict_curation import _core
from dict_curation.babylon import header_helper, language


def transliterate_headword_with_sanscript(
  headwords,
  definition,
  source_script=sanscript.IAST,
  dest_script=sanscript.DEVANAGARI,
  dry_run=False,
):
  return _core.babylon_transliterate_headword_with_sanscript(
    list(headwords), definition, source_script=source_script, dest_script=dest_script
  )


def remove_devanagari_headwords(headwords, definition):
  return _core.babylon_remove_devanagari_headwords(list(headwords), definition)


def add_devanagari_headwords(headwords, definition, source_script, language=None, pre_options=()):
  if language is not None and "urdu" == language.lower() and source_script == sanscript.ISO:
    optitrans_headwords = [sanscript.SCHEMES[sanscript.OPTITRANS].approximate_from_iso_urdu(x) for x in headwords]
    optitrans_headwords += [x.replace("E", "e") for x in optitrans_headwords]
    devanagari_headwords = [sanscript.transliterate(x, _from=sanscript.OPTITRANS, _to=sanscript.DEVANAGARI) for x in optitrans_headwords]
    devanagari_headwords += [x.replace("-", "").replace("\u200d", "") for x in devanagari_headwords]
    optitrans_headwords = [x.replace("{}", "") for x in optitrans_headwords]
    devanagari_headwords = devanagari_headwords + optitrans_headwords
  else:
    import aksharamukha.transliterate

    devanagari_headwords = [
      aksharamukha.transliterate.process(
        src=source_script, tgt="Devanagari", txt=headword, nativize=True, pre_options=list(pre_options)
      )
      for headword in headwords
    ]
  return (list(dict.fromkeys(list(headwords) + devanagari_headwords)), definition)


def add_lazy_anusvaara_headwords(headwords, definition, source_script):
  return _core.babylon_add_lazy_anusvaara_headwords(list(headwords), definition, source_script)


def transliterate_tamil(headwords, definition, dest_script="Devanagari"):
  import aksharamukha.transliterate
  from indic_transliteration import aksharamukha_helper, detect

  new_headwords = []
  transcribed_headwords = []
  for headword in headwords:
    headword_script = detect.detect(headword).lower()
    if headword_script == dest_script.lower():
      continue
    new_headwords.append(headword)
    if headword_script == "tamil":
      for pre_opts in ([], ["TamilTranscribe"], ["TamilTranscribeDialect"]):
        transcribed_headwords.append(
          aksharamukha.transliterate.process(
            src="Tamil", tgt=dest_script, txt=headword, nativize=True, pre_options=pre_opts, post_options=[]
          )
        )
      transcribed_headwords.append(
        aksharamukha_helper.transliterate_tamil(text=headword, dest_script=dest_script)
      )
  new_headwords.extend(transcribed_headwords)
  new_headwords = list(dict.fromkeys(new_headwords))
  definition = aksharamukha_helper.transliterate_tamil(text=definition, dest_script=dest_script)
  definition = f"{'|'.join(new_headwords)}<br>{definition}"
  return (new_headwords, definition)


def process_dir(source_script, dest_script, source_dir, dest_dir=None, pre_options=(), post_options=(), overwrite=False):
  from indic_transliteration import aksharamukha_helper

  script_to_suffix = {"Devanagari": "dev", "ISO": "en"}
  dest_dir_suffix = script_to_suffix[dest_script]
  source_dir = source_dir.rstrip("/")
  if dest_dir is None:
    dest_dir_base = "%s_%s-script" % (os.path.basename(source_dir), dest_dir_suffix)
    dest_dir = os.path.join(os.path.dirname(source_dir), dest_dir_base)

  for subdir in os.listdir(source_dir):
    subdir_path = os.path.join(source_dir, subdir)
    if os.path.isdir(subdir_path):
      dest_dict_name = "%s_%s" % (subdir, dest_dir_suffix)
      source_dict_path = os.path.join(subdir_path, subdir + ".babylon")
      if os.path.exists(source_dict_path):
        dest_path = os.path.join(dest_dir, dest_dict_name, dest_dict_name + ".babylon")
        if not os.path.exists(dest_path) or overwrite:
          if source_script == "Tamil" and "en-head" not in source_dir:
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            shutil.copy(source_dict_path, dest_path)
            dict_curation.babylon.transform(
              file_path=dest_path, transformer=transliterate_tamil, dry_run=False, dest_script=dest_script
            )
          else:
            aksharamukha_helper.convert_file(
              source_path=source_dict_path,
              dest_path=dest_path,
              source_script=source_script,
              dest_script=dest_script,
              pre_options=list(pre_options),
              post_options=list(post_options),
            )
          headers = header_helper.get_headers(dest_path)
          language_pair = language.get_language_pair_string(file_path=dest_path)
          default_headers = header_helper.get_default_headers(dest_path)
          headers["bookname"] = f"{default_headers['bookname']} {language_pair}"
          header_helper.set_headers(dest_path, headers)
        else:
          logging.info("Skipping %s as it exists", dest_path)
      else:
        logging.warning("did not find %s", source_dict_path)
