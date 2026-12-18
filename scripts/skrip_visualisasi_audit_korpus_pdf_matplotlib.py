"""
Skrip Visualisasi Audit & Profil Korpus PDF (Matplotlib)
========================================================
Membaca keluaran CSV/JSON dari `02_extract_and_audit_parallel.py`:
  - data/evidence/bukti_korpus.csv
  - data/evidence/dokumen_gagal_ekstraksi.csv
  - data/evidence/ringkasan_korpus.json (opsional untuk metadata konfigurasi)

Menghasilkan 6 grafik beresolusi tinggi (300 DPI) + 1 tabel CSV ringkasan
untuk kebutuhan dokumentasi Bab III / Bab IV dan lampiran sidang skripsi:
  1. 01_lolos_vs_gagal_per_kategori.png      -> Perbandingan lolos vs gagal per kategori
  2. 02_rincian_alasan_gagal.png             -> Penyebab kegagalan total & per kategori
  3. 03_metode_ekstraksi_korpus.png          -> Distribusi metode cascade ekstraksi
  4. 04_distribusi_word_dan_page_count.png   -> Histogram jumlah kata & boxplot halaman
  5. 05_rekap_halaman_dan_kata_per_kategori.png -> Volume halaman & kata dokumen lolos
  6. 06_dashboard_ringkasan_korpus.png       -> Dasbor ringkasan 2x2 siap presentasi
  7. tabel_ringkasan_statistik_korpus.csv    -> Tabel statistik deskriptif per kategori

Catatan keandalan:
  Skrip ini menghitung ulang seluruh statistik per kategori langsung dari
  `bukti_korpus.csv` dan `dokumen_gagal_ekstraksi.csv`, sehingga tetap akurat
  meskipun `ringkasan_korpus.json` berasal dari eksekusi skrip versi lama.

Instalasi dependensi:
    pip install matplotlib numpy

Cara menjalankan:
    python 02b_visualize_corpus_audit.py
    python 02b_visualize_corpus_audit.py --evidence-dir data/evidence --out-dir data/evidence/visualizations --dpi 300
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# Gunakan backend non-interaktif (Agg) sebelum mengimpor pyplot agar aman di server/terminal
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
from matplotlib.patches import FancyBboxPatch
from matplotlib.ticker import FuncFormatter


# ==============================================================================
# KONFIGURASI PALET WARNA & PEMETAAN LABEL BAHASA INDONESIA
# ==============================================================================

# Palet warna netral-modern yang kontras dan ramah pembacaan cetak/layar
COLOR_PRIMARY = "#1B4965"     # Biru laut gelap (Lolos / Utama)
COLOR_SECONDARY = "#2A9D8F"   # Teal lembut (Aksen positif / Halaman)
COLOR_FAIL = "#D66853"        # Terracotta/Coral (Gagal)
COLOR_ACCENT = "#E9C46A"      # Kuning emas lembut (Sorotan / Batas)
COLOR_SLATE = "#627D98"       # Abu kebiruan (Teks sekunder / Grid)
COLOR_DARK = "#102A43"        # Biru arang gelap (Judul utama)
COLOR_BG_CARD = "#F4F7FA"     # Latar belakang kartu KPI
COLOR_BORDER = "#D9E2EC"      # Garis tepi halus

# Urutan kategori konsisten mengikuti struktur penelitian
CATEGORY_ORDER: List[str] = [
    "artikel_ilmiah",
    "ebook",
    "kebijakan_publik",
    "keuangan",
    "majalah_koran",
]

CATEGORY_LABELS: Dict[str, str] = {
    "artikel_ilmiah": "Artikel Ilmiah",
    "ebook": "E-Book",
    "kebijakan_publik": "Kebijakan Publik",
    "keuangan": "Laporan Keuangan",
    "majalah_koran": "Majalah & Koran",
}

# Warna untuk alasan kegagalan ekstraksi
FAIL_PALETTE: List[str] = [
    "#D66853",
    "#E76F51",
    "#E9A03B",
    "#8D99AE",
    "#5C6B73",
    "#9B5DE5",
    "#264653",
]

# Warna tetap untuk setiap metode ekstraksi cascade
METHOD_COLORS: Dict[str, str] = {
    "pymupdf": "#1B4965",
    "pymupdf4llm": "#2A9D8F",
    "pymupdf+ocr_hybrid": "#E9A03B",
    "pymupdf4llm+ocr_hybrid": "#F4A261",
    "ocr_tesseract": "#D66853",
}

METHOD_LABELS: Dict[str, str] = {
    "pymupdf": "PyMuPDF (Tingkat 1)",
    "pymupdf4llm": "PyMuPDF4LLM (Tingkat 2)",
    "pymupdf+ocr_hybrid": "PyMuPDF + OCR (Hybrid)",
    "pymupdf4llm+ocr_hybrid": "PyMuPDF4LLM + OCR (Hybrid)",
    "ocr_tesseract": "OCR Tesseract (Tingkat 3)",
}

# Warna kategori untuk visualisasi boxplot dan distribusi
CATEGORY_COLORS: Dict[str, str] = {
    "artikel_ilmiah": "#1B4965",
    "ebook": "#2A9D8F",
    "kebijakan_publik": "#457B9D",
    "keuangan": "#E9A03B",
    "majalah_koran": "#D66853",
}


# ==============================================================================
# UTILITAS FORMAT ANGKA INDONESIA & GAYA GLOBAL MATPLOTLIB
# ==============================================================================

def fmt_int_id(value: float | int) -> str:
    """Format bilangan bulat memakai pemisah ribuan titik (standar penulisan Indonesia)."""
    return f"{int(round(value)):,}".replace(",", ".")


def fmt_float_id(value: float, decimals: int = 1) -> str:
    """Format bilangan desimal memakai titik ribuan dan koma desimal."""
    raw = f"{value:,.{decimals}f}"
    return raw.replace(",", "_").replace(".", ",").replace("_", ".")


def fmt_compact_id(value: float) -> str:
    """Format angka besar secara ringkas (rb / jt / M) untuk label grafik yang padat."""
    abs_val = abs(value)
    if abs_val >= 1_000_000_000:
        return f"{fmt_float_id(value / 1_000_000_000, 2)} M"
    if abs_val >= 1_000_000:
        return f"{fmt_float_id(value / 1_000_000, 2)} jt"
    if abs_val >= 1_000:
        return f"{fmt_float_id(value / 1_000, 1)} rb"
    return fmt_int_id(value)


def get_category_label(src: str) -> str:
    """Konversi nama folder kategori menjadi label rapi untuk sumbu grafik."""
    return CATEGORY_LABELS.get(src, src.replace("_", " ").title())


def get_method_label(method: str) -> str:
    """Konversi kode metode ekstraksi menjadi label deskriptif."""
    return METHOD_LABELS.get(method, method.replace("_", " ").title())


def get_fail_label(status: str, min_words: int) -> str:
    """Konversi kode status gagal menjadi keterangan Bahasa Indonesia yang jelas."""
    mapping = {
        "below_min_words": f"Di Bawah {fmt_int_id(min_words)} Kata",
        "duplikat_file": "Duplikat Biner (L1)",
        "duplikat_teks": "Duplikat Teks (L2)",
        "empty_or_scanned": "Kosong / Scan Gagal OCR",
        "rusak_terkunci": "PDF Rusak / Terkunci",
        "ocr_page_limit_exceeded": "Melebihi Batas Hal. OCR",
    }
    return mapping.get(status, status.replace("_", " ").title())


def safe_int(raw: Any, default: int = 0) -> int:
    """Konversi nilai CSV ke integer secara aman tanpa memutus eksekusi."""
    try:
        return int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return default


def configure_matplotlib_style() -> None:
    """Terapkan gaya visual akademik yang bersih, modern, dan bebas noise."""
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans", "Arial", "Segoe UI", "Helvetica"],
            "font.size": 10,
            "axes.titlesize": 12.5,
            "axes.titleweight": "bold",
            "axes.titlecolor": COLOR_DARK,
            "axes.labelsize": 10.5,
            "axes.labelcolor": COLOR_DARK,
            "axes.edgecolor": "#CBD5E1",
            "axes.linewidth": 0.9,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.color": "#E2E8F0",
            "grid.linestyle": "--",
            "grid.linewidth": 0.7,
            "grid.alpha": 0.85,
            "axes.axisbelow": True,
            "xtick.color": COLOR_SLATE,
            "ytick.color": COLOR_DARK,
            "legend.frameon": True,
            "legend.facecolor": "white",
            "legend.edgecolor": "#CBD5E1",
            "legend.framealpha": 0.95,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
        }
    )


def save_figure(fig: plt.Figure, out_path: Path, dpi: int) -> None:
    """Simpan gambar dengan margin rapi lalu tutup figure untuk menghemat RAM."""
    fig.savefig(
        out_path,
        dpi=dpi,
        bbox_inches="tight",
        pad_inches=0.28,
        facecolor="white",
    )
    plt.close(fig)
    print(f"[SAVED] {out_path}")


def draw_boxplot_compat(
    ax: plt.Axes,
    data: List[np.ndarray],
    labels: List[str],
    **kwargs: Any,
) -> Dict[str, Any]:
    """Kompatibilitas parameter `tick_labels` (Matplotlib >=3.9) vs `labels` (<3.9)."""
    try:
        return ax.boxplot(data, tick_labels=labels, **kwargs)
    except TypeError:
        return ax.boxplot(data, labels=labels, **kwargs)


# ==============================================================================
# PEMUATAN DATA AUDIT & AGREGASI STATISTIK
# ==============================================================================

def load_csv_rows(csv_path: Path) -> List[Dict[str, str]]:
    """Baca file CSV ber-encoding utf-8-sig dengan penanganan error informatif."""
    if not csv_path.exists():
        return []
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            return list(reader)
    except OSError as exc:
        raise RuntimeError(f"Gagal membaca CSV '{csv_path}': {exc}") from exc


def load_summary_json(json_path: Path) -> Dict[str, Any]:
    """Muat ringkasan_korpus.json bila tersedia (bersifat opsional)."""
    if not json_path.exists():
        return {}
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as exc:
        print(f"[WARN] Tidak dapat memuat '{json_path}' ({exc}); lanjut dari CSV.")
        return {}


def load_audit_data(
    evidence_dir: Path,
    min_words_override: Optional[int],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any], int]:
    """
    Muat dokumen lolos, dokumen gagal, metadata JSON opsional, serta ambang MIN_WORDS.
    """
    valid_path = evidence_dir / "bukti_korpus.csv"
    failed_path = evidence_dir / "dokumen_gagal_ekstraksi.csv"
    summary_path = evidence_dir / "ringkasan_korpus.json"

    if not valid_path.exists():
        raise FileNotFoundError(
            f"File wajib tidak ditemukan: {valid_path}\n"
            f"Pastikan `02_extract_and_audit_parallel.py` sudah dijalankan terlebih dahulu."
        )

    raw_valid = load_csv_rows(valid_path)
    raw_failed = load_csv_rows(failed_path)
    summary_json = load_summary_json(summary_path)

    if not raw_valid and not raw_failed:
        raise ValueError("Kedua file CSV audit kosong; tidak ada data untuk divisualisasikan.")

    if not failed_path.exists():
        print(f"[WARN] File '{failed_path}' tidak ditemukan; statistik gagal dianggap 0.")

    # Normalisasi tipe numerik pada baris valid
    valid_rows: List[Dict[str, Any]] = []
    for r in raw_valid:
        valid_rows.append(
            {
                "doc_id": (r.get("doc_id") or "").strip(),
                "source": (r.get("source") or "lainnya").strip(),
                "filepath": (r.get("filepath") or "").strip(),
                "page_count": safe_int(r.get("page_count")),
                "char_count": safe_int(r.get("char_count")),
                "word_count": safe_int(r.get("word_count")),
                "extract_method": (r.get("extract_method") or "unknown").strip(),
                "ocr_pages": safe_int(r.get("ocr_pages")),
                "archive_date": (r.get("archive_date") or "").strip(),
            }
        )

    # Normalisasi tipe numerik pada baris gagal
    failed_rows: List[Dict[str, Any]] = []
    for r in raw_failed:
        failed_rows.append(
            {
                "record_id": (r.get("record_id") or "").strip(),
                "source": (r.get("source") or "lainnya").strip(),
                "filepath": (r.get("filepath") or "").strip(),
                "page_count": safe_int(r.get("page_count")),
                "char_count": safe_int(r.get("char_count")),
                "word_count": safe_int(r.get("word_count")),
                "extract_method": (r.get("extract_method") or "none").strip(),
                "status": (r.get("status") or "lainnya").strip(),
                "notes": (r.get("notes") or "").strip(),
                "archive_date": (r.get("archive_date") or "").strip(),
            }
        )

    # Tentukan ambang MIN_WORDS dari CLI, ringkasan JSON, atau default 500
    cfg = summary_json.get("konfigurasi", {}) if isinstance(summary_json, dict) else {}
    min_words = (
        min_words_override
        if min_words_override is not None
        else safe_int(cfg.get("min_words"), default=500)
    )

    return valid_rows, failed_rows, summary_json, min_words


def ordered_sources(
    valid_rows: List[Dict[str, Any]],
    failed_rows: List[Dict[str, Any]],
) -> List[str]:
    """Susun daftar kategori secara stabil sesuai CATEGORY_ORDER plus kategori baru jika ada."""
    present = {r["source"] for r in valid_rows} | {r["source"] for r in failed_rows}
    ordered = [s for s in CATEGORY_ORDER if s in present]
    extras = sorted(present - set(ordered))
    return ordered + extras


def compute_stats_per_source(
    sources: List[str],
    valid_rows: List[Dict[str, Any]],
    failed_rows: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Hitung tabel statistik lengkap per kategori langsung dari data CSV."""
    valid_by_src: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    failed_by_src: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in valid_rows:
        valid_by_src[r["source"]].append(r)
    for r in failed_rows:
        failed_by_src[r["source"]].append(r)

    stats: List[Dict[str, Any]] = []
    for src in sources:
        v_list = valid_by_src[src]
        f_list = failed_by_src[src]
        lolos = len(v_list)
        gagal = len(f_list)
        mentah = lolos + gagal
        pct_lolos = (lolos / mentah * 100.0) if mentah > 0 else 0.0

        pages_arr = np.array([r["page_count"] for r in v_list], dtype=float)
        words_arr = np.array([r["word_count"] for r in v_list], dtype=float)
        chars_arr = np.array([r["char_count"] for r in v_list], dtype=float)
        ocr_docs = sum(1 for r in v_list if r["ocr_pages"] > 0)
        ocr_pages_sum = sum(r["ocr_pages"] for r in v_list)

        stats.append(
            {
                "source": src,
                "label": get_category_label(src),
                "mentah": mentah,
                "lolos": lolos,
                "gagal": gagal,
                "persen_lolos": round(pct_lolos, 2),
                "total_halaman_lolos": int(pages_arr.sum()) if lolos else 0,
                "rata_rata_halaman": round(float(pages_arr.mean()), 2) if lolos else 0.0,
                "median_halaman": round(float(np.median(pages_arr)), 1) if lolos else 0.0,
                "total_kata_lolos": int(words_arr.sum()) if lolos else 0,
                "rata_rata_kata": round(float(words_arr.mean()), 1) if lolos else 0.0,
                "median_kata": round(float(np.median(words_arr)), 1) if lolos else 0.0,
                "total_karakter_lolos": int(chars_arr.sum()) if lolos else 0,
                "dokumen_menggunakan_ocr": ocr_docs,
                "total_halaman_ocr": ocr_pages_sum,
            }
        )
    return stats


