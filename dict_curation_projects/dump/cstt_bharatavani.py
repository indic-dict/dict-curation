"""Scrape CSTT English-Hindi glossaries from Bharatavani and build a Babylon dictionary."""

from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import html as html_lib
import json
import logging
from pathlib import Path
import re
import time
from typing import Iterable, Mapping, Sequence

from bs4 import BeautifulSoup
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

LOGGER = logging.getLogger(__name__)

BHARATAVANI_SURF_URL = "https://sec.bharatavani.in/home/dictionarysurf/"
DEFAULT_OUT_DIR = Path.home() / "gitland/indic-dict/dicts/stardict-hindi/en-head/cstt_en_hi"
DEFAULT_CACHE_DIR = Path("/tmp/opencode/cstt/cache")

CORE_GLOSSARIES: dict[int, str] = {
    104: "Computer Science Glossary (English-Hindi)",
    306: "Glossary of Information Technology (English-Hindi)",
    371: "Fundamental Glossary of Mathematics (English-Hindi)",
    341: "Paribhasha Kosh: Econometrics, Demography, Math. Economics & Economic Statistics (English-Hindi)",
    39: "Glossary of Operational Research (English-Hindi)",
    48: "Quality Control Glossary (English-Hindi)",
}

ALL_CSTT_EN_HI_GLOSSARIES: dict[int, str] = {
    **CORE_GLOSSARIES,
    36: "Fundamental Glossary of Broadcast (English-Hindi)",
    38: "Glossary of History (English-Hindi)",
    40: "Glossary of Psychology (Updated) (English-Hindi)",
    41: "Definitional Dictionary of Library and Information Sciences (English-Hindi)",
    60: "Glossary of Electronics (English-Hindi)",
    67: "Physics Learners Glossary (English-Hindi)",
    68: "Agriculture: A Fundamental Glossary (English-Hindi)",
    69: "Definitional Dictionary of Psychology (English-Hindi)",
    71: "Fundamental Glossary of Political Science (English-Hindi)",
    73: "Definitional Dictionary of Petroleum Technology (English-Hindi)",
    74: "Botany: A Fundamental Glossary (English-Hindi)",
    76: "Glossary of Geophysics Terms (English-Hindi)",
    84: "Definitional Dictionary of Environmental Science (English-Hindi)",
    86: "Physics: A Fundamental Glossary (English-Hindi)",
    87: "Space Science Glossary (English-Hindi)",
    89: "Glossary of Cell Biology (English-Hindi)",
    91: "Glossary of Geography (English-Hindi)",
    93: "Glossary of General Geology Terms (English-Hindi)",
    94: "Glossary of Botany (English-Hindi)",
    96: "Glossary of Climatology (English-Hindi)",
    98: "Definitional Dictionary of Agricultural Entomology (English-Hindi)",
    101: "Glossary of Applied Geology Terms (English-Hindi)",
    103: "Comprehensive Glossary of Zoology (English-Hindi)",
    106: "Glossary of Chemistry (English-Hindi)",
    107: "Glossary of Chemical Engineering (English-Hindi)",
    115: "Glossary of Mining and Geology (English-Hindi)",
    116: "Glossary of Home Science (English-Hindi)",
    120: "Glossary of Linguistics (English-Hindi)",
    124: "Fundamental Administrative Terminology (English-Hindi)",
    132: "Rajaneetivijnan Paribhasha Kosh (English-Hindi)",
    135: "Definitional Dictionary of Mechanical Engineering (English-Hindi)",
    136: "Definitional Dictionary of Nematology (English-Hindi)",
    138: "Civil Engineering Paribhasha Kosha (English-Hindi)",
    143: "Maanachitravijnan Paribhasha Kosh (English-Hindi)",
    148: "Definitional Dictionary of Microbiology (English-Hindi)",
    158: "Definitional Dictionary of Zoology (English-Hindi)",
    162: "Kosh Vigyan Kosh (English-Hindi)",
    164: "Definitional Dictionary of Surgical Terms (English-Hindi)",
    165: "Definitional Dictionary of Botany (English-Hindi)",
    166: "Vanijya Paribhasha Kosh (English-Hindi)",
    169: "Samaj Karya Paribhasha Kosh (English-Hindi)",
    171: "Western Music Definitional Dictionary (English-Hindi)",
    174: "Definitional Dictionary of Cell Biology (English-Hindi)",
    176: "Definitional Dictionary of Philosophy (English-Hindi)",
    177: "Definitional Dictionary of Soil Science (English-Hindi)",
    190: "Definitional Dictionary of Petrology (English-Hindi)",
    195: "Glossary of Economic Geology Terms (English-Hindi)",
    197: "Medical Sciences: A Fundamental Glossary (English-Hindi)",
    199: "Glossary of Journalism and Printing (English-Hindi)",
    200: "Definitional Dictionary of International Law (English-Hindi)",
    201: "Palaeobotany Definitional Dictionary (English-Hindi)",
    203: "Definitional Dictionary of Management Science (English-Hindi)",
    208: "Consolidated Defence Glossary (English-Hindi)",
    209: "Economics: A Fundamental Glossary (English-Hindi)",
    211: "Fundamental Glossary of Geography (English-Hindi)",
    212: "Patrakarita Paribhasha Kosh (English-Hindi)",
    214: "Glossary of Sericulture (English-Hindi)",
    216: "Shiksha Paribhasha Kosh Part-1 (English-Hindi)",
    217: "Fundamental Glossary of Library and Information Science (English-Hindi)",
    220: "Definitional Dictionary of Dramatics-Film and Television (English-Hindi)",
    223: "Pustakalaya Vigyan Paribhasha Kosh (English-Hindi)",
    225: "Fundamental Glossary of Mechanical Engineering (English-Hindi)",
    227: "Home Science: A Fundamental Glossary (English-Hindi)",
    228: "Glossary of Forestry (English-Hindi)",
    229: "Glossary of Palaeontology Terms (English-Hindi)",
    234: "Chemistry: Learners Glossary (English-Hindi)",
    235: "Clinical Diagnostics and Pathology Glossary (English-Hindi)",
    236: "Comprehensive Glossary of Technical Terms: Printing Engineering (English-Hindi)",
    238: "Glossary of Cell and Molecular Biology (English-Hindi)",
    240: "Glossary of Plasma Physics (English-Hindi)",
    241: "Fundamental Glossary of Telecommunication Terminology (English-Hindi)",
    242: "Glossary of Mineralogy Terms (English-Hindi)",
    243: "Definitional Dictionary of Metallurgy (English-Hindi)",
    246: "Glossary of Petrology Terms (English-Hindi)",
    248: "Library and Information Science Glossary (English-Hindi)",
    263: "Biology: Learners Glossary (English-Hindi)",
    276: "Learners Glossary of Sociology (English-Hindi)",
    277: "Glossary of Semiconductor (English-Hindi)",
    278: "Economics Learners Glossary (English-Hindi)",
    292: "Toxicology and Medical Jurisprudence Glossary (English-Hindi)",
    301: "Glossary of Structural Geology and Tectonics (English-Hindi)",
    303: "Glossary of Capital Market and Associated Terminology (English-Hindi)",
    304: "Chemistry: A Fundamental Glossary (English-Hindi)",
    308: "Biotechnology: A Fundamental Glossary (English-Hindi)",
    309: "Definitional Dictionary of Physics (English-Hindi)",
    310: "Itihas Paribhasha Kosh (English-Hindi)",
    311: "Definitional Dictionary of Archaeology (English-Hindi)",
    312: "Definitional Dictionary of Electrical Engineering (English-Hindi)",
    316: "Definitional Dictionary of Plant Pathology (English-Hindi)",
    345: "Definitional Dictionary of Plant Genetics (English-Hindi)",
}


