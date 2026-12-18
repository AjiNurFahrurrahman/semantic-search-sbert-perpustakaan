"""
Skrip Diagnostik Cepat & Baca-Saja untuk Audit Korpus Bab III
=============================================================
Menjawab 4 kebutuhan verifikasi tanpa mengubah berkas data apa pun:
  1. Subfolder asal pada seluruh kategori (mis. `doaj_tambahan/` di `artikel_ilmiah`).
  2. Petunjuk portal sumber kategori `keuangan` (`kemenkeu.go.id` vs `idx.co.id`).
  3. Profil panjang halaman & sampel teks kategori `ebook` (termasuk yang gagal).
  4. Diagnosa PDF yang "halamannya kosong semua": apakah benar-benar kosong,
     memuat lapisan teks tersembunyi, atau hanya gagal dirender pratinjau VS Code.

Cara menjalankan (dari root folder proyek):
  # Dengan Docker (pakai image audit yang sudah ada):
  docker compose run --rm extract python scripts/cek_sampel_audit.py
  docker compose run --rm extract python scripts/cek_sampel_audit.py --doc-id DOC_00012

  # Tanpa Docker (lokal):
  python scripts/cek_sampel_audit.py
  python scripts/cek_sampel_audit.py --doc-id DOC_00012 --sample-blank 15
"""

from __future__ import annotations

import argparse
import csv
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List

import fitz  # PyMuPDF
import numpy as np

DOMAIN_RE = re.compile(
    r"\b(?:https?://)?(?:www\.)?"
    r"([a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:go\.id|co\.id|ac\.id|or\.id|org|com|id))\b",
    re.IGNORECASE,
)

NOISE_DOMAINS = {
    "w3.org",
    "doi.org",
    "creativecommons.org",
    "microsoft.com",
    "adobe.com",
    "google.com",
    "gmail.com",
    "yahoo.com",
}


def load_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        print(f"[WARN] File tidak ditemukan: {path}")
        return []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def get_top_folder(filepath: str) -> str:
    parts = [p for p in filepath.replace("\\", "/").split("/") if p]
    return parts[0] if len(parts) > 1 else "(root)"


def extract_body_from_txt(txt_path: Path, max_chars: int = 3000) -> str:
    if not txt_path.exists():
        return ""
    try:
        with open(txt_path, "r", encoding="utf-8", errors="ignore") as f:
            raw = f.read(max_chars + 1500)
        parts = raw.split("=" * 60, 1)
        body = parts[1] if len(parts) == 2 else raw
        body = re.sub(r"\s+", " ", body).strip()
        return body[:max_chars]
    except OSError:
        return ""


