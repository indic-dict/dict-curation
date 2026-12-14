use std::collections::HashMap;
use std::fs::{self, File};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, UNIX_EPOCH};

use chrono::NaiveDateTime;
use regex::Regex;
use url::Url;

use crate::stardict::tar_utils::extract_tar_atomically;
use crate::{DictCurationError, Result};

pub const CONNECT_READ_TIMEOUT_SECS: u64 = 20;
pub const DOWNLOAD_TIMEOUT_SECS: u64 = 180;
pub const DEFAULT_INDEX_URL: &str =
  "https://github.com/indic-dict/stardict-index/releases/download/current/dictionaryIndices.md";

#[derive(Debug, Clone)]
pub struct DictInfo {
  pub dict_tar_url: String,
  pub destination_folder: String,
  pub dict_name: String,
  pub tar_filename: String,
  pub timestamp: f64,
}

impl DictInfo {
  pub fn new(dict_tar_url: impl Into<String>, destination_folder: impl Into<String>) -> Self {
    let url = dict_tar_url.into();
    let dest = destination_folder.into();
    let tar_filename = url
      .trim_end_matches('/')
      .rsplit('/')
      .next()
      .unwrap_or("")
      .to_string();
    let parts: Vec<&str> = tar_filename.split("__").collect();
    let dict_name = if parts.len() == 1 {
      tar_filename.split('.').next().unwrap_or("").to_string()
    } else {
      parts[0].to_string()
    };
    let timestamp = if parts.len() > 1 {
      let ts_str = parts[1].replace('Z', "");
      NaiveDateTime::parse_from_str(&ts_str, "%Y-%m-%d_%H-%M-%S")
        .map(|dt| dt.and_utc().timestamp() as f64)
        .unwrap_or(0.0)
    } else {
      0.0
    };
    Self {
      dict_tar_url: url,
      destination_folder: dest,
      dict_name,
      tar_filename,
      timestamp,
    }
  }
}

#[derive(Debug, Clone)]
pub struct DictIndex {
  pub index_url: String,
  pub download_path_prefix: String,
  pub download_path: String,
  pub dict_tar_urls: Vec<String>,
  pub dictionaries: Vec<DictInfo>,
}

fn normalize_join(prefix: &str, rel: &str) -> String {
  let joined = Path::new(prefix).join(rel.trim_start_matches('/'));
  let mut parts: Vec<String> = Vec::new();
  let is_abs = joined.is_absolute();
  for comp in joined.components() {
    match comp {
      std::path::Component::RootDir => {}
      std::path::Component::CurDir => {}
      std::path::Component::ParentDir => {
        parts.pop();
      }
      std::path::Component::Normal(s) => {
        parts.push(s.to_string_lossy().into_owned());
      }
      std::path::Component::Prefix(p) => {
        parts.push(p.as_os_str().to_string_lossy().into_owned());
      }
    }
  }
  if is_abs {
    format!("/{}", parts.join("/"))
  } else if parts.is_empty() {
    ".".to_string()
  } else {
    parts.join("/")
  }
}

impl DictIndex {
  pub fn new(index_url: impl Into<String>, download_path_prefix: impl Into<String>) -> Self {
    let url = index_url.into();
    let prefix = download_path_prefix.into();
    let mut rel = url
      .trim()
      .replace("https://raw.githubusercontent.com/", "")
      .replace("file://", "")
      .replace("master/", "")
      .replace("gh-pages/", "");
    let re = Regex::new(r"tars/tars.*\.MD").unwrap();
    rel = re.replace_all(&rel, "").into_owned();
    let download_path = normalize_join(&prefix, &rel);
    let dict_tar_urls = get_urls_from_index_md(&url, CONNECT_READ_TIMEOUT_SECS);
    let dictionaries = dict_tar_urls
      .iter()
      .map(|u| DictInfo::new(u.trim(), &download_path))
      .collect();
    Self {
      index_url: url,
      download_path_prefix: prefix,
      download_path,
      dict_tar_urls,
      dictionaries,
    }
  }
}

fn read_text_with_timeouts(url: &str, timeout_secs: u64) -> Result<String> {
  if let Ok(parsed) = Url::parse(url) {
    if parsed.scheme() == "file" {
      let local_path = parsed
        .to_file_path()
        .map_err(|_| DictCurationError::InvalidInput(format!("Invalid file URL: {url}")))?;
      return Ok(fs::read_to_string(local_path)?);
    }
    let agent: ureq::Agent = ureq::Agent::config_builder()
      .timeout_global(Some(Duration::from_secs(timeout_secs)))
      .build()
      .into();
    let mut resp = agent
      .get(url)
      .header("User-Agent", "dict-curation/1.0")
      .call()
      .map_err(|e| DictCurationError::Http(e.to_string()))?;
    return resp
      .body_mut()
      .read_to_string()
      .map_err(|e| DictCurationError::Http(e.to_string()));
  }
  Ok(fs::read_to_string(url)?)
}

/// Fetch a `dictionaryIndices.md` or `tars.MD` file and return active URLs.
pub fn get_urls_from_index_md(url: &str, timeout_secs: u64) -> Vec<String> {
  let Ok(text) = read_text_with_timeouts(url, timeout_secs) else {
    return Vec::new();
  };
  let mut urls = Vec::new();
  for raw_line in text.lines() {
    if raw_line.starts_with('<')
      || raw_line.starts_with("http")
      || raw_line.starts_with("ftp")
      || raw_line.starts_with("file:")
    {
      let cleaned = raw_line.replace(['<', '>'], "").trim().to_string();
      if !cleaned.is_empty() {
        urls.push(cleaned);
      }
    }
  }
  urls
}