def export_summary_table_csv(
    stats_rows: List[Dict[str, Any]],
    out_dir: Path,
) -> Path:
    """Simpan tabel statistik deskriptif per kategori untuk langsung disalin ke naskah."""
    out_path = out_dir / "tabel_ringkasan_statistik_korpus.csv"
    fieldnames = [
        "source",
        "label",
        "mentah",
        "lolos",
        "gagal",
        "persen_lolos",
        "total_halaman_lolos",
        "rata_rata_halaman",
        "median_halaman",
        "total_kata_lolos",
        "rata_rata_kata",
        "median_kata",
        "total_karakter_lolos",
        "dokumen_menggunakan_ocr",
        "total_halaman_ocr",
    ]
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(stats_rows)
    print(f"[SAVED] {out_path}")
    return out_path


# ==============================================================================
# FUNGSI PEMBUATAN 6 GRAFIK UTAMA
# ==============================================================================

def plot_01_valid_vs_failed(
    stats_rows: List[Dict[str, Any]],
    out_dir: Path,
    dpi: int,
) -> None:
    """Grafik 1: Stacked horizontal bar jumlah dokumen Lolos vs Gagal per kategori."""
    labels = [r["label"] for r in stats_rows][::-1]
    lolos = np.array([r["lolos"] for r in stats_rows][::-1], dtype=float)
    gagal = np.array([r["gagal"] for r in stats_rows][::-1], dtype=float)
    totals = lolos + gagal

    total_all = int(totals.sum())
    total_lolos = int(lolos.sum())
    total_gagal = int(gagal.sum())
    overall_pct = (total_lolos / total_all * 100.0) if total_all > 0 else 0.0

    y = np.arange(len(labels))
    fig, ax = plt.subplots(figsize=(10.5, 5.6))

    bars_ok = ax.barh(
        y,
        lolos,
        height=0.58,
        color=COLOR_PRIMARY,
        edgecolor="white",
        linewidth=0.8,
        label="Lolos Validasi",
    )
    bars_fail = ax.barh(
        y,
        gagal,
        left=lolos,
        height=0.58,
        color=COLOR_FAIL,
        edgecolor="white",
        linewidth=0.8,
        label="Gagal Validasi",
    )

    max_total = max(float(totals.max()), 1.0)
    ax.set_xlim(0, max_total * 1.28)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=10.5, fontweight="medium")
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_int_id(x)))
    ax.set_xlabel("Jumlah Dokumen PDF")
    ax.yaxis.grid(False)

    # Anotasi jumlah total & persentase lolos di ujung kanan setiap batang
    for idx, (ok_val, fail_val, tot_val) in enumerate(zip(lolos, gagal, totals)):
        pct = (ok_val / tot_val * 100.0) if tot_val > 0 else 0.0
        ax.text(
            tot_val + max_total * 0.018,
            idx,
            f"{fmt_int_id(tot_val)} total  ({fmt_float_id(pct, 1)}% lolos)",
            va="center",
            ha="left",
            fontsize=9.2,
            color=COLOR_DARK,
            fontweight="semibold",
        )
        # Tampilkan angka di dalam batang hanya bila lebarnya cukup (> 11% dari skala)
        if ok_val >= max_total * 0.11:
            ax.text(
                ok_val / 2,
                idx,
                fmt_int_id(ok_val),
                va="center",
                ha="center",
                fontsize=8.8,
                color="white",
                fontweight="bold",
            )
        if fail_val >= max_total * 0.11:
            ax.text(
                ok_val + fail_val / 2,
                idx,
                fmt_int_id(fail_val),
                va="center",
                ha="center",
                fontsize=8.8,
                color="white",
                fontweight="bold",
            )

    fig.suptitle(
        "Perbandingan Dokumen Lolos dan Gagal Validasi per Kategori Sumber",
        fontsize=13.5,
        fontweight="bold",
        color=COLOR_DARK,
        y=0.98,
    )
    ax.set_title(
        f"Total Mentah: {fmt_int_id(total_all)} PDF   |   "
        f"Lolos: {fmt_int_id(total_lolos)} ({fmt_float_id(overall_pct, 1)}%)   |   "
        f"Gagal: {fmt_int_id(total_gagal)}",
        fontsize=10,
        color=COLOR_SLATE,
        fontweight="normal",
        pad=14,
    )
    ax.legend(loc="lower right", ncol=2, fontsize=9.5)

    # Gunakan referensi variabel bar agar linter bersih
    _ = (bars_ok, bars_fail)
    save_figure(fig, out_dir / "01_lolos_vs_gagal_per_kategori.png", dpi)


