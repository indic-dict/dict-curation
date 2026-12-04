"""Tests for ported dict-tools functionality in ``dict_curation.stardict``."""

from __future__ import annotations

import io
import os
import tarfile
from pathlib import Path
from unittest import mock

import pytest
from indic_transliteration import sanscript

from dict_curation.stardict import builder, cli, github_repo, headwords, installer, tar_utils


def _write_tar_gz(tar_gz_path: Path, entries: dict[str, str]) -> None:
    with tarfile.open(tar_gz_path, "w:gz") as tf:
        for name, body in entries.items():
            data = body.encode("utf-8")
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))


# ---------------------------------------------------------------------------
# Ports of StardictTarTest.scala
# ---------------------------------------------------------------------------


def test_extract_replaces_existing_file_atomically_without_truncating_open_fd(tmp_path: Path):
    dest_dir = tmp_path / "dest"
    dest_dir.mkdir()
    existing_file = dest_dir / "sample.dict.dz"
    existing_file.write_bytes(b"OLD_INODE_CONTENT_12345")

    # Hold open FD like a running GoldenDict instance would before tar extraction.
    with open(existing_file, "rb") as open_stream:
        tar_gz = tmp_path / "sample.tar.gz"
        _write_tar_gz(
            tar_gz,
            {
                "sample.dict.dz": "NEW_INODE_CONTENT",
                "sample.ifo": "bookname=sample\n",
            },
        )
        tar_utils.extract_tar_atomically(tar_gz, dest_dir)
        assert open_stream.read() == b"OLD_INODE_CONTENT_12345"

    assert existing_file.read_text(encoding="utf-8") == "NEW_INODE_CONTENT"
    assert (existing_file.stat().st_mode & 0o444) == 0o444
    assert (dest_dir / "sample.ifo").read_text(encoding="utf-8") == "bookname=sample\n"


def test_extract_rejects_zipslip_path_traversal(tmp_path: Path):
    tar_gz = tmp_path / "evil.tar.gz"
    _write_tar_gz(tar_gz, {"../escape.txt": "pwned"})
    dest_dir = tmp_path / "dest"
    with pytest.raises(OSError, match="outside of the target dir"):
        tar_utils.extract_tar_atomically(tar_gz, dest_dir)


def test_get_urls_from_index_md_parses_local_and_handles_missing(tmp_path: Path):
    md_file = tmp_path / "dictionaryIndices.md"
    md_file.write_text(
        "# header\n"
        "<https://example.com/a/tars.MD>  \n"
        "Disabled: <https://example.com/skip/tars.MD>\n"
        "http://example.com/b/tars.MD\n",
        encoding="utf-8",
    )
    urls = installer.get_urls_from_index_md(md_file.as_uri())
    assert urls == ["https://example.com/a/tars.MD", "http://example.com/b/tars.MD"]

    missing = installer.get_urls_from_index_md((tmp_path / "missing.md").as_uri())
    assert missing == []


def test_github_repo_parses_raw_and_release_urls():
    assert github_repo.GithubRepo.get_github_org_repo_branch(
        "https://github.com/indic-dict/stardict-sanskrit/raw/gh-pages/sa-head/en-entries/tars"
    ) == ("indic-dict", "stardict-sanskrit", "gh-pages")
    assert github_repo.GithubRepo.get_github_org_repo_branch(
        "https://github.com/indic-dict/stardict-sanskrit/releases/download/current"
    ) == ("indic-dict", "stardict-sanskrit", "current")
    with pytest.raises(ValueError):
        github_repo.GithubRepo.get_github_org_repo_branch("https://example.com/nope")


def test_write_release_files_list_md_writes_sorted_unique_with_trailing_spaces(tmp_path: Path):
    md_path = tmp_path / "tars" / "tars.MD"
    tar_utils.write_release_files_list_md(
        md_path,
        [
            "https://github.com/indic-dict/stardict-sanskrit/releases/download/current/b__2026.tar.gz",
            "https://github.com/indic-dict/stardict-sanskrit/releases/download/current/a__2026.tar.gz",
            "https://github.com/indic-dict/stardict-sanskrit/releases/download/current/a__2026.tar.gz",
        ],
    )
    lines = md_path.read_text(encoding="utf-8").splitlines()
    assert lines == [
        "https://github.com/indic-dict/stardict-sanskrit/releases/download/current/a__2026.tar.gz  ",
        "https://github.com/indic-dict/stardict-sanskrit/releases/download/current/b__2026.tar.gz  ",
    ]


