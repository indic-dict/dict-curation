use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};

use indexmap::IndexSet;
use regex::Regex;

use crate::{DictCurationError, Result};

const LAT_PATH_MARKERS: &[&str] = &["sa-head", "sanskrit-kAvya", "sanskrit-vyAkaraNa"];

fn script_priority(scheme: &str) -> u8 {
  match scheme {
    "gurmukhi" => 0,
    "oriya" => 1,
    "kannada" => 2,
    "telugu" => 3,
    "malayalam" => 4,
    "gujarati" => 5,
    "devanagari" => 6,
    "bengali" => 7,
    "assamese" => 8,
    "sinhala" => 9,
    _ => 255,
  }
}

fn block_to_scheme(block: u32) -> Option<&'static str> {
  match block {
    0 => Some("devanagari"),
    1 => Some("bengali"),
    2 => Some("gurmukhi"),
    3 => Some("gujarati"),
    4 => Some("oriya"),
    6 => Some("telugu"),
    7 => Some("kannada"),
    8 => Some("malayalam"),
    9 => Some("sinhala"),
    _ => None,
  }
}

/// Detect dominant Indic script among the 10 supported Brahmic scripts.
pub fn detect_indic_script(word: &str) -> Option<&'static str> {
  if word.is_empty() || word.is_ascii() {
    return None;
  }
  let mut counts: HashMap<&'static str, usize> = HashMap::new();
  let mut has_assamese_marker = false;
  for ch in word.chars() {
    let o = ch as u32;
    if !(0x0900..=0x0DFF).contains(&o) {
      continue;
    }
    let block = (o - 0x0900) >> 7;
    if let Some(scheme) = block_to_scheme(block) {
      if ch == '\u{09f0}' || ch == '\u{09f1}' {
        has_assamese_marker = true;
      }
      *counts.entry(scheme).or_insert(0) += 1;
    }
  }
  if counts.is_empty() {
    return None;
  }
  if has_assamese_marker {
    if let Some(bengali_count) = counts.remove("bengali") {
      *counts.entry("assamese").or_insert(0) += bengali_count;
    }
  }
  counts
    .into_iter()
    .max_by(|(sa, ca), (sb, cb)| {
      ca.cmp(cb)
        .then_with(|| script_priority(sb).cmp(&script_priority(sa)))
    })
    .map(|(s, _)| s)
}

/// Replace Devanagari anusvara `ं` with homorganic nasal before varga consonants or word-end.
pub fn get_non_anusvara_variant(text: &str) -> String {
  if !text.contains('ं') {
    return text.to_string();
  }
  let chars: Vec<char> = text.chars().collect();
  let mut out = String::with_capacity(text.len());
  let mut i = 0usize;
  while i < chars.len() {
    if chars[i] == 'ं' {
      let mut j = i + 1;
      while j < chars.len() && chars[j].is_whitespace() {
        j += 1;
      }
      if j == chars.len() && j == i + 1 {
        out.push_str("म्");
        i += 1;
        continue;
      }
      if j < chars.len() {
        let nasal = match chars[j] {
          '\u{0915}'..='\u{0919}' => Some("ङ्"),
          '\u{091A}'..='\u{091E}' => Some("ञ्"),
          '\u{0924}'..='\u{0928}' => Some("न्"),
          '\u{091F}'..='\u{0923}' => Some("ण्"),
          '\u{092A}'..='\u{092E}' => Some("म्"),
          _ => None,
        };
        if let Some(n) = nasal {
          out.push_str(n);
          for &sp in &chars[i + 1..j] {
            out.push(sp);
          }
          out.push(chars[j]);
          i = j + 1;
          continue;
        }
      }
    }
    out.push(chars[i]);
    i += 1;
  }
  out
}

pub fn transliterate_brahmic_to_dev(text: &str, src_scheme: &str) -> Result<String> {
  sanscript::transliterate_named(text, src_scheme, "devanagari").ok_or_else(|| {
    DictCurationError::InvalidInput(format!("Unsupported source scheme: {src_scheme}"))
  })
}

pub fn transliterate_dev_to_roman(text: &str, dest_scheme: &str) -> Result<String> {
  sanscript::transliterate_named(text, "devanagari", dest_scheme).ok_or_else(|| {
    DictCurationError::InvalidInput(format!("Unsupported dest scheme: {dest_scheme}"))
  })
}

pub fn headword_sort_key(word: &str) -> (i64, String) {
  let mut score = word.chars().count() as i64;
  if word.contains('_') {
    score -= 1000;
  }
  match detect_indic_script(word) {
    Some("devanagari") => score += 1000,
    Some("kannada") => score += 70,
    Some("telugu") => score += 69,
    _ => {}
  }
  (-score, word.to_string())
}