@dataclass(frozen=True)
class GlossaryEntry:
  """One English-Hindi entry extracted from a Bharatavani CSTT glossary."""

  did: int
  glossary_name: str
  headword: str
  definition_lines: tuple[str, ...]


def make_session(pool_size: int = 16) -> requests.Session:
  """Create a requests Session configured with connection pooling and retries."""
  session = requests.Session()
  retry = Retry(
      total=4,
      backoff_factor=0.5,
      status_forcelist=(429, 500, 502, 503, 504),
      allowed_methods=("GET",),
  )
  adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size, max_retries=retry)
  session.mount("https://", adapter)
  session.mount("http://", adapter)
  session.headers.update({"User-Agent": "Mozilla/5.0 (indic-dict cstt scraper)"})
  return session


def _clean_text(text: str) -> str:
  text = html_lib.unescape(text or "")
  text = text.replace("\r", " ").replace("\n", " ")
  text = re.sub(r"\s+", " ", text).strip()
  return text


def parse_ttext_value(raw_html: str) -> tuple[str, tuple[str, ...]] | None:
  """Parse a Bharatavani hidden ttext HTML fragment into (headword, definition_lines)."""
  if not raw_html or not raw_html.strip():
    return None
  soup = BeautifulSoup(raw_html, "html.parser")
  paragraphs = [_clean_text(p.get_text(" ", strip=True)) for p in soup.find_all("p")]
  paragraphs = [p for p in paragraphs if p]
  if not paragraphs:
    text = _clean_text(soup.get_text(" ", strip=True))
    return (text, ()) if text else None

  headword = paragraphs[0]
  def_lines = tuple(paragraphs[1:])
  if headword.lower() == "english" and def_lines == ("Hindi",):
    return None
  if not def_lines:
    return None
  return headword, def_lines


