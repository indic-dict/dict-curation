use std::fs::File;
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::Path;

use indexmap::IndexMap;

use crate::babylon::language;
use crate::{DictCurationError, Result};

/// Read `#key=value` headers at the top of a `.babylon` file.
pub fn get_headers(file_path: &Path) -> Result<IndexMap<String, String>> {
  let file = File::open(file_path)?;
  let mut reader = BufReader::new(file);
  let mut headers = IndexMap::new();
  let mut first_line = String::new();
  let n = reader.read_line(&mut first_line)?;
  if n == 0 || !first_line.trim().is_empty() {
    // A dict without headers (or empty file)
    return Ok(headers);
  }
  let mut line = String::new();
  loop {
    line.clear();
    if reader.read_line(&mut line)? == 0 {
      break;
    }
    let trimmed = line.trim();
    if !headers.is_empty() && !trimmed.starts_with('#') {
      if !trimmed.is_empty() {
        return Err(DictCurationError::Message(format!(
          "Expected blank line after headers in {}, got {trimmed:?}",
          file_path.display()
        )));
      }
      return Ok(headers);
    }
    if let Some(rest) = trimmed.strip_prefix('#') {
      if let Some((key, value)) = rest.split_once('=') {
        headers.insert(key.to_string(), value.to_string());
      }
    }
  }
  Ok(headers)
}

/// Replace headers at the top of a `.babylon` file, preserving the body.
pub fn set_headers(file_path: &Path, headers: &IndexMap<String, String>) -> Result<()> {
  let content = std::fs::read_to_string(file_path)?;
  let body_lines: Vec<&str> = content
    .split_inclusive('\n')
    .skip_while(|line| line.trim().is_empty() || line.starts_with('#'))
    .collect();

  let fout = File::create(file_path)?;
  let mut writer = BufWriter::new(fout);
  if !headers.is_empty() {
    writeln!(writer)?;
    for (k, v) in headers {
      writeln!(writer, "#{k}={v}")?;
    }
    writeln!(writer)?;
  }
  for line in body_lines {
    writer.write_all(line.as_bytes())?;
  }
  writer.flush()?;
  Ok(())
}

/// Populate standard HTML Babylon headers (`sametypesequence=h`, `stripmethod=keep`).
pub fn set_html_headers(headers: &mut IndexMap<String, String>) {
  headers.insert("sametypesequence".to_string(), "h".to_string());
  headers.insert("stripmethod".to_string(), "keep".to_string());
}

/// Build default headers for `file_path` including deduced language pair.
pub fn get_default_headers(file_path: &Path) -> Result<IndexMap<String, String>> {
  let mut headers = IndexMap::new();
  let base_name = file_path
    .file_name()
    .and_then(|s| s.to_str())
    .unwrap_or("");
  let stripped = match base_name.find(".babylon") {
    Some(idx) => &base_name[..idx],
    None => base_name,
  };
  let pair = language::get_language_pair_string(&file_path.to_string_lossy(), None, None)?;
  headers.insert("bookname".to_string(), format!("{stripped} {pair}"));
  set_html_headers(&mut headers);
  Ok(headers)
}

/// Return the 0-based line index where entry #1 starts.
pub fn get_non_header_line_1_index(file_path: &Path) -> Result<usize> {
  let headers = get_headers(file_path)?;
  if headers.is_empty() {
    Ok(1)
  } else {
    Ok(headers.len() + 2)
  }
}