# ---------------------------------------------------------------------------
# Headword expansion & transliteration parity tests
# ---------------------------------------------------------------------------


def test_non_anusvara_variant_all_vargas_and_terminal():
    assert headwords.get_non_anusvara_variant("संकल्प") == "सङ्कल्प"
    assert headwords.get_non_anusvara_variant("संचय") == "सञ्चय"
    assert headwords.get_non_anusvara_variant("संतोष") == "सन्तोष"
    assert headwords.get_non_anusvara_variant("कंठ") == "कण्ठ"
    assert headwords.get_non_anusvara_variant("संपत्ति") == "सम्पत्ति"
    assert headwords.get_non_anusvara_variant("रामं") == "रामम्"
    assert headwords.get_non_anusvara_variant("संस्कृत") == "संस्कृत"


@pytest.mark.parametrize(
    "scheme,sample",
    [
        (sanscript.TELUGU, "కుశలం మండుట ప్లీ అక్షరాలు ఋషి"),
        (sanscript.KANNADA, "ಕನ್ನಡ ಸಂಸ್ಕೃತ ಋಷಿ ೞ"),
        (sanscript.MALAYALAM, "മലയാളം സംസ്കൃതം ഋഷി റ്റ"),
        (sanscript.GUJARATI, "ગુજરાતી સંસ્કૃત ઋષિ"),
        (sanscript.BENGALI, "বাংলা সংস্কৃত ঋষি ৎ"),
        ("assamese", "অসমীয়া সংস্কৃত ঋষি ৰ ৱ"),
        (sanscript.GURMUKHI, "ਪੰਜਾਬੀ ਸਂਸਕ੍ਰਿਤ ਪੱਕਾ"),
        (sanscript.ORIYA, "ଓଡ଼ିଆ ସଂସ୍କୃତ ଋଷି"),
        ("sinhala", "සිංහල සංස්කෘත ඍෂි"),
    ],
)
def test_brahmic_to_dev_parity_with_sanscript(scheme: str, sample: str):
    fast_fn = headwords._build_brahmic_to_dev_fn(scheme)
    expected = sanscript.transliterate(sample, scheme, sanscript.DEVANAGARI)
    assert fast_fn(sample) == expected


@pytest.mark.parametrize("dest", [sanscript.OPTITRANS, sanscript.IAST, sanscript.ISO])
def test_dev_to_roman_parity_with_sanscript_including_accents(dest: str):
    sample = "अग्निमीळे पुरोहितं ॐ क्षत्रिय ज्ञान सचुञ्चु सङ्कल्प क़दम ड़ ढ़ अ॒ग्निमी॑ळे अ᳓ग्नि᳙"
    fast_fn = headwords._build_dev_to_roman_fn(dest)
    expected = sanscript.transliterate(sample, sanscript.DEVANAGARI, dest)
    assert fast_fn(sample) == expected


