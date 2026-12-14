use std::collections::BTreeSet;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::Path;

use crate::Result;

/// Return sorted unique non-empty headwords from a `.babylon` file.
pub fn get_headwords(in_path: &Path) -> Result<Vec<String>> {
  let file = File::open(in_path)?;
  let reader = BufReader::new(file);
  let mut headwords = BTreeSet::new();
  let mut in_header = true;
  let mut body_index = 0usize;
  for line_res in reader.lines() {
    let line = line_res?;
    if in_header {
      if line.trim().is_empty() || line.starts_with('#') {
        continue;
      }
      in_header = false;
    }
    if body_index % 3 == 0 {
      for hw in line.trim().split('|') {
        if !hw.is_empty() {
          headwords.insert(hw.to_string());
        }
      }
    }
    body_index += 1;
  }
  Ok(headwords.into_iter().collect())
}
