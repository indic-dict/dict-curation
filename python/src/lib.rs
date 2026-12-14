//! PyO3 bindings for the `dict_curation` core crate.
//!
//! The Python package is a thin shell over this module (`dict_curation._core`);
//! all core logic lives in the `dict_curation` Rust crate.

use std::path::{Path, PathBuf};

use indexmap::IndexMap;
use pyo3::create_exception;
use pyo3::exceptions::{PyIOError, PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

use dict_curation::{Definition, DictCurationError};

create_exception!(_core, DictCurationPyError, PyRuntimeError, "dict_curation core error");

fn to_pyerr(err: DictCurationError) -> PyErr {
  match err {
    DictCurationError::Io(e) => PyIOError::new_err(e.to_string()),
    DictCurationError::ZipSlip(msg) => PyIOError::new_err(msg),
    DictCurationError::InvalidInput(msg) => PyValueError::new_err(msg),
    DictCurationError::Regex(e) => PyValueError::new_err(e.to_string()),
    other => DictCurationPyError::new_err(other.to_string()),
  }
}

fn conv<T>(res: dict_curation::Result<T>) -> PyResult<T> {
  res.map_err(to_pyerr)
}

fn dict_to_indexmap(dict: &Bound<'_, PyDict>) -> PyResult<IndexMap<String, String>> {
  let mut map = IndexMap::new();
  for (k, v) in dict.iter() {
    map.insert(k.extract::<String>()?, v.extract::<String>()?);
  }
  Ok(map)
}

fn indexmap_to_pydict<'py>(py: Python<'py>, map: &IndexMap<String, String>) -> PyResult<Bound<'py, PyDict>> {
  let d = PyDict::new(py);
  for (k, v) in map {
    d.set_item(k, v)?;
  }
  Ok(d)
}

// ---------- babylon ----------

#[pyfunction]
fn babylon_find_files(dir_path: &str) -> Vec<String> {
  dict_curation::babylon::find_babylon_files(Path::new(dir_path))
    .into_iter()
    .map(|p| p.to_string_lossy().into_owned())
    .collect()
}

#[pyfunction]
#[pyo3(signature = (dest_path, definitions, headers=None))]
fn babylon_dump(
  dest_path: &str,
  definitions: Vec<(Vec<String>, String)>,
  headers: Option<&Bound<'_, PyDict>>,
) -> PyResult<()> {
  let defs: Vec<Definition> = definitions
    .into_iter()
    .map(|(headwords_tuple, meaning)| Definition {
      headwords_tuple,
      meaning,
    })
    .collect();
  let hdr_map = match headers {
    Some(d) => Some(dict_to_indexmap(d)?),
    None => None,
  };
  conv(dict_curation::babylon::dump(
    Path::new(dest_path),
    &defs,
    hdr_map.as_ref(),
  ))
}

#[pyfunction]
#[pyo3(signature = (file_path, transformer, dry_run=false))]
fn babylon_transform_file(
  file_path: &str,
  transformer: Py<PyAny>,
  dry_run: bool,
) -> PyResult<()> {
  let res = dict_curation::babylon::transform_file(
    Path::new(file_path),
    |headwords, definition| {
      Python::attach(|py| {
        let out = transformer
          .call1(py, (headwords.to_vec(), definition))
          .map_err(|e| DictCurationError::Message(e.to_string()))?;
        let pair: (Vec<String>, String) = out
          .extract(py)
          .map_err(|e: PyErr| DictCurationError::Message(e.to_string()))?;
        Ok(pair)
      })
    },
    dry_run,
  );
  conv(res)
}

#[pyfunction]
fn babylon_get_headers<'py>(py: Python<'py>, file_path: &str) -> PyResult<Bound<'py, PyDict>> {
  let map = conv(dict_curation::babylon::header_helper::get_headers(Path::new(
    file_path,
  )))?;
  indexmap_to_pydict(py, &map)
}

#[pyfunction]
fn babylon_set_headers(file_path: &str, headers: &Bound<'_, PyDict>) -> PyResult<()> {
  let map = dict_to_indexmap(headers)?;
  conv(dict_curation::babylon::header_helper::set_headers(
    Path::new(file_path),
    &map,
  ))
}

#[pyfunction]
#[pyo3(signature = (headers=None))]
fn babylon_set_html_headers<'py>(
  py: Python<'py>,
  headers: Option<&Bound<'py, PyDict>>,
) -> PyResult<Bound<'py, PyDict>> {
  let mut map = match headers {
    Some(d) => dict_to_indexmap(d)?,
    None => IndexMap::new(),
  };
  dict_curation::babylon::header_helper::set_html_headers(&mut map);
  if let Some(d) = headers {
    d.set_item("sametypesequence", "h")?;
    d.set_item("stripmethod", "keep")?;
    return Ok(d.clone());
  }
  indexmap_to_pydict(py, &map)
}

