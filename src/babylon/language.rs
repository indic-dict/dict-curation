use std::path::Path;

use regex::Regex;

use crate::babylon::header_helper;
use crate::{DictCurationError, Result};

fn map_language_alias(lang: &str) -> &str {
  match lang {
    "ayurveda" => "sa",
    "prakrit" => "pali",
    "test" => "en",
    other => other,
  }
}

/// Standardize a language name or tag to a 2-letter ISO-639-1 tag (when available).
pub fn standardize_language_tag(lang: &str) -> Result<String> {
  if lang.len() <= 2 {
    return Ok(lang.to_lowercase());
  }
  let lower = lang.trim().to_lowercase();
  if let Some(parsed) = isolang::Language::from_name(&lower)
    .or_else(|| isolang::Language::from_639_3(&lower))
  {
    if let Some(code2) = parsed.to_639_1() {
      return Ok(code2.to_string());
    }
    return Ok(parsed.to_639_3().to_string());
  }
  Err(DictCurationError::InvalidInput(format!(
    "Unknown language tag: {lang}"
  )))
}

pub fn get_main_language(file_path: &str) -> Result<String> {
  let re = Regex::new(r"stardict[-_][^/-_]+")?;
  let last = re.find_iter(file_path).last().ok_or_else(|| {
    DictCurationError::InvalidInput(format!(
      "Could not deduce main language from path: {file_path}"
    ))
  })?;
  let raw = &last.as_str()["stardict-".len()..];
  Ok(map_language_alias(raw).to_string())
}

pub fn deduce_entry_language(file_path: &str) -> Result<String> {
  let main_language = get_main_language(file_path)?;
  let re = Regex::new(r"[^/\-_]+[_-]entries")?;
  if let Some(m) = re.find(file_path) {
    let s = m.as_str();
    let dest = &s[..s.len() - "-entries".len()];
    if dest.starts_with("other") {
      return Ok(main_language);
    }
    return Ok(dest.to_string());
  }
  Ok(main_language)
}

pub fn deduce_source_language(file_path: &str) -> Result<String> {
  let main_language = get_main_language(file_path)?;
  let re = Regex::new(r"[^/\-_]+[-_]head")?;
  let raw = if let Some(m) = re.find(file_path) {
    let s = m.as_str();
    &s[..s.len() - "-head".len()]
  } else {
    main_language.as_str()
  };
  Ok(map_language_alias(raw).to_string())
}

pub fn get_language_pair_string(
  file_path: &str,
  dest_language: Option<&str>,
  src_language: Option<&str>,
) -> Result<String> {
  let src_raw = match src_language {
    Some(s) => s.to_string(),
    None => deduce_source_language(file_path)?,
  };
  let src = standardize_language_tag(&src_raw)?;
  let dest_raw = match dest_language {
    Some(d) => d.to_string(),
    None => deduce_entry_language(file_path)?,
  };
  let dest = standardize_language_tag(&dest_raw)?;
  Ok(format!("({src}-{dest})"))
}

pub fn set_languages(
  file_path: &Path,
  src_language: Option<&str>,
  dest_language: Option<&str>,
) -> Result<()> {
  let file_path_str = file_path.to_string_lossy();
  let lang_pair = get_language_pair_string(&file_path_str, dest_language, src_language)?;
  let mut headers = header_helper::get_headers(file_path)?;
  header_helper::set_html_headers(&mut headers);
  if !headers.contains_key("bookname") {
    let base = file_path
      .file_name()
      .and_then(|s| s.to_str())
      .unwrap_or("")
      .replace(".babylon_final", "")
      .replace(".babylon", "");
    headers.insert("bookname".to_string(), base);
  }
  let preset_re = Regex::new(r"\(..-..\)")?;
  let bookname = headers.get("bookname").cloned().unwrap_or_default();
  if preset_re.is_match(&bookname) {
    return Ok(());
  }
  headers.insert("bookname".to_string(), format!("{bookname} {lang_pair}"));
  header_helper::set_headers(file_path, &headers)?;
  Ok(())
}
