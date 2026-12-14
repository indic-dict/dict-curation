use std::collections::BTreeSet;
use std::fs::{self, File};
use std::io::{self, BufWriter, Read, Write};
use std::path::{Component, Path, PathBuf};

use flate2::read::GzDecoder;
use flate2::write::GzEncoder;
use flate2::Compression;
use regex::Regex;
use tempfile::NamedTempFile;

use crate::stardict::github_repo::GithubRepo;
use crate::{DictCurationError, Result};

pub fn file_pattern_to_tar_regex() -> Regex {
  Regex::new(r"^(?:.*\.ifo|.*\.idx|.*\.dz|.*\.syn|.*LICENSE.*)$").unwrap()
}

pub fn is_stardict_tar_member(path: &Path) -> bool {
  let pat = file_pattern_to_tar_regex();
  pat.is_match(&path.to_string_lossy())
}

fn resolve_under_dest(dest_dir: &Path, entry_path: &Path) -> Result<PathBuf> {
  let mut rel = PathBuf::new();
  for comp in entry_path.components() {
    match comp {
      Component::CurDir => {}
      Component::Normal(p) => rel.push(p),
      Component::ParentDir => {
        if !rel.pop() {
          return Err(DictCurationError::ZipSlip(format!(
            "Entry is outside of the target dir: {}",
            entry_path.display()
          )));
        }
      }
      Component::RootDir | Component::Prefix(_) => {
        return Err(DictCurationError::ZipSlip(format!(
          "Entry is outside of the target dir: {}",
          entry_path.display()
        )));
      }
    }
  }
  Ok(dest_dir.join(rel))
}

fn extract_archive_reader<R: Read>(mut archive: tar::Archive<R>, dest_dir: &Path) -> Result<()> {
  for entry_res in archive.entries()? {
    let mut entry = entry_res?;
    let entry_path = entry.path()?.into_owned();
    let target = resolve_under_dest(dest_dir, &entry_path)?;
    if target != dest_dir && !target.starts_with(dest_dir) {
      return Err(DictCurationError::ZipSlip(format!(
        "Entry is outside of the target dir: {}",
        entry_path.display()
      )));
    }
    let entry_type = entry.header().entry_type();
    if entry_type.is_dir() {
      if target.exists() && !target.is_dir() {
        fs::remove_file(&target)?;
      }
      fs::create_dir_all(&target)?;
      continue;
    }
    if !entry_type.is_file() {
      continue;
    }

    let parent = target.parent().unwrap_or(dest_dir);
    if parent.exists() && !parent.is_dir() {
      fs::remove_file(parent)?;
    }
    fs::create_dir_all(parent)?;
    if target.exists() && target.is_dir() {
      fs::remove_dir_all(&target)?;
    }

    let file_name = target
      .file_name()
      .and_then(|s| s.to_str())
      .unwrap_or("tmp");
    let mut tmp = tempfile::Builder::new()
      .prefix(&format!(".{file_name}."))
      .suffix(".tmp")
      .tempfile_in(parent)?;
    io::copy(&mut entry, tmp.as_file_mut())?;
    tmp.as_file_mut().flush()?;

    #[cfg(unix)]
    {
      use std::os::unix::fs::PermissionsExt;
      let raw_mode = entry.header().mode().unwrap_or(0o644) & 0o777;
      let mode = if raw_mode == 0 { 0o644 } else { raw_mode };
      fs::set_permissions(tmp.path(), fs::Permissions::from_mode(mode))?;
    }

    tmp.persist(&target).map_err(|e| e.error)?;
  }
  Ok(())
}

/// Extract a `.tar` or `.tar.gz` archive into `destination_path` safely and atomically.
pub fn extract_tar_atomically(tar_path: &Path, destination_path: &Path) -> Result<()> {
  fs::create_dir_all(destination_path)?;
  let dest_dir = fs::canonicalize(destination_path)?;

  let mut magic = [0u8; 2];
  {
    let mut f = File::open(tar_path)?;
    let _ = f.read(&mut magic)?;
  }
  let file = File::open(tar_path)?;
  if magic == [0x1f, 0x8b] {
    let gz = GzDecoder::new(file);
    extract_archive_reader(tar::Archive::new(gz), &dest_dir)
  } else {
    extract_archive_reader(tar::Archive::new(file), &dest_dir)
  }
}

/// Create a gzip-compressed tarball with flat basenames.
pub fn create_stardict_tar(files: &[PathBuf], dest_tar_path: &Path) -> Result<PathBuf> {
  if let Some(parent) = dest_tar_path.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  let mut sorted_files = files.to_vec();
  sorted_files.sort();
  let fout = File::create(dest_tar_path)?;
  let enc = GzEncoder::new(fout, Compression::default());
  let mut builder = tar::Builder::new(enc);
  for p in &sorted_files {
    let name = p
      .file_name()
      .ok_or_else(|| DictCurationError::InvalidInput(format!("No filename for {}", p.display())))?;
    builder.append_path_with_name(p, name)?;
  }
  let enc = builder.into_inner()?;
  enc.finish()?;
  Ok(dest_tar_path.to_path_buf())
}

/// Extract timestamp segment from `<dict>__<ts>__<size>MB.tar.gz`.
pub fn get_timestamp_from_name(file_name: &str) -> Option<String> {
  let tail = file_name.rsplit('/').next().unwrap_or(file_name);
  let base = tail.split('.').next().unwrap_or(tail);
  let mut parts = base.split("__");
  let _ = parts.next();
  parts.next().map(str::to_string)
}