#[pyfunction]
fn babylon_get_default_headers<'py>(
  py: Python<'py>,
  file_path: &str,
) -> PyResult<Bound<'py, PyDict>> {
  let map = conv(dict_curation::babylon::header_helper::get_default_headers(
    Path::new(file_path),
  ))?;
  indexmap_to_pydict(py, &map)
}

#[pyfunction]
fn babylon_get_non_header_line_1_index(file_path: &str) -> PyResult<usize> {
  conv(dict_curation::babylon::header_helper::get_non_header_line_1_index(Path::new(file_path)))
}

#[pyfunction]
fn babylon_get_main_language(file_path: &str) -> PyResult<String> {
  conv(dict_curation::babylon::language::get_main_language(file_path))
}

#[pyfunction]
fn babylon_deduce_entry_language(file_path: &str) -> PyResult<String> {
  conv(dict_curation::babylon::language::deduce_entry_language(
    file_path,
  ))
}

#[pyfunction]
fn babylon_deduce_source_language(file_path: &str) -> PyResult<String> {
  conv(dict_curation::babylon::language::deduce_source_language(
    file_path,
  ))
}

#[pyfunction]
#[pyo3(signature = (file_path, dest_language=None, src_language=None))]
fn babylon_get_language_pair_string(
  file_path: &str,
  dest_language: Option<&str>,
  src_language: Option<&str>,
) -> PyResult<String> {
  conv(dict_curation::babylon::language::get_language_pair_string(
    file_path,
    dest_language,
    src_language,
  ))
}

#[pyfunction]
#[pyo3(signature = (file_path, src_language=None, dest_language=None))]
fn babylon_set_languages(
  file_path: &str,
  src_language: Option<&str>,
  dest_language: Option<&str>,
) -> PyResult<()> {
  conv(dict_curation::babylon::language::set_languages(
    Path::new(file_path),
    src_language,
    dest_language,
  ))
}

#[pyfunction]
fn babylon_get_headwords(in_path: &str) -> PyResult<Vec<String>> {
  conv(dict_curation::babylon::headwords_helper::get_headwords(
    Path::new(in_path),
  ))
}

#[pyfunction]
#[pyo3(signature = (in_path, do_fix_newlines=false))]
fn babylon_get_definitions(
  in_path: &str,
  do_fix_newlines: bool,
) -> PyResult<(Vec<(String, (Vec<String>, String))>, Vec<(Vec<String>, String)>)> {
  let res = conv(dict_curation::babylon::definitions_helper::get_definitions(
    Path::new(in_path),
    do_fix_newlines,
  ))?;
  let map_entries = res
    .map
    .into_iter()
    .map(|(k, d)| (k, (d.headwords_tuple, d.meaning)))
    .collect();
  let list_entries = res
    .list
    .into_iter()
    .map(|d| (d.headwords_tuple, d.meaning))
    .collect();
  Ok((map_entries, list_entries))
}

#[pyfunction]
fn babylon_fix_newlines(lines: Vec<String>) -> Vec<String> {
  dict_curation::babylon::cleaner::fix_newlines(lines)
}

#[pyfunction]
#[pyo3(signature = (out_path_dir, glob_pattern="**/*.babylon"))]
fn babylon_join_segments_in_dir(out_path_dir: &str, glob_pattern: &str) -> PyResult<()> {
  conv(dict_curation::babylon::cleaner::join_babylon_segments_in_dir(
    Path::new(out_path_dir),
    glob_pattern,
  ))
}

#[pyfunction]
fn babylon_split_to_chunks(input_path: &str, num_chunks: usize) -> PyResult<()> {
  conv(dict_curation::babylon::cleaner::split_to_chunks(
    Path::new(input_path),
    num_chunks,
  ))
}

#[pyfunction]
#[pyo3(signature = (file_path, out_path_dir=None))]
fn babylon_split_to_per_headword_segments(
  file_path: &str,
  out_path_dir: Option<&str>,
) -> PyResult<()> {
  conv(
    dict_curation::babylon::cleaner::split_to_per_headword_babylon_segments(
      Path::new(file_path),
      out_path_dir.map(Path::new),
    ),
  )
}

