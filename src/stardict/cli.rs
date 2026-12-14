use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use clap::{Parser, Subcommand};

use crate::stardict::{builder, installer};
use crate::Result;

fn parse_bool_str(value: &str) -> std::result::Result<bool, String> {
  match value.trim().to_ascii_lowercase().as_str() {
    "1" | "true" | "t" | "yes" | "y" => Ok(true),
    "0" | "false" | "f" | "no" | "n" => Ok(false),
    _ => Err(format!("Expected boolean value, got: {value:?}")),
  }
}

fn clean_token(value: Option<String>) -> Option<String> {
  value.filter(|v| !v.is_empty() && v != "NONE")
}

#[derive(Debug, Parser)]
#[command(
  name = "dict-tools",
  about = "Build, package, and install Indic StarDict dictionaries."
)]
pub struct Cli {
  #[command(subcommand)]
  pub command: Commands,
}

#[derive(Debug, Subcommand)]
pub enum Commands {
  /// Install/update StarDict dictionaries.
  Install {
    #[arg(long = "destinationPath", visible_alias = "destination-path")]
    destination_path: String,
    #[arg(
      long = "dictRepoIndexUrl",
      visible_alias = "dict-repo-index-url",
      default_value = installer::DEFAULT_INDEX_URL
    )]
    dict_repo_index_url: String,
    #[arg(long = "dictPattern", visible_alias = "dict-pattern", default_value = ".*")]
    dict_pattern: String,
    #[arg(long = "overwrite", default_value_t = false, num_args = 0..=1, default_missing_value = "true", value_parser = parse_bool_str)]
    overwrite: bool,
    #[arg(long = "workers", default_value_t = 8)]
    workers: usize,
  },

  /// Full build: .babylon -> .babylon_final -> StarDict -> .tar.gz -> GitHub Release + tars.MD.
  #[command(name = "makeIndicStardictTar")]
  MakeIndicStardictTar {
    #[arg(long = "urlBase", visible_alias = "url-base")]
    url_base: String,
    #[arg(long = "dictPattern", visible_alias = "dict-pattern", default_value = ".*")]
    dict_pattern: String,
    #[arg(long = "babylonBinary", visible_alias = "babylon-binary")]
    babylon_binary: String,
    #[arg(long = "githubToken", visible_alias = "github-token")]
    github_token: Option<String>,
    #[arg(long = "overwrite", default_value_t = false, num_args = 0..=1, default_missing_value = "true", value_parser = parse_bool_str)]
    overwrite: bool,
    #[arg(long = "baseDir", visible_alias = "base-dir", default_value = ".")]
    base_dir: String,
    #[arg(long = "releaseTag", visible_alias = "release-tag", default_value = "current")]
    release_tag: String,
  },

  /// Add Devanagari, non-anusvara, OPTITRANS (and IAST/ISO for Sanskrit) headwords.
  #[command(name = "addStandardHeadwords")]
  AddStandardHeadwords {
    #[arg(long = "dictPattern", visible_alias = "dict-pattern", default_value = ".*")]
    dict_pattern: String,
    #[arg(long = "overwrite", default_value_t = false, num_args = 0..=1, default_missing_value = "true", value_parser = parse_bool_str)]
    overwrite: bool,
    #[arg(long = "baseDir", visible_alias = "base-dir", default_value = ".")]
    base_dir: String,
  },

  /// Generate per-headword Markdown files.
  #[command(name = "makePerHeadwordMdFiles")]
  MakePerHeadwordMdFiles {
    #[arg(long = "destinationPath", visible_alias = "destination-path")]
    destination_path: String,
    #[arg(long = "sourcePath", visible_alias = "source-path")]
    source_path: String,
    #[arg(long = "overwrite", default_value_t = false, num_args = 0..=1, default_missing_value = "true", value_parser = parse_bool_str)]
    overwrite: bool,
  },

  /// Package StarDict directories into .tar.gz.
  #[command(name = "makeTars")]
  MakeTars {
    #[arg(long = "urlBase", visible_alias = "url-base")]
    url_base: String,
    #[arg(long = "dictPattern", visible_alias = "dict-pattern", default_value = ".*")]
    dict_pattern: String,
    #[arg(long = "overwrite", default_value_t = false, num_args = 0..=1, default_missing_value = "true", value_parser = parse_bool_str)]
    overwrite: bool,
    #[arg(long = "baseDir", visible_alias = "base-dir", default_value = ".")]
    base_dir: String,
  },

  /// Compile .babylon/.babylon_final to StarDict.
  #[command(name = "makeStardict")]
  MakeStardict {
    #[arg(long = "babylonBinary", visible_alias = "babylon-binary")]
    babylon_binary: String,
    #[arg(long = "dictPattern", visible_alias = "dict-pattern", default_value = ".*")]
    dict_pattern: String,
    #[arg(long = "overwrite", default_value_t = false, num_args = 0..=1, default_missing_value = "true", value_parser = parse_bool_str)]
    overwrite: bool,
    #[arg(long = "baseDir", visible_alias = "base-dir", default_value = ".")]
    base_dir: String,
  },

  /// Write tars.MD from local/remote archives.
  #[command(name = "writeTarsList")]
  WriteTarsList {
    #[arg(long = "destinationPath", visible_alias = "destination-path")]
    destination_path: String,
    #[arg(long = "urlBase", visible_alias = "url-base")]
    url_base: String,
    #[arg(long = "overwrite", default_value_t = false, num_args = 0..=1, default_missing_value = "true", value_parser = parse_bool_str)]
    overwrite: bool,
  },

  /// Compress multiple dict directories into one tarball.
  #[command(name = "compressAllDicts")]
  CompressAllDicts {
    #[arg(long = "destinationPath", visible_alias = "destination-path")]
    destination_path: String,
    #[arg(long = "inputPaths", visible_alias = "input-paths")]
    input_paths: String,
    #[arg(long = "overwrite", default_value_t = false, num_args = 0..=1, default_missing_value = "true", value_parser = parse_bool_str)]
    overwrite: bool,
  },
}