pub fn download_to_file(url: &str, dest_path: &Path, timeout_secs: u64) -> Result<()> {
  if let Some(parent) = dest_path.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  if let Ok(parsed) = Url::parse(url) {
    if parsed.scheme() == "file" {
      let local_path = parsed
        .to_file_path()
        .map_err(|_| DictCurationError::InvalidInput(format!("Invalid file URL: {url}")))?;
      fs::copy(local_path, dest_path)?;
      return Ok(());
    }
    let agent: ureq::Agent = ureq::Agent::config_builder()
      .timeout_global(Some(Duration::from_secs(timeout_secs)))
      .build()
      .into();
    let resp = agent
      .get(url)
      .header("User-Agent", "dict-curation/1.0")
      .call()
      .map_err(|e| DictCurationError::Http(e.to_string()))?;
    let mut reader = resp.into_body().into_reader();
    let mut fout = File::create(dest_path)?;
    io::copy(&mut reader, &mut fout)?;
    return Ok(());
  }
  fs::copy(url, dest_path)?;
  Ok(())
}

fn recursive_list_files(folder: &Path) -> Vec<PathBuf> {
  if !folder.exists() {
    return Vec::new();
  }
  walkdir::WalkDir::new(folder)
    .into_iter()
    .filter_map(|e| e.ok())
    .filter(|e| e.file_type().is_file())
    .map(|e| e.into_path())
    .collect()
}

fn install_one(dict_info: &DictInfo, overwrite: bool) -> (&'static str, String) {
  let dict_folder = Path::new(&dict_info.destination_folder).join(&dict_info.dict_name);
  let local_files = recursive_list_files(&dict_folder);
  let dict_ifo = local_files
    .iter()
    .find(|f| {
      f.file_name()
        .and_then(|s| s.to_str())
        .map(|n| n.ends_with("ifo"))
        .unwrap_or(false)
    })
    .cloned();
  let does_dict_exist = dict_folder.exists() && local_files.len() >= 3 && dict_ifo.is_some();
  let local_newer = does_dict_exist
    && (dict_info.timestamp == 0.0
      || dict_ifo
        .as_ref()
        .and_then(|p| fs::metadata(p).ok())
        .and_then(|m| m.modified().ok())
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs_f64() > dict_info.timestamp)
        .unwrap_or(false));

  if !overwrite && local_newer {
    return ("skipped", dict_info.dict_name.clone());
  }

  let tar_dest = dict_folder.join(&dict_info.tar_filename);
  if let Err(e) = fs::create_dir_all(&dict_folder) {
    return ("failed", format!("{}: {e}", dict_info.dict_name));
  }
  let res = (|| -> Result<()> {
    download_to_file(&dict_info.dict_tar_url, &tar_dest, DOWNLOAD_TIMEOUT_SECS)?;
    extract_tar_atomically(&tar_dest, &dict_folder)?;
    Ok(())
  })();
  let _ = fs::remove_file(&tar_dest);
  match res {
    Ok(()) => ("installed", dict_info.dict_name.clone()),
    Err(e) => ("failed", format!("{}: {e}", dict_info.dict_name)),
  }
}

fn run_bounded_pool<T, R, F>(items: &[T], max_workers: usize, f: F) -> Vec<R>
where
  T: Sync,
  R: Send,
  F: Fn(&T) -> R + Sync,
{
  if items.is_empty() {
    return Vec::new();
  }
  let n_workers = max_workers.max(1).min(items.len());
  let next_idx = Mutex::new(0usize);
  let results: Mutex<Vec<(usize, R)>> = Mutex::new(Vec::with_capacity(items.len()));

  std::thread::scope(|s| {
    for _ in 0..n_workers {
      s.spawn(|| loop {
        let idx = {
          let mut guard = next_idx.lock().unwrap();
          let i = *guard;
          if i >= items.len() {
            break;
          }
          *guard += 1;
          i
        };
        let res = f(&items[idx]);
        results.lock().unwrap().push((idx, res));
      });
    }
  });

  let mut out = results.into_inner().unwrap();
  out.sort_by_key(|(idx, _)| *idx);
  out.into_iter().map(|(_, r)| r).collect()
}

/// Install/update StarDict dictionaries from an index of `tars.MD` feeds.
pub fn install(
  destination: &str,
  index_of_indices_url: &str,
  dict_filter_regex: &str,
  overwrite: bool,
  max_workers: usize,
) -> Result<HashMap<String, Vec<String>>> {
  let indices = get_urls_from_index_md(index_of_indices_url, CONNECT_READ_TIMEOUT_SECS);
  let full_pat = Regex::new(&format!("^(?:{dict_filter_regex})$"))?;

  let dict_indices = run_bounded_pool(&indices, max_workers, |idx_url| {
    DictIndex::new(idx_url, destination)
  });

  let mut dictionaries: Vec<DictInfo> = Vec::new();
  for di in dict_indices {
    for d in di.dictionaries {
      if full_pat.is_match(&d.dict_name) {
        dictionaries.push(d);
      }
    }
  }

  let mut summary: HashMap<String, Vec<String>> = HashMap::new();
  summary.insert("installed".to_string(), Vec::new());
  summary.insert("skipped".to_string(), Vec::new());
  summary.insert("failed".to_string(), Vec::new());

  if dictionaries.is_empty() {
    return Ok(summary);
  }

  let outcomes = run_bounded_pool(&dictionaries, max_workers, |d| install_one(d, overwrite));
  for (status, detail) in outcomes {
    if let Some(list) = summary.get_mut(status) {
      list.push(detail);
    }
  }
  Ok(summary)
}