#[pyfunction]
fn babylon_dump_headwords_file(in_path: &str, out_path: &str) -> PyResult<()> {
  conv(dict_curation::babylon::exporter::dump_headwords_file(
    Path::new(in_path),
    Path::new(out_path),
  ))
}

#[pyfunction]
fn babylon_dump_definitions_file(in_path: &str, out_path: &str) -> PyResult<()> {
  conv(dict_curation::babylon::exporter::dump_definitions_file(
    Path::new(in_path),
    Path::new(out_path),
  ))
}

#[pyfunction]
#[pyo3(signature = (headwords, definition, source_script="iast", dest_script="devanagari"))]
fn babylon_transliterate_headword_with_sanscript(
  headwords: Vec<String>,
  definition: &str,
  source_script: &str,
  dest_script: &str,
) -> PyResult<(Vec<String>, String)> {
  conv(
    dict_curation::babylon::lipi::transliterate_headword_with_sanscript(
      &headwords,
      definition,
      source_script,
      dest_script,
    ),
  )
}

#[pyfunction]
fn babylon_remove_devanagari_headwords(
  headwords: Vec<String>,
  definition: &str,
) -> (Vec<String>, String) {
  dict_curation::babylon::lipi::remove_devanagari_headwords(&headwords, definition)
}

#[pyfunction]
fn babylon_add_lazy_anusvaara_headwords(
  headwords: Vec<String>,
  definition: &str,
  source_script: &str,
) -> PyResult<(Vec<String>, String)> {
  conv(dict_curation::babylon::lipi::add_lazy_anusvaara_headwords(
    &headwords,
    definition,
    source_script,
  ))
}

// ---------- csv_importer ----------

#[pyfunction]
#[pyo3(signature = (source_file_path, dest_file_path, delimiter=","))]
fn import_2col_dict(source_file_path: &str, dest_file_path: &str, delimiter: &str) -> PyResult<()> {
  let bytes = delimiter.as_bytes();
  if bytes.len() != 1 {
    return Err(PyValueError::new_err(format!(
      "delimiter must be a single ASCII byte, got {delimiter:?}"
    )));
  }
  conv(dict_curation::csv_importer::import_2col_dict(
    Path::new(source_file_path),
    Path::new(dest_file_path),
    bytes[0],
  ))
}

// ---------- stardict.headwords ----------

#[pyfunction]
fn detect_indic_script(word: &str) -> Option<&'static str> {
  dict_curation::stardict::headwords::detect_indic_script(word)
}

#[pyfunction]
fn get_non_anusvara_variant(text: &str) -> String {
  dict_curation::stardict::headwords::get_non_anusvara_variant(text)
}

#[pyfunction]
fn transliterate_brahmic_to_dev(text: &str, src_scheme: &str) -> PyResult<String> {
  conv(dict_curation::stardict::headwords::transliterate_brahmic_to_dev(text, src_scheme))
}

#[pyfunction]
fn transliterate_dev_to_roman(text: &str, dest_scheme: &str) -> PyResult<String> {
  conv(dict_curation::stardict::headwords::transliterate_dev_to_roman(text, dest_scheme))
}

#[pyfunction]
fn headword_sort_key(word: &str) -> (i64, String) {
  dict_curation::stardict::headwords::headword_sort_key(word)
}

#[pyfunction]
#[pyo3(signature = (headwords, add_latin=false, sort=true))]
fn transform_standard_headwords(
  headwords: Vec<String>,
  add_latin: bool,
  sort: bool,
) -> PyResult<Vec<String>> {
  conv(dict_curation::stardict::headwords::transform_standard_headwords(
    &headwords,
    add_latin,
    sort,
  ))
}

#[pyfunction]
#[pyo3(signature = (infile_str, output_ext="babylon_final", headword_transformer=None, sort=true))]
fn fix_headwords(
  infile_str: &str,
  output_ext: &str,
  headword_transformer: Option<Py<PyAny>>,
  sort: bool,
) -> PyResult<String> {
  let out = match headword_transformer {
    None => conv(dict_curation::stardict::headwords::fix_headwords::<
      fn(Vec<String>) -> dict_curation::Result<Vec<String>>,
    >(Path::new(infile_str), output_ext, None, sort))?,
    Some(py_fn) => conv(dict_curation::stardict::headwords::fix_headwords(
      Path::new(infile_str),
      output_ext,
      Some(|orig: Vec<String>| {
        Python::attach(|py| {
          let obj = py_fn
            .call1(py, (orig,))
            .map_err(|e| DictCurationError::Message(e.to_string()))?;
          let items: Vec<String> = obj
            .extract(py)
            .map_err(|e: PyErr| DictCurationError::Message(e.to_string()))?;
          Ok(items)
        })
      }),
      sort,
    ))?,
  };
  Ok(out.to_string_lossy().into_owned())
}

