use std::collections::HashMap;
use std::fs::File;
use std::path::Path;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use regex::Regex;
use serde::{Deserialize, Serialize};
use url::form_urlencoded;

use crate::stardict::tar_utils::get_timestamp_from_name;
use crate::{DictCurationError, Result};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ReleaseAsset {
  pub id: u64,
  pub name: String,
  pub browser_download_url: String,
  pub size: u64,
}

#[derive(Debug, Clone)]
pub struct GithubRepo {
  pub github_org: String,
  pub github_repo: String,
  pub github_token: Option<String>,
  pub branch: Option<String>,
  pub timeout_secs: u64,
  commit_time_cache: Arc<Mutex<HashMap<(String, Option<String>), Option<String>>>>,
}

fn encode_path_component(s: &str) -> String {
  let mut out = String::with_capacity(s.len());
  for b in s.as_bytes() {
    match b {
      b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
        out.push(*b as char);
      }
      _ => {
        out.push_str(&format!("%{:02X}", b));
      }
    }
  }
  out
}

fn encode_path_preserve_slash(s: &str) -> String {
  s.split('/')
    .map(encode_path_component)
    .collect::<Vec<_>>()
    .join("/")
}

impl GithubRepo {
  pub fn new(
    github_org: impl Into<String>,
    github_repo: impl Into<String>,
    github_token: Option<String>,
    branch: Option<String>,
    timeout_secs: u64,
  ) -> Self {
    let token = github_token.filter(|t| !t.is_empty() && t != "NONE");
    Self {
      github_org: github_org.into(),
      github_repo: github_repo.into(),
      github_token: token,
      branch,
      timeout_secs,
      commit_time_cache: Arc::new(Mutex::new(HashMap::new())),
    }
  }

  pub fn from_url(url: &str, github_token: Option<String>) -> Result<Self> {
    let (org, repo, branch) = Self::get_github_org_repo_branch(url)?;
    Ok(Self::new(org, repo, github_token, Some(branch), 300))
  }

  pub fn get_github_org_repo_branch(url: &str) -> Result<(String, String, String)> {
    let raw_re = Regex::new(r".+github\.com/(.+?)/(.+?)/raw/(.+?)/.*")?;
    let rel_re = Regex::new(r".+github\.com/(.+?)/(.+?)/releases/download/([^/]+).*")?;
    if let Some(caps) = raw_re.captures(url).or_else(|| rel_re.captures(url)) {
      return Ok((
        caps[1].to_string(),
        caps[2].to_string(),
        caps[3].to_string(),
      ));
    }
    Err(DictCurationError::InvalidInput(format!(
      "Unrecognized GitHub repo URL format: {url}"
    )))
  }

  pub fn release_base_download_url(&self, tag: &str) -> String {
    format!(
      "https://github.com/{}/{}/releases/download/{}",
      self.github_org, self.github_repo, tag
    )
  }

  fn agent(&self) -> ureq::Agent {
    ureq::Agent::config_builder()
      .timeout_global(Some(Duration::from_secs(self.timeout_secs)))
      .http_status_as_error(false)
      .build()
      .into()
  }

  fn apply_headers<B>(
    &self,
    mut req: ureq::RequestBuilder<B>,
    content_type: Option<&str>,
  ) -> ureq::RequestBuilder<B> {
    req = req
      .header("Accept", "application/vnd.github+json")
      .header("X-GitHub-Api-Version", "2022-11-28")
      .header("User-Agent", "dict-curation/1.0");
    if let Some(ref tok) = self.github_token {
      req = req.header("Authorization", &format!("Bearer {tok}"));
    }
    if let Some(ct) = content_type {
      req = req.header("Content-Type", ct);
    }
    req
  }

  pub fn api_request(
    &self,
    method: &str,
    url: &str,
    body: Option<&[u8]>,
    content_type: &str,
  ) -> Result<(u16, String)> {
    let agent = self.agent();
    let resp_res = match (method, body) {
      ("GET", None) => self.apply_headers(agent.get(url), None).call(),
      ("DELETE", None) => self.apply_headers(agent.delete(url), None).call(),
      ("HEAD", None) => self.apply_headers(agent.head(url), None).call(),
      ("POST", Some(b)) => self
        .apply_headers(agent.post(url), Some(content_type))
        .send(b),
      ("POST", None) => self.apply_headers(agent.post(url), None).send_empty(),
      ("PUT", Some(b)) => self
        .apply_headers(agent.put(url), Some(content_type))
        .send(b),
      ("PATCH", Some(b)) => self
        .apply_headers(agent.patch(url), Some(content_type))
        .send(b),
      _ => {
        return Err(DictCurationError::InvalidInput(format!(
          "Unsupported HTTP method/body combination: {method}"
        )));
      }
    };
    match resp_res {
      Ok(mut resp) => {
        let status = resp.status().as_u16();
        let text = resp.body_mut().read_to_string().unwrap_or_default();
        Ok((status, text))
      }
      Err(e) => Err(DictCurationError::Http(e.to_string())),
    }
  }