def test_add_standard_headwords_sanskrit_and_non_sanskrit(tmp_path: Path):
    # Sanskrit path -> includes IAST + ISO + OPTITRANS + non-anusvara
    sa_dir = tmp_path / "sa-head" / "sample"
    sa_dir.mkdir(parents=True)
    sa_bab = sa_dir / "sample.babylon"
    sa_bab.write_text(
        "\n#bookname=sample (sa-en)\n#sametypesequence=h\n\n"
        "रामं|संकल्प\nMeaning 1\n\n"
        "सचुञ्चु\nMeaning 2\n\n",
        encoding="utf-8",
    )
    out_sa = headwords.add_standard_headwords(sa_bab)
    assert out_sa == sa_dir / "sample.babylon_final"
    lines = out_sa.read_text(encoding="utf-8").splitlines()
    assert lines[1] == "#bookname=sample (sa-en)"
    hw1 = lines[4].split("|")
    # Devanagari sorted before Latin
    assert hw1[0] in ("सङ्कल्प", "संकल्प", "रामम्", "रामं")
    assert {"रामं", "रामम्", "संकल्प", "सङ्कल्प", "rAmaM", "rAmam", "sankalpa", "rāmaṃ", "rāmam", "rāmaṁ"} <= set(hw1)

    hw2 = lines[7].split("|")
    assert {"सचुञ्चु", "sachunchu", "sacuñcu"} <= set(hw2)

    # Non-Sanskrit Telugu path -> adds Devanagari + non-anusvara + OPTITRANS, NOT IAST/ISO
    te_dir = tmp_path / "te-head" / "sample_te"
    te_dir.mkdir(parents=True)
    te_bab = te_dir / "sample_te.babylon"
    te_bab.write_text(
        "#bookname=sample_te (te-en)\n\n"
        "కుశలం\nwell-being\n\n",
        encoding="utf-8",
    )
    out_te = headwords.add_standard_headwords(te_bab)
    te_lines = out_te.read_text(encoding="utf-8").splitlines()
    te_hw = te_lines[2].split("|")
    assert {"कुशलं", "कुशलम्", "కుశలం", "kushalaM", "kushalam"} <= set(te_hw)
    assert "kuśalaṃ" not in te_hw
    # Devanagari precedes Telugu which precedes Latin
    assert te_hw.index("कुशलम्") < te_hw.index("కుశలం") < te_hw.index("kushalaM")


def test_headword_sort_key_underscore_demotion():
    words = ["a_b_c_d_e", "ab", "अ"]
    words.sort(key=headwords.headword_sort_key)
    assert words == ["अ", "ab", "a_b_c_d_e"]


# ---------------------------------------------------------------------------
# Installer end-to-end test using local file:// feeds
# ---------------------------------------------------------------------------


def test_installer_install_and_skip_newer_and_overwrite(tmp_path: Path):
    feed_dir = tmp_path / "feed"
    feed_dir.mkdir()
    tar1 = feed_dir / "alpha__2020-01-01_00-00-00Z__0MB.tar.gz"
    tar2 = feed_dir / "beta__2020-01-01_00-00-00Z__0MB.tar.gz"
    _write_tar_gz(tar1, {"alpha.ifo": "v1", "alpha.idx": "idx", "alpha.dict.dz": "dz"})
    _write_tar_gz(tar2, {"beta.ifo": "v1", "beta.idx": "idx", "beta.dict.dz": "dz"})

    tars_md = feed_dir / "tars" / "tars.MD"
    tars_md.parent.mkdir()
    tars_md.write_text(f"{tar1.as_uri()}  \n{tar2.as_uri()}  \n", encoding="utf-8")

    master_md = feed_dir / "dictionaryIndices.md"
    master_md.write_text(f"<{tars_md.as_uri()}>\n", encoding="utf-8")

    dest = tmp_path / "installed"
    res1 = installer.install(
        destination=str(dest),
        index_of_indices_url=master_md.as_uri(),
        dict_filter_regex="alpha",
        overwrite=False,
    )
    assert res1["installed"] == ["alpha"]
    assert res1["failed"] == []

    # Second run without overwrite should skip because local .ifo mtime > 2020
    res2 = installer.install(
        destination=str(dest),
        index_of_indices_url=master_md.as_uri(),
        dict_filter_regex="alpha",
        overwrite=False,
    )
    assert res2["skipped"] == ["alpha"]
    assert res2["installed"] == []

    # Overwrite=True should reinstall
    _write_tar_gz(tar1, {"alpha.ifo": "v2", "alpha.idx": "idx", "alpha.dict.dz": "dz"})
    res3 = installer.install(
        destination=str(dest),
        index_of_indices_url=master_md.as_uri(),
        dict_filter_regex="alpha",
        overwrite=True,
    )
    assert res3["installed"] == ["alpha"]
    ifo_files = list(dest.rglob("alpha.ifo"))
    assert len(ifo_files) == 1
    assert ifo_files[0].read_text(encoding="utf-8") == "v2"