def inspect_pdf_visual(pdf_path: Path, max_pages_check: int = 5) -> Dict[str, Any]:
    """Render beberapa halaman pada 50 DPI grayscale untuk cek apakah benar kosong."""
    if not pdf_path.exists():
        return {"error": f"File tidak ditemukan: {pdf_path}"}

    doc: fitz.Document | None = None
    try:
        doc = fitz.open(pdf_path)
        n_pages = len(doc)
        if n_pages == 0:
            return {"error": "PDF memiliki 0 halaman"}

        if n_pages <= max_pages_check:
            indices = list(range(n_pages))
        else:
            indices = sorted(
                {int(round(i * (n_pages - 1) / (max_pages_check - 1))) for i in range(max_pages_check)}
            )

        per_page = []
        visually_blank = 0
        max_ink = 0.0
        total_images = 0
        total_chars = 0

        for idx in indices:
            page = doc[idx]
            pix = page.get_pixmap(dpi=50, colorspace=fitz.csGRAY, alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8)
            ink_ratio = float((arr < 245).mean()) if arr.size else 0.0
            n_img = len(page.get_images(full=False))
            n_draw = len(page.get_drawings())
            raw_len = len((page.get_text("text") or "").strip())

            is_blank = ink_ratio < 0.001  # < 0.1% piksel non-putih
            if is_blank:
                visually_blank += 1
            max_ink = max(max_ink, ink_ratio)
            total_images += n_img
            total_chars += raw_len

            per_page.append(
                {
                    "page": idx + 1,
                    "ink_pct": round(ink_ratio * 100, 3),
                    "images": n_img,
                    "drawings": n_draw,
                    "raw_chars": raw_len,
                    "blank_visual": is_blank,
                }
            )

        all_checked_blank = visually_blank == len(indices)
        if not all_checked_blank:
            diagnosis = "ADA_ISI_VISUAL (jika kosong di VS Code, coba buka di Chrome/Edge)"
        elif total_chars > 0:
            diagnosis = "PUTIH_VISUAL_TAPI_ADA_TEKS (lapisan teks tersembunyi/putih/font rusak)"
        elif total_images > 0:
            diagnosis = "PUTIH_VISUAL_TAPI_ADA_GAMBAR (gambar mungkin putih/korup/kompresi tak didukung)"
        else:
            diagnosis = "BENAR_BENAR_KOSONG"

        return {
            "page_count": n_pages,
            "file_kb": round(pdf_path.stat().st_size / 1024, 1),
            "checked_pages": len(indices),
            "visually_blank_pages": visually_blank,
            "all_checked_blank": all_checked_blank,
            "max_ink_pct": round(max_ink * 100, 3),
            "total_images_checked": total_images,
            "total_raw_chars_checked": total_chars,
            "diagnosis": diagnosis,
            "per_page": per_page,
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        if doc is not None:
            doc.close()


def section_subfolders(valid_rows: List[Dict[str, str]]) -> None:
    print("\n=== 1. CEK SUBFOLDER ASAL (UNTUK `doaj_tambahan/` DKK.) ===")
    by_src: Dict[str, Counter] = defaultdict(Counter)
    for r in valid_rows:
        by_src[r.get("source", "")][get_top_folder(r.get("filepath", ""))] += 1

    for src in sorted(by_src.keys()):
        items = by_src[src].most_common(12)
        summary = ", ".join(f"{k}: {v}" for k, v in items)
        print(f"  [{src}] -> {summary}")


def section_keuangan(valid_rows: List[Dict[str, str]]) -> None:
    print("\n=== 2. CEK SUMBER KATEGORI `keuangan` (KEMENKEU vs IDX) ===")
    rows = [r for r in valid_rows if r.get("source") == "keuangan"]
    print(f"  Total baris lolos keuangan: {len(rows)}")
    print("  Contoh 8 filepath:")
    for r in rows[:8]:
        print(f"    - {r['doc_id']} | {r['page_count']} hal | {r['filepath']}")

    domain_hits: Counter = Counter()
    kw_hits: Counter = Counter()
    keywords = [
        "kementerian keuangan",
        "kemenkeu",
        "apbn",
        "djpb",
        "bursa efek",
        "idx",
        "tbk",
        "ojk",
        "bank indonesia",
        "laporan keuangan pemerintah",
        "emiten",
    ]
    sample_n = min(40, len(rows))
    step = max(1, len(rows) // sample_n) if sample_n else 1
    sampled = rows[::step][:sample_n]

    for r in sampled:
        body = extract_body_from_txt(Path(r.get("text_path", "")), max_chars=4000).lower()
        for m in DOMAIN_RE.findall(body):
            dom = m.lower()
            if dom not in NOISE_DOMAINS:
                domain_hits[dom] += 1
        for kw in keywords:
            if kw in body:
                kw_hits[kw] += 1

    print(f"  Domain terdeteksi pada {len(sampled)} sampel awal teks:")
    print("   ", dict(domain_hits.most_common(10)) if domain_hits else "(tidak ada)")
    print("  Kata kunci sumber terdeteksi:")
    print("   ", dict(kw_hits.most_common(10)) if kw_hits else "(tidak ada)")


def section_ebook(valid_rows: List[Dict[str, str]], failed_rows: List[Dict[str, str]]) -> None:
    print("\n=== 3. CEK KARAKTERISTIK KATEGORI `ebook` (MENGAPA RATA-RATA 4,43 HAL.) ===")
    rows = [r for r in valid_rows if r.get("source") == "ebook"]
    if not rows:
        print("  Tidak ada baris ebook.")
        return

    pages = np.array([int(r.get("page_count") or 0) for r in rows], dtype=int)
    print(
        f"  Lolos={len(rows)} | min={pages.min()} | p25={int(np.percentile(pages, 25))} | "
        f"median={int(np.median(pages))} | p75={int(np.percentile(pages, 75))} | "
        f"max={pages.max()} | <=5 hal={int((pages <= 5).sum())} | >20 hal={int((pages > 20).sum())}"
    )

    print("  Contoh 8 ebook lolos + cuplikan teks awal:")
    for r in rows[:8]:
        snippet = extract_body_from_txt(Path(r.get("text_path", "")), max_chars=140)
        print(f"    - {r['doc_id']} ({r['page_count']} hal, {r['word_count']} kata) | {r['filepath']}")
        print(f"      teks: {snippet[:140]}")

    eb_fail = [r for r in failed_rows if r.get("source") == "ebook"]
    print(f"  Contoh 5 ebook gagal (total gagal={len(eb_fail)}):")
    for r in eb_fail[:5]:
        print(f"    - {r['record_id']} | {r['status']} | {r['page_count']} hal | {r['word_count']} kata | {r['filepath']}")


def section_blank_check(
    valid_rows: List[Dict[str, str]],
    target_doc_id: str | None,
    sample_per_cat: int,
) -> None:
    print("\n=== 4. DIAGNOSA PDF HALAMAN KOSONG ===")
    if target_doc_id:
        match = [r for r in valid_rows if r.get("doc_id") == target_doc_id]
        if not match:
            print(f"  [WARN] {target_doc_id} tidak ditemukan di bukti_korpus.csv")
            return
        r = match[0]
        res = inspect_pdf_visual(Path(r.get("pdf_path", "")), max_pages_check=6)
        print(f"  Target: {r['doc_id']} | source={r['source']} | method={r['extract_method']} | ocr_pages={r['ocr_pages']}")
        print(f"  Filepath asli: {r['filepath']}")
        print(f"  Diagnosis: {res.get('diagnosis', res.get('error'))}")
        if "per_page" in res:
            print(f"  Ukuran: {res['file_kb']} KB | Halaman: {res['page_count']}")
            for p in res["per_page"]:
                print(
                    f"    hal {p['page']:>3}: tinta={p['ink_pct']:>6}% | "
                    f"img={p['images']} | draw={p['drawings']} | raw_chars={p['raw_chars']} | "
                    f"blank={p['blank_visual']}"
                )
        snippet = extract_body_from_txt(Path(r.get("text_path", "")), max_chars=260)
        print(f"  Cuplikan teks terekstrak (.txt): {snippet}")
        return

    # Cek cepat file berukuran sangat kecil (< 20 KB) di seluruh korpus valid
    tiny_pdfs = []
    for r in valid_rows:
        p = Path(r.get("pdf_path", ""))
        if p.exists():
            sz = p.stat().st_size
            if sz < 20 * 1024:
                tiny_pdfs.append((sz, r))
    print(f"  PDF valid berukuran < 20 KB: {len(tiny_pdfs)} berkas")
    for sz, r in tiny_pdfs[:5]:
        print(f"    - {r['doc_id']} ({r['source']}, {sz/1024:.1f} KB, {r['page_count']} hal, {r['extract_method']})")

    # Sampling visual per kategori
    by_src: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for r in valid_rows:
        by_src[r.get("source", "")].append(r)

    print(f"\n  Spot-check visual ({sample_per_cat} sampel merata per kategori, 50 DPI):")
    for src in sorted(by_src.keys()):
        rows = by_src[src]
        step = max(1, len(rows) // sample_per_cat)
        sampled = rows[::step][:sample_per_cat]
        suspects = []
        ok_count = 0
        for r in sampled:
            res = inspect_pdf_visual(Path(r.get("pdf_path", "")), max_pages_check=4)
            if res.get("all_checked_blank"):
                suspects.append((r, res))
            elif "error" in res:
                suspects.append((r, res))
            else:
                ok_count += 1
        print(f"  [{src}] normal={ok_count}/{len(sampled)} | curiga kosong/error={len(suspects)}")
        for r, res in suspects:
            print(
                f"    ! {r['doc_id']} ({r['extract_method']}, {r['page_count']} hal): "
                f"{res.get('diagnosis', res.get('error'))}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Cek sampel audit & diagnosa PDF kosong.")
    parser.add_argument("--evidence-dir", type=Path, default=Path("data/evidence"))
    parser.add_argument("--doc-id", type=str, default=None, help="Periksa 1 DOC_xxxxx spesifik")
    parser.add_argument("--sample-blank", type=int, default=10, help="Jumlah sampel PDF per kategori")
    args = parser.parse_args()

    valid_rows = load_csv(args.evidence_dir / "bukti_korpus.csv")
    failed_rows = load_csv(args.evidence_dir / "dokumen_gagal_ekstraksi.csv")
    if not valid_rows:
        return

    if args.doc_id:
        section_blank_check(valid_rows, args.doc_id, args.sample_blank)
    else:
        section_subfolders(valid_rows)
        section_keuangan(valid_rows)
        section_ebook(valid_rows, failed_rows)
        section_blank_check(valid_rows, None, args.sample_blank)


if __name__ == "__main__":
    main()