  fn stream_upload(
    &self,
    url: &str,
    file_path: &Path,
    content_type: &str,
  ) -> Result<(u16, String)> {
    let file_size = std::fs::metadata(file_path)?.len();
    let file = File::open(file_path)?;
    let agent = self.agent();
    let req = self
      .apply_headers(agent.post(url), Some(content_type))
      .header("Content-Length", &file_size.to_string());
    match req.send(ureq::SendBody::from_owned_reader(file)) {
      Ok(mut resp) => {
        let status = resp.status().as_u16();
        let body = resp.body_mut().read_to_string().unwrap_or_default();
        Ok((status, body))
      }
      Err(e) => Err(DictCurationError::Http(e.to_string())),
    }
  }

  pub fn get_release_by_tag(&self, tag: &str) -> Option<(u64, String)> {
    let encoded_tag = encode_path_component(tag);
    let url = format!(
      "https://api.github.com/repos/{}/{}/releases/tags/{encoded_tag}",
      self.github_org, self.github_repo
    );
    let (status, body) = self.api_request("GET", &url, None, "application/json").ok()?;
    if status == 200 {
      let data: serde_json::Value = serde_json::from_str(&body).ok()?;
      let id = data["id"].as_u64()?;
      let upload_raw = data["upload_url"].as_str()?;
      let upload_url = upload_raw.split('{').next().unwrap_or(upload_raw).to_string();
      return Some((id, upload_url));
    }
    None
  }

  pub fn ensure_release(&self, tag: &str) -> Result<(u64, String)> {
    if let Some(existing) = self.get_release_by_tag(tag) {
      return Ok(existing);
    }
    let payload = serde_json::json!({
      "tag_name": tag,
      "name": "Current release",
      "body": "StarDict dictionary tarballs (GitHub Releases)",
      "draft": false,
      "prerelease": false,
    });
    let payload_bytes = serde_json::to_vec(&payload)?;
    let url = format!(
      "https://api.github.com/repos/{}/{}/releases",
      self.github_org, self.github_repo
    );
    let (status, body) = self.api_request("POST", &url, Some(&payload_bytes), "application/json")?;
    if (200..300).contains(&status) {
      let data: serde_json::Value = serde_json::from_str(&body)?;
      let id = data["id"].as_u64().ok_or_else(|| {
        DictCurationError::Message(format!("Missing release id in response: {body}"))
      })?;
      let upload_raw = data["upload_url"].as_str().unwrap_or("");
      let upload_url = upload_raw.split('{').next().unwrap_or(upload_raw).to_string();
      return Ok((id, upload_url));
    }
    Err(DictCurationError::Http(format!(
      "Failed to create release '{tag}' in {}/{} ({status}): {body}",
      self.github_org, self.github_repo
    )))
  }

  pub fn get_release_assets(&self, tag: &str) -> Vec<ReleaseAsset> {
    let Some((release_id, _)) = self.get_release_by_tag(tag) else {
      return Vec::new();
    };
    let mut assets = Vec::new();
    let mut page = 1usize;
    loop {
      let url = format!(
        "https://api.github.com/repos/{}/{}/releases/{release_id}/assets?per_page=100&page={page}",
        self.github_org, self.github_repo
      );
      let Ok((status, body)) = self.api_request("GET", &url, None, "application/json") else {
        break;
      };
      if status != 200 {
        break;
      }
      let Ok(items) = serde_json::from_str::<Vec<serde_json::Value>>(&body) else {
        break;
      };
      let count = items.len();
      for item in items {
        if let (Some(id), Some(name), Some(dl_url), Some(size)) = (
          item["id"].as_u64(),
          item["name"].as_str(),
          item["browser_download_url"].as_str(),
          item["size"].as_u64(),
        ) {
          assets.push(ReleaseAsset {
            id,
            name: name.to_string(),
            browser_download_url: dl_url.to_string(),
            size,
          });
        }
      }
      if count < 100 {
        break;
      }
      page += 1;
    }
    assets
  }

  pub fn get_file_name_timestamp_from_github_release(
    &self,
    file_name_prefix: &str,
    tag: &str,
  ) -> Option<String> {
    let prefix = format!("{file_name_prefix}__");
    self
      .get_release_assets(tag)
      .into_iter()
      .find(|a| a.name.starts_with(&prefix))
      .and_then(|a| get_timestamp_from_name(&a.name))
  }

