use std::collections::{BTreeSet, HashMap};
use std::fs::{self, File};
use std::io::{BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::UNIX_EPOCH;

use chrono::{DateTime, Local};
use flate2::write::GzEncoder;
use flate2::Compression;
use indexmap::IndexMap;
use regex::Regex;

use crate::stardict::github_repo::{GithubRepo, ReleaseAsset};
use crate::stardict::headwords::add_standard_headwords;
use crate::stardict::tar_utils::{
  create_stardict_tar, file_pattern_to_tar_regex, get_timestamp_from_name, write_files_list_md,
  write_release_files_list_md,
};
use crate::{DictCurationError, Result};

pub const MAX_INTERMEDIATE_BABYLON_FINAL_BYTES: u64 = 99_000_000;

#[derive(Debug, Clone)]
pub struct DictionaryFolder {
  pub dir_path: PathBuf,
  pub name: String,
  pub dir_name: String,
  pub babylon_file: Option<PathBuf>,
  pub babylon_final_file: Option<PathBuf>,
  pub ifo_file: Option<PathBuf>,
  pub dict_file: Option<PathBuf>,
  pub dict_dz_file: Option<PathBuf>,
  pub tar_file: Option<PathBuf>,
}

impl DictionaryFolder {
  pub fn new(dir_path: &Path) -> Self {
    let resolved = fs::canonicalize(dir_path).unwrap_or_else(|_| dir_path.to_path_buf());
    let name = resolved
      .file_name()
      .and_then(|s| s.to_str())
      .unwrap_or("")
      .to_string();
    let mut folder = Self {
      dir_path: resolved,
      name: name.clone(),
      dir_name: name,
      babylon_file: None,
      babylon_final_file: None,
      ifo_file: None,
      dict_file: None,
      dict_dz_file: None,
      tar_file: None,
    };
    folder.update_file_vars();
    folder
  }

  pub fn update_file_vars(&mut self) {
    let bab = self.dir_path.join(format!("{}.babylon", self.dir_name));
    self.babylon_file = if bab.is_file() { Some(bab) } else { None };

    let bab_final = self.dir_path.join(format!("{}.babylon_final", self.dir_name));
    self.babylon_final_file = if bab_final.is_file() {
      Some(bab_final)
    } else {
      None
    };

    self.ifo_file = None;
    self.dict_file = None;
    self.dict_dz_file = None;
    if self.dir_path.is_dir() {
      if let Ok(rd) = fs::read_dir(&self.dir_path) {
        let mut children: Vec<PathBuf> = rd.filter_map(|e| e.ok()).map(|e| e.path()).collect();
        children.sort();
        for child in children {
          if !child.is_file() {
            continue;
          }
          let fname = child.file_name().and_then(|s| s.to_str()).unwrap_or("");
          if fname.ends_with(".ifo") && self.ifo_file.is_none() {
            self.ifo_file = Some(child);
          } else if fname == format!("{}.dict", self.dir_name) {
            self.dict_file = Some(child);
          } else if fname.ends_with(".dict.dz") && self.dict_dz_file.is_none() {
            self.dict_dz_file = Some(child);
          }
        }
      }
    }

    let tar_dir = self.get_output_dir("tar");
    self.tar_file = None;
    if tar_dir.is_dir() {
      if let Ok(tar_re) = Regex::new(&format!(r"^{}.*\.tar\.gz$", regex::escape(&self.dir_name))) {
        if let Ok(rd) = fs::read_dir(&tar_dir) {
          let mut children: Vec<PathBuf> = rd.filter_map(|e| e.ok()).map(|e| e.path()).collect();
          children.sort();
          for child in children {
            if child.is_file() {
              if let Some(name) = child.file_name().and_then(|s| s.to_str()) {
                if tar_re.is_match(name) {
                  self.tar_file = Some(child);
                  break;
                }
              }
            }
          }
        }
      }
    }
  }

  pub fn babylon_final_newer_than_babylon(&mut self) -> bool {
    let bab_final = self.dir_path.join(format!("{}.babylon_final", self.dir_name));
    if bab_final.is_file() {
      self.babylon_final_file = Some(bab_final);
    }
    match (&self.babylon_final_file, &self.babylon_file) {
      (Some(bf), Some(b)) => {
        let m_bf = fs::metadata(bf).and_then(|m| m.modified()).ok();
        let m_b = fs::metadata(b).and_then(|m| m.modified()).ok();
        match (m_bf, m_b) {
          (Some(t1), Some(t2)) => t1 >= t2,
          _ => false,
        }
      }
      _ => false,
    }
  }

  pub fn get_final_babylon_file(&mut self) -> Option<PathBuf> {
    let bab_final = self.dir_path.join(format!("{}.babylon_final", self.dir_name));
    if bab_final.is_file() {
      self.babylon_final_file = Some(bab_final.clone());
      return Some(bab_final);
    }
    self.babylon_file.clone()
  }

  pub fn get_output_dir(&self, output_type: &str) -> PathBuf {
    let parent = self.dir_path.parent().unwrap_or(&self.dir_path);
    parent.join(format!("{output_type}s"))
  }

  pub fn get_output_list_file(&self, output_type: &str) -> PathBuf {
    self
      .get_output_dir(output_type)
      .join(format!("{output_type}s.MD"))
  }

  pub fn get_local_timestamp_string(&mut self) -> String {
    let ref_file = self.get_final_babylon_file().or_else(|| self.ifo_file.clone());
    if let Some(rf) = ref_file {
      if let Ok(meta) = fs::metadata(&rf) {
        if let Ok(mod_t) = meta.modified() {
          let dt: DateTime<Local> = mod_t.into();
          return dt.format("%Y-%m-%d_%H-%M-%S").to_string();
        }
      }
    }
    let now: DateTime<Local> = Local::now();
    now.format("%Y-%m-%d_%H-%M-%S").to_string()
  }

  pub fn get_expected_final_file_name(
    &mut self,
    size_mb_str: &str,
    timestamp: Option<&str>,
    ext: &str,
  ) -> String {
    let ts = match timestamp {
      Some(t) => t.to_string(),
      None => self.get_local_timestamp_string(),
    };
    format!("{}__{}__{}MB.{}", self.dir_name, ts, size_mb_str, ext)
  }

  pub fn git_dict_file_matches_source(
    &self,
    github_repo: &GithubRepo,
    source_file: Option<&Path>,
    release_assets: Option<&[ReleaseAsset]>,
    release_tag: &str,
  ) -> bool {
    let src = match source_file {
      Some(p) => p,
      None => match &self.babylon_file {
        Some(p) => p.as_path(),
        None => return false,
      },
    };
    let Some(source_ts) = github_repo.get_github_update_time(&src.to_string_lossy(), None) else {
      return false;
    };
    let prefix = format!("{}__", self.name);
    let remote_ts = if let Some(assets) = release_assets {
      assets
        .iter()
        .find(|a| a.name.starts_with(&prefix))
        .and_then(|a| get_timestamp_from_name(&a.name))
    } else {
      github_repo.get_file_name_timestamp_from_github_release(&self.name, release_tag)
    };
    Some(source_ts) == remote_ts
  }

  pub fn make_stardict_from_babylon_file(&mut self, babylon_binary: &str) -> Result<()> {
    if let Some(ref bab) = self.babylon_file.clone() {
      if !self.name.contains("spokensanskrit") && !self.babylon_final_newer_than_babylon() {
        add_standard_headwords(bab, "babylon_final", 2000, true)?;
      }
    }
    self.run_compiler_and_dictzip(babylon_binary)
  }

  pub fn run_compiler_and_dictzip(&mut self, babylon_binary: &str) -> Result<()> {
    let bab_file = self.get_final_babylon_file().ok_or_else(|| {
      DictCurationError::Io(std::io::Error::new(
        std::io::ErrorKind::NotFound,
        format!("No babylon file found in {}", self.dir_path.display()),
      ))
    })?;

    let _output = Command::new(babylon_binary)
      .arg(&bab_file)
      .current_dir(&self.dir_path)
      .output()?;

    let dict_path = self.dir_path.join(format!("{}.dict", self.dir_name));
    if dict_path.is_file() {
      let _ = Command::new("dictzip").arg(&dict_path).output();
    }
    self.update_file_vars();
    Ok(())
  }

  pub fn make_tar(
    &mut self,
    file_pattern: Option<&Regex>,
    timestamp: Option<&str>,
  ) -> Result<Option<PathBuf>> {
    let default_pat = file_pattern_to_tar_regex();
    let pat = file_pattern.unwrap_or(&default_pat);

    let tar_dir = self.get_output_dir("tar");
    if tar_dir.is_dir() {
      if let Ok(old_re) = Regex::new(&format!(r"^{}__.*\.tar\.gz$", regex::escape(&self.dir_name))) {
        if let Ok(rd) = fs::read_dir(&tar_dir) {
          for child in rd.filter_map(|e| e.ok()).map(|e| e.path()) {
            if child.is_file() {
              if let Some(name) = child.file_name().and_then(|s| s.to_str()) {
                if old_re.is_match(name) {
                  let _ = fs::remove_file(&child);
                }
              }
            }
          }
        }
      }
    }

    let mut files_to_compress: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&self.dir_path) {
      let mut entries: Vec<PathBuf> = rd.filter_map(|e| e.ok()).map(|e| e.path()).collect();
      entries.sort();
      for p in entries {
        if p.is_file() && pat.is_match(&p.to_string_lossy()) {
          files_to_compress.push(p);
        }
      }
    }
    if files_to_compress.is_empty() {
      return Ok(None);
    }

    let target_tar = tar_dir.join(self.get_expected_final_file_name("unk", timestamp, "tar.gz"));
    create_stardict_tar(&files_to_compress, &target_tar)?;
    let size_mb = fs::metadata(&target_tar)?.len() / (1024 * 1024);
    let final_tar =
      tar_dir.join(self.get_expected_final_file_name(&size_mb.to_string(), timestamp, "tar.gz"));
    fs::rename(&target_tar, &final_tar)?;
    self.update_file_vars();
    Ok(Some(final_tar))
  }

  pub fn delete_large_intermediate_files(&mut self, max_bytes: u64) -> Result<()> {
    if let Some(bab_file) = self.get_final_babylon_file() {
      let fname = bab_file.file_name().and_then(|s| s.to_str()).unwrap_or("");
      if fname.ends_with("babylon_final") {
        let size = fs::metadata(&bab_file)?.len();
        if size > max_bytes {
          fs::remove_file(&bab_file)?;
          self.babylon_final_file = None;
        }
      }
    }
    Ok(())
  }
}