def parse_page_entries(html_text: str, did: int, glossary_name: str) -> tuple[int, list[GlossaryEntry]]:
  """Parse total page count and entries from a dictionarysurf HTML page."""
  soup = BeautifulSoup(html_text, "html.parser")
  last_link = soup.find("a", string=lambda s: s and "Last" in s)
  total_pages = 1
  if last_link and "pageno=" in last_link.get("href", ""):
    m = re.search(r"pageno=(\d+)", last_link["href"])
    if m:
      total_pages = int(m.group(1))

  entries: list[GlossaryEntry] = []
  for inp in soup.select('input[name^="ttext"]'):
    parsed = parse_ttext_value(inp.get("value", ""))
    if parsed is None:
      continue
    headword, def_lines = parsed
    entries.append(
        GlossaryEntry(
            did=did,
            glossary_name=glossary_name,
            headword=headword,
            definition_lines=def_lines,
        )
    )
  return total_pages, entries


def fetch_glossary(
    session: requests.Session,
    did: int,
    glossary_name: str,
    cache_dir: Path,
    max_workers: int = 16,
    overwrite_cache: bool = False,
) -> list[GlossaryEntry]:
  """Fetch all pages of one Bharatavani glossary, using a local JSONL cache."""
  cache_dir.mkdir(parents=True, exist_ok=True)
  cache_file = cache_dir / f"did_{did}.jsonl"
  if cache_file.exists() and not overwrite_cache:
    cached: list[GlossaryEntry] = []
    with cache_file.open("r", encoding="utf-8") as fh:
      for line in fh:
        if not line.strip():
          continue
        obj = json.loads(line)
        cached.append(
            GlossaryEntry(
                did=obj["did"],
                glossary_name=obj["glossary_name"],
                headword=obj["headword"],
                definition_lines=tuple(obj["definition_lines"]),
            )
        )
    LOGGER.info("Loaded %d cached entries for did=%d (%s)", len(cached), did, glossary_name)
    return cached

  def fetch_page(pageno: int) -> tuple[int, list[GlossaryEntry]]:
    resp = session.get(
        BHARATAVANI_SURF_URL,
        params={"did": did, "pageno": pageno, "letter": 1, "language": "English"},
        timeout=25,
    )
    resp.raise_for_status()
    return parse_page_entries(resp.text, did=did, glossary_name=glossary_name)

  t0 = time.time()
  total_pages, page1_entries = fetch_page(1)
  LOGGER.info("Fetching did=%d (%s): %d pages", did, glossary_name, total_pages)
  page_results: dict[int, list[GlossaryEntry]] = {1: page1_entries}

  if total_pages > 1:
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
      futures = {pool.submit(fetch_page, p): p for p in range(2, total_pages + 1)}
      for fut in as_completed(futures):
        p = futures[fut]
        _, ents = fut.result()
        page_results[p] = ents

  all_entries: list[GlossaryEntry] = []
  for p in range(1, total_pages + 1):
    all_entries.extend(page_results[p])

  tmp_cache = cache_file.with_suffix(".jsonl.tmp")
  with tmp_cache.open("w", encoding="utf-8") as fh:
    for entry in all_entries:
      fh.write(
          json.dumps(
              {
                  "did": entry.did,
                  "glossary_name": entry.glossary_name,
                  "headword": entry.headword,
                  "definition_lines": list(entry.definition_lines),
              },
              ensure_ascii=False,
          )
          + "\n"
      )
  tmp_cache.replace(cache_file)
  LOGGER.info(
      "Fetched %d entries across %d pages for did=%d in %.1fs",
      len(all_entries),
      total_pages,
      did,
      time.time() - t0,
  )
  return all_entries


def _sanitize_headword(headword: str) -> str:
  return re.sub(r"\s+", " ", headword.replace("|", "/")).strip()


