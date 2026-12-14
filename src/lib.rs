//! Dictionary curation, Babylon/StarDict build, headword expansion, and installer toolkit.
//!
//! The Python package `dict_curation` is a thin shell over this crate
//! (via the PyO3 bindings in the `python/` workspace member).

pub mod babylon;
pub mod csv_importer;
pub mod stardict;

use std::io;

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct Definition {
  pub headwords_tuple: Vec<String>,
  pub meaning: String,
}

#[derive(Debug, thiserror::Error)]
pub enum DictCurationError {
  #[error(transparent)]
  Io(#[from] io::Error),
  #[error(transparent)]
  CurationUtils(#[from] curation_utils::file_helper::FileHelperError),
  #[error(transparent)]
  Regex(#[from] regex::Error),
  #[error(transparent)]
  Csv(#[from] csv::Error),
  #[error(transparent)]
  Json(#[from] serde_json::Error),
  #[error("invalid input: {0}")]
  InvalidInput(String),
  #[error("{0}")]
  ZipSlip(String),
  #[error("HTTP error: {0}")]
  Http(String),
  #[error("{0}")]
  Message(String),
}

pub type Result<T> = std::result::Result<T, DictCurationError>;
