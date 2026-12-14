use std::fs::{self, File};
use std::io::{BufRead, BufReader};
use std::path::Path;

use indexmap::IndexMap;

use crate::babylon::cleaner;
use crate::{Definition, DictCurationError, Result};

#[derive(Debug, Clone)]
pub struct DefinitionsResult {
  pub map: IndexMap<String, Definition>,
  pub list: Vec<Definition>,
}

/// Parse `.babylon` entries into a headword->Definition map and an ordered list of definitions.
pub fn get_definitions(in_path: &Path, do_fix_newlines: bool) -> Result<DefinitionsResult> {
  let file = File::open(in_path)?;
  let reader = BufReader::new(file);
  let mut raw_lines = Vec::new();
  let mut in_header = true;
  for line_res in reader.lines() {
    let mut line = line_res?;
    line.push('\n');
    if in_header {
      if line.trim().is_empty() || line.starts_with('#') {
        continue;
      }
      in_header = false;
    }
    raw_lines.push(line);
  }

  let lines = if do_fix_newlines {
    let fixed = cleaner::fix_newlines(raw_lines);
    let fixed_path = format!("{}_fixed", in_path.display());
    fs::write(&fixed_path, fixed.concat())?;
    fixed
  } else {
    raw_lines
  };

  let mut map = IndexMap::new();
  let mut list = Vec::new();
  let mut current_headwords: Vec<String> = Vec::new();

  for (index, line) in lines.iter().enumerate() {
    match index % 3 {
      0 => {
        current_headwords = line.trim().split('|').map(str::to_string).collect();
      }
      1 => {
        let meaning = line.trim().to_string();
        if meaning.is_empty() {
          continue;
        }
        let def = Definition {
          headwords_tuple: current_headwords.clone(),
          meaning,
        };
        list.push(def.clone());
        for hw in &current_headwords {
          if !hw.is_empty() {
            map.insert(hw.clone(), def.clone());
          }
        }
      }
      _ => {
        if !line.trim().is_empty() {
          return Err(DictCurationError::InvalidInput(format!(
            "Bad line {}: {:?}",
            index + 1,
            line
          )));
        }
      }
    }
  }

  Ok(DefinitionsResult { map, list })
}
