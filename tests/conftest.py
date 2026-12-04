"""Shared pytest fixtures for clean-checkout reproducible Phase 10.3 corpus tests."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import zipfile

import pytest

from corpus.acquisition import sha256_file
from corpus.adapters.wto_adapter import DEFAULT_WTO_MEMBER, EXPECTED_WTO_HEADER
from corpus.pipeline import import_source_file, load_phase8_config, prepare_splits


REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_provenance_sidecar(target: Path, source_id: str, license_id: str, url: str) -> None:
    sidecar = {
        "source_id": source_id,
        "source_url": url,
        "official_item_url": url,
        "license_id": license_id,
        "bytes": target.stat().st_size,
        "sha256": sha256_file(target),
        "retrieved_at": "2026-11-13T00:00:00+00:00",
    }
    target.with_name(target.name + ".provenance.json").write_text(
        json.dumps(sidecar, indent=2), encoding="utf-8"
    )


def _populate_clean_phase10_3_workspace(ws_root: Path) -> Path:
    """Build a complete, real Phase 10.3 corpus + SQLite provenance workspace in tmp_path."""
    shutil.copytree(REPO_ROOT / "configs", ws_root / "configs", dirs_exist_ok=True)
    cfg = load_phase8_config(ws_root / "configs/phase10_3_corpus.json")

    # 1. Tatoeba CC0 tar.bz2 archive (80 ara + 80 eng + 80 fra sentences)
    raw_ext = ws_root / "data/raw/external"
    raw_p10_2 = raw_ext / "phase10_2"
    raw_p10_2.mkdir(parents=True, exist_ok=True)

    tatoeba_lines: list[str] = []
    sent_id = 1000
    for idx in range(1, 81):
        sent_id += 1
        tatoeba_lines.append(
            f"{sent_id}\tara\tهذه جملة عربية علمية موثقة رقم {idx} لاختبار جودة الترميز والتقسيم المتوازن بدون أي تسرب بين المجموعات.\t2026-01-01 00:00:00\n"
        )
        sent_id += 1
        tatoeba_lines.append(
            f"{sent_id}\teng\tVerified English sentence number {idx} created for deterministic multilingual corpus split and tokenizer readiness testing.\t2026-01-01 00:00:00\n"
        )
        sent_id += 1
        tatoeba_lines.append(
            f"{sent_id}\tfra\tPhrase française vérifiée numéro {idx} destinée à la validation multilingue et au contrôle strict de reproductibilité.\t2026-01-01 00:00:00\n"
        )

    tatoeba_tar_path = raw_ext / "tatoeba_cc0.tar.bz2"
    tsv_bytes = "".join(tatoeba_lines).encode("utf-8")
    with tarfile.open(tatoeba_tar_path, "w:bz2") as tf:
        info = tarfile.TarInfo(name="sentences_CC0.csv")
        info.size = len(tsv_bytes)
        tf.addfile(info, io.BytesIO(tsv_bytes))
    _write_provenance_sidecar(
        tatoeba_tar_path,
        "tatoeba_cc0",
        "CC0-1.0",
        "https://downloads.tatoeba.org/exports/sentences_CC0.tar.bz2",
    )

    # 2. QNL Arabic OCR v2 ZIP + metadata CSV (15 Arabic documents + embedded checksums.sha256)
    qnl_zip = raw_p10_2 / "qnl_arabic_ocr_v2.zip"
    qnl_csv = raw_p10_2 / "qnl_arabic_ocr_v2_metadata.csv"
    csv_header = "CALL #(ITEM),RECORD #(ITEM),Repository URL,Catalog URL,AUTHOR,ADD AUTHOR,PUB INFO,TITLE,DESCRIPTION,VOLUME\n"
    csv_rows = [csv_header]
    checksum_rows = []
    with zipfile.ZipFile(qnl_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for i in range(1, 16):
            rec_id = f"i1009{i:04d}"
            member = f"{rec_id}-000{i:03d}.txt"
            book_text = (
                f"كتاب التراث العربي الأصيل الجزء {i} من محفوظات مكتبة قطر الوطنية، يتناول علوم اللغة العربية "
                f"والبلاغة والمنطق والتاريخ العلمي بدقة عالية وتوثيق منهجي رصين للباحثين والدارسين في المجلد رقم {i}."
            )
            b_data = book_text.encode("utf-8")
            b_sha = hashlib.sha256(b_data).hexdigest()
            checksum_rows.append(f"{b_sha} *{member}\r\n")
            zf.writestr(member, b_data)
            csv_rows.append(
                f"CALL-{i},{rec_id},https://ediscovery.qnl.qa/{i},https://library.qnl.qa/{i},"
                f"مؤلف التراث {i},,الدوحة 1920,كتاب التراث {i},200 ص,1\n"
            )
        zf.writestr("checksums.sha256", "".join(checksum_rows).encode("utf-8"))
    qnl_csv.write_text("".join(csv_rows), encoding="utf-8")
    for p_qnl in (qnl_zip, qnl_csv):
        _write_provenance_sidecar(
            p_qnl,
            "qnl_arabic_ocr_v2",
            "PUBLIC_DOMAIN_TEXTS; CC0-1.0_METADATA",
            "https://manara.qnl.qa/articles/dataset/Arabic_OCR_Corpus_2_894_items_from_QNL_Collection_/26984785",
        )

    # 3. WTO Public EN-FR Parallel Corpus ZIP (25 documents across 5 domains)
    wto_zip = raw_p10_2 / "wto_en_fr_corpus_2019_EN-FR.zip"
    wto_header = "\t".join(EXPECTED_WTO_HEADER) + "\r\n"
    domains = ("AG", "SPS", "TBT", "DS", "MIN")
    wto_rows = [wto_header]
    seg_uid = 700000
    for doc_idx in range(1, 26):
        doc_id = str(4000 + doc_idx)
        dom = domains[(doc_idx - 1) % len(domains)]
        for seg_no in (1, 2):
            seg_uid += 1
            en_txt = (
                f"World Trade Organization official {dom} notification document {doc_id} segment {seg_no} "
                f"covering multilateral trade rules and regulatory transparency."
            )
            fr_txt = (
                f"Document officiel {dom} numéro {doc_id} segment {seg_no} de l'Organisation mondiale du commerce "
                f"portant sur la transparence réglementaire et les échanges."
            )
            wto_rows.append(
                f"{seg_uid}\t{doc_id}\t{seg_no}\t2019\t\\G\\{dom}\\\tD{doc_idx}.doc\t{en_txt}\t{fr_txt}\t1-1\t{dom}\r\n"
            )
    with zipfile.ZipFile(wto_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(DEFAULT_WTO_MEMBER, "".join(wto_rows).encode("utf-8"))
    _write_provenance_sidecar(
        wto_zip,
        "wto_public_corpus_en_fr",
        "WTO_PUBLIC_CORPUS_TERMS",
        "https://www.wto.org/english/res_e/corpus_e/corpus_e.htm",
    )

    # 4. Quarantine & frozen Phase 10.2 fixture files (read-only inventory verification in Phase 10.8)
    frozen_base = ws_root / "data/processed/phase10_2"
    for rel_frozen in (
        "imported/tatoeba.jsonl",
        "imported/qnl.jsonl",
        "normalized/tatoeba.jsonl",
        "normalized/qnl.jsonl",
        "splits_v1/train.jsonl",
        "splits_v1/validation.jsonl",
        "splits_v1/test.jsonl",
    ):
        fpath = frozen_base / rel_frozen
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_text('{"text": "frozen"}\n', encoding="utf-8")

    for idx_p in range(11):
        opath = frozen_base / "aborted" / f"attempt_{idx_p:02d}.jsonl.partial"
        opath.parent.mkdir(parents=True, exist_ok=True)
        opath.write_bytes(b"partial")

    parts_dir = raw_p10_2 / ".parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    for idx_part in range(17):
        (parts_dir / f"chunk_{idx_part:02d}.part").write_bytes(b"part")

    # 5. Execute real Phase 10.3 import + normalize + document-grouped split + SQLite indexing
    imp_tat = import_source_file(
        "tatoeba_cc0",
        tatoeba_tar_path,
        "data/processed/phase10_3/imported/tatoeba_cc0.jsonl",
        project_root=ws_root,
        config=cfg,
    )
    imp_qnl = import_source_file(
        "qnl_arabic_ocr_v2",
        qnl_zip,
        "data/processed/phase10_3/imported/qnl_arabic_ocr_v2.jsonl",
        project_root=ws_root,
        config=cfg,
    )
    imp_wto = import_source_file(
        "wto_public_corpus_en_fr",
        wto_zip,
        "data/processed/phase10_3/imported/wto_public_corpus_en_fr.jsonl",
        project_root=ws_root,
        config=cfg,
    )

    prepare_splits(
        [imp_tat["imported_file"], imp_qnl["imported_file"], imp_wto["imported_file"]],
        project_root=ws_root,
        config=cfg,
        retain_stage_texts=False,
        run_id="run-multilingual:phase10_3-1337",
        run_manifest_path=ws_root / "data/processed/phase10_3/run_manifest.json",
    )
    return ws_root


@pytest.fixture(scope="session")
def phase10_3_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return REPO_ROOT if gitignored multi-GB Phase 10.3 data is present, else build a real workspace in tmp_path."""
    has_local_dump = (
        (REPO_ROOT / "data/processed/phase10_3/run_manifest.json").is_file()
        and (REPO_ROOT / "data/metadata/phase10_3_corpus.sqlite3").is_file()
        and (REPO_ROOT / "data/raw/external/tatoeba_cc0.tar.bz2").is_file()
        and (REPO_ROOT / "data/raw/external/phase10_2/wto_en_fr_corpus_2019_EN-FR.zip").is_file()
    )
    if has_local_dump:
        return REPO_ROOT
    ws = tmp_path_factory.mktemp("phase10_3_clean_checkout")
    return _populate_clean_phase10_3_workspace(ws)
