use std::fs::{self, File};
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::Path;

use crate::{DictCurationError, Result};

/// Import a 2-column CSV/TSV (skipping `#` comments) into a `.babylon` file,
/// adding Devanagari and non-lazy-anusvara headword variants.
pub fn import_2col_dict(
  source_file_path: &Path,
  dest_file_path: &Path,
  delimiter: u8,
) -> Result<()> {
  if let Some(parent) = dest_file_path.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  let fin = File::open(source_file_path)?;
  let reader = BufReader::new(fin);
  let mut decommented = String::new();
  for line_res in reader.lines() {
    let line = line_res?;
    let raw = line.split('#').next().unwrap_or("").trim();
    if !raw.is_empty() && !line.is_empty() {
      decommented.push_str(&line);
      decommented.push('\n');
    }
  }

  let mut csv_reader = csv::ReaderBuilder::new()
    .has_headers(false)
    .delimiter(delimiter)
    .from_reader(decommented.as_bytes());

  let mut writer = BufWriter::new(File::create(dest_file_path)?);
  for rec_res in csv_reader.records() {
    let rec = rec_res?;
    if rec.len() < 2 {
      return Err(DictCurationError::InvalidInput(format!(
        "Expected at least 2 columns in {}",
        source_file_path.display()
      )));
    }
    let hw0 = rec[0].to_string();
    let mut headwords = vec![hw0.clone()];
    let source_script = sanscript::detect(&hw0).as_str();
    let headword_dev = if source_script != "devanagari" {
      let dev = sanscript::transliterate_named(&hw0, source_script, "devanagari")
        .unwrap_or_else(|| hw0.clone());
      headwords.push(dev.clone());
      dev
    } else {
      hw0
    };
    let headword_dev_non_lazy = sanscript::fix_lazy_anusvaara(&headword_dev, false, true, true);
    if headword_dev_non_lazy != headword_dev {
      headwords.push(headword_dev_non_lazy);
    }
    let meaning = rec[1].replace('\n', "<br>");
    writeln!(writer, "{}\n{}\n", headwords.join("|"), meaning)?;
  }
  writer.flush()?;
  Ok(())
}

#[cfg(test)]
mod tests {
  use super::*;
  use tempfile::tempdir;

  #[test]
  fn import_2col_csv_adds_devanagari_and_non_lazy() {
    let dir = tempdir().unwrap();
    let src = dir.path().join("in.csv");
    let dst = dir.path().join("out.babylon");
    fs::write(&src, "# comment\nsaMkalpa,\"meaning 1\nline 2\"\n").unwrap();
    import_2col_dict(&src, &dst, b',').unwrap();
    let out = fs::read_to_string(&dst).unwrap();
    assert!(out.contains("saMkalpa|संकल्प|सङ्कल्प\nmeaning 1<br>line 2\n"));
  }
}
