use std::fs::{self, File};
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};

use curation_utils::file_helper;

use crate::babylon::{self, definitions_helper, header_helper, language};
use crate::{DictCurationError, Result};

/// Merge unexpected non-blank separator lines (`index % 3 == 2`) into the preceding definition using `<br>`.
pub fn fix_newlines(mut lines: Vec<String>) -> Vec<String> {
  let mut index = 0usize;
  while index < lines.len() {
    if index % 3 == 2 && !lines[index].trim().is_empty() {
      let extra = lines.remove(index);
      let prev = lines[index - 1].trim().to_string();
      lines[index - 1] = format!("{prev}<br>{extra}");
      continue;
    }
    index += 1;
  }
  lines
}

/// Concatenate sorted `.babylon` segments matching `glob_pattern` under `out_path_dir` into the parent directory.
pub fn join_babylon_segments_in_dir(out_path_dir: &Path, glob_pattern: &str) -> Result<()> {
  let final_dir = out_path_dir.parent().ok_or_else(|| {
    DictCurationError::InvalidInput(format!(
      "No parent directory for {}",
      out_path_dir.display()
    ))
  })?;
  let final_name = format!(
    "{}.babylon",
    final_dir
      .file_name()
      .and_then(|s| s.to_str())
      .unwrap_or("dict")
  );
  let pattern = out_path_dir.join(glob_pattern);
  let pattern_str = pattern.to_string_lossy();
  let mut input_files: Vec<PathBuf> = glob::glob(&pattern_str)
    .map_err(|e| DictCurationError::InvalidInput(e.to_string()))?
    .filter_map(|res| res.ok())
    .collect();
  input_files.sort();
  file_helper::concatenate_files(&input_files, &final_dir.join(final_name), false)?;
  Ok(())
}

/// Split a `.babylon` file into `num_chunks` sibling dictionaries with HTML headers.
pub fn split_to_chunks(input_path: &Path, num_chunks: usize) -> Result<()> {
  if num_chunks == 0 {
    return Err(DictCurationError::InvalidInput(
      "num_chunks must be > 0".to_string(),
    ));
  }
  let defs = definitions_helper::get_definitions(input_path, false)?.list;
  let chunk_size = defs.len() / num_chunks + 1;

  let mut headers = header_helper::get_headers(input_path)?;
  header_helper::set_html_headers(&mut headers);

  let parent_dir = input_path.parent().ok_or_else(|| {
    DictCurationError::InvalidInput(format!("No parent for {}", input_path.display()))
  })?;
  let grand_parent = parent_dir.parent().unwrap_or(parent_dir);
  let dict_name_base = parent_dir
    .file_name()
    .and_then(|s| s.to_str())
    .unwrap_or("dict");

  for (index, chunk) in defs.chunks(chunk_size).enumerate() {
    let dict_name = format!("{dict_name_base}_{}", index + 1);
    let dict_path = grand_parent.join(&dict_name).join(format!("{dict_name}.babylon"));
    let lang_pair = language::get_language_pair_string(&dict_path.to_string_lossy(), None, None)?;
    let mut chunk_headers = headers.clone();
    chunk_headers.insert(
      "bookname".to_string(),
      format!("{dict_name_base} p{} {lang_pair}", index + 1),
    );
    babylon::dump(&dict_path, chunk, Some(&chunk_headers))?;
  }
  Ok(())
}

/// Split a `.babylon` file into one file per headword inside `out_path_dir`.
pub fn split_to_per_headword_babylon_segments(
  file_path: &Path,
  out_path_dir: Option<&Path>,
) -> Result<()> {
  let defs = definitions_helper::get_definitions(file_path, false)?.map;
  let default_dir;
  let target_dir = match out_path_dir {
    Some(d) => d,
    None => {
      let base = file_path
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .replace(".babylon", "");
      default_dir = file_path
        .parent()
        .unwrap_or_else(|| Path::new("."))
        .join(base);
      &default_dir
    }
  };
  for (headword, definition) in defs {
    fs::create_dir_all(target_dir)?;
    let file_name = file_helper::clean_file_name(&format!("{headword}.babylon"));
    let out_path = target_dir.join(file_name);
    let mut w = BufWriter::new(File::create(out_path)?);
    writeln!(w, "{headword}\n{}\n", definition.meaning)?;
    w.flush()?;
  }
  Ok(())
}