#[pyfunction]
#[pyo3(signature = (infile_str, output_ext="babylon_final", batch_size=2000, sort=true))]
fn add_standard_headwords(
  infile_str: &str,
  output_ext: &str,
  batch_size: usize,
  sort: bool,
) -> PyResult<String> {
  let out = conv(dict_curation::stardict::headwords::add_standard_headwords(
    Path::new(infile_str),
    output_ext,
    batch_size,
    sort,
  ))?;
  Ok(out.to_string_lossy().into_owned())
}

// ---------- stardict.tar_utils ----------

#[pyfunction]
fn is_stardict_tar_member(path: &str) -> bool {
  dict_curation::stardict::tar_utils::is_stardict_tar_member(Path::new(path))
}

#[pyfunction]
fn extract_tar_atomically(tar_path: &str, destination_path: &str) -> PyResult<()> {
  conv(dict_curation::stardict::tar_utils::extract_tar_atomically(
    Path::new(tar_path),
    Path::new(destination_path),
  ))
}

#[pyfunction]
fn create_stardict_tar(files: Vec<String>, dest_tar_path: &str) -> PyResult<String> {
  let paths: Vec<PathBuf> = files.into_iter().map(PathBuf::from).collect();
  let out = conv(dict_curation::stardict::tar_utils::create_stardict_tar(
    &paths,
    Path::new(dest_tar_path),
  ))?;
  Ok(out.to_string_lossy().into_owned())
}

#[pyfunction]
fn get_timestamp_from_name(file_name: &str) -> Option<String> {
  dict_curation::stardict::tar_utils::get_timestamp_from_name(file_name)
}

#[pyfunction]
fn get_dict_id_from_name(file_name: &str) -> String {
  dict_curation::stardict::tar_utils::get_dict_id_from_name(file_name)
}

#[pyfunction]
fn write_release_files_list_md(md_path: &str, urls: Vec<String>) -> PyResult<String> {
  let out = conv(dict_curation::stardict::tar_utils::write_release_files_list_md(
    Path::new(md_path),
    &urls,
  ))?;
  Ok(out.to_string_lossy().into_owned())
}

#[pyfunction]
#[pyo3(signature = (md_path, url_base, github_repo=None, ext="tar.gz"))]
fn write_files_list_md(
  md_path: &str,
  url_base: &str,
  github_repo: Option<&GithubRepo>,
  ext: &str,
) -> PyResult<String> {
  let out = conv(dict_curation::stardict::tar_utils::write_files_list_md(
    Path::new(md_path),
    url_base,
    github_repo.map(|g| &g.inner),
    ext,
  ))?;
  Ok(out.to_string_lossy().into_owned())
}

// ---------- stardict.github_repo ----------

#[pyclass(name = "ReleaseAsset", from_py_object)]
#[derive(Clone)]
struct ReleaseAsset {
  #[pyo3(get, set)]
  id: u64,
  #[pyo3(get, set)]
  name: String,
  #[pyo3(get, set)]
  browser_download_url: String,
  #[pyo3(get, set)]
  size: u64,
}

#[pymethods]
impl ReleaseAsset {
  #[new]
  fn new(id: u64, name: String, browser_download_url: String, size: u64) -> Self {
    Self {
      id,
      name,
      browser_download_url,
      size,
    }
  }
}

impl From<dict_curation::stardict::github_repo::ReleaseAsset> for ReleaseAsset {
  fn from(a: dict_curation::stardict::github_repo::ReleaseAsset) -> Self {
    Self {
      id: a.id,
      name: a.name,
      browser_download_url: a.browser_download_url,
      size: a.size,
    }
  }
}

impl From<&ReleaseAsset> for dict_curation::stardict::github_repo::ReleaseAsset {
  fn from(a: &ReleaseAsset) -> Self {
    Self {
      id: a.id,
      name: a.name.clone(),
      browser_download_url: a.browser_download_url.clone(),
      size: a.size,
    }
  }
}

#[pyclass(name = "GithubRepo", from_py_object)]
#[derive(Clone)]
struct GithubRepo {
  inner: dict_curation::stardict::github_repo::GithubRepo,
}

#[pymethods]
impl GithubRepo {
  #[new]
  #[pyo3(signature = (github_org, github_repo, github_token=None, branch=None, timeout=300))]
  fn new(
    github_org: String,
    github_repo: String,
    github_token: Option<String>,
    branch: Option<String>,
    timeout: u64,
  ) -> Self {
    Self {
      inner: dict_curation::stardict::github_repo::GithubRepo::new(
        github_org,
        github_repo,
        github_token,
        branch,
        timeout,
      ),
    }
  }