pub fn get_matching_directories(file_pattern: &str, base_dir: &Path) -> Result<Vec<PathBuf>> {
  let base = fs::canonicalize(base_dir).unwrap_or_else(|_| base_dir.to_path_buf());
  let pat = Regex::new(&format!("^(?:(?:.*/)?{file_pattern})$"))?;
  let mut dirs: Vec<PathBuf> = Vec::new();
  if base.is_dir() {
    for entry in fs::read_dir(&base)? {
      let p = entry?.path();
      if p.is_dir() {
        if let Some(name) = p.file_name().and_then(|s| s.to_str()) {
          if name != "tars" && pat.is_match(name) {
            dirs.push(p);
          }
        }
      }
    }
  }
  dirs.sort();
  Ok(dirs)
}

pub fn get_matching_dictionaries(
  file_pattern: &str,
  base_dir: &Path,
) -> Result<Vec<DictionaryFolder>> {
  Ok(
    get_matching_directories(file_pattern, base_dir)?
      .into_iter()
      .map(|d| DictionaryFolder::new(&d))
      .collect(),
  )
}

pub fn get_recursive_dict_dirs(base_paths: &[PathBuf]) -> Vec<DictionaryFolder> {
  let mut seen: BTreeSet<PathBuf> = BTreeSet::new();
  let mut folders = Vec::new();
  for base in base_paths {
    let mut files: Vec<PathBuf> = walkdir::WalkDir::new(base)
      .into_iter()
      .filter_map(|e| e.ok())
      .filter(|e| e.file_type().is_file())
      .map(|e| e.into_path())
      .collect();
    files.sort();
    for p in files {
      let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
      if fname.ends_with(".babylon") || fname.ends_with(".babylon_final") {
        if let Some(parent) = p.parent() {
          let resolved = fs::canonicalize(parent).unwrap_or_else(|_| parent.to_path_buf());
          if seen.insert(resolved.clone()) {
            folders.push(DictionaryFolder::new(&resolved));
          }
        }
      }
    }
  }
  folders
}