# ---------------------------------------------------------------------------
# Builder, per-headword MD, and CLI tests
# ---------------------------------------------------------------------------


def test_make_indic_stardict_tar_offline_mocked_github(tmp_path: Path):
    base = tmp_path / "stardict-sanskrit" / "sa-head" / "en-entries"
    dict_dir = base / "mydict"
    dict_dir.mkdir(parents=True)
    (dict_dir / "mydict.babylon").write_text(
        "#bookname=mydict (sa-en)\n\nराम\nRama\n\n", encoding="utf-8"
    )

    # Fake babylon compiler script that emits .ifo, .idx, .dict.dz next to input
    fake_bab = tmp_path / "fake_babylon.sh"
    fake_bab.write_text(
        "#!/bin/sh\n"
        'd=$(dirname "$1")\n'
        'b=$(basename "$1" .babylon_final)\n'
        'b=$(basename "$b" .babylon)\n'
        'echo "bookname=$b" > "$d/$b.ifo"\n'
        'echo "idx" > "$d/$b.idx"\n'
        'echo "dz" > "$d/$b.dict.dz"\n',
        encoding="utf-8",
    )
    os.chmod(fake_bab, 0o755)

    with mock.patch.object(
        github_repo.GithubRepo, "get_release_assets", return_value=[]
    ), mock.patch.object(
        github_repo.GithubRepo,
        "get_github_update_time",
        return_value="2026-12-04_10-00-00Z",
    ), mock.patch(
        "dict_curation.stardict.builder.add_standard_headwords",
        wraps=headwords.add_standard_headwords,
    ) as spy_add_hw:
        rc = cli.main(
            [
                "makeIndicStardictTar",
                "--urlBase=https://github.com/indic-dict/stardict-sanskrit/raw/gh-pages/sa-head/en-entries/tars",
                "--dictPattern=.*",
                f"--babylonBinary={fake_bab}",
                "--githubToken=NONE",
                "--overwrite=false",
                f"--baseDir={base}",
            ]
        )

    assert rc == 0
    assert spy_add_hw.call_count == 1
    assert (dict_dir / "mydict.babylon_final").is_file()
    tar_files = list((base / "tars").glob("mydict__2026-12-04_10-00-00Z__*MB.tar.gz"))
    assert len(tar_files) == 1
    tars_md = (base / "tars" / "tars.MD").read_text(encoding="utf-8")
    assert (
        f"https://github.com/indic-dict/stardict-sanskrit/releases/download/current/{tar_files[0].name}  "
        in tars_md
    )


def test_make_per_headword_md_files(tmp_path: Path):
    src = tmp_path / "src"
    d = src / "demo"
    d.mkdir(parents=True)
    long_word = "a" * 60
    (d / "demo.babylon").write_text(
        f"#bookname=demo\n\nhello|{long_word}\nworld\n\n", encoding="utf-8"
    )
    dst = tmp_path / "dst"
    rc = cli.main(
        [
            "makePerHeadwordMdFiles",
            f"--sourcePath={src}",
            f"--destinationPath={dst}",
        ]
    )
    assert rc == 0
    hello_md = dst / "demo" / "h" / "he" / "hel" / "hell" / "hello.md"
    assert hello_md.is_file()
    assert 'headword: "hello"' in hello_md.read_text(encoding="utf-8")
    long_md = dst / "demo" / "a" / "aa" / "aaa" / "aaaa" / f"{'a' * 51}.md"
    assert long_md.is_file()
    idx = (dst / "demo" / "_index.md").read_text(encoding="utf-8")
    assert "dictName=demo" in idx
    assert "stringsDefined = 2" in idx


def test_tar_name_parsers():
    name = "mw-cologne__2026-10-18_12-34-56Z__12MB.tar.gz"
    assert tar_utils.get_dict_id_from_name(name) == "mw-cologne"
    assert tar_utils.get_timestamp_from_name(name) == "2026-10-18_12-34-56Z"