pub fn run(cli: Cli) -> Result<i32> {
  match cli.command {
    Commands::Install {
      destination_path,
      dict_repo_index_url,
      dict_pattern,
      overwrite,
      workers,
    } => {
      let summary = installer::install(
        &destination_path,
        &dict_repo_index_url,
        &dict_pattern,
        overwrite,
        workers,
      )?;
      let installed = summary.get("installed").map(Vec::len).unwrap_or(0);
      let skipped = summary.get("skipped").map(Vec::len).unwrap_or(0);
      let failed = summary.get("failed").map(Vec::len).unwrap_or(0);
      eprintln!(
        "Install complete: {installed} installed, {skipped} skipped, {failed} failed"
      );
      if failed > 0 && installed == 0 && skipped == 0 {
        return Ok(1);
      }
      Ok(0)
    }
    Commands::MakeIndicStardictTar {
      url_base,
      dict_pattern,
      babylon_binary,
      github_token,
      overwrite,
      base_dir,
      release_tag,
    } => {
      builder::make_indic_stardict_tar(
        &dict_pattern,
        &babylon_binary,
        &url_base,
        clean_token(github_token),
        overwrite,
        Path::new(&base_dir),
        &release_tag,
      )?;
      Ok(0)
    }
    Commands::AddStandardHeadwords {
      dict_pattern,
      overwrite,
      base_dir,
    } => {
      builder::add_standard_headwords_batch(&dict_pattern, overwrite, Path::new(&base_dir))?;
      Ok(0)
    }
    Commands::MakePerHeadwordMdFiles {
      destination_path,
      source_path,
      overwrite: _,
    } => {
      builder::make_per_headword_md_files(Path::new(&source_path), Path::new(&destination_path))?;
      Ok(0)
    }
    Commands::MakeTars {
      url_base,
      dict_pattern,
      overwrite,
      base_dir,
    } => {
      builder::make_tars_batch(&dict_pattern, &url_base, overwrite, Path::new(&base_dir))?;
      Ok(0)
    }
    Commands::MakeStardict {
      babylon_binary,
      dict_pattern,
      overwrite,
      base_dir,
    } => {
      builder::make_stardict_batch(&dict_pattern, &babylon_binary, overwrite, Path::new(&base_dir))?;
      Ok(0)
    }
    Commands::WriteTarsList {
      destination_path,
      url_base,
      overwrite: _,
    } => {
      builder::write_tars_list(Path::new(&destination_path), &url_base)?;
      Ok(0)
    }
    Commands::CompressAllDicts {
      destination_path,
      input_paths,
      overwrite: _,
    } => {
      let paths: Vec<PathBuf> = input_paths
        .split(',')
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .collect();
      builder::compress_all_dicts(&paths, Path::new(&destination_path))?;
      Ok(0)
    }
  }
}