def plot_02_failure_reasons(
    sources: List[str],
    failed_rows: List[Dict[str, Any]],
    min_words: int,
    out_dir: Path,
    dpi: int,
) -> None:
    """Grafik 2: 2 panel alasan gagal (kiri: total alasan, kanan: sebaran per kategori)."""
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.6, 5.6), gridspec_kw={"width_ratios": [1.05, 1.15]}
    )
    fig.suptitle(
        "Analisis Rincian Penyebab Kegagalan Ekstraksi & Penyaringan Dokumen",
        fontsize=13.5,
        fontweight="bold",
        color=COLOR_DARK,
        y=1.01,
    )

    if not failed_rows:
        for ax in (ax1, ax2):
            ax.axis("off")
            ax.text(
                0.5,
                0.5,
                "Tidak ada dokumen yang gagal validasi\npada korpus ini (0 berkas gagal).",
                ha="center",
                va="center",
                fontsize=11,
                color=COLOR_SLATE,
                bbox=dict(boxstyle="round,pad=0.6", fc=COLOR_BG_CARD, ec=COLOR_BORDER),
            )
        save_figure(fig, out_dir / "02_rincian_alasan_gagal.png", dpi)
        return

    status_counts = Counter(r["status"] for r in failed_rows)
    sorted_statuses = [k for k, _ in status_counts.most_common()]
    total_fail = len(failed_rows)

    color_map = {
        st: FAIL_PALETTE[i % len(FAIL_PALETTE)] for i, st in enumerate(sorted_statuses)
    }

    # Panel kiri: horizontal bar total per status
    st_labels = [get_fail_label(st, min_words) for st in sorted_statuses][::-1]
    st_vals = [status_counts[st] for st in sorted_statuses][::-1]
    st_colors = [color_map[st] for st in sorted_statuses][::-1]
    y_pos = np.arange(len(st_labels))
    max_val = max(st_vals)

    ax1.barh(y_pos, st_vals, height=0.58, color=st_colors, edgecolor="white", linewidth=0.8)
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels(st_labels, fontsize=9.5)
    ax1.set_xlim(0, max_val * 1.32)
    ax1.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_int_id(x)))
    ax1.set_xlabel("Jumlah Dokumen Gagal")
    ax1.set_title(f"Total per Alasan Gagal (n = {fmt_int_id(total_fail)})", fontsize=11, pad=10)
    ax1.yaxis.grid(False)

    for idx, val in enumerate(st_vals):
        pct = val / total_fail * 100.0
        ax1.text(
            val + max_val * 0.02,
            idx,
            f"{fmt_int_id(val)} ({fmt_float_id(pct, 1)}%)",
            va="center",
            ha="left",
            fontsize=8.8,
            color=COLOR_DARK,
            fontweight="semibold",
        )

    # Panel kanan: stacked bar komposisi alasan gagal per kategori
    src_fail_matrix: Dict[str, Counter] = defaultdict(Counter)
    for r in failed_rows:
        src_fail_matrix[r["source"]][r["status"]] += 1

    cat_labels = [get_category_label(s) for s in sources]
    x_pos = np.arange(len(sources))
    bottoms = np.zeros(len(sources), dtype=float)

    for st in sorted_statuses:
        vals = np.array([src_fail_matrix[s][st] for s in sources], dtype=float)
        ax2.bar(
            x_pos,
            vals,
            bottom=bottoms,
            width=0.62,
            color=color_map[st],
            edgecolor="white",
            linewidth=0.6,
            label=get_fail_label(st, min_words),
        )
        bottoms += vals

    max_cat_fail = max(float(bottoms.max()), 1.0)
    ax2.set_ylim(0, max_cat_fail * 1.18)
    ax2.set_xticks(x_pos)
    ax2.set_xticklabels(cat_labels, rotation=18, ha="right", fontsize=9.2)
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda y, pos: fmt_int_id(y)))
    ax2.set_ylabel("Jumlah Dokumen Gagal")
    ax2.set_title("Distribusi Alasan Gagal per Kategori Sumber", fontsize=11, pad=10)
    ax2.xaxis.grid(False)

    for idx, tot in enumerate(bottoms):
        ax2.text(
            idx,
            tot + max_cat_fail * 0.02,
            fmt_int_id(tot),
            ha="center",
            va="bottom",
            fontsize=8.6,
            color=COLOR_DARK,
            fontweight="semibold",
        )

    ax2.legend(loc="upper right", fontsize=8.3, ncol=1)
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    save_figure(fig, out_dir / "02_rincian_alasan_gagal.png", dpi)