  pub fn upload_release_asset(
    &self,
    file_path: &Path,
    file_name_prefix: &str,
    tag: &str,
    existing_assets: Option<&mut Vec<ReleaseAsset>>,
    release_info: Option<(u64, String)>,
  ) -> Result<String> {
    let (_, upload_url_base) = match release_info {
      Some(info) => info,
      None => self.ensure_release(tag)?,
    };

    let mut owned_assets;
    let assets: &mut Vec<ReleaseAsset> = match existing_assets {
      Some(a) => a,
      None => {
        owned_assets = self.get_release_assets(tag);
        &mut owned_assets
      }
    };

    let path_name = file_path
      .file_name()
      .and_then(|s| s.to_str())
      .ok_or_else(|| {
        DictCurationError::InvalidInput(format!("Invalid file path: {}", file_path.display()))
      })?;
    let prefix = format!("{file_name_prefix}__");
    let stale_ids: Vec<u64> = assets
      .iter()
      .filter(|a| a.name.starts_with(&prefix) || a.name == path_name)
      .map(|a| a.id)
      .collect();

    for asset_id in &stale_ids {
      let url = format!(
        "https://api.github.com/repos/{}/{}/releases/assets/{asset_id}",
        self.github_org, self.github_repo
      );
      if let Ok((del_status, _)) = self.api_request("DELETE", &url, None, "application/json") {
        if (200..300).contains(&del_status) {
          assets.retain(|a| a.id != *asset_id);
        }
      }
    }

    let encoded_name = encode_path_component(path_name);
    let upload_url = format!("{upload_url_base}?name={encoded_name}");
    let (status, body) = self.stream_upload(&upload_url, file_path, "application/gzip")?;
    if (200..300).contains(&status) {
      let data: serde_json::Value = serde_json::from_str(&body)?;
      let dl_url = data["browser_download_url"]
        .as_str()
        .unwrap_or("")
        .to_string();
      let default_size = std::fs::metadata(file_path)?.len();
      assets.push(ReleaseAsset {
        id: data["id"].as_u64().unwrap_or(0),
        name: data["name"].as_str().unwrap_or(path_name).to_string(),
        browser_download_url: dl_url.clone(),
        size: data["size"].as_u64().unwrap_or(default_size),
      });
      return Ok(dl_url);
    }
    Err(DictCurationError::Http(format!(
      "Failed to upload release asset {path_name} ({status}): {body}"
    )))
  }

  pub fn get_git_path(&self, file_path: &str) -> String {
    let abs = std::fs::canonicalize(file_path)
      .map(|p| p.to_string_lossy().into_owned())
      .unwrap_or_else(|_| file_path.to_string());
    let normalized = abs.replace('\\', "/");
    let pattern = format!(r"^.+/{}/", regex::escape(&self.github_repo));
    if let Ok(re) = Regex::new(&pattern) {
      re.replace(&normalized, "").into_owned()
    } else {
      normalized
    }
  }

  pub fn get_dir_contents(&self, dir_path: &str) -> Vec<serde_json::Value> {
    let rel_path = encode_path_preserve_slash(&self.get_git_path(dir_path));
    let mut url = format!(
      "https://api.github.com/repos/{}/{}/contents/{rel_path}",
      self.github_org, self.github_repo
    );
    if let Some(ref b) = self.branch {
      url.push_str(&format!("?ref={}", encode_path_component(b)));
    }
    let Ok((status, body)) = self.api_request("GET", &url, None, "application/json") else {
      return Vec::new();
    };
    if status != 200 {
      return Vec::new();
    }
    let Ok(val) = serde_json::from_str::<serde_json::Value>(&body) else {
      return Vec::new();
    };
    match val {
      serde_json::Value::Array(arr) => arr,
      other => vec![other],
    }
  }

  pub fn get_content_list(&self, tar_dir_file_path: &str, extension: &str) -> Vec<serde_json::Value> {
    self
      .get_dir_contents(tar_dir_file_path)
      .into_iter()
      .filter(|item| {
        item
          .get("name")
          .and_then(|v| v.as_str())
          .map(|n| n.ends_with(extension))
          .unwrap_or(false)
      })
      .collect()
  }

  pub fn get_github_update_time(&self, file_path: &str, branch: Option<&str>) -> Option<String> {
    let rel_path = self.get_git_path(file_path);
    let cache_key = (rel_path.clone(), branch.map(str::to_string));
    if let Some(cached) = self.commit_time_cache.lock().unwrap().get(&cache_key) {
      return cached.clone();
    }
    let mut ser = form_urlencoded::Serializer::new(String::new());
    ser.append_pair("path", &rel_path);
    ser.append_pair("per_page", "1");
    if let Some(b) = branch {
      ser.append_pair("sha", b);
    }
    let query = ser.finish();
    let url = format!(
      "https://api.github.com/repos/{}/{}/commits?{query}",
      self.github_org, self.github_repo
    );
    let result = match self.api_request("GET", &url, None, "application/json") {
      Ok((200, body)) => {
        serde_json::from_str::<Vec<serde_json::Value>>(&body)
          .ok()
          .and_then(|commits| {
            commits
              .first()
              .and_then(|c| c["commit"]["author"]["date"].as_str())
              .map(|d| d.replace('T', "_").replace(':', "-"))
          })
      }
      _ => None,
    };
    self
      .commit_time_cache
      .lock()
      .unwrap()
      .insert(cache_key, result.clone());
    result
  }
}