  #[getter]
  fn github_org(&self) -> &str {
    &self.inner.github_org
  }

  #[getter]
  fn github_repo(&self) -> &str {
    &self.inner.github_repo
  }

  #[getter]
  fn github_token(&self) -> Option<&str> {
    self.inner.github_token.as_deref()
  }

  #[getter]
  fn branch(&self) -> Option<&str> {
    self.inner.branch.as_deref()
  }

  #[getter]
  fn timeout(&self) -> u64 {
    self.inner.timeout_secs
  }

  #[classmethod]
  #[pyo3(signature = (url, github_token=None))]
  fn from_url(_cls: &Bound<'_, pyo3::types::PyType>, url: &str, github_token: Option<String>) -> PyResult<Self> {
    let inner = conv(dict_curation::stardict::github_repo::GithubRepo::from_url(
      url,
      github_token,
    ))?;
    Ok(Self { inner })
  }

  #[staticmethod]
  fn get_github_org_repo_branch(url: &str) -> PyResult<(String, String, String)> {
    conv(dict_curation::stardict::github_repo::GithubRepo::get_github_org_repo_branch(url))
  }

  #[pyo3(signature = (tag="current"))]
  fn release_base_download_url(&self, tag: &str) -> String {
    self.inner.release_base_download_url(tag)
  }

  #[pyo3(signature = (tag="current"))]
  fn get_release_by_tag(&self, tag: &str) -> Option<(u64, String)> {
    self.inner.get_release_by_tag(tag)
  }

  #[pyo3(signature = (tag="current"))]
  fn ensure_release(&self, tag: &str) -> PyResult<(u64, String)> {
    conv(self.inner.ensure_release(tag))
  }

  #[pyo3(signature = (tag="current"))]
  fn get_release_assets(&self, tag: &str) -> Vec<ReleaseAsset> {
    self
      .inner
      .get_release_assets(tag)
      .into_iter()
      .map(ReleaseAsset::from)
      .collect()
  }

  #[pyo3(signature = (file_name_prefix, tag="current"))]
  fn get_file_name_timestamp_from_github_release(
    &self,
    file_name_prefix: &str,
    tag: &str,
  ) -> Option<String> {
    self
      .inner
      .get_file_name_timestamp_from_github_release(file_name_prefix, tag)
  }

  #[pyo3(signature = (file_path, file_name_prefix, tag="current", existing_assets=None, release_info=None))]
  fn upload_release_asset(
    &self,
    file_path: &str,
    file_name_prefix: &str,
    tag: &str,
    existing_assets: Option<&Bound<'_, PyList>>,
    release_info: Option<(u64, String)>,
  ) -> PyResult<String> {
    match existing_assets {
      Some(py_list) => {
        let mut rust_assets: Vec<dict_curation::stardict::github_repo::ReleaseAsset> = Vec::new();
        for item in py_list.iter() {
          let ra: PyRef<'_, ReleaseAsset> = item.extract()?;
          rust_assets.push((&*ra).into());
        }
        let url = conv(self.inner.upload_release_asset(
          Path::new(file_path),
          file_name_prefix,
          tag,
          Some(&mut rust_assets),
          release_info,
        ))?;
        let py = py_list.py();
        py_list.call_method0("clear")?;
        for a in rust_assets {
          py_list.append(Py::new(py, ReleaseAsset::from(a))?)?;
        }
        Ok(url)
      }
      None => conv(self.inner.upload_release_asset(
        Path::new(file_path),
        file_name_prefix,
        tag,
        None,
        release_info,
      )),
    }
  }

  fn get_git_path(&self, file_path: &str) -> String {
    self.inner.get_git_path(file_path)
  }

  #[pyo3(signature = (file_path, branch=None))]
  fn get_github_update_time(&self, file_path: &str, branch: Option<&str>) -> Option<String> {
    self.inner.get_github_update_time(file_path, branch)
  }

  fn get_dir_contents_json(&self, dir_path: &str) -> String {
    let items = self.inner.get_dir_contents(dir_path);
    format!(
      "[{}]",
      items
        .into_iter()
        .map(|v| v.to_string())
        .collect::<Vec<_>>()
        .join(",")
    )
  }