fn contains_devanagari(s: &str) -> bool {
  s.chars().any(|c| ('\u{0900}'..='\u{097f}').contains(&c))
}

/// Expand a single entry's headword list with Devanagari, non-anusvara, OPTITRANS, and optional IAST/ISO.
pub fn transform_standard_headwords(
  headwords: &[String],
  add_latin: bool,
  sort: bool,
) -> Result<Vec<String>> {
  let mut seen: IndexSet<String> = IndexSet::new();
  let mut dev_words: Vec<String> = Vec::new();

  for w in headwords {
    if w.is_empty() {
      continue;
    }
    seen.insert(w.clone());
    if let Some(sc) = detect_indic_script(w) {
      if sc == "devanagari" {
        dev_words.push(w.clone());
      } else {
        let dw = transliterate_brahmic_to_dev(w, sc)?;
        if !dw.is_empty() {
          seen.insert(dw.clone());
          if contains_devanagari(&dw) {
            dev_words.push(dw);
          }
        }
      }
    } else if contains_devanagari(w) {
      dev_words.push(w.clone());
    }
  }

  let mut extra_dev = Vec::new();
  for w in &dev_words {
    if w.contains('ं') {
      let nw = get_non_anusvara_variant(w);
      if !nw.is_empty() && seen.insert(nw.clone()) {
        extra_dev.push(nw);
      }
    }
  }
  dev_words.extend(extra_dev);

  if !dev_words.is_empty() {
    let joined = dev_words.join("\x01");
    for w in transliterate_dev_to_roman(&joined, "optitrans")?.split('\x01') {
      if !w.is_empty() {
        seen.insert(w.to_string());
      }
    }
    if add_latin {
      for w in transliterate_dev_to_roman(&joined, "iast")?.split('\x01') {
        if !w.is_empty() {
          seen.insert(w.to_string());
        }
      }
      for w in transliterate_dev_to_roman(&joined, "iso")?.split('\x01') {
        if !w.is_empty() {
          seen.insert(w.to_string());
        }
      }
    }
  }

  let mut words: Vec<String> = seen.into_iter().collect();
  if sort {
    words.sort_by_cached_key(|w| headword_sort_key(w));
  }
  Ok(words)
}

fn replace_extension(infile: &Path, output_ext: &str) -> PathBuf {
  let s = infile.to_string_lossy();
  let re = Regex::new(r"\.[^.]+$").unwrap();
  let replaced = if re.is_match(&s) {
    re.replace(&s, format!(".{output_ext}")).into_owned()
  } else {
    format!("{s}.{output_ext}")
  };
  PathBuf::from(replaced)
}

fn is_header_line(line: &str) -> bool {
  line.starts_with('#') || line.trim().is_empty()
}

/// Stream-process a `.babylon` file, transforming each entry's headwords line.
pub fn fix_headwords<F>(
  infile: &Path,
  output_ext: &str,
  mut transformer: Option<F>,
  sort: bool,
) -> Result<PathBuf>
where
  F: FnMut(Vec<String>) -> Result<Vec<String>>,
{
  let outfile = replace_extension(infile, output_ext);
  if let Some(parent) = outfile.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  let fin = File::open(infile)?;
  let mut reader = BufReader::new(fin);
  let fout = File::create(&outfile)?;
  let mut writer = BufWriter::with_capacity(1 << 20, fout);

  let mut raw_line = String::new();
  let mut first_body: Option<String> = None;
  loop {
    raw_line.clear();
    if reader.read_line(&mut raw_line)? == 0 {
      break;
    }
    let line = raw_line.trim_end_matches(&['\r', '\n'][..]);
    if is_header_line(line) {
      writeln!(writer, "{line}")?;
    } else {
      first_body = Some(line.to_string());
      break;
    }
  }

  let mut emit_entry = |hw_line: &str, def_line: &str| -> Result<()> {
    let orig: Vec<String> = hw_line.split('|').map(str::to_string).collect();
    let transformed = match transformer.as_mut() {
      Some(f) => f(orig)?,
      None => orig,
    };
    let mut fixed: Vec<String> = transformed
      .into_iter()
      .filter(|w| !w.is_empty())
      .collect::<IndexSet<_>>()
      .into_iter()
      .collect();
    if sort {
      fixed.sort_by_cached_key(|w| headword_sort_key(w));
    }
    writeln!(writer, "{}\n{}\n", fixed.join("|"), def_line)?;
    Ok(())
  };

  let mut def_raw = String::new();
  let mut blank_raw = String::new();
  if let Some(first) = first_body {
    def_raw.clear();
    reader.read_line(&mut def_raw)?;
    blank_raw.clear();
    reader.read_line(&mut blank_raw)?;
    emit_entry(&first, def_raw.trim_end_matches(&['\r', '\n'][..]))?;
  }

  let mut hw_raw = String::new();
  loop {
    hw_raw.clear();
    if reader.read_line(&mut hw_raw)? == 0 {
      break;
    }
    def_raw.clear();
    reader.read_line(&mut def_raw)?;
    blank_raw.clear();
    reader.read_line(&mut blank_raw)?;
    let hw_s = hw_raw.trim_end_matches(&['\r', '\n'][..]);
    let def_s = def_raw.trim_end_matches(&['\r', '\n'][..]);
    if hw_s.is_empty() && def_s.is_empty() {
      continue;
    }
    emit_entry(hw_s, def_s)?;
  }

  writer.flush()?;
  Ok(outfile)
}