def plot_03_extraction_methods(
    sources: List[str],
    valid_rows: List[Dict[str, Any]],
    out_dir: Path,
    dpi: int,
) -> None:
    """Grafik 3: 2 panel distribusi metode ekstraksi cascade pada dokumen lolos."""
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.6, 5.5), gridspec_kw={"width_ratios": [1.0, 1.2]}
    )
    fig.suptitle(
        "Distribusi Penggunaan Metode Ekstraksi Bertingkat (Cascade) pada Dokumen Lolos",
        fontsize=13.3,
        fontweight="bold",
        color=COLOR_DARK,
        y=1.01,
    )

    if not valid_rows:
        for ax in (ax1, ax2):
            ax.axis("off")
            ax.text(0.5, 0.5, "Tidak ada dokumen lolos untuk ditampilkan.", ha="center", va="center")
        save_figure(fig, out_dir / "03_metode_ekstraksi_korpus.png", dpi)
        return

    method_counts = Counter(r["extract_method"] for r in valid_rows)
    sorted_methods = [m for m, _ in method_counts.most_common()]
    total_valid = len(valid_rows)
    fallback_palette = ["#1B4965", "#2A9D8F", "#E9A03B", "#D66853", "#627D98", "#8E44AD"]
    m_colors = {
        m: METHOD_COLORS.get(m, fallback_palette[i % len(fallback_palette)])
        for i, m in enumerate(sorted_methods)
    }

    # Panel kiri: horizontal bar jumlah & persentase tiap metode (jauh lebih terbaca daripada pie
    # bila salah satu metode porsinya sangat kecil, misal < 2%)
    m_labels = [get_method_label(m) for m in sorted_methods][::-1]
    m_vals = [method_counts[m] for m in sorted_methods][::-1]
    c_list = [m_colors[m] for m in sorted_methods][::-1]
    y_pos = np.arange(len(m_labels))
    max_val = max(m_vals)

    ax1.barh(y_pos, m_vals, height=0.52, color=c_list, edgecolor="white", linewidth=0.8)
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels(m_labels, fontsize=9.5)
    ax1.set_xlim(0, max_val * 1.35)
    ax1.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_int_id(x)))
    ax1.set_xlabel("Jumlah Dokumen Lolos")
    ax1.set_title(f"Rekap Global Metode (n = {fmt_int_id(total_valid)})", fontsize=11, pad=10)
    ax1.yaxis.grid(False)

    for idx, val in enumerate(m_vals):
        pct = val / total_valid * 100.0
        ax1.text(
            val + max_val * 0.02,
            idx,
            f"{fmt_int_id(val)} ({fmt_float_id(pct, 1)}%)",
            va="center",
            ha="left",
            fontsize=8.8,
            color=COLOR_DARK,
            fontweight="semibold",
        )

    # Panel kanan: 100% stacked bar proporsi metode pada masing-masing kategori
    src_method: Dict[str, Counter] = defaultdict(Counter)
    src_totals: Counter = Counter()
    for r in valid_rows:
        src_method[r["source"]][r["extract_method"]] += 1
        src_totals[r["source"]] += 1

    cat_labels = [get_category_label(s) for s in sources]
    x_pos = np.arange(len(sources))
    bottoms = np.zeros(len(sources), dtype=float)

    for m in sorted_methods:
        pcts = np.array(
            [
                (src_method[s][m] / src_totals[s] * 100.0) if src_totals[s] > 0 else 0.0
                for s in sources
            ],
            dtype=float,
        )
        ax2.bar(
            x_pos,
            pcts,
            bottom=bottoms,
            width=0.6,
            color=m_colors[m],
            edgecolor="white",
            linewidth=0.7,
            label=get_method_label(m),
        )
        # Tampilkan label persen pada segmen yang cukup tinggi (>= 9%)
        for idx, p in enumerate(pcts):
            if p >= 9.0:
                ax2.text(
                    idx,
                    bottoms[idx] + p / 2.0,
                    f"{fmt_float_id(p, 0)}%",
                    ha="center",
                    va="center",
                    fontsize=8.4,
                    color="white",
                    fontweight="bold",
                )
        bottoms += pcts

    ax2.set_ylim(0, 114)
    ax2.set_yticks([0, 20, 40, 60, 80, 100])
    ax2.set_yticklabels(["0%", "20%", "40%", "60%", "80%", "100%"])
    ax2.set_xticks(x_pos)
    ax2.set_xticklabels(cat_labels, rotation=18, ha="right", fontsize=9.2)
    ax2.set_ylabel("Proporsi Dokumen (%)")
    ax2.set_title("Proporsi Metode Ekstraksi per Kategori Sumber", fontsize=11, pad=10)
    ax2.xaxis.grid(False)
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.20), ncol=2, fontsize=8.6)

    fig.tight_layout(rect=[0, 0.04, 1, 0.96])
    save_figure(fig, out_dir / "03_metode_ekstraksi_korpus.png", dpi)