pub fn make_indic_stardict_tar(
  dict_pattern: &str,
  babylon_binary: &str,
  tar_base_url: &str,
  github_token: Option<String>,
  overwrite: bool,
  base_dir: &Path,
  release_tag: &str,
) -> Result<()> {
  let all_dictionaries = get_matching_dictionaries(".*", base_dir)?;
  let mut dictionaries = get_matching_dictionaries(dict_pattern, base_dir)?;
  let token = github_token.filter(|t| !t.is_empty() && t != "NONE");
  let github_repo = GithubRepo::from_url(tar_base_url, token.clone())?;
  let release_download_base = github_repo.release_base_download_url(release_tag);
  let mut existing_release_assets = github_repo.get_release_assets(release_tag);
  let mut release_info: Option<(u64, String)> = None;

  let mut asset_urls_by_dict: HashMap<String, String> = HashMap::new();
  for d in &all_dictionaries {
    let prefix = format!("{}__", d.name);
    if let Some(asset) = existing_release_assets
      .iter()
      .find(|a| a.name.starts_with(&prefix))
    {
      asset_urls_by_dict.insert(d.name.clone(), asset.browser_download_url.clone());
    }
  }

  let mut list_md_path: Option<PathBuf> = None;

  let mut publish_tar = |dictionary: &DictionaryFolder,
                         existing_assets: &mut Vec<ReleaseAsset>|
   -> Result<()> {
    let Some(ref tar_path) = dictionary.tar_file else {
      return Ok(());
    };
    if token.is_some() {
      if release_info.is_none() {
        release_info = Some(github_repo.ensure_release(release_tag)?);
      }
      let dl_url = github_repo.upload_release_asset(
        tar_path,
        &dictionary.name,
        release_tag,
        Some(existing_assets),
        release_info.clone(),
      )?;
      asset_urls_by_dict.insert(dictionary.name.clone(), dl_url);
      let _ = fs::remove_file(tar_path);
    } else {
      let name = tar_path
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("");
      asset_urls_by_dict.insert(
        dictionary.name.clone(),
        format!("{release_download_base}/{name}"),
      );
    }
    Ok(())
  };

  for dictionary in &mut dictionaries {
    if let Some(bab_file) = dictionary.babylon_file.clone() {
      list_md_path = Some(dictionary.get_output_list_file("tar"));
      let matches = dictionary.git_dict_file_matches_source(
        &github_repo,
        Some(&bab_file),
        Some(&existing_release_assets),
        release_tag,
      );
      if !matches || overwrite {
        if !dictionary.name.contains("spokensanskrit") {
          add_standard_headwords(&bab_file, "babylon_final", 2000, true)?;
          dictionary.update_file_vars();
        }
        dictionary.make_stardict_from_babylon_file(babylon_binary)?;
        let ts = github_repo.get_github_update_time(&bab_file.to_string_lossy(), None);
        dictionary.make_tar(None, ts.as_deref())?;
        publish_tar(dictionary, &mut existing_release_assets)?;
        dictionary.delete_large_intermediate_files(MAX_INTERMEDIATE_BABYLON_FINAL_BYTES)?;
      }
    } else if let Some(ifo_file) = dictionary.ifo_file.clone() {
      list_md_path = Some(dictionary.get_output_list_file("tar"));
      let matches = dictionary.git_dict_file_matches_source(
        &github_repo,
        Some(&ifo_file),
        Some(&existing_release_assets),
        release_tag,
      );
      if !matches || overwrite {
        let ts = github_repo.get_github_update_time(&ifo_file.to_string_lossy(), None);
        dictionary.make_tar(None, ts.as_deref())?;
        publish_tar(dictionary, &mut existing_release_assets)?;
      }
    }
  }

  if let Some(md_path) = list_md_path {
    let urls: Vec<String> = asset_urls_by_dict.into_values().collect();
    write_release_files_list_md(&md_path, &urls)?;
  }
  Ok(())
}