  #[pyo3(signature = (tar_dir_file_path, extension="tar.gz"))]
  fn get_content_list_json(&self, tar_dir_file_path: &str, extension: &str) -> String {
    let items = self.inner.get_content_list(tar_dir_file_path, extension);
    format!(
      "[{}]",
      items
        .into_iter()
        .map(|v| v.to_string())
        .collect::<Vec<_>>()
        .join(",")
    )
  }
}

// ---------- stardict.installer ----------

#[pyfunction]
#[pyo3(signature = (url, timeout=20))]
fn get_urls_from_index_md(url: &str, timeout: u64) -> Vec<String> {
  dict_curation::stardict::installer::get_urls_from_index_md(url, timeout)
}

#[pyfunction]
#[pyo3(signature = (url, dest_path, timeout=180))]
fn download_to_file(url: &str, dest_path: &str, timeout: u64) -> PyResult<()> {
  conv(dict_curation::stardict::installer::download_to_file(
    url,
    Path::new(dest_path),
    timeout,
  ))
}

#[pyfunction]
#[pyo3(signature = (destination, index_of_indices_url=dict_curation::stardict::installer::DEFAULT_INDEX_URL, dict_filter_regex=".*", overwrite=false, max_workers=8))]
fn install_stardict(
  destination: &str,
  index_of_indices_url: &str,
  dict_filter_regex: &str,
  overwrite: bool,
  max_workers: usize,
) -> PyResult<std::collections::HashMap<String, Vec<String>>> {
  conv(dict_curation::stardict::installer::install(
    destination,
    index_of_indices_url,
    dict_filter_regex,
    overwrite,
    max_workers,
  ))
}

// ---------- stardict.builder ----------

#[pyfunction]
#[pyo3(signature = (file_pattern=".*", base_dir="."))]
fn get_matching_directories(file_pattern: &str, base_dir: &str) -> PyResult<Vec<String>> {
  let dirs = conv(dict_curation::stardict::builder::get_matching_directories(
    file_pattern,
    Path::new(base_dir),
  ))?;
  Ok(dirs
    .into_iter()
    .map(|p| p.to_string_lossy().into_owned())
    .collect())
}

#[pyfunction]
fn get_recursive_dict_dir_paths(base_paths: Vec<String>) -> Vec<String> {
  let paths: Vec<PathBuf> = base_paths.into_iter().map(PathBuf::from).collect();
  dict_curation::stardict::builder::get_recursive_dict_dirs(&paths)
    .into_iter()
    .map(|d| d.dir_path.to_string_lossy().into_owned())
    .collect()
}

#[pyfunction]
#[pyo3(signature = (dest_path, word, prefix_path_depth=4))]
fn get_per_headword_md_path(dest_path: &str, word: &str, prefix_path_depth: usize) -> String {
  dict_curation::stardict::builder::get_per_headword_md_path(
    Path::new(dest_path),
    word,
    prefix_path_depth,
  )
  .to_string_lossy()
  .into_owned()
}

#[pyfunction]
#[pyo3(signature = (babylon_path, dict_name, dest_path, headword_pattern=".+", prefix_path_depth=4, entry_separator="----------"))]
fn dump_per_headword_markdown_files(
  babylon_path: &str,
  dict_name: &str,
  dest_path: &str,
  headword_pattern: &str,
  prefix_path_depth: usize,
  entry_separator: &str,
) -> PyResult<()> {
  conv(dict_curation::stardict::builder::dump_per_headword_markdown_files(
    Path::new(babylon_path),
    dict_name,
    Path::new(dest_path),
    headword_pattern,
    prefix_path_depth,
    entry_separator,
  ))
}

#[pyfunction]
#[pyo3(signature = (source_dir=".", dest_dir="."))]
fn make_per_headword_md_files(source_dir: &str, dest_dir: &str) -> PyResult<()> {
  conv(dict_curation::stardict::builder::make_per_headword_md_files(
    Path::new(source_dir),
    Path::new(dest_dir),
  ))
}

#[pyfunction]
#[pyo3(signature = (dict_pattern=".*", overwrite=false, base_dir="."))]
fn add_standard_headwords_batch(dict_pattern: &str, overwrite: bool, base_dir: &str) -> PyResult<()> {
  conv(dict_curation::stardict::builder::add_standard_headwords_batch(
    dict_pattern,
    overwrite,
    Path::new(base_dir),
  ))
}

#[pyfunction]
#[pyo3(signature = (dict_pattern=".*", babylon_binary="/usr/lib/stardict-tools/babylon", overwrite=false, base_dir="."))]
fn make_stardict_batch(
  dict_pattern: &str,
  babylon_binary: &str,
  overwrite: bool,
  base_dir: &str,
) -> PyResult<()> {
  conv(dict_curation::stardict::builder::make_stardict_batch(
    dict_pattern,
    babylon_binary,
    overwrite,
    Path::new(base_dir),
  ))
}

