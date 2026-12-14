pub mod cleaner;
pub mod definitions_helper;
pub mod exporter;
pub mod header_helper;
pub mod headwords_helper;
pub mod language;
pub mod lipi;

use std::fs::{self, File};
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};

use indexmap::IndexMap;
use walkdir::WalkDir;

use crate::{Definition, Result};

/// Collect all `.babylon_final` files followed by `.babylon` files under `dir_path`.
pub fn find_babylon_files(dir_path: &Path) -> Vec<PathBuf> {
  let mut finals = Vec::new();
  let mut plains = Vec::new();
  for entry in WalkDir::new(dir_path).into_iter().filter_map(|e| e.ok()) {
    if !entry.file_type().is_file() {
      continue;
    }
    let path = entry.into_path();
    match path.extension().and_then(|s| s.to_str()) {
      Some("babylon_final") => finals.push(path),
      Some("babylon") => plains.push(path),
      _ => {}
    }
  }
  finals.extend(plains);
  finals
}

/// Write definitions and optional headers to a `.babylon` file.
pub fn dump(
  dest_path: &Path,
  definitions: &[Definition],
  headers: Option<&IndexMap<String, String>>,
) -> Result<()> {
  if let Some(parent) = dest_path.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  let file = File::create(dest_path)?;
  let mut w = BufWriter::new(file);
  if let Some(hdrs) = headers {
    writeln!(w)?;
    for (k, v) in hdrs {
      writeln!(w, "#{k}={v}")?;
    }
    writeln!(w)?;
  }
  for def in definitions {
    writeln!(w, "{}", def.headwords_tuple.join("|"))?;
    writeln!(w, "{}", def.meaning.trim())?;
    writeln!(w)?;
  }
  w.flush()?;
  Ok(())
}

/// Stream-transform entries in a `.babylon` file using `transformer(headwords, definition)`.
pub fn transform_file<F>(file_path: &Path, mut transformer: F, dry_run: bool) -> Result<()>
where
  F: FnMut(&[String], &str) -> Result<(Vec<String>, String)>,
{
  let line_1_index = header_helper::get_non_header_line_1_index(file_path)?;
  let tmp_file_path = PathBuf::from(format!("{}_fixed", file_path.display()));
  let fin = File::open(file_path)?;
  let reader = BufReader::new(fin);
  let mut lines: Vec<String> = Vec::new();
  for line_res in reader.lines() {
    let mut l = line_res?;
    l.push('\n');
    lines.push(l);
  }

  {
    let fout = File::create(&tmp_file_path)?;
    let mut writer = BufWriter::new(fout);
    let mut line_number = 0usize;
    while line_number < lines.len() {
      let dest_line = if line_number >= line_1_index
        && (line_number - line_1_index) % 3 == 0
        && line_number + 1 < lines.len()
      {
        let headwords: Vec<String> = lines[line_number]
          .trim()
          .split('|')
          .map(str::to_string)
          .collect();
        let def_in = lines[line_number + 1].clone();
        let (new_headwords, new_def) = transformer(&headwords, &def_in)?;
        lines[line_number + 1] = if new_def.ends_with('\n') {
          new_def
        } else {
          format!("{new_def}\n")
        };
        let mut joined = new_headwords.join("|");
        if !joined.ends_with('\n') {
          joined.push('\n');
        }
        joined
      } else {
        lines[line_number].clone()
      };
      writer.write_all(dest_line.as_bytes())?;
      if dry_run {
        print!("{dest_line}");
      }
      line_number += 1;
    }
    writer.flush()?;
  }

  if !dry_run {
    fs::remove_file(file_path)?;
    fs::rename(&tmp_file_path, file_path)?;
  }
  Ok(())
}

#[cfg(test)]
mod tests {
  use super::*;
  use tempfile::tempdir;

  #[test]
  fn babylon_dump_headers_definitions_and_headwords_roundtrip() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("stardict-sanskrit").join("sa-head").join("en-entries").join("demo").join("demo.babylon");
    let mut headers = IndexMap::new();
    headers.insert("bookname".to_string(), "demo".to_string());
    header_helper::set_html_headers(&mut headers);

    let defs = vec![
      Definition {
        headwords_tuple: vec!["राम".to_string(), "rAma".to_string()],
        meaning: "Rama".to_string(),
      },
      Definition {
        headwords_tuple: vec!["कृष्ण".to_string()],
        meaning: "Krishna".to_string(),
      },
    ];
    dump(&path, &defs, Some(&headers)).unwrap();

    let got_headers = header_helper::get_headers(&path).unwrap();
    assert_eq!(got_headers.get("bookname").unwrap(), "demo");
    assert_eq!(got_headers.get("sametypesequence").unwrap(), "h");
    assert_eq!(header_helper::get_non_header_line_1_index(&path).unwrap(), 5);

    let got_hw = headwords_helper::get_headwords(&path).unwrap();
    assert_eq!(got_hw, vec!["rAma", "कृष्ण", "राम"]);

    let got_defs = definitions_helper::get_definitions(&path, false).unwrap();
    assert_eq!(got_defs.list.len(), 2);
    assert_eq!(got_defs.map["राम"].meaning, "Rama");

    let pair = language::get_language_pair_string(&path.to_string_lossy(), None, None).unwrap();
    assert_eq!(pair, "(sa-en)");

    language::set_languages(&path, None, None).unwrap();
    let updated = header_helper::get_headers(&path).unwrap();
    assert_eq!(updated.get("bookname").unwrap(), "demo (sa-en)");
  }

  #[test]
  fn cleaner_fix_newlines_and_split_and_lipi() {
    let fixed = cleaner::fix_newlines(vec![
      "a\n".to_string(),
      "line1\n".to_string(),
      "line2\n".to_string(),
      "\n".to_string(),
    ]);
    assert_eq!(fixed, vec!["a\n", "line1<br>line2\n", "\n"]);

    let (hws, def) = lipi::transliterate_headword_with_sanscript(
      &["rāma".to_string()],
      "def",
      "iast",
      "devanagari",
    )
    .unwrap();
    assert_eq!(hws, vec!["राम"]);
    assert_eq!(def, "def");

    let (filtered, _) = lipi::remove_devanagari_headwords(
      &["राम".to_string(), "rAma".to_string()],
      "def",
    );
    assert_eq!(filtered, vec!["rAma"]);

    let (lazy, _) = lipi::add_lazy_anusvaara_headwords(
      &["सङ्कल्प".to_string()],
      "def",
      "devanagari",
    )
    .unwrap();
    assert!(lazy.contains(&"संकल्प".to_string()));
  }
}