pub fn run_from<I, T>(args: I) -> Result<i32>
where
  I: IntoIterator<Item = T>,
  T: Into<OsString> + Clone,
{
  let cli = Cli::parse_from(args);
  run(cli)
}

pub fn main_exit() -> ExitCode {
  let cli = Cli::parse();
  match run(cli) {
    Ok(0) => ExitCode::SUCCESS,
    Ok(code) => ExitCode::from(code as u8),
    Err(err) => {
      eprintln!("dict-tools error: {err}");
      ExitCode::FAILURE
    }
  }
}

#[cfg(test)]
mod tests {
  use super::*;
  use std::fs;
  use tempfile::tempdir;

  #[test]
  fn cli_parses_legacy_camelcase_and_kebab_flags() {
    let cli = Cli::try_parse_from([
      "dict-tools",
      "makeIndicStardictTar",
      "--urlBase=https://github.com/indic-dict/stardict-sanskrit/releases/download/current",
      "--dictPattern=.*",
      "--babylonBinary=/usr/lib/stardict-tools/babylon",
      "--githubToken=NONE",
      "--overwrite=false",
      "--baseDir=.",
    ])
    .unwrap();
    match cli.command {
      Commands::MakeIndicStardictTar {
        url_base,
        dict_pattern,
        babylon_binary,
        github_token,
        overwrite,
        base_dir,
        release_tag,
      } => {
        assert_eq!(
          url_base,
          "https://github.com/indic-dict/stardict-sanskrit/releases/download/current"
        );
        assert_eq!(dict_pattern, ".*");
        assert_eq!(babylon_binary, "/usr/lib/stardict-tools/babylon");
        assert_eq!(clean_token(github_token), None);
        assert!(!overwrite);
        assert_eq!(base_dir, ".");
        assert_eq!(release_tag, "current");
      }
      _ => panic!("expected MakeIndicStardictTar"),
    }

    let cli_kebab = Cli::try_parse_from([
      "dict-tools",
      "addStandardHeadwords",
      "--dict-pattern",
      "demo.*",
      "--overwrite=true",
      "--base-dir",
      "/tmp",
    ])
    .unwrap();
    match cli_kebab.command {
      Commands::AddStandardHeadwords {
        dict_pattern,
        overwrite,
        base_dir,
      } => {
        assert_eq!(dict_pattern, "demo.*");
        assert!(overwrite);
        assert_eq!(base_dir, "/tmp");
      }
      _ => panic!("expected AddStandardHeadwords"),
    }
  }

  #[test]
  fn cli_runs_add_standard_headwords_and_per_headword_md() {
    let dir = tempdir().unwrap();
    let src = dir.path().join("sa-head");
    let d = src.join("demo");
    fs::create_dir_all(&d).unwrap();
    let bab = d.join("demo.babylon");
    fs::write(&bab, "#bookname=demo\n\nराम\nRama\n\n").unwrap();

    let rc = run_from([
      "dict-tools",
      "addStandardHeadwords",
      "--dictPattern=.*",
      "--overwrite=true",
      &format!("--baseDir={}", src.display()),
    ])
    .unwrap();
    assert_eq!(rc, 0);
    let final_bab = d.join("demo.babylon_final");
    assert!(final_bab.is_file());
    let content = fs::read_to_string(&final_bab).unwrap();
    assert!(content.contains("rAma"));
    assert!(content.contains("rāma"));

    let md_dst = dir.path().join("md_out");
    let rc2 = run_from([
      "dict-tools",
      "makePerHeadwordMdFiles",
      &format!("--sourcePath={}", src.display()),
      &format!("--destinationPath={}", md_dst.display()),
    ])
    .unwrap();
    assert_eq!(rc2, 0);
    assert!(md_dst.join("demo").join("_index.md").is_file());
  }
}