#[pyfunction]
#[pyo3(signature = (dict_pattern=".*", tar_base_url="", overwrite=false, base_dir="."))]
fn make_tars_batch(
  dict_pattern: &str,
  tar_base_url: &str,
  overwrite: bool,
  base_dir: &str,
) -> PyResult<()> {
  conv(dict_curation::stardict::builder::make_tars_batch(
    dict_pattern,
    tar_base_url,
    overwrite,
    Path::new(base_dir),
  ))
}

#[pyfunction]
fn write_tars_list(destination_path: &str, url_base: &str) -> PyResult<String> {
  let out = conv(dict_curation::stardict::builder::write_tars_list(
    Path::new(destination_path),
    url_base,
  ))?;
  Ok(out.to_string_lossy().into_owned())
}

#[pyfunction]
fn compress_all_dicts(input_paths: Vec<String>, destination_path: &str) -> PyResult<String> {
  let paths: Vec<PathBuf> = input_paths.into_iter().map(PathBuf::from).collect();
  let out = conv(dict_curation::stardict::builder::compress_all_dicts(
    &paths,
    Path::new(destination_path),
  ))?;
  Ok(out.to_string_lossy().into_owned())
}

#[pyfunction]
#[pyo3(signature = (dict_pattern=".*", babylon_binary="/usr/lib/stardict-tools/babylon", tar_base_url="", github_token=None, overwrite=false, base_dir=".", release_tag="current"))]
fn make_indic_stardict_tar(
  dict_pattern: &str,
  babylon_binary: &str,
  tar_base_url: &str,
  github_token: Option<String>,
  overwrite: bool,
  base_dir: &str,
  release_tag: &str,
) -> PyResult<()> {
  conv(dict_curation::stardict::builder::make_indic_stardict_tar(
    dict_pattern,
    babylon_binary,
    tar_base_url,
    github_token,
    overwrite,
    Path::new(base_dir),
    release_tag,
  ))
}

#[pyfunction]
fn dict_folder_inspect(
  dir_path: &str,
) -> (
  String,
  String,
  Option<String>,
  Option<String>,
  Option<String>,
  Option<String>,
  Option<String>,
  Option<String>,
) {
  let f = dict_curation::stardict::builder::DictionaryFolder::new(Path::new(dir_path));
  (
    f.dir_path.to_string_lossy().into_owned(),
    f.name,
    f.babylon_file.map(|p| p.to_string_lossy().into_owned()),
    f.babylon_final_file.map(|p| p.to_string_lossy().into_owned()),
    f.ifo_file.map(|p| p.to_string_lossy().into_owned()),
    f.dict_file.map(|p| p.to_string_lossy().into_owned()),
    f.dict_dz_file.map(|p| p.to_string_lossy().into_owned()),
    f.tar_file.map(|p| p.to_string_lossy().into_owned()),
  )
}

#[pyfunction]
fn dict_folder_babylon_final_newer(dir_path: &str) -> bool {
  let mut f = dict_curation::stardict::builder::DictionaryFolder::new(Path::new(dir_path));
  f.babylon_final_newer_than_babylon()
}

#[pyfunction]
fn dict_folder_local_timestamp(dir_path: &str) -> String {
  let mut f = dict_curation::stardict::builder::DictionaryFolder::new(Path::new(dir_path));
  f.get_local_timestamp_string()
}

#[pyfunction]
fn dict_folder_run_compiler(dir_path: &str, babylon_binary: &str) -> PyResult<()> {
  let mut f = dict_curation::stardict::builder::DictionaryFolder::new(Path::new(dir_path));
  conv(f.run_compiler_and_dictzip(babylon_binary))
}

#[pyfunction]
#[pyo3(signature = (dir_path, file_pattern=None, timestamp=None))]
fn dict_folder_make_tar(
  dir_path: &str,
  file_pattern: Option<&str>,
  timestamp: Option<&str>,
) -> PyResult<Option<String>> {
  let mut f = dict_curation::stardict::builder::DictionaryFolder::new(Path::new(dir_path));
  let compiled = match file_pattern {
    Some(p) => Some(regex::Regex::new(&format!("^(?:{p})$")).map_err(DictCurationError::Regex).map_err(to_pyerr)?),
    None => None,
  };
  let res = conv(f.make_tar(compiled.as_ref(), timestamp))?;
  Ok(res.map(|p| p.to_string_lossy().into_owned()))
}

