"""
Skrip Patch Cepat `source_url` pada Berkas Bukti Audit (Tanpa Ekstrak Ulang)
============================================================================
Memperbarui kolom `source_url` berdasarkan temuan resmi `cek_sampel_audit.py`:
  - artikel_ilmiah : tambah `doaj.org` (2.370 dok) dan `neliti.com` (74 dok)
  - keuangan       : ganti `idx.co.id (VERIFIKASI...)` -> `kemenkeu.go.id; bi.go.id; bpk.go.id`
                     (258 Kemenkeu, 87 Bank Indonesia, 75 BPK)
  - ebook          : sesuaikan dengan sumber asli (cek catatan id.wikibooks.org di bawah!)

Berkas yang diperbarui:
  1. data/evidence/bukti_korpus.csv
  2. data/evidence/bukti_korpus.json
  3. data/evidence/ringkasan_korpus.json
  4. data/processed/extracted_docs.jsonl (opsional, jika berkas ada)

Cara menjalankan (dari root folder proyek):
  docker compose run --rm extract python scripts/update_source_urls.py
  # atau lokal:
  python scripts/update_source_urls.py
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Dict

EVIDENCE_DIR = Path("data/evidence")
PROCESSED_JSONL = Path("data/processed/extracted_docs.jsonl")

# Sesuaikan bagian `ebook` bila sumbernya memang Wikibuku (`id.wikibooks.org`)
# atau gabungan dengan `buku.kemdikbud.go.id`.
UPDATED_SOURCE_URLS: Dict[str, str] = {
    "artikel_ilmiah": "garuda.kemdikbud.go.id; scholar.google.com; doaj.org; neliti.com",
    "ebook": "id.wikibooks.org",
    "kebijakan_publik": "jdihn.go.id; peraturan.bpk.go.id; mkri.id",
    "keuangan": "kemenkeu.go.id; bi.go.id; bpk.go.id",
    "majalah_koran": "mediakom.kemkes.go.id; jendela.kemdikbud.go.id; archive.org",
}


def patch_csv(path: Path) -> int:
    if not path.exists():
        print(f"[SKIP] Tidak ditemukan: {path}")
        return 0
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        rows = list(reader)

    changed = 0
    for row in rows:
        src = row.get("source", "")
        new_url = UPDATED_SOURCE_URLS.get(src)
        if new_url and row.get("source_url") != new_url:
            row["source_url"] = new_url
            changed += 1

    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"[OK] {path} -> {changed:,} baris diperbarui")
    return changed


def patch_bukti_json(path: Path) -> int:
    if not path.exists():
        print(f"[SKIP] Tidak ditemukan: {path}")
        return 0
    with open(path, "r", encoding="utf-8") as f:
        rows = json.load(f)

    changed = 0
    for row in rows:
        src = row.get("source", "")
        new_url = UPDATED_SOURCE_URLS.get(src)
        if new_url and row.get("source_url") != new_url:
            row["source_url"] = new_url
            changed += 1

    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)

    print(f"[OK] {path} -> {changed:,} entri diperbarui")
    return changed


def patch_ringkasan_json(path: Path) -> int:
    if not path.exists():
        print(f"[SKIP] Tidak ditemukan: {path}")
        return 0
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    changed = 0
    per_source = data.get("per_source", {})
    for src, bucket in per_source.items():
        new_url = UPDATED_SOURCE_URLS.get(src)
        if new_url and bucket.get("source_url") != new_url:
            bucket["source_url"] = new_url
            changed += 1

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"[OK] {path} -> {changed} kategori diperbarui")
    return changed


def patch_jsonl(path: Path) -> int:
    if not path.exists():
        print(f"[SKIP] Tidak ditemukan: {path}")
        return 0
    tmp_path = path.with_suffix(".jsonl.tmp")
    changed = 0
    with (
        open(path, "r", encoding="utf-8") as f_in,
        open(tmp_path, "w", encoding="utf-8") as f_out,
    ):
        for line in f_in:
            if not line.strip():
                continue
            obj = json.loads(line)
            src = obj.get("source", "")
            new_url = UPDATED_SOURCE_URLS.get(src)
            if new_url and obj.get("source_url") != new_url:
                obj["source_url"] = new_url
                changed += 1
            f_out.write(json.dumps(obj, ensure_ascii=False) + "\n")

    tmp_path.replace(path)
    print(f"[OK] {path} -> {changed:,} baris diperbarui")
    return changed


def main() -> None:
    print("Memperbarui `source_url` pada seluruh berkas bukti...")
    patch_csv(EVIDENCE_DIR / "bukti_korpus.csv")
    patch_bukti_json(EVIDENCE_DIR / "bukti_korpus.json")
    patch_ringkasan_json(EVIDENCE_DIR / "ringkasan_korpus.json")
    patch_jsonl(PROCESSED_JSONL)
    print("Selesai! Jangan lupa samakan juga `ZIP_CONFIG` di `scripts/extraksi_dan_cleaning.py`.")


if __name__ == "__main__":
    main()