/// Generate `.babylon_final` from `.babylon` with standard Indic/Roman headwords.
pub fn add_standard_headwords(
  infile: &Path,
  output_ext: &str,
  batch_size: usize,
  sort: bool,
) -> Result<PathBuf> {
  let infile_str = infile.to_string_lossy();
  let outfile = replace_extension(infile, output_ext);
  if let Some(parent) = outfile.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  let add_latin = LAT_PATH_MARKERS.iter().any(|m| infile_str.contains(m));

  let fin = File::open(infile)?;
  let mut reader = BufReader::new(fin);
  let fout = File::create(&outfile)?;
  let mut writer = BufWriter::with_capacity(1 << 20, fout);

  let mut raw_line = String::new();
  let mut first_body: Option<String> = None;
  loop {
    raw_line.clear();
    if reader.read_line(&mut raw_line)? == 0 {
      break;
    }
    let line = raw_line.trim_end_matches(&['\r', '\n'][..]);
    if is_header_line(line) {
      writeln!(writer, "{line}")?;
    } else {
      first_body = Some(line.to_string());
      break;
    }
  }

  let batch_cap = batch_size.max(1);
  let mut batch: Vec<(Vec<String>, String)> = Vec::with_capacity(batch_cap);

  let flush_batch = |entries: &[(Vec<String>, String)], w: &mut BufWriter<File>| -> Result<()> {
    let mut other_by_script: HashMap<&'static str, Vec<String>> = HashMap::new();
    struct EntryRec {
      seen: IndexSet<String>,
      dev_words: Vec<String>,
      other_refs: Vec<(&'static str, usize)>,
      def_line: String,
    }
    let mut recs: Vec<EntryRec> = Vec::with_capacity(entries.len());

    for (orig, def_line) in entries {
      let mut seen = IndexSet::new();
      let mut dev_words = Vec::new();
      let mut other_refs = Vec::new();
      for hw in orig {
        if hw.is_empty() || !seen.insert(hw.clone()) {
          continue;
        }
        if let Some(sc) = detect_indic_script(hw) {
          if sc == "devanagari" {
            dev_words.push(hw.clone());
          } else {
            let list = other_by_script.entry(sc).or_default();
            other_refs.push((sc, list.len()));
            list.push(hw.clone());
          }
        } else if contains_devanagari(hw) {
          dev_words.push(hw.clone());
        }
      }
      recs.push(EntryRec {
        seen,
        dev_words,
        other_refs,
        def_line: def_line.clone(),
      });
    }

    let mut other_converted: HashMap<&'static str, Vec<String>> = HashMap::new();
    for (sc, wlist) in other_by_script {
      let conv = transliterate_brahmic_to_dev(&wlist.join("\x01"), sc)?;
      other_converted.insert(sc, conv.split('\x01').map(str::to_string).collect());
    }

    let mut all_dev: Vec<String> = Vec::new();
    let mut dev_slices: Vec<(usize, usize)> = Vec::with_capacity(recs.len());
    for rec in &mut recs {
      for &(sc, idx) in &rec.other_refs {
        let dw = &other_converted[sc][idx];
        if !dw.is_empty() && rec.seen.insert(dw.clone()) && contains_devanagari(dw) {
          rec.dev_words.push(dw.clone());
        }
      }
      let mut extra = Vec::new();
      for dw in &rec.dev_words {
        if dw.contains('ं') {
          let nw = get_non_anusvara_variant(dw);
          if !nw.is_empty() && rec.seen.insert(nw.clone()) {
            extra.push(nw);
          }
        }
      }
      rec.dev_words.extend(extra);
      let start = all_dev.len();
      all_dev.extend(rec.dev_words.iter().cloned());
      dev_slices.push((start, all_dev.len()));
    }

    let (opti_all, iast_all, iso_all) = if !all_dev.is_empty() {
      let joined = all_dev.join("\x01");
      let opti: Vec<String> = transliterate_dev_to_roman(&joined, "optitrans")?
        .split('\x01')
        .map(str::to_string)
        .collect();
      if add_latin {
        let iast: Vec<String> = transliterate_dev_to_roman(&joined, "iast")?
          .split('\x01')
          .map(str::to_string)
          .collect();
        let iso: Vec<String> = transliterate_dev_to_roman(&joined, "iso")?
          .split('\x01')
          .map(str::to_string)
          .collect();
        (Some(opti), Some(iast), Some(iso))
      } else {
        (Some(opti), None, None)
      }
    } else {
      (None, None, None)
    };

    for (mut rec, (s0, s1)) in recs.into_iter().zip(dev_slices) {
      if s1 > s0 {
        if let Some(ref opti) = opti_all {
          for w in &opti[s0..s1] {
            if !w.is_empty() {
              rec.seen.insert(w.clone());
            }
          }
        }
        if add_latin {
          if let (Some(ref iast), Some(ref iso)) = (&iast_all, &iso_all) {
            for w in &iast[s0..s1] {
              if !w.is_empty() {
                rec.seen.insert(w.clone());
              }
            }
            for w in &iso[s0..s1] {
              if !w.is_empty() {
                rec.seen.insert(w.clone());
              }
            }
          }
        }
      }
      let mut words: Vec<String> = rec.seen.into_iter().collect();
      if sort {
        words.sort_by_cached_key(|word| headword_sort_key(word));
      }
      writeln!(w, "{}\n{}\n", words.join("|"), rec.def_line)?;
    }
    Ok(())
  };

  let mut def_raw = String::new();
  let mut blank_raw = String::new();
  if let Some(first) = first_body {
    def_raw.clear();
    reader.read_line(&mut def_raw)?;
    blank_raw.clear();
    reader.read_line(&mut blank_raw)?;
    batch.push((
      first.split('|').map(str::to_string).collect(),
      def_raw.trim_end_matches(&['\r', '\n'][..]).to_string(),
    ));
  }

  let mut hw_raw = String::new();
  loop {
    hw_raw.clear();
    if reader.read_line(&mut hw_raw)? == 0 {
      break;
    }
    def_raw.clear();
    reader.read_line(&mut def_raw)?;
    blank_raw.clear();
    reader.read_line(&mut blank_raw)?;
    let hw_s = hw_raw.trim_end_matches(&['\r', '\n'][..]);
    let def_s = def_raw.trim_end_matches(&['\r', '\n'][..]);
    if hw_s.is_empty() && def_s.is_empty() {
      continue;
    }
    batch.push((
      hw_s.split('|').map(str::to_string).collect(),
      def_s.to_string(),
    ));
    if batch.len() >= batch_cap {
      flush_batch(&batch, &mut writer)?;
      batch.clear();
    }
  }

  if !batch.is_empty() {
    flush_batch(&batch, &mut writer)?;
  }
  writer.flush()?;
  Ok(outfile)
}

#[cfg(test)]
mod tests {
  use super::*;
  use tempfile::tempdir;

  #[test]
  fn non_anusvara_and_sort_and_standard_headwords() {
    assert_eq!(get_non_anusvara_variant("संकल्प"), "सङ्कल्प");
    assert_eq!(get_non_anusvara_variant("संचय"), "सञ्चय");
    assert_eq!(get_non_anusvara_variant("संतोष"), "सन्तोष");
    assert_eq!(get_non_anusvara_variant("कंठ"), "कण्ठ");
    assert_eq!(get_non_anusvara_variant("संपत्ति"), "सम्पत्ति");
    assert_eq!(get_non_anusvara_variant("रामं"), "रामम्");

    let dir = tempdir().unwrap();
    let sa_dir = dir.path().join("sa-head").join("demo");
    fs::create_dir_all(&sa_dir).unwrap();
    let bab = sa_dir.join("demo.babylon");
    fs::write(&bab, "\n#bookname=demo\n\nरामं|संकल्प\nMeaning\n\n").unwrap();
    let out = add_standard_headwords(&bab, "babylon_final", 2000, true).unwrap();
    let text = fs::read_to_string(out).unwrap();
    assert!(text.contains("रामम्"));
    assert!(text.contains("rAmaM"));
    assert!(text.contains("rāmaṃ"));
  }
}