pub fn get_per_headword_md_path(
  dest_path: &Path,
  word: &str,
  prefix_path_depth: usize,
) -> PathBuf {
  let mut out = dest_path.to_path_buf();
  let chars: Vec<char> = word.chars().collect();
  for i in 0..prefix_path_depth {
    if chars.len() > i {
      let seg: String = chars[..=i].iter().collect();
      out.push(seg);
    }
  }
  let truncated: String = if chars.len() > 50 {
    chars[..51].iter().collect()
  } else {
    word.to_string()
  };
  out.push(format!("{truncated}.md"));
  out
}

pub fn dump_per_headword_markdown_files(
  babylon_path: &Path,
  dict_name: &str,
  dest_path: &Path,
  headword_pattern: &str,
  prefix_path_depth: usize,
  entry_separator: &str,
) -> Result<()> {
  let pat = Regex::new(&format!("^(?:{headword_pattern})$"))?;
  let mut word_to_meanings: IndexMap<String, Vec<String>> = IndexMap::new();

  let file = File::open(babylon_path)?;
  let reader = BufReader::new(file);
  let mut lines_iter = reader
    .lines()
    .map(|l| l.map(|s| s.trim_end_matches(&['\r', '\n'][..]).to_string()));

  let mut first_body: Option<String> = None;
  while let Some(line_res) = lines_iter.next() {
    let line = line_res?;
    if !(line.starts_with('#') || line.trim().is_empty()) {
      first_body = Some(line);
      break;
    }
  }

  let mut consume = |hw_line: &str,
                     iter: &mut dyn Iterator<Item = std::io::Result<String>>|
   -> Result<bool> {
    if hw_line.trim().is_empty() {
      return Ok(false);
    }
    let Some(meaning_res) = iter.next() else {
      return Ok(false);
    };
    let meaning = meaning_res?;
    let _ = iter.next(); // blank separator
    for hw in hw_line.split('|') {
      if !hw.is_empty() && pat.is_match(hw) {
        word_to_meanings
          .entry(hw.to_string())
          .or_default()
          .push(meaning.clone());
      }
    }
    Ok(true)
  };

  if let Some(first) = first_body {
    if consume(&first, &mut lines_iter)? {
      while let Some(hw_res) = lines_iter.next() {
        let hw_line = hw_res?;
        if !consume(&hw_line, &mut lines_iter)? {
          break;
        }
      }
    }
  }

  fs::create_dir_all(dest_path)?;
  for (word, meanings) in &word_to_meanings {
    let md_file = get_per_headword_md_path(dest_path, word, prefix_path_depth);
    if let Some(parent) = md_file.parent() {
      fs::create_dir_all(parent)?;
    }
    let mut fout = BufWriter::new(File::create(md_file)?);
    writeln!(fout, "---\nheadword: \"{word}\"\n---\n\n")?;
    for meaning in meanings {
      writeln!(fout, "{meaning}\n{entry_separator}")?;
    }
    fout.flush()?;
  }

  let index_file = dest_path.join("_index.md");
  fs::write(
    index_file,
    format!(
      "dictName={dict_name}\n\nstringsDefined = {}\n",
      word_to_meanings.len()
    ),
  )?;
  Ok(())
}