/// Extract dictionary ID prefix from `<dict>__<ts>__<size>MB.tar.gz`.
pub fn get_dict_id_from_name(file_name: &str) -> String {
  let tail = file_name.rsplit('/').next().unwrap_or(file_name);
  let base = tail.split('.').next().unwrap_or(tail);
  base.split("__").next().unwrap_or(base).to_string()
}

/// Write sorted, unique release download URLs with two trailing spaces (Markdown line breaks).
pub fn write_release_files_list_md(md_path: &Path, urls: &[String]) -> Result<PathBuf> {
  if let Some(parent) = md_path.parent() {
    if !parent.as_os_str().is_empty() {
      fs::create_dir_all(parent)?;
    }
  }
  let unique_sorted: BTreeSet<&String> = urls.iter().collect();
  let mut w = BufWriter::new(File::create(md_path)?);
  for url in unique_sorted {
    writeln!(w, "{url}  ")?;
  }
  w.flush()?;
  Ok(md_path.to_path_buf())
}

/// Write `tars.MD` combining local archives with already-uploaded GitHub Release assets.
pub fn write_files_list_md(
  md_path: &Path,
  url_base: &str,
  github_repo: Option<&GithubRepo>,
  ext: &str,
) -> Result<PathBuf> {
  let parent = md_path.parent().unwrap_or_else(|| Path::new("."));
  fs::create_dir_all(parent)?;
  let url_base_final = url_base.trim_end_matches('/');

  let mut local_archives: Vec<PathBuf> = if parent.exists() {
    fs::read_dir(parent)?
      .filter_map(|e| e.ok())
      .map(|e| e.path())
      .filter(|p| {
        p.is_file()
          && p.file_name()
            .and_then(|s| s.to_str())
            .map(|n| n.ends_with(ext))
            .unwrap_or(false)
      })
      .map(|p| fs::canonicalize(&p).unwrap_or(p))
      .collect()
  } else {
    Vec::new()
  };
  local_archives.sort();

  let local_dict_ids: BTreeSet<String> = local_archives
    .iter()
    .filter_map(|p| p.file_name().and_then(|s| s.to_str()))
    .map(get_dict_id_from_name)
    .collect();

  let mut uploaded_archives: Vec<String> = Vec::new();
  if let Some(repo) = github_repo {
    if ext == "tar.gz" {
      for asset in repo.get_release_assets("current") {
        if asset.name.ends_with(ext) && !local_dict_ids.contains(&get_dict_id_from_name(&asset.name))
        {
          uploaded_archives.push(asset.browser_download_url);
        }
      }
    } else {
      let dir_resolved = fs::canonicalize(parent).unwrap_or_else(|_| parent.to_path_buf());
      for item in repo.get_content_list(&dir_resolved.to_string_lossy(), ext) {
        if let (Some(dl), Some(name)) = (
          item.get("download_url").and_then(|v| v.as_str()),
          item.get("name").and_then(|v| v.as_str()),
        ) {
          if !local_dict_ids.contains(&get_dict_id_from_name(name)) {
            uploaded_archives.push(dl.to_string());
          }
        }
      }
    }
  }

  let local_base = if ext == "tar.gz" && url_base_final.contains("/raw/") {
    let (org, repo, _) = GithubRepo::get_github_org_repo_branch(&format!("{url_base_final}/"))?;
    format!("https://github.com/{org}/{repo}/releases/download/current")
  } else {
    url_base_final.to_string()
  };

  let mut all_urls: Vec<String> = local_archives
    .iter()
    .filter_map(|p| p.file_name().and_then(|s| s.to_str()))
    .map(|name| format!("{local_base}/{name}"))
    .collect();
  all_urls.extend(uploaded_archives);

  write_release_files_list_md(md_path, &all_urls)
}

pub fn temp_file_unused_guard(_p: &NamedTempFile) {}

#[cfg(test)]
mod tests {
  use super::*;
  use tempfile::tempdir;

  #[test]
  fn tar_roundtrip_and_zipslip_rejection() {
    let dir = tempdir().unwrap();
    let src_dir = dir.path().join("src");
    fs::create_dir_all(&src_dir).unwrap();
    let f1 = src_dir.join("demo.ifo");
    let f2 = src_dir.join("demo.idx");
    fs::write(&f1, "bookname=demo\n").unwrap();
    fs::write(&f2, "idxdata").unwrap();

    let tar_path = dir.path().join("demo.tar.gz");
    create_stardict_tar(&[f1, f2], &tar_path).unwrap();

    let dst_dir = dir.path().join("dst");
    extract_tar_atomically(&tar_path, &dst_dir).unwrap();
    assert_eq!(fs::read_to_string(dst_dir.join("demo.ifo")).unwrap(), "bookname=demo\n");

    // Craft an evil tar with ../escape.txt
    let evil_tar = dir.path().join("evil.tar.gz");
    {
      let fout = File::create(&evil_tar).unwrap();
      let enc = GzEncoder::new(fout, Compression::default());
      let mut builder = tar::Builder::new(enc);
      let data = b"pwned";
      let mut header = tar::Header::new_gnu();
      let name_bytes = b"../escape.txt";
      header.as_gnu_mut().unwrap().name[..name_bytes.len()].copy_from_slice(name_bytes);
      header.set_size(data.len() as u64);
      header.set_mode(0o644);
      header.set_cksum();
      builder.append(&header, &data[..]).unwrap();
      let enc = builder.into_inner().unwrap();
      enc.finish().unwrap();
    }
    let err = extract_tar_atomically(&evil_tar, &dst_dir).unwrap_err();
    assert!(err.to_string().contains("outside of the target dir"));
  }
}
