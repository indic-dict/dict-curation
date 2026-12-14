use std::fs::{self, File};
use std::io::{BufWriter, Write};
use std::path::Path;

use crate::babylon::{definitions_helper, headwords_helper};
use crate::Result;

/// Write sorted unique headwords from `in_path` (one per line) to `out_path`.
pub fn dump_headwords_file(in_path: &Path, out_path: &Path) -> Result<()> {
  let headwords = headwords_helper::get_headwords(in_path)?;
  if let Some(parent) = out_path.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  let mut w = BufWriter::new(File::create(out_path)?);
  for hw in headwords {
    writeln!(w, "{hw}")?;
  }
  w.flush()?;
  Ok(())
}

/// Write meanings from `in_path` (one per line) to `out_path`.
pub fn dump_definitions_file(in_path: &Path, out_path: &Path) -> Result<()> {
  let defs = definitions_helper::get_definitions(in_path, false)?;
  if let Some(parent) = out_path.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  let mut w = BufWriter::new(File::create(out_path)?);
  for def in defs.map.values() {
    writeln!(w, "{}", def.meaning)?;
  }
  w.flush()?;
  Ok(())
}