pub fn make_per_headword_md_files(source_dir: &Path, dest_dir: &Path) -> Result<()> {
  let src_root = fs::canonicalize(source_dir).unwrap_or_else(|_| source_dir.to_path_buf());
  let dst_root = fs::canonicalize(dest_dir).unwrap_or_else(|_| dest_dir.to_path_buf());
  for dictionary in get_recursive_dict_dirs(&[src_root.clone()]) {
    let Some(bab_file) = dictionary.babylon_file else {
      continue;
    };
    let rel = dictionary
      .dir_path
      .strip_prefix(&src_root)
      .unwrap_or(&dictionary.dir_path);
    dump_per_headword_markdown_files(
      &bab_file,
      &dictionary.name,
      &dst_root.join(rel),
      ".+",
      4,
      "----------",
    )?;
  }
  Ok(())
}

pub fn add_standard_headwords_batch(
  dict_pattern: &str,
  overwrite: bool,
  base_dir: &Path,
) -> Result<()> {
  for mut dictionary in get_matching_dictionaries(dict_pattern, base_dir)? {
    let Some(bab) = dictionary.babylon_file.clone() else {
      continue;
    };
    if dictionary.name.contains("spokensanskrit") {
      continue;
    }
    if overwrite || !dictionary.babylon_final_newer_than_babylon() {
      add_standard_headwords(&bab, "babylon_final", 2000, true)?;
    }
  }
  Ok(())
}

