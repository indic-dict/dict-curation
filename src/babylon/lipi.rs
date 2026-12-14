use indexmap::IndexSet;
use regex::Regex;

use crate::{DictCurationError, Result};

fn dedup_preserve(items: Vec<String>) -> Vec<String> {
  let set: IndexSet<String> = items.into_iter().collect();
  set.into_iter().collect()
}

pub fn transliterate_headword_with_sanscript(
  headwords: &[String],
  definition: &str,
  source_script: &str,
  dest_script: &str,
) -> Result<(Vec<String>, String)> {
  let mut out = Vec::with_capacity(headwords.len());
  for hw in headwords {
    let conv = sanscript::transliterate_named(hw, source_script, dest_script).ok_or_else(|| {
      DictCurationError::InvalidInput(format!(
        "Unsupported sanscript scheme pair: {source_script} -> {dest_script}"
      ))
    })?;
    out.push(conv);
  }
  Ok((dedup_preserve(out), definition.to_string()))
}

pub fn remove_devanagari_headwords(
  headwords: &[String],
  definition: &str,
) -> (Vec<String>, String) {
  let dev_re = Regex::new(r"[\u0900-\u097f]").unwrap();
  let filtered = headwords
    .iter()
    .filter(|hw| !dev_re.is_match(hw))
    .cloned()
    .collect();
  (filtered, definition.to_string())
}

pub fn add_lazy_anusvaara_headwords(
  headwords: &[String],
  definition: &str,
  source_script: &str,
) -> Result<(Vec<String>, String)> {
  let mut combined = headwords.to_vec();
  for hw in headwords {
    let variant = sanscript::force_lazy_anusvaara_for_scheme_name(source_script, hw)
      .ok_or_else(|| {
        DictCurationError::InvalidInput(format!("Unsupported sanscript scheme: {source_script}"))
      })?;
    combined.push(variant);
  }
  Ok((dedup_preserve(combined), definition.to_string()))
}