#[pyfunction]
#[pyo3(signature = (dir_path, max_bytes=99_000_000))]
fn dict_folder_delete_large_intermediate_files(dir_path: &str, max_bytes: u64) -> PyResult<()> {
  let mut f = dict_curation::stardict::builder::DictionaryFolder::new(Path::new(dir_path));
  conv(f.delete_large_intermediate_files(max_bytes))
}

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
  m.add("DictCurationError", m.py().get_type::<DictCurationPyError>())?;

  // babylon
  m.add_function(wrap_pyfunction!(babylon_find_files, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_dump, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_transform_file, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_get_headers, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_set_headers, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_set_html_headers, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_get_default_headers, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_get_non_header_line_1_index, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_get_main_language, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_deduce_entry_language, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_deduce_source_language, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_get_language_pair_string, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_set_languages, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_get_headwords, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_get_definitions, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_fix_newlines, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_join_segments_in_dir, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_split_to_chunks, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_split_to_per_headword_segments, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_dump_headwords_file, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_dump_definitions_file, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_transliterate_headword_with_sanscript, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_remove_devanagari_headwords, m)?)?;
  m.add_function(wrap_pyfunction!(babylon_add_lazy_anusvaara_headwords, m)?)?;

  // csv_importer
  m.add_function(wrap_pyfunction!(import_2col_dict, m)?)?;

  // stardict
  m.add_function(wrap_pyfunction!(detect_indic_script, m)?)?;
  m.add_function(wrap_pyfunction!(get_non_anusvara_variant, m)?)?;
  m.add_function(wrap_pyfunction!(transliterate_brahmic_to_dev, m)?)?;
  m.add_function(wrap_pyfunction!(transliterate_dev_to_roman, m)?)?;
  m.add_function(wrap_pyfunction!(headword_sort_key, m)?)?;
  m.add_function(wrap_pyfunction!(transform_standard_headwords, m)?)?;
  m.add_function(wrap_pyfunction!(fix_headwords, m)?)?;
  m.add_function(wrap_pyfunction!(add_standard_headwords, m)?)?;

  m.add_function(wrap_pyfunction!(is_stardict_tar_member, m)?)?;
  m.add_function(wrap_pyfunction!(extract_tar_atomically, m)?)?;
  m.add_function(wrap_pyfunction!(create_stardict_tar, m)?)?;
  m.add_function(wrap_pyfunction!(get_timestamp_from_name, m)?)?;
  m.add_function(wrap_pyfunction!(get_dict_id_from_name, m)?)?;
  m.add_function(wrap_pyfunction!(write_release_files_list_md, m)?)?;
  m.add_function(wrap_pyfunction!(write_files_list_md, m)?)?;

  m.add_class::<ReleaseAsset>()?;
  m.add_class::<GithubRepo>()?;

  m.add_function(wrap_pyfunction!(get_urls_from_index_md, m)?)?;
  m.add_function(wrap_pyfunction!(download_to_file, m)?)?;
  m.add_function(wrap_pyfunction!(install_stardict, m)?)?;

  m.add_function(wrap_pyfunction!(get_matching_directories, m)?)?;
  m.add_function(wrap_pyfunction!(get_recursive_dict_dir_paths, m)?)?;
  m.add_function(wrap_pyfunction!(get_per_headword_md_path, m)?)?;
  m.add_function(wrap_pyfunction!(dump_per_headword_markdown_files, m)?)?;
  m.add_function(wrap_pyfunction!(make_per_headword_md_files, m)?)?;
  m.add_function(wrap_pyfunction!(add_standard_headwords_batch, m)?)?;
  m.add_function(wrap_pyfunction!(make_stardict_batch, m)?)?;
  m.add_function(wrap_pyfunction!(make_tars_batch, m)?)?;
  m.add_function(wrap_pyfunction!(write_tars_list, m)?)?;
  m.add_function(wrap_pyfunction!(compress_all_dicts, m)?)?;
  m.add_function(wrap_pyfunction!(make_indic_stardict_tar, m)?)?;
  m.add_function(wrap_pyfunction!(dict_folder_inspect, m)?)?;
  m.add_function(wrap_pyfunction!(dict_folder_babylon_final_newer, m)?)?;
  m.add_function(wrap_pyfunction!(dict_folder_local_timestamp, m)?)?;
  m.add_function(wrap_pyfunction!(dict_folder_run_compiler, m)?)?;
  m.add_function(wrap_pyfunction!(dict_folder_make_tar, m)?)?;
  m.add_function(wrap_pyfunction!(dict_folder_delete_large_intermediate_files, m)?)?;
  Ok(())
}