def build_babylon_entries(entries: Iterable[GlossaryEntry]) -> list[tuple[str, str]]:
  """Merge GlossaryEntry items by lowercase headword into (headwords_line, definition_line) pairs."""
  grouped: dict[str, list[GlossaryEntry]] = defaultdict(list)
  for entry in entries:
    hw = _sanitize_headword(entry.headword)
    if not hw or not entry.definition_lines:
      continue
    grouped[hw.lower()].append(entry)

  babylon_pairs: list[tuple[str, str]] = []
  for key in sorted(grouped.keys()):
    group = grouped[key]
    surface_forms: list[str] = []
    seen_surfaces: set[str] = set()
    body_blocks: list[str] = []
    seen_blocks: set[tuple[str, tuple[str, ...]]] = set()

    for entry in group:
      hw = _sanitize_headword(entry.headword)
      if hw not in seen_surfaces:
        seen_surfaces.add(hw)
        surface_forms.append(hw)
      sig = (entry.glossary_name, entry.definition_lines)
      if sig in seen_blocks:
        continue
      seen_blocks.add(sig)
      short_name = re.sub(r"\s*\(English-Hindi\)\s*$", "", entry.glossary_name).strip()
      escaped_lines = [html_lib.escape(line, quote=False) for line in entry.definition_lines]
      if len(escaped_lines) == 1:
        body_blocks.append(f"[{short_name}] {escaped_lines[0]}")
      else:
        joined = "<BR>".join(escaped_lines)
        body_blocks.append(f"[{short_name}] {joined}")

    if not surface_forms or not body_blocks:
      continue
    title = html_lib.escape(surface_forms[0], quote=False)
    definition = f"{title}<BR><BR>" + "<BR>".join(body_blocks)
    babylon_pairs.append(("|".join(surface_forms), definition))

  return babylon_pairs


def write_babylon(
    entries: Sequence[GlossaryEntry],
    out_dir: Path,
    glossaries_used: Mapping[int, str],
) -> Path:
  """Write cstt_en_hi.babylon and README.md into out_dir."""
  out_dir.mkdir(parents=True, exist_ok=True)
  babylon_path = out_dir / "cstt_en_hi.babylon"
  pairs = build_babylon_entries(entries)
  glossary_list = "; ".join(glossaries_used.values())

  with babylon_path.open("w", encoding="utf-8") as fh:
    fh.write("\n#bookname=cstt_en_hi (en-hi)\n")
    fh.write(
        "#description=Commission for Scientific and Technical Terminology (CSTT) "
        f"English-Hindi Glossaries via Bharatavani ({len(glossaries_used)} glossaries: {glossary_list})\n\n"
    )
    for heads, defn in pairs:
      fh.write(f"{heads}\n{defn}\n\n")

  readme_path = out_dir / "README.md"
  lines = [
      "# CSTT English-Hindi Glossaries (`cstt_en_hi`)",
      "",
      "Standardized technical terminology published by the **Commission for Scientific and Technical Terminology (CSTT)**, Ministry of Education, Government of India, scraped from Bharatavani (`https://sec.bharatavani.in`).",
      "",
      f"- Total merged headwords: {len(pairs)}",
      "- Included glossaries:",
      "",
  ]
  for did, name in glossaries_used.items():
    lines.append(f"  - `did={did}`: {name}")
  lines.append("")
  readme_path.write_text("\n".join(lines), encoding="utf-8")

  LOGGER.info("Wrote %d merged headwords to %s", len(pairs), babylon_path)
  return babylon_path


def main(argv: Sequence[str] | None = None) -> int:
  logging.basicConfig(
      level=logging.INFO,
      format="%(levelname)s:%(asctime)s:%(module)s:%(lineno)d %(message)s",
  )
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument(
      "--preset",
      choices=("core", "all"),
      default="core",
      help="Glossary subset to fetch ('core' = CS/IT/Math/Stats/OR/QC; 'all' = all listed CSTT en-hi dicts)",
  )
  parser.add_argument(
      "--dids",
      type=int,
      nargs="+",
      help="Explicit list of Bharatavani did integers to include (overrides --preset)",
  )
  parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
  parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
  parser.add_argument("--max-workers", type=int, default=16)
  parser.add_argument("--overwrite-cache", action="store_true")
  args = parser.parse_args(argv)

  if args.dids:
    glossaries = {
        did: ALL_CSTT_EN_HI_GLOSSARIES.get(did, f"CSTT Glossary (did={did})")
        for did in args.dids
    }
  elif args.preset == "all":
    glossaries = ALL_CSTT_EN_HI_GLOSSARIES
  else:
    glossaries = CORE_GLOSSARIES

  session = make_session(pool_size=max(args.max_workers, 16))
  all_entries: list[GlossaryEntry] = []
  for did, name in glossaries.items():
    all_entries.extend(
        fetch_glossary(
            session=session,
            did=did,
            glossary_name=name,
            cache_dir=args.cache_dir,
            max_workers=args.max_workers,
            overwrite_cache=args.overwrite_cache,
        )
    )

  write_babylon(all_entries, out_dir=args.out_dir, glossaries_used=glossaries)
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