pub fn make_stardict_batch(
  dict_pattern: &str,
  babylon_binary: &str,
  overwrite: bool,
  base_dir: &Path,
) -> Result<()> {
  for mut dictionary in get_matching_dictionaries(dict_pattern, base_dir)? {
    if dictionary.babylon_file.is_none() {
      continue;
    }
    if overwrite || dictionary.ifo_file.is_none() {
      dictionary.make_stardict_from_babylon_file(babylon_binary)?;
    }
  }
  Ok(())
}

pub fn make_tars_batch(
  dict_pattern: &str,
  tar_base_url: &str,
  overwrite: bool,
  base_dir: &Path,
) -> Result<()> {
  let mut list_md_path: Option<PathBuf> = None;
  for mut dictionary in get_matching_dictionaries(dict_pattern, base_dir)? {
    if dictionary.ifo_file.is_none() {
      continue;
    }
    list_md_path = Some(dictionary.get_output_list_file("tar"));
    if overwrite || dictionary.tar_file.is_none() {
      dictionary.make_tar(None, None)?;
    }
  }
  if let Some(md_path) = list_md_path {
    if !tar_base_url.is_empty() {
      write_files_list_md(&md_path, tar_base_url, None, "tar.gz")?;
    }
  }
  Ok(())
}

pub fn write_tars_list(destination_path: &Path, url_base: &str) -> Result<PathBuf> {
  write_files_list_md(destination_path, url_base, None, "tar.gz")
}

pub fn compress_all_dicts(input_paths: &[PathBuf], destination_path: &Path) -> Result<PathBuf> {
  if let Some(parent) = destination_path.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  let pat = file_pattern_to_tar_regex();
  let dest_canon = fs::canonicalize(destination_path).ok();
  let fout = File::create(destination_path)?;
  let enc = GzEncoder::new(fout, Compression::default());
  let mut builder = tar::Builder::new(enc);

  for base in input_paths {
    let base_path = fs::canonicalize(base).unwrap_or_else(|_| base.to_path_buf());
    let mut files: Vec<PathBuf> = walkdir::WalkDir::new(&base_path)
      .into_iter()
      .filter_map(|e| e.ok())
      .filter(|e| e.file_type().is_file())
      .map(|e| e.into_path())
      .collect();
    files.sort();
    for p in files {
      let name = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
      if name.ends_with(".tar.gz") || pat.is_match(&p.to_string_lossy()) {
        if let Some(ref dc) = dest_canon {
          if fs::canonicalize(&p).ok().as_ref() == Some(dc) {
            continue;
          }
        }
        let rel = p.strip_prefix(&base_path).unwrap_or(&p);
        builder.append_path_with_name(&p, rel)?;
      }
    }
  }

  let enc = builder.into_inner()?;
  enc.finish()?;
  let _ = UNIX_EPOCH;
  Ok(destination_path.to_path_buf())
}
