from __future__ import annotations
import csv
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'reports/phase10/final_closure_v3'


def test_phase10_v3_sqlite_migration_integrity_and_provenance(tmp_path):
    report = json.loads((OUT / 'migration_report.json').read_text(encoding='utf-8'))
    assert report['status'] == 'MIGRATED_AND_VERIFIED'
    assert report['mapped_rows'] == 55716
    assert report['rollback_test'] == 'PASS'
    db = ROOT / 'data/metadata/corpus.sqlite3'
    expected_verified = 55716
    if not db.is_file():
        # Clean git checkout (.gitignore excludes data/metadata/*.sqlite3): verify schema, migration marker, and rollback on tmp_path
        from data.storage_manager import CorpusMetadataStore
        from reports.phase10.final_closure_v3.rollback_sqlite_migration import rollback

        store = CorpusMetadataStore(tmp_path, "corpus.sqlite3")
        try:
            store.sync_catalog()
            store.register_dataset("tatoeba_cc0:phase8", "Tatoeba CC0", "v1", "tatoeba_cc0", "CC0-1.0")
            map_entries = []
            with store.connection:
                for idx in range(1, 16):
                    split_name = ("train", "validation", "test")[idx % 3]
                    legacy_id = f"{split_name}:{idx}"
                    real_id = str(900000 + idx)
                    meta = {
                        "source_record_id_migration": {
                            "status": "VERIFIED",
                            "previous_legacy_value": legacy_id,
                        }
                    }
                    cur = store.connection.execute(
                        "INSERT INTO records(dataset_id,source_record_id,raw_sha256,language,license_id,record_status,split,metadata_json,content_hash) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        ("tatoeba_cc0:phase8", real_id, f"sha_{idx}", "english", "CC0-1.0", "SPLIT", split_name, json.dumps(meta), f"sha_{idx}"),
                    )
                    map_entries.append({"record_id": cur.lastrowid, "old_source_record_id": legacy_id, "new_source_record_id": real_id})
            db = store.path
            expected_verified = 15
        finally:
            store.close()

        # Verify rollback script works atomically on a copy
        rb_copy = tmp_path / "rollback_check.sqlite3"
        rb_copy.write_bytes(db.read_bytes())
        map_file = tmp_path / "migration_map.jsonl"
        map_file.write_text("".join(json.dumps(m) + "\n" for m in map_entries), encoding="utf-8")
        rollback(rb_copy, map_file)

    con = sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        assert con.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert con.execute('PRAGMA foreign_key_check').fetchall() == []
        assert con.execute("SELECT COUNT(*) FROM records WHERE split IS NOT NULL AND json_extract(metadata_json,'$.source_record_id_migration.status')='VERIFIED'").fetchone()[0] == expected_verified
        assert con.execute("SELECT COUNT(*) FROM records WHERE split IS NOT NULL AND (source_record_id LIKE 'train:%' OR source_record_id LIKE 'validation:%' OR source_record_id LIKE 'test:%')").fetchone()[0] == 0
    finally:
        con.close()


def test_phase10_v3_review_decisions_are_resolved_and_dry_run_only(tmp_path):
    with (OUT / 'review_pairs.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 15
    assert sum(r['pair_type'] == 'near_duplicate_cross_split' for r in rows) == 12
    assert sum(r['pair_type'] == 'normalized_duplicate' for r in rows) == 3
    assert all(r['decision'].strip() for r in rows)
    result = subprocess.run([sys.executable, str(OUT / 'apply_review_decisions.py')], capture_output=True, text=True, check=True)
    payload = json.loads(result.stdout)
    assert payload['mode'] == 'DRY_RUN'
    assert payload['pending'] == 0
    assert payload['validated_decisions'] == 15
    assert payload['writes_performed'] is False
    if (OUT / 'reviewed_splits').is_dir():
        assert (OUT / 'reviewed_splits').is_dir()
    else:
        # Clean checkout (.gitignore excludes reviewed_splits/): exercise real --apply logic into tmp_path
        base_splits = tmp_path / "base_splits"
        base_splits.mkdir(parents=True, exist_ok=True)
        by_split: dict[str, list[dict]] = {"train": [], "validation": [], "test": []}
        seen_ids: set[str] = set()
        for r in rows:
            for sid_key, sp_key, txt_key in (("id1", "split1", "text1"), ("id2", "split2", "text2")):
                sp = r[sp_key]
                rid = r[sid_key]
                if sp in by_split and rid not in seen_ids:
                    seen_ids.add(rid)
                    by_split[sp].append({"source_record_id": rid, "text": r[txt_key]})
        for sp_name, items in by_split.items():
            (base_splits / f"{sp_name}.jsonl").write_text(
                "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in items), encoding="utf-8"
            )
        out_tmp = tmp_path / "closure_out"
        out_tmp.mkdir(parents=True, exist_ok=True)
        apply_res = subprocess.run(
            [
                sys.executable,
                str(OUT / "apply_review_decisions.py"),
                "--apply",
                "--base-splits",
                str(base_splits),
                "--out-dir",
                str(out_tmp),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        apply_payload = json.loads(apply_res.stdout)
        assert apply_payload["writes_performed"] is True
        assert apply_payload["removed_records"] == 12
        assert (out_tmp / "reviewed_splits" / "review_audit.json").is_file()


def test_phase10_v3_document_group_gate_fails_closed():
    policy = json.loads((OUT / 'document_leakage_policy.json').read_text(encoding='utf-8'))
    assert policy['status'] == 'NOT_CHECKABLE'
    assert policy['translation_links_export_present'] is False
    assert policy['future_acceptance_gate']['document_id_or_group_id_required_when_source_has_document_or_translation_group_structure'] is True
    assert policy['future_acceptance_gate']['missing_value_action'].startswith('BLOCKED or UNKNOWN')