def plot_04_word_and_page_distributions(
    sources: List[str],
    valid_rows: List[Dict[str, Any]],
    min_words: int,
    out_dir: Path,
    dpi: int,
) -> None:
    """Grafik 4: Histogram jumlah kata (skala log) & boxplot jumlah halaman per kategori."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.6))
    fig.suptitle(
        "Distribusi Panjang Dokumen Lolos Validasi (Jumlah Kata dan Halaman)",
        fontsize=13.5,
        fontweight="bold",
        color=COLOR_DARK,
        y=1.01,
    )

    words = np.array([r["word_count"] for r in valid_rows if r["word_count"] > 0], dtype=float)
    if words.size == 0:
        for ax in (ax1, ax2):
            ax.axis("off")
            ax.text(0.5, 0.5, "Data word_count / page_count tidak tersedia.", ha="center", va="center")
        save_figure(fig, out_dir / "04_distribusi_word_dan_page_count.png", dpi)
        return

    # Panel kiri: histogram word_count memakai bin logaritmik agar rentang 500 - 500.000 terbaca
    low = max(float(words.min()), float(min_words) * 0.8 if min_words > 0 else 1.0)
    high = float(words.max())
    if high <= low:
        high = low * 10.0

    bins = np.geomspace(low, high, 36)
    ax1.hist(words, bins=bins, color=COLOR_PRIMARY, alpha=0.88, edgecolor="white", linewidth=0.55)
    ax1.set_xscale("log")

    med_words = float(np.median(words))
    mean_words = float(np.mean(words))

    if min_words > 0:
        ax1.axvline(
            min_words,
            color=COLOR_FAIL,
            linestyle="--",
            linewidth=1.8,
            label=f"Batas Min. ({fmt_int_id(min_words)} kata)",
        )
    ax1.axvline(
        med_words,
        color=COLOR_SECONDARY,
        linestyle="-.",
        linewidth=1.8,
        label=f"Median ({fmt_int_id(med_words)} kata)",
    )

    ax1.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_compact_id(x)))
    ax1.yaxis.set_major_formatter(FuncFormatter(lambda y, pos: fmt_int_id(y)))
    ax1.set_xlabel("Jumlah Kata per Dokumen (Skala Logaritmik)")
    ax1.set_ylabel("Frekuensi Dokumen")
    ax1.set_title(
        f"Distribusi Jumlah Kata (Rata-rata: {fmt_int_id(mean_words)} kata)",
        fontsize=11,
        pad=10,
    )
    ax1.legend(loc="upper right", fontsize=8.8)

    # Panel kanan: boxplot jumlah halaman per kategori (skala log Y)
    box_data: List[np.ndarray] = []
    box_labels: List[str] = []
    box_colors: List[str] = []
    for src in sources:
        arr = np.array(
            [r["page_count"] for r in valid_rows if r["source"] == src and r["page_count"] > 0],
            dtype=float,
        )
        if arr.size > 0:
            box_data.append(arr)
            box_labels.append(get_category_label(src))
            box_colors.append(CATEGORY_COLORS.get(src, COLOR_SLATE))

    if box_data:
        bp = draw_boxplot_compat(
            ax2,
            box_data,
            box_labels,
            patch_artist=True,
            showfliers=False,  # Hindari titik outlier ekstrem menutupi pola kuartil utama
            widths=0.52,
            medianprops=dict(color=COLOR_DARK, linewidth=1.8),
            whiskerprops=dict(color=COLOR_SLATE, linewidth=1.1),
            capprops=dict(color=COLOR_SLATE, linewidth=1.1),
        )
        for patch, color in zip(bp["boxes"], box_colors):
            patch.set_facecolor(color)
            patch.set_alpha(0.82)
            patch.set_edgecolor(COLOR_DARK)
            patch.set_linewidth(0.8)

        ax2.set_yscale("log")
        ax2.yaxis.set_major_formatter(FuncFormatter(lambda y, pos: fmt_int_id(y)))
        ax2.set_xticklabels(box_labels, rotation=18, ha="right", fontsize=9.2)
        ax2.set_ylabel("Jumlah Halaman per Dokumen (Skala Log)")
        ax2.set_title("Sebaran Halaman per Kategori (Tanpa Outlier Ekstrem)", fontsize=11, pad=10)
        ax2.xaxis.grid(False)

        # Anotasi median di atas tiap kotak
        for idx, arr in enumerate(box_data, start=1):
            med_p = float(np.median(arr))
            q3_p = float(np.percentile(arr, 75))
            ax2.text(
                idx,
                q3_p * 1.15,
                f"med: {fmt_float_id(med_p, 0)}",
                ha="center",
                va="bottom",
                fontsize=7.8,
                color=COLOR_DARK,
                fontweight="semibold",
            )
    else:
        ax2.axis("off")
        ax2.text(0.5, 0.5, "Data halaman per kategori tidak tersedia.", ha="center", va="center")

    fig.tight_layout(rect=[0, 0, 1, 0.96])
    save_figure(fig, out_dir / "04_distribusi_word_dan_page_count.png", dpi)


def plot_05_volume_pages_and_words(
    stats_rows: List[Dict[str, Any]],
    out_dir: Path,
    dpi: int,
) -> None:
    """Grafik 5: Volume total halaman teks dan total kata per kategori dokumen lolos."""
    labels = [r["label"] for r in stats_rows][::-1]
    pages = np.array([r["total_halaman_lolos"] for r in stats_rows][::-1], dtype=float)
    words = np.array([r["total_kata_lolos"] for r in stats_rows][::-1], dtype=float)
    y_pos = np.arange(len(labels))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.4, 5.2), sharey=True)
    fig.suptitle(
        "Volume Teks Korpus Dokumen Lolos per Kategori (Halaman dan Kata)",
        fontsize=13.5,
        fontweight="bold",
        color=COLOR_DARK,
        y=1.01,
    )

    # Panel kiri: total halaman
    max_p = max(float(pages.max()), 1.0)
    ax1.barh(y_pos, pages, height=0.56, color=COLOR_SECONDARY, edgecolor="white", linewidth=0.8)
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels(labels, fontsize=10, fontweight="medium")
    ax1.set_xlim(0, max_p * 1.32)
    ax1.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_compact_id(x)))
    ax1.set_xlabel("Total Halaman")
    ax1.set_title(f"Total Halaman: {fmt_int_id(pages.sum())}", fontsize=11, pad=10)
    ax1.yaxis.grid(False)

    tot_p = max(float(pages.sum()), 1.0)
    for idx, val in enumerate(pages):
        ax1.text(
            val + max_p * 0.02,
            idx,
            f"{fmt_int_id(val)} ({fmt_float_id(val / tot_p * 100.0, 1)}%)",
            va="center",
            ha="left",
            fontsize=8.6,
            color=COLOR_DARK,
            fontweight="semibold",
        )

    # Panel kanan: total kata
    max_w = max(float(words.max()), 1.0)
    ax2.barh(y_pos, words, height=0.56, color=COLOR_PRIMARY, edgecolor="white", linewidth=0.8)
    ax2.set_xlim(0, max_w * 1.35)
    ax2.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_compact_id(x)))
    ax2.set_xlabel("Total Kata")
    ax2.set_title(f"Total Kata: {fmt_compact_id(words.sum())}", fontsize=11, pad=10)
    ax2.yaxis.grid(False)

    tot_w = max(float(words.sum()), 1.0)
    for idx, val in enumerate(words):
        ax2.text(
            val + max_w * 0.02,
            idx,
            f"{fmt_compact_id(val)} ({fmt_float_id(val / tot_w * 100.0, 1)}%)",
            va="center",
            ha="left",
            fontsize=8.6,
            color=COLOR_DARK,
            fontweight="semibold",
        )

    fig.tight_layout(rect=[0, 0, 1, 0.96])
    save_figure(fig, out_dir / "05_rekap_halaman_dan_kata_per_kategori.png", dpi)


def plot_06_summary_dashboard(
    stats_rows: List[Dict[str, Any]],
    valid_rows: List[Dict[str, Any]],
    failed_rows: List[Dict[str, Any]],
    summary_json: Dict[str, Any],
    min_words: int,
    out_dir: Path,
    dpi: int,
) -> None:
    """Grafik 6: Dasbor ringkasan 2x2 dengan kartu KPI di atas (siap slide sidang)."""
    total_lolos = len(valid_rows)
    total_gagal = len(failed_rows)
    total_mentah = total_lolos + total_gagal
    pct_lolos = (total_lolos / total_mentah * 100.0) if total_mentah > 0 else 0.0
    total_pages = sum(r["total_halaman_lolos"] for r in stats_rows)
    total_words = sum(r["total_kata_lolos"] for r in stats_rows)
    waktu_audit = summary_json.get("waktu_audit", "-")

    fig = plt.figure(figsize=(14.5, 9.2), facecolor="white")
    gs = GridSpec(
        3,
        2,
        height_ratios=[0.62, 1.55, 1.55],
        hspace=0.40,
        wspace=0.30,
    )

    # Baris 0: Kartu KPI Ringkas
    ax_kpi = fig.add_subplot(gs[0, :])
    ax_kpi.set_xlim(0, 1)
    ax_kpi.set_ylim(0, 1)
    ax_kpi.axis("off")

    kpis = [
        ("TOTAL PDF MENTAH", fmt_int_id(total_mentah), f"5 kategori sumber", COLOR_SLATE),
        ("DOKUMEN LOLOS", fmt_int_id(total_lolos), f"{fmt_float_id(pct_lolos, 1)}% dari total", COLOR_PRIMARY),
        ("DOKUMEN GAGAL", fmt_int_id(total_gagal), f"Batas min. {fmt_int_id(min_words)} kata", COLOR_FAIL),
        ("TOTAL HALAMAN LOLOS", fmt_int_id(total_pages), "Siap text chunking", COLOR_SECONDARY),
        ("TOTAL KATA BERSIH", fmt_compact_id(total_words), f"Audit: {waktu_audit[:10]}", COLOR_DARK),
    ]
    n_kpis = len(kpis)
    gap = 0.018
    card_w = (1.0 - gap * (n_kpis - 1)) / n_kpis

    for i, (title, value, subtitle, accent) in enumerate(kpis):
        x0 = i * (card_w + gap)
        rect = FancyBboxPatch(
            (x0, 0.06),
            card_w,
            0.86,
            boxstyle="round,pad=0.012,rounding_size=0.02",
            facecolor=COLOR_BG_CARD,
            edgecolor=COLOR_BORDER,
            linewidth=1.1,
        )
        ax_kpi.add_patch(rect)
        # Garis aksen tipis di sisi atas kartu
        accent_bar = FancyBboxPatch(
            (x0 + 0.008, 0.85),
            card_w - 0.016,
            0.055,
            boxstyle="round,pad=0.002,rounding_size=0.01",
            facecolor=accent,
            edgecolor="none",
        )
        ax_kpi.add_patch(accent_bar)
        ax_kpi.text(
            x0 + card_w / 2,
            0.68,
            title,
            ha="center",
            va="center",
            fontsize=8.2,
            fontweight="bold",
            color=COLOR_SLATE,
        )
        ax_kpi.text(
            x0 + card_w / 2,
            0.41,
            value,
            ha="center",
            va="center",
            fontsize=17,
            fontweight="bold",
            color=COLOR_DARK,
        )
        ax_kpi.text(
            x0 + card_w / 2,
            0.18,
            subtitle,
            ha="center",
            va="center",
            fontsize=7.9,
            color=COLOR_SLATE,
        )

    # Panel (1,0): Lolos vs Gagal per Kategori
    ax_a = fig.add_subplot(gs[1, 0])
    labels_rev = [r["label"] for r in stats_rows][::-1]
    ok_rev = np.array([r["lolos"] for r in stats_rows][::-1], dtype=float)
    fail_rev = np.array([r["gagal"] for r in stats_rows][::-1], dtype=float)
    y_a = np.arange(len(labels_rev))
    max_a = max(float((ok_rev + fail_rev).max()), 1.0)
    ax_a.barh(y_a, ok_rev, height=0.56, color=COLOR_PRIMARY, label="Lolos")
    ax_a.barh(y_a, fail_rev, left=ok_rev, height=0.56, color=COLOR_FAIL, label="Gagal")
    ax_a.set_yticks(y_a)
    ax_a.set_yticklabels(labels_rev, fontsize=9)
    ax_a.set_xlim(0, max_a * 1.24)
    ax_a.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_compact_id(x)))
    ax_a.set_title("A. Dokumen Lolos vs Gagal per Kategori", fontsize=11, pad=8)
    ax_a.yaxis.grid(False)
    for idx, tot in enumerate(ok_rev + fail_rev):
        pct = (ok_rev[idx] / tot * 100.0) if tot > 0 else 0.0
        ax_a.text(
            tot + max_a * 0.02,
            idx,
            f"{fmt_float_id(pct, 0)}%",
            va="center",
            ha="left",
            fontsize=8.2,
            color=COLOR_DARK,
            fontweight="semibold",
        )
    ax_a.legend(loc="lower right", fontsize=8.4)

    # Panel (1,1): Rincian Alasan Gagal
    ax_b = fig.add_subplot(gs[1, 1])
    if failed_rows:
        st_cnt = Counter(r["status"] for r in failed_rows)
        st_sorted = [k for k, _ in st_cnt.most_common()][:6]
        b_labels = [get_fail_label(s, min_words) for s in st_sorted][::-1]
        b_vals = [st_cnt[s] for s in st_sorted][::-1]
        b_colors = [FAIL_PALETTE[i % len(FAIL_PALETTE)] for i in range(len(st_sorted))][::-1]
        y_b = np.arange(len(b_labels))
        max_b = max(b_vals)
        ax_b.barh(y_b, b_vals, height=0.56, color=b_colors)
        ax_b.set_yticks(y_b)
        ax_b.set_yticklabels(b_labels, fontsize=8.8)
        ax_b.set_xlim(0, max_b * 1.28)
        ax_b.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_compact_id(x)))
        ax_b.yaxis.grid(False)
        for idx, val in enumerate(b_vals):
            ax_b.text(
                val + max_b * 0.02,
                idx,
                fmt_int_id(val),
                va="center",
                ha="left",
                fontsize=8.2,
                color=COLOR_DARK,
                fontweight="semibold",
            )
    else:
        ax_b.axis("off")
        ax_b.text(0.5, 0.5, "0 Dokumen Gagal", ha="center", va="center", color=COLOR_SLATE)
    ax_b.set_title("B. Penyebab Kegagalan Ekstraksi", fontsize=11, pad=8)

    # Panel (2,0): Metode Ekstraksi Cascade
    ax_c = fig.add_subplot(gs[2, 0])
    if valid_rows:
        m_cnt = Counter(r["extract_method"] for r in valid_rows)
        m_sorted = [m for m, _ in m_cnt.most_common()]
        c_labels = [get_method_label(m) for m in m_sorted][::-1]
        c_vals = [m_cnt[m] for m in m_sorted][::-1]
        c_colors = [METHOD_COLORS.get(m, COLOR_SLATE) for m in m_sorted][::-1]
        y_c = np.arange(len(c_labels))
        max_c = max(c_vals)
        ax_c.barh(y_c, c_vals, height=0.52, color=c_colors)
        ax_c.set_yticks(y_c)
        ax_c.set_yticklabels(c_labels, fontsize=8.8)
        ax_c.set_xlim(0, max_c * 1.32)
        ax_c.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_compact_id(x)))
        ax_c.yaxis.grid(False)
        for idx, val in enumerate(c_vals):
            pct = val / total_lolos * 100.0
            ax_c.text(
                val + max_c * 0.02,
                idx,
                f"{fmt_int_id(val)} ({fmt_float_id(pct, 1)}%)",
                va="center",
                ha="left",
                fontsize=8.2,
                color=COLOR_DARK,
                fontweight="semibold",
            )
    ax_c.set_title("C. Distribusi Metode Ekstraksi Dokumen Lolos", fontsize=11, pad=8)

    # Panel (2,1): Histogram Jumlah Kata (Skala Log)
    ax_d = fig.add_subplot(gs[2, 1])
    words = np.array([r["word_count"] for r in valid_rows if r["word_count"] > 0], dtype=float)
    if words.size > 0:
        low = max(float(words.min()), float(min_words) * 0.8 if min_words > 0 else 1.0)
        high = float(words.max()) if float(words.max()) > low else low * 10.0
        bins = np.geomspace(low, high, 30)
        ax_d.hist(words, bins=bins, color=COLOR_SECONDARY, alpha=0.88, edgecolor="white", linewidth=0.5)
        ax_d.set_xscale("log")
        if min_words > 0:
            ax_d.axvline(min_words, color=COLOR_FAIL, linestyle="--", linewidth=1.6, label=f"Min. {fmt_int_id(min_words)}")
        ax_d.axvline(
            float(np.median(words)),
            color=COLOR_PRIMARY,
            linestyle="-.",
            linewidth=1.6,
            label=f"Med. {fmt_int_id(float(np.median(words)))}",
        )
        ax_d.xaxis.set_major_formatter(FuncFormatter(lambda x, pos: fmt_compact_id(x)))
        ax_d.yaxis.set_major_formatter(FuncFormatter(lambda y, pos: fmt_int_id(y)))
        ax_d.set_xlabel("Jumlah Kata (Skala Logaritmik)", fontsize=9.2)
        ax_d.set_ylabel("Frekuensi", fontsize=9.2)
        ax_d.legend(loc="upper right", fontsize=8.1)
    ax_d.set_title("D. Distribusi Jumlah Kata per Dokumen", fontsize=11, pad=8)

    fig.suptitle(
        "Ringkasan Hasil Ekstraksi & Audit Kualitas Korpus Perpustakaan Digital",
        fontsize=15,
        fontweight="bold",
        color=COLOR_DARK,
        y=0.965,
    )
    save_figure(fig, out_dir / "06_dashboard_ringkasan_korpus.png", dpi)


# ==============================================================================
# EKSEKUSI UTAMA (CLI)
# ==============================================================================

def parse_args() -> argparse.Namespace:
    """Baca argumen baris perintah opsional."""
    parser = argparse.ArgumentParser(
        description="Membuat visualisasi grafik audit korpus PDF dari output CSV/JSON."
    )
    parser.add_argument(
        "--evidence-dir",
        type=Path,
        default=Path("data/evidence"),
        help="Folder yang berisi bukti_korpus.csv dan dokumen_gagal_ekstraksi.csv",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data/evidence/visualizations"),
        help="Folder tujuan penyimpanan file PNG grafik dan tabel ringkasan",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=300,
        help="Resolusi gambar PNG (default: 300 DPI untuk kebutuhan cetak skripsi)",
    )
    parser.add_argument(
        "--min-words",
        type=int,
        default=None,
        help="Override ambang minimum kata untuk label grafik (default: ikut ringkasan_korpus.json / 500)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    configure_matplotlib_style()

    print("========================================================")
    print("MEMULAI PEMBUATAN VISUALISASI AUDIT KORPUS")
    print("========================================================")

    try:
        valid_rows, failed_rows, summary_json, min_words = load_audit_data(
            evidence_dir=args.evidence_dir,
            min_words_override=args.min_words,
        )
    except Exception as exc:
        print(f"[ERR] {exc}")
        sys.exit(1)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    sources = ordered_sources(valid_rows, failed_rows)
    stats_rows = compute_stats_per_source(sources, valid_rows, failed_rows)

    print(
        f"[INFO] Data dimuat | Lolos: {fmt_int_id(len(valid_rows))} | "
        f"Gagal: {fmt_int_id(len(failed_rows))} | Kategori: {len(sources)} | "
        f"Ambang kata: {fmt_int_id(min_words)}"
    )

    try:
        export_summary_table_csv(stats_rows, args.out_dir)
        plot_01_valid_vs_failed(stats_rows, args.out_dir, args.dpi)
        plot_02_failure_reasons(sources, failed_rows, min_words, args.out_dir, args.dpi)
        plot_03_extraction_methods(sources, valid_rows, args.out_dir, args.dpi)
        plot_04_word_and_page_distributions(sources, valid_rows, min_words, args.out_dir, args.dpi)
        plot_05_volume_pages_and_words(stats_rows, args.out_dir, args.dpi)
        plot_06_summary_dashboard(
            stats_rows, valid_rows, failed_rows, summary_json, min_words, args.out_dir, args.dpi
        )
    except Exception as exc:
        print(f"[ERR] Terjadi kesalahan saat membuat visualisasi: {exc}")
        sys.exit(1)

    print("\n================ VISUALISASI SELESAI ================")
    print(f"Semua grafik (300 DPI) & tabel tersimpan di: {args.out_dir.resolve()}")


if __name__ == "__main__":
    main()