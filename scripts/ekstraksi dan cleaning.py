"""
Pipeline Ekstraksi & Audit Korpus PDF Paralel (4 Worker)
========================================================
Fitur utama:
1. Membaca langsung dari 5 file ZIP tanpa perlu ekstrak manual (hemat disk &
   menjaga timestamp asli arsip).
2. Eksekusi paralel memakai ProcessPoolExecutor (default: 4 worker) dengan:
   - OMP_THREAD_LIMIT=1 agar Tesseract OCR tidak berebut thread (mencegah lag/freeze).
   - Antrean future terbatas (bounded in-flight queue) agar penggunaan RAM tetap aman.
   - Cache handle ZipFile per worker (tidak re-parse direktori ZIP ribuan kali).
3. Ekstraksi bertingkat (Cascade):
   - Tingkat 1: PyMuPDF (fitz)           -> default cepat untuk semua PDF.
   - Tingkat 2: pymupdf4llm (selektif)   -> opsional untuk kategori multi-kolom/tabel
                                            dengan batas halaman agar tidak macet.
   - Tingkat 3: OCR Tesseract (ind+eng)  -> hanya untuk halaman yang teks digitalnya
                                            minim (< MIN_PAGE_ALNUM_CHARS), memakai
                                            resolusi terkontrol, batas halaman OCR,
                                            dan timeout per halaman.
4. Deduplikasi 2 lapis:
   - Lapis 1 (pra-ekstraksi): identik ukuran + CRC32 -> verifikasi MD5 biner
     (file duplikat langsung dilewati tanpa buang waktu OCR).
   - Lapis 2 (pasca-ekstraksi): MD5 teks bersih ternormalisasi lintas kategori.
5. Filter kualitas & logging gagal:
   - PDF rusak/terkunci, melewati batas halaman OCR, kosong/scan gagal OCR,
     duplikat, maupun dokumen dengan word_count < 500 dicatat ke
     dokumen_gagal_ekstraksi.csv beserta alasannya.
6. Checkpoint & resume otomatis:
   - Aman bila dihentikan dengan Ctrl+C atau PC restart. Jalankan ulang skrip
     untuk melanjutkan sisa berkas yang belum diproses.
   - doc_id diurutkan deterministik di tahap finalisasi (tidak terpengaruh
     urutan selesai worker).
7. Metadata ringkas sesuai kebutuhan + bukti audit otomatis:
   - Core metadata: doc_id, source, filepath, page_count, char_count, word_count
   - Audit ringan otomatis: extract_method, ocr_pages, source_url, archive_date

Instalasi dependensi:
    pip install pymupdf pymupdf4llm pytesseract pillow

Catatan Windows untuk OCR Tesseract:
    Install Tesseract OCR + bahasa "ind" (Indonesian) dan "eng" (English),
    lalu isi TESSERACT_CMD di bawah bila tesseract.exe belum masuk PATH.
"""

from __future__ import annotations

import os

# WAJIB diset sebelum library berat / worker dibuat agar OpenMP pada Tesseract
# tidak memunculkan 4 thread x 4 worker = 16 thread yang membuat PC hang.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import atexit
import csv
import errno
import gc
import hashlib
import json
import multiprocessing
import re
import shutil
import sys
import time
import zipfile
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import fitz  # PyMuPDF

# ==============================================================================
# KONFIGURASI UTAMA (SESUAIKAN DENGAN LINGKUNGAN LOKAL ANDA)
# ==============================================================================

ZIP_DIR = Path("data/raw_zips")           # Lokasi 5 file ZIP PDF Anda
EVIDENCE_DIR = Path("data/evidence")      # Output CSV/JSON bukti untuk revisi dosen
PROCESSED_DIR = Path("data/processed")    # Output JSONL teks bersih untuk Tahap 3
CHECKPOINT_DIR = EVIDENCE_DIR / "_checkpoint"

# Folder output fisik untuk aplikasi web perpustakaan (hanya dokumen LOLOS)
PDF_OUT_DIR = Path("data/pdfs_valid")         # data/pdfs_valid/<source>/<doc_id>.pdf
DOCS_OUT_DIR = Path("data/docs_extracted")    # data/docs_extracted/<source>/<doc_id>.txt

# Kontrol penyimpanan berkas fisik
SAVE_VALID_PDFS = True                        # True = ekstrak PDF asli agar bisa ditampilkan di web
SAVE_EXTRACTED_TEXT_FILES = True              # True = simpan teks bersih per dokumen (.txt) selain JSONL
SKIP_EXISTING_PDFS = True                     # True = lewati salin ulang bila doc_id, path, dan MD5 cocok

# Jumlah worker paralel (disarankan 4 untuk laptop/PC >= 4 core & RAM >= 16 GB;
# turunkan ke 2 atau 3 jika RAM sering penuh saat OCR).
NUM_WORKERS = 4
MAX_IN_FLIGHT = NUM_WORKERS * 2           # Batas PDF aktif bersamaan di antrean RAM

# Aturan filter kualitas dokumen
MIN_WORDS = 500                           # Batas bawah jumlah kata (di bawah ini gagal)
MIN_PAGE_ALNUM_CHARS = 80                 # Ambang karakter alfanumerik per halaman;
                                          # di bawah ini halaman dianggap scan/kosong

# Aturan Tingkat 2: pymupdf4llm (opsional, selektif per kategori)
ENABLE_PYMUPDF4LLM = True
MAX_LLM_PAGES = 30                        # Dokumen > 30 hal tetap pakai pymupdf biasa
                                          # agar tidak macet di laporan/buku ratusan hal

# Aturan Tingkat 3: OCR Tesseract (hanya fallback halaman scan)
ENABLE_OCR = True
# Isi path jika tesseract belum masuk PATH Windows, contoh:
# TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
TESSERACT_CMD: Optional[str] = None
OCR_LANG = "ind+eng"                      # Fallback otomatis ke "eng" jika "ind" tidak ada
OCR_DPI = 150                             # 150 DPI cepat & cukup jelas (opsional 200)
OCR_TIMEOUT_SEC = 25                      # Batas detik maksimal per halaman OCR
MAX_OCR_PAGES_PER_DOC = 50                # Batas halaman yang di-OCR dalam 1 dokumen
# Pilihan jika halaman scan > MAX_OCR_PAGES_PER_DOC:
#   "fail"     -> hentikan OCR & catat ke log gagal (direkomendasikan: data utuh)
#   "skip_ocr" -> lewati OCR, tetap pakai teks digital yang ada lalu cek >= 500 kata
OCR_OVER_LIMIT_ACTION = "fail"

# Daftar 5 arsip ZIP sumber
# PENTING: Periksa kesesuaian sumber "keuangan" (Kemenkeu.zip vs idx.co.id di draft!)
ZIP_CONFIG: List[Dict[str, Any]] = [
    {
        "zip_file": "artikel_ilmiah.zip",
        "source": "artikel_ilmiah",
        "source_url": "garuda.kemdikbud.go.id; scholar.google.com",
        "use_pymupdf4llm": True,          # Rata-rata ~10 hal & banyak multi-kolom
        "trim_references": True,          # Pangkas Daftar Pustaka untuk cegah false positive
    },
    {
        "zip_file": "ebook.zip",
        "source": "ebook",
        "source_url": "buku.kemdikbud.go.id",
        "use_pymupdf4llm": False,
        "trim_references": False,
    },
    {
        "zip_file": "dokumen_pemerintahan.zip",
        "source": "kebijakan_publik",
        "source_url": "jdihn.go.id; peraturan.bpk.go.id; mkri.id",
        "use_pymupdf4llm": False,
        "trim_references": False,
    },
    {
        "zip_file": "Kemenkeu.zip",
        "source": "keuangan",
        "source_url": "idx.co.id (VERIFIKASI: cocokkan dengan isi Kemenkeu.zip!)",
        "use_pymupdf4llm": False,         # Rata-rata ~185 hal -> terlalu berat jika llm penuh
        "trim_references": False,
    },
    {
        "zip_file": "majalah_koran.zip",
        "source": "majalah_koran",
        "source_url": "mediakom.kemkes.go.id; jendela.kemdikbud.go.id; archive.org",
        "use_pymupdf4llm": False,
        "trim_references": False,
    },
]

# Pola Regex global (dikompilasi sekali agar cepat)
CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
ALNUM_RE = re.compile(r"[A-Za-z0-9\u00C0-\u024F]")
WORD_RE = re.compile(r"[A-Za-z0-9\u00C0-\u024F]+(?:[-'][A-Za-z0-9\u00C0-\u024F]+)*")
REF_HEADER_RE = re.compile(
    r"^\s*(?:\d+\.?\s*)?(?:daftar\s+pustaka|references|referensi|bibliography)\s*:?\s*$",
    re.IGNORECASE,
)

# Regex pembersihan simbol Markdown hasil pymupdf4llm
MD_IMG_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
MD_HEADING_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")
MD_RULE_RE = re.compile(r"(?m)^\s*(?:[-*_]{3,}|\|[\s:\-|]+\|)\s*$")
MD_EMPH_RE = re.compile(r"(\*\*|__|\*|~~|`)")

# Cache handle ZipFile di dalam masing-masing proses worker
_WORKER_ZIPS: Dict[str, zipfile.ZipFile] = {}
_WORKER_HAS_LLM = False
_WORKER_HAS_OCR = False
_WORKER_OCR_LANG = "eng"


# ==============================================================================
# UTILITAS PEMBERSIHAN & PERHITUNGAN TEKS
# ==============================================================================

def silence_mupdf() -> None:
    """Matikan pesan error/peringatan internal MuPDF agar terminal tetap bersih."""
    try:
        fitz.TOOLS.mupdf_display_errors(False)
        if hasattr(fitz.TOOLS, "mupdf_display_warnings"):
            fitz.TOOLS.mupdf_display_warnings(False)
    except Exception:
        pass


def parse_zip_datetime(info: zipfile.ZipInfo) -> str:
    """Ubah timestamp ZipInfo menjadi string YYYY-MM-DD HH:MM:SS yang valid."""
    try:
        dt = datetime(*info.date_time)
        if 1990 <= dt.year <= 2030:
            return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    return ""


def strip_markdown(text: str) -> str:
    """Bersihkan penanda Markdown dari keluaran pymupdf4llm tanpa merusak paragraf."""
    text = MD_IMG_RE.sub(r"\1", text)
    text = MD_LINK_RE.sub(r"\1", text)
    text = MD_HEADING_RE.sub("", text)
    text = MD_RULE_RE.sub("", text)
    text = text.replace("|", " ")
    text = MD_EMPH_RE.sub("", text)
    return text


def normalize_page_text(text: str, from_markdown: bool = False) -> str:
    """Normalisasi ringan karakter kontrol & spasi sambil menjaga batas paragraf."""
    if not text:
        return ""
    if from_markdown:
        text = strip_markdown(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = CTRL_CHARS_RE.sub(" ", text)
    # Rapikan spasi horizontal tiap baris namun pertahankan baris baru untuk chunking
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def count_alnum(text: str) -> int:
    """Hitung karakter huruf/angka (mencegah simbol noise dianggap teks sah)."""
    return len(ALNUM_RE.findall(text))


def count_words(text: str) -> int:
    """Hitung jumlah kata bermakna (mengabaikan tanda baca atau simbol berdiri sendiri)."""
    return len(WORD_RE.findall(text))


def trim_references(pages_data: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], bool]:
    """Pangkas bagian Daftar Pustaka / References pada paruh akhir artikel ilmiah."""
    if not pages_data:
        return pages_data, False
    start_idx = len(pages_data) // 2
    for i in range(start_idx, len(pages_data)):
        lines = pages_data[i]["text"].splitlines()
        kept_lines: List[str] = []
        found = False
        for line in lines:
            if REF_HEADER_RE.match(line):
                found = True
                break
            kept_lines.append(line)
        if found:
            trimmed = pages_data[:i]
            tail = "\n".join(kept_lines).strip()
            if tail:
                trimmed.append({"page": pages_data[i]["page"], "text": tail})
            return trimmed, True
    return pages_data, False


def compute_text_md5(full_text: str) -> str:
    """Hitung hash MD5 atas teks bersih huruf kecil tanpa spasi berlebih (dedup L2)."""
    normalized = re.sub(r"\s+", " ", full_text).strip().lower()
    return hashlib.md5(normalized.encode("utf-8", errors="ignore")).hexdigest()


def compute_bytes_md5(data: bytes) -> str:
    """Hitung hash MD5 biner file PDF (dedup L1)."""
    return hashlib.md5(data).hexdigest()


# ==============================================================================
# INISIALISASI WORKER & PENGECEKAN DEPENDENSI
# ==============================================================================

def _close_worker_zips() -> None:
    """Tutup seluruh handle ZipFile milik worker saat proses berakhir."""
    for zf in list(_WORKER_ZIPS.values()):
        try:
            zf.close()
        except Exception:
            pass
    _WORKER_ZIPS.clear()


def _get_worker_zip(zip_path: str) -> zipfile.ZipFile:
    """Ambil handle ZipFile yang di-cache agar tidak memindai header ZIP berulang."""
    zf = _WORKER_ZIPS.get(zip_path)
    if zf is None:
        zf = zipfile.ZipFile(zip_path, "r")
        _WORKER_ZIPS[zip_path] = zf
    return zf


def worker_init(
    has_llm: bool,
    has_ocr: bool,
    ocr_lang: str,
    tesseract_cmd: Optional[str],
) -> None:
    """Inisialisasi state internal untuk setiap proses worker paralel."""
    global _WORKER_HAS_LLM, _WORKER_HAS_OCR, _WORKER_OCR_LANG
    os.environ["OMP_THREAD_LIMIT"] = "1"
    silence_mupdf()
    atexit.register(_close_worker_zips)

    _WORKER_HAS_LLM = has_llm
    _WORKER_HAS_OCR = has_ocr
    _WORKER_OCR_LANG = ocr_lang

    if has_ocr and tesseract_cmd:
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd


def check_runtime_capabilities() -> Tuple[bool, bool, str]:
    """Cek ketersediaan pymupdf4llm dan Tesseract OCR sekali di proses utama."""
    has_llm = False
    if ENABLE_PYMUPDF4LLM:
        try:
            import pymupdf4llm  # noqa: F401
            has_llm = True
            print("[INFO] Tingkat 2 pymupdf4llm : AKTIF")
        except ImportError:
            print("[WARN] pymupdf4llm belum terinstal -> fallback ke pymupdf biasa.")
    else:
        print("[INFO] Tingkat 2 pymupdf4llm : NONAKTIF (konfigurasi)")

    has_ocr = False
    active_lang = OCR_LANG
    if ENABLE_OCR:
        try:
            import pytesseract
            from PIL import Image  # noqa: F401

            if TESSERACT_CMD:
                pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
            langs = set(pytesseract.get_languages(config=""))
            requested = [x.strip() for x in OCR_LANG.split("+") if x.strip()]
            available = [x for x in requested if x in langs]
            if not available:
                print(
                    f"[WARN] Paket bahasa OCR {requested} tidak ditemukan "
                    f"(tersedia: {sorted(langs)}). OCR DINONAKTIFKAN."
                )
            else:
                if len(available) < len(requested):
                    missing = [x for x in requested if x not in langs]
                    print(
                        f"[WARN] Bahasa OCR {missing} tidak tersedia; "
                        f"menggunakan '{'+'.join(available)}'."
                    )
                active_lang = "+".join(available)
                has_ocr = True
                print(f"[INFO] Tingkat 3 OCR Tesseract: AKTIF (lang={active_lang}, dpi={OCR_DPI})")
        except Exception as exc:
            print(f"[WARN] Tesseract OCR tidak siap ({exc}) -> OCR DINONAKTIFKAN.")
    else:
        print("[INFO] Tingkat 3 OCR Tesseract: NONAKTIF (konfigurasi)")

    return has_llm, has_ocr, active_lang


# ==============================================================================
# LOGIKA EKSTRAKSI BERTINGKAT (CASCADE) PER PDF DI DALAM WORKER
# ==============================================================================

def _extract_pages_pymupdf(doc: fitz.Document) -> List[str]:
    """Tingkat 1: ekstraksi teks digital cepat per halaman menggunakan PyMuPDF."""
    texts: List[str] = []
    for idx in range(len(doc)):
        raw = doc[idx].get_text("text") or ""
        texts.append(normalize_page_text(raw, from_markdown=False))
    return texts


def _noop_ocr(
    page: Any,
    pixmap: Any = None,
    dpi: int = 150,
    language: str = "eng",
    keep_ocr_text: bool = False,
    **kwargs: Any,
) -> None:
    """Plugin OCR kosong (no-op) sebagai lapis pengaman agar Tingkat 2 tidak menjalankan OCR."""
    return None


def _extract_pages_pymupdf4llm(doc: fitz.Document) -> Optional[List[str]]:
    """
    Tingkat 2: ekstraksi sadar tata letak (multi-kolom/tabel) via PyMuPDF 2.x / pymupdf4llm.
    Mengembalikan None jika gagal sehingga otomatis fallback ke Tingkat 1.
    """
    try:
        import inspect
        import pymupdf4llm

        # Pada PyMuPDF 2.0+ (termasuk v2.2), pymupdf4llm.to_markdown hanyalah wrapper
        # (*args, **kwargs) ke doc.to_markdown() yang memiliki signature parameter lengkap.
        use_doc_method = callable(getattr(doc, "to_markdown", None))
        target_fn = doc.to_markdown if use_doc_method else pymupdf4llm.to_markdown

        # Tentukan nilai nonaktif OCR: bool False untuk API resmi v2.x;
        # cek OCRMode.NEVER hanya bila memakai pymupdf4llm versi lama (non-Document method).
        ocr_off: Any = False
        if not use_doc_method:
            for mod_name in ("pymupdf4llm.ocr", "pymupdf4llm.helpers.document_layout"):
                try:
                    mod = __import__(mod_name, fromlist=["OCRMode"])
                    if hasattr(mod, "OCRMode") and hasattr(mod.OCRMode, "NEVER"):
                        ocr_off = mod.OCRMode.NEVER
                        break
                except Exception:
                    continue

        params = inspect.signature(target_fn).parameters
        has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )

        # Susun argumen secara eksplisit dan jangan pernah memanggil tanpa use_ocr=False
        kwargs: Dict[str, Any] = {"page_chunks": True}
        if "show_progress" in params or has_var_kw:
            kwargs["show_progress"] = False
        if "force_ocr" in params or has_var_kw:
            kwargs["force_ocr"] = False

        if "use_ocr" in params or has_var_kw:
            kwargs["use_ocr"] = ocr_off
        elif hasattr(pymupdf4llm, "use_layout"):
            # Fallback ke mode non-layout jika parameter use_ocr benar-benar tidak ada
            pymupdf4llm.use_layout(False)

        # Lapis pengaman ganda: pasang ocr_function kosong agar Tesseract/RapidOCR
        # mustahil dijalankan di Tingkat 2 meskipun terjadi bug heuristik internal.
        if "ocr_function" in params or has_var_kw:
            kwargs["ocr_function"] = _noop_ocr

        try:
            chunks = target_fn(**kwargs) if use_doc_method else target_fn(doc, **kwargs)
        except TypeError:
            # Coba ulang minimal tanpa ocr_function/opsi tambahan, tetapi TETAP matikan OCR.
            # Jika masih ditolak, biarkan exception naik agar fallback ke Tingkat 1 (pymupdf).
            minimal_kwargs: Dict[str, Any] = {"page_chunks": True}
            if "use_ocr" in params or has_var_kw:
                minimal_kwargs["use_ocr"] = False
            else:
                return None
            if "force_ocr" in params or has_var_kw:
                minimal_kwargs["force_ocr"] = False
            chunks = (
                target_fn(**minimal_kwargs)
                if use_doc_method
                else target_fn(doc, **minimal_kwargs)
            )

        if not isinstance(chunks, list) or not chunks:
            return None

        # PyMuPDF 2.2 memakai metadata["page_number"] (berbasis 1);
        # versi lama bisa memakai metadata["page"] (berbasis 0 atau 1).
        raw_page_nums: List[int] = []
        for idx, ch in enumerate(chunks):
            meta = ch.get("metadata", {}) if isinstance(ch, dict) else {}
            pnum = meta.get("page_number", meta.get("page", idx + 1))
            if isinstance(pnum, int) and not isinstance(pnum, bool):
                raw_page_nums.append(pnum)
        offset = 1 if (raw_page_nums and min(raw_page_nums) == 0) else 0

        texts = [""] * len(doc)
        for idx, ch in enumerate(chunks):
            if not isinstance(ch, dict):
                continue
            meta = ch.get("metadata", {}) or {}
            pnum = meta.get("page_number", meta.get("page", idx + 1))
            is_valid_int = isinstance(pnum, int) and not isinstance(pnum, bool)
            p_idx = (pnum + offset - 1) if is_valid_int else idx
            if 0 <= p_idx < len(doc):
                cleaned = normalize_page_text(ch.get("text", "") or "", from_markdown=True)
                texts[p_idx] = (texts[p_idx] + "\n" + cleaned).strip() if texts[p_idx] else cleaned
        return texts
    except Exception:
        return None


def _ocr_single_page(page: fitz.Page) -> Tuple[str, Optional[str]]:
    """
    Tingkat 3: OCR satu halaman scan memakai pixmap grayscale + Tesseract timeout.
    Mengembalikan (teks_bersih, pesan_error_jika_ada).
    """
    try:
        import pytesseract
        from PIL import Image

        # Grayscale menghemat ~66% RAM dibanding RGB tanpa menurunkan mutu OCR
        pix = page.get_pixmap(dpi=OCR_DPI, colorspace=fitz.csGRAY, alpha=False)
        img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        try:
            raw_ocr = pytesseract.image_to_string(
                img,
                lang=_WORKER_OCR_LANG,
                config="--psm 3",
                timeout=OCR_TIMEOUT_SEC,
            )
        finally:
            img.close()
            del pix

        return normalize_page_text(raw_ocr or "", from_markdown=False), None
    except RuntimeError:
        return "", f"timeout>{OCR_TIMEOUT_SEC}s"
    except Exception as exc:
        return "", str(exc)[:60]


def process_one_pdf(task: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """
    Fungsi utama yang dieksekusi di tiap worker paralel untuk 1 berkas PDF.
    Mengembalikan:
        (meta_record, page_record_atau_None)
    """
    source = task["source"]
    zip_path = task["zip_path"]
    filepath = task["filepath"]
    archive_date = task["archive_date"]
    source_url = task["source_url"]
    use_llm_cfg = task["use_pymupdf4llm"]
    trim_ref_cfg = task["trim_references"]

    meta: Dict[str, Any] = {
        "source": source,
        "filepath": filepath,
        "page_count": 0,
        "char_count": 0,
        "word_count": 0,
        "extract_method": "none",
        "ocr_pages": 0,
        "source_url": source_url,
        "archive_date": archive_date,
        "file_md5": "",
        "text_md5": "",
        "status": "",
        "notes": "",
    }

    doc: Optional[fitz.Document] = None
    pdf_bytes: Optional[bytes] = None
    try:
        zf = _get_worker_zip(zip_path)
        pdf_bytes = zf.read(filepath)
        meta["file_md5"] = compute_bytes_md5(pdf_bytes)

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        if doc.needs_pass:
            meta["status"] = "rusak_terkunci"
            meta["notes"] = "PDF terkunci password"
            return meta, None

        page_count = len(doc)
        meta["page_count"] = page_count
        if page_count == 0:
            meta["status"] = "rusak_terkunci"
            meta["notes"] = "PDF tidak memiliki halaman (0 halaman)"
            return meta, None

        # ------------------------------------------------------------------
        # TINGKAT 1 & TINGKAT 2 (pymupdf default / pymupdf4llm selektif)
        # ------------------------------------------------------------------
        base_method = "pymupdf"
        page_texts = _extract_pages_pymupdf(doc)
        digital_pages_count = sum(
            1 for t in page_texts if count_alnum(t) >= MIN_PAGE_ALNUM_CHARS
        )

        notes_list: List[str] = []
        if (
            _WORKER_HAS_LLM
            and use_llm_cfg
            and page_count <= MAX_LLM_PAGES
            and digital_pages_count > 0
        ):
            llm_texts = _extract_pages_pymupdf4llm(doc)
            if llm_texts is not None:
                # Pastikan hasil llm tidak justru kehilangan teks drastis
                old_chars = sum(len(t) for t in page_texts)
                new_chars = sum(len(t) for t in llm_texts)
                if new_chars >= old_chars * 0.7:
                    page_texts = llm_texts
                    base_method = "pymupdf4llm"
                else:
                    notes_list.append("pymupdf4llm_lebih_pendek_fallback_pymupdf")
            else:
                notes_list.append("pymupdf4llm_error_fallback_pymupdf")

        # ------------------------------------------------------------------
        # TINGKAT 3: OCR HANYA PADA HALAMAN MINIM TEKS DIGITAL
        # ------------------------------------------------------------------
        pages_needing_ocr = [
            i for i, t in enumerate(page_texts) if count_alnum(t) < MIN_PAGE_ALNUM_CHARS
        ]
        ocr_success_pages = 0
        ocr_errors = 0

        if pages_needing_ocr:
            if not _WORKER_HAS_OCR:
                notes_list.append(f"{len(pages_needing_ocr)}_hal_scan_ocr_nonaktif")
            elif len(pages_needing_ocr) > MAX_OCR_PAGES_PER_DOC:
                if OCR_OVER_LIMIT_ACTION == "fail":
                    meta["extract_method"] = base_method
                    meta["status"] = "ocr_page_limit_exceeded"
                    meta["notes"] = (
                        f"Halaman butuh OCR ({len(pages_needing_ocr)}) melebihi batas "
                        f"MAX_OCR_PAGES_PER_DOC={MAX_OCR_PAGES_PER_DOC}"
                    )
                    return meta, None
                notes_list.append(
                    f"ocr_dilewati({len(pages_needing_ocr)}_hal>batas_{MAX_OCR_PAGES_PER_DOC})"
                )
            else:
                for p_idx in pages_needing_ocr:
                    ocr_text, err = _ocr_single_page(doc[p_idx])
                    if err:
                        ocr_errors += 1
                    elif count_alnum(ocr_text) > count_alnum(page_texts[p_idx]):
                        page_texts[p_idx] = ocr_text
                        ocr_success_pages += 1

        meta["ocr_pages"] = ocr_success_pages
        if ocr_errors > 0:
            notes_list.append(f"ocr_error_atau_timeout={ocr_errors}_hal")

        # Tetapkan label metode ekstraksi final secara transparan
        if ocr_success_pages == 0:
            meta["extract_method"] = base_method
        elif ocr_success_pages == page_count:
            meta["extract_method"] = "ocr_tesseract"
        else:
            meta["extract_method"] = f"{base_method}+ocr_hybrid"

        # Susun daftar halaman berisi teks
        pages_data = [
            {"page": i + 1, "text": t}
            for i, t in enumerate(page_texts)
            if t.strip()
        ]

        # Pangkas Daftar Pustaka hanya untuk artikel ilmiah
        if trim_ref_cfg and pages_data:
            pages_data, trimmed = trim_references(pages_data)
            if trimmed:
                notes_list.append("daftar_pustaka_dipangkas")

        full_text = "\n\n".join(p["text"] for p in pages_data).strip()
        char_count = len(full_text)
        word_count = count_words(full_text)

        meta["char_count"] = char_count
        meta["word_count"] = word_count

        # Filter awal teks kosong / gagal baca / di bawah 500 kata
        if word_count == 0 or char_count == 0:
            meta["status"] = "empty_or_scanned"
            meta["notes"] = "; ".join(
                notes_list + ["Tidak ada teks yang berhasil diekstrak"]
            )
            return meta, None

        if word_count < MIN_WORDS:
            meta["status"] = "below_min_words"
            meta["notes"] = "; ".join(
                [f"word_count={word_count} < {MIN_WORDS}"] + notes_list
            )
            return meta, None

        meta["text_md5"] = compute_text_md5(full_text)
        meta["status"] = "kandidat_lolos"
        meta["notes"] = "; ".join(notes_list) if notes_list else "OK"

        page_record = {
            "source": source,
            "filepath": filepath,
            "extract_method": meta["extract_method"],
            "page_count": page_count,
            "char_count": char_count,
            "word_count": word_count,
            "pages": pages_data,
        }
        return meta, page_record

    except Exception as exc:
        meta["status"] = "rusak_terkunci"
        meta["notes"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        return meta, None

    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass
        # Bebaskan memori buffer PDF besar sesegera mungkin
        del doc
        del pdf_bytes
        if meta["page_count"] >= 100:
            gc.collect()


# ==============================================================================
# TAHAP 1: PEMINDAIAN ZIP & DEDUPLIKASI BINER CEPAT (SIZE + CRC32 -> MD5)
# ==============================================================================

def scan_zips_and_dedup_l1() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Memindai 5 file ZIP tanpa mengekstrak seluruh PDF ke disk.
    Jika ada 2 berkas dengan (file_size, CRC32) identik, MD5 biner diverifikasi
    sehingga duplikat pasti langsung dicatat & tidak dikirim ke worker OCR.
    """
    tasks: List[Dict[str, Any]] = []
    l1_duplicates: List[Dict[str, Any]] = []

    seen_by_crc: Dict[Tuple[int, int], Dict[str, Dict[str, str]]] = {}
    opened_zips: Dict[str, zipfile.ZipFile] = {}

    def get_zip(path_str: str) -> zipfile.ZipFile:
        if path_str not in opened_zips:
            opened_zips[path_str] = zipfile.ZipFile(path_str, "r")
        return opened_zips[path_str]

    try:
        for cfg in ZIP_CONFIG:
            zip_path = ZIP_DIR / cfg["zip_file"]
            if not zip_path.exists():
                print(f"[SKIP] ZIP tidak ditemukan: {zip_path}")
                continue

            zip_path_str = str(zip_path.resolve())
            zf = get_zip(zip_path_str)
            entries = sorted(
                (
                    info
                    for info in zf.infolist()
                    if not info.is_dir()
                    and "__MACOSX" not in info.filename
                    and not Path(info.filename).name.startswith("._")
                    and info.filename.lower().endswith(".pdf")
                ),
                key=lambda x: x.filename,
            )

            print(f"[SCAN] {cfg['zip_file']} ({cfg['source']}): {len(entries):,} berkas PDF")

            for info in entries:
                archive_date = parse_zip_datetime(info)
                sig = (info.file_size, info.CRC)

                is_dup = False
                dup_of_label = ""
                cur_md5 = ""

                if sig in seen_by_crc:
                    # Potensi duplikat -> hitung MD5 biner eksak untuk memastikan
                    bucket = seen_by_crc[sig]
                    # Pastikan berkas pertama di bucket sudah dihitung MD5 aslinya
                    if "__pending__" in bucket:
                        orig = bucket.pop("__pending__")
                        orig_bytes = get_zip(orig["zip_path"]).read(orig["filepath"])
                        orig_md5 = compute_bytes_md5(orig_bytes)
                        bucket[orig_md5] = orig
                        del orig_bytes

                    cur_bytes = zf.read(info.filename)
                    cur_md5 = compute_bytes_md5(cur_bytes)
                    del cur_bytes

                    if cur_md5 in bucket:
                        is_dup = True
                        orig = bucket[cur_md5]
                        dup_of_label = f"{orig['source']}/{orig['filepath']}"
                    else:
                        bucket[cur_md5] = {
                            "source": cfg["source"],
                            "zip_path": zip_path_str,
                            "filepath": info.filename,
                        }
                else:
                    # Belum pernah muncul: simpan sebagai pending (0 I/O tambahan!)
                    seen_by_crc[sig] = {
                        "__pending__": {
                            "source": cfg["source"],
                            "zip_path": zip_path_str,
                            "filepath": info.filename,
                        }
                    }

                if is_dup:
                    l1_duplicates.append(
                        {
                            "source": cfg["source"],
                            "filepath": info.filename,
                            "page_count": 0,
                            "char_count": 0,
                            "word_count": 0,
                            "extract_method": "skipped_l1",
                            "ocr_pages": 0,
                            "source_url": cfg["source_url"],
                            "archive_date": archive_date,
                            "file_md5": cur_md5,
                            "text_md5": "",
                            "status": "duplikat_file",
                            "notes": f"Duplikat biner (MD5) dari {dup_of_label}",
                        }
                    )
                else:
                    tasks.append(
                        {
                            "source": cfg["source"],
                            "zip_path": zip_path_str,
                            "filepath": info.filename,
                            "archive_date": archive_date,
                            "source_url": cfg["source_url"],
                            "use_pymupdf4llm": cfg["use_pymupdf4llm"],
                            "trim_references": cfg["trim_references"],
                        }
                    )
    finally:
        for zf in opened_zips.values():
            try:
                zf.close()
            except Exception:
                pass

    return tasks, l1_duplicates


# ==============================================================================
# UTILITAS CHECKPOINT & FINALISASI DETERMINISTIK
# ==============================================================================

def load_checkpoint_meta(meta_ckpt_path: Path) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Muat checkpoint metadata hasil run sebelumnya (aman terhadap baris terpotong)."""
    loaded: Dict[Tuple[str, str], Dict[str, Any]] = {}
    if not meta_ckpt_path.exists():
        return loaded

    bad_lines = 0
    with open(meta_ckpt_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                key = (rec["source"], rec["filepath"])
                loaded[key] = rec
            except Exception:
                bad_lines += 1

    if bad_lines:
        print(f"[WARN] Mengabaikan {bad_lines} baris checkpoint terpotong (sisa crash).")
    return loaded


def format_extracted_doc_txt(row: Dict[str, Any], pages: List[Dict[str, Any]]) -> str:
    """Susun isi dokumen teks bersih per halaman agar mudah dibaca/diaudit."""
    header_lines = [
        f"DOC_ID: {row['doc_id']}",
        f"SOURCE: {row['source']}",
        f"FILEPATH: {row['filepath']}",
        f"EXTRACT_METHOD: {row['extract_method']}",
        f"ARCHIVE_DATE: {row.get('archive_date', '')}",
        f"PAGE_COUNT: {row['page_count']}",
        f"WORD_COUNT: {row['word_count']}",
        f"PDF_PATH: {row.get('pdf_path', '')}",
        "=" * 60,
    ]
    body_parts = [f"--- Halaman {p['page']} ---\n{p['text']}" for p in pages]
    return "\n".join(header_lines) + "\n\n" + "\n\n".join(body_parts).strip() + "\n"


def extract_valid_pdfs(
    valid_record_by_key: Dict[Tuple[str, str], Dict[str, Any]],
    valid_file_md5_by_key: Dict[Tuple[str, str], str],
    source_to_zip: Dict[str, Path],
) -> Dict[str, Any]:
    """
    Mengekstrak hanya berkas PDF yang LOLOS validasi dari masing-masing ZIP ke:
        data/pdfs_valid/<source>/<doc_id>.pdf

    Penamaan berbasis doc_id menjaga path tetap pendek, unik, dan aman untuk
    URL FastAPI (menghindari batas 260 karakter Windows dan karakter ilegal).
    Manifest MD5 dipakai agar file yang identik tidak disalin ulang saat resume
    sekaligus mencegah bentrok jika penomoran doc_id berubah.
    """
    stats: Dict[str, Any] = {
        "saved": 0,
        "reused": 0,
        "failed": 0,
        "total_bytes": 0,
    }
    if not valid_record_by_key:
        return stats

    PDF_OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = PDF_OUT_DIR / "_pdf_manifest.json"
    old_manifest: Dict[str, Dict[str, str]] = {}
    if manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                loaded_manifest = json.load(f)
                if isinstance(loaded_manifest, dict):
                    old_manifest = loaded_manifest
        except Exception:
            old_manifest = {}

    new_manifest: Dict[str, Dict[str, str]] = {}

    # Kelompokkan per source agar setiap file ZIP cukup dibuka satu kali
    grouped: Dict[str, List[Tuple[Tuple[str, str], Dict[str, Any]]]] = {}
    for key, row in valid_record_by_key.items():
        grouped.setdefault(row["source"], []).append((key, row))

    disk_full = False
    processed = 0
    total_valid = len(valid_record_by_key)

    for src, items in sorted(grouped.items()):
        zip_path = source_to_zip.get(src)
        if zip_path is None or not zip_path.exists():
            print(f"[WARN] ZIP sumber untuk '{src}' tidak ditemukan; PDF tidak disalin.")
            stats["failed"] += len(items)
            continue

        src_dir = PDF_OUT_DIR / src
        src_dir.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(zip_path, "r") as zf:
            for key, row in items:
                doc_id = row["doc_id"]
                filepath = row["filepath"]
                file_md5 = valid_file_md5_by_key.get(key, "")
                target_pdf = src_dir / f"{doc_id}.pdf"
                # Pakai format POSIX (/) agar seragam di Windows, Linux, MongoDB, dan FastAPI
                rel_pdf_path = target_pdf.as_posix()

                prev_entry = old_manifest.get(doc_id)
                is_same_file = (
                    SKIP_EXISTING_PDFS
                    and prev_entry is not None
                    and prev_entry.get("source") == src
                    and prev_entry.get("filepath") == filepath
                    and bool(file_md5)
                    and prev_entry.get("file_md5") == file_md5
                    and target_pdf.exists()
                    and target_pdf.stat().st_size > 0
                )

                if is_same_file:
                    row["pdf_path"] = rel_pdf_path
                    stats["reused"] += 1
                    stats["total_bytes"] += target_pdf.stat().st_size
                    new_manifest[doc_id] = prev_entry
                    processed += 1
                    continue

                if disk_full:
                    stats["failed"] += 1
                    continue

                # Tulis ke file sementara lalu replace atomik agar tidak ada PDF korup setengah tulis
                tmp_pdf = target_pdf.with_suffix(".pdf.tmp")
                try:
                    with zf.open(filepath, "r") as f_src, open(tmp_pdf, "wb") as f_dst:
                        shutil.copyfileobj(f_src, f_dst, length=1024 * 1024)
                    os.replace(tmp_pdf, target_pdf)

                    size_bytes = target_pdf.stat().st_size
                    row["pdf_path"] = rel_pdf_path
                    stats["saved"] += 1
                    stats["total_bytes"] += size_bytes
                    new_manifest[doc_id] = {
                        "source": src,
                        "filepath": filepath,
                        "file_md5": file_md5,
                    }
                except OSError as exc:
                    if tmp_pdf.exists():
                        try:
                            tmp_pdf.unlink()
                        except OSError:
                            pass
                    stats["failed"] += 1
                    if exc.errno == errno.ENOSPC:
                        print("[ERR] Ruang disk penuh saat menyalin PDF! Ekstraksi PDF dihentikan.")
                        disk_full = True
                    else:
                        print(f"[ERR] Gagal menyalin {doc_id} ({filepath}): {exc}")
                except Exception as exc:
                    if tmp_pdf.exists():
                        try:
                            tmp_pdf.unlink()
                        except OSError:
                            pass
                    stats["failed"] += 1
                    print(f"[ERR] Gagal ekstrak PDF {doc_id} ({filepath}): {exc}")

                processed += 1
                if processed % 500 == 0 or processed == total_valid:
                    print(
                        f"   [PDF] {processed:,}/{total_valid:,} "
                        f"(disalin: {stats['saved']:,}, dipakai ulang: {stats['reused']:,}, "
                        f"gagal: {stats['failed']:,})"
                    )

    try:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(new_manifest, f, ensure_ascii=False, indent=2)
    except OSError as exc:
        print(f"[WARN] Gagal menyimpan manifest PDF: {exc}")

    stale_ids = sorted(set(old_manifest.keys()) - set(new_manifest.keys()))
    if stale_ids:
        print(
            f"[WARN] Ada {len(stale_ids):,} berkas PDF lama di {PDF_OUT_DIR} yang "
            f"tidak lagi masuk korpus aktif (contoh: {stale_ids[:3]}). Hapus manual jika perlu."
        )

    return stats


def finalize_outputs(
    all_meta_by_key: Dict[Tuple[str, str], Dict[str, Any]],
    l1_duplicates: List[Dict[str, Any]],
    pages_ckpt_path: Path,
    has_llm: bool,
    has_ocr: bool,
    active_lang: str,
    elapsed_seconds: float,
) -> None:
    """
    Finalisasi deterministik:
    1. Gabungkan hasil worker + duplikat biner L1.
    2. Urutkan berdasarkan (source, filepath) agar doc_id selalu konsisten.
    3. Jalankan deduplikasi L2 (MD5 teks bersih lintas kategori).
    4. Tulis bukti_korpus.csv/.json, dokumen_gagal_ekstraksi.csv,
       ringkasan_korpus.json, dan extracted_docs.jsonl bersih secara streaming.
    """
    combined: List[Dict[str, Any]] = list(all_meta_by_key.values()) + list(l1_duplicates)
    combined.sort(key=lambda r: (r["source"], r["filepath"]))

    seen_text_md5: Dict[str, str] = {}
    valid_records: List[Dict[str, Any]] = []
    failed_records: List[Dict[str, Any]] = []
    winning_doc_ids: Dict[Tuple[str, str], str] = {}
    valid_record_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    valid_file_md5_by_key: Dict[Tuple[str, str], str] = {}

    summary: Dict[str, Any] = {
        "waktu_audit": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "durasi_ekstraksi_detik": round(elapsed_seconds, 2),
        "konfigurasi": {
            "num_workers": NUM_WORKERS,
            "min_words": MIN_WORDS,
            "min_page_alnum_chars": MIN_PAGE_ALNUM_CHARS,
            "pymupdf4llm_aktif": has_llm,
            "max_llm_pages": MAX_LLM_PAGES,
            "ocr_aktif": has_ocr,
            "ocr_lang": active_lang if has_ocr else "",
            "ocr_dpi": OCR_DPI if has_ocr else 0,
            "ocr_timeout_sec": OCR_TIMEOUT_SEC if has_ocr else 0,
            "max_ocr_pages_per_doc": MAX_OCR_PAGES_PER_DOC if has_ocr else 0,
            "ocr_over_limit_action": OCR_OVER_LIMIT_ACTION,
            "save_valid_pdfs": SAVE_VALID_PDFS,
            "save_extracted_text_files": SAVE_EXTRACTED_TEXT_FILES,
        },
        "total_mentah": 0,
        "total_lolos": 0,
        "total_gagal": 0,
        "total_halaman_lolos": 0,
        "total_kata_lolos": 0,
        "total_karakter_lolos": 0,
        "rincian_gagal": Counter(),
        "rincian_metode_lolos": Counter(),
        "per_source": {},
    }

    source_buckets: Dict[str, Dict[str, Any]] = {}
    for cfg in ZIP_CONFIG:
        source_buckets[cfg["source"]] = {
            "nama_zip": cfg["zip_file"],
            "source_url": cfg["source_url"],
            "mentah": 0,
            "lolos": 0,
            "gagal": 0,
            "total_halaman_lolos": 0,
            "total_kata_lolos": 0,
            "rincian_gagal": Counter(),
            "rincian_metode_lolos": Counter(),
            "dates": [],
        }

    doc_counter = 0
    fail_counter = 0

    for rec in combined:
        src = rec["source"]
        bucket = source_buckets.setdefault(
            src,
            {
                "nama_zip": "",
                "source_url": rec.get("source_url", ""),
                "mentah": 0,
                "lolos": 0,
                "gagal": 0,
                "total_halaman_lolos": 0,
                "total_kata_lolos": 0,
                "rincian_gagal": Counter(),
                "rincian_metode_lolos": Counter(),
                "dates": [],
            },
        )
        bucket["mentah"] += 1
        summary["total_mentah"] += 1
        if rec.get("archive_date"):
            bucket["dates"].append(rec["archive_date"])

        if rec["status"] == "kandidat_lolos":
            t_md5 = rec.get("text_md5", "")
            if t_md5 and t_md5 in seen_text_md5:
                # Duplikat teks lintas kategori (L2)
                fail_counter += 1
                dup_id = seen_text_md5[t_md5]
                fail_row = {
                    "record_id": f"FAIL_{fail_counter:05d}",
                    "source": src,
                    "filepath": rec["filepath"],
                    "page_count": rec["page_count"],
                    "char_count": rec["char_count"],
                    "word_count": rec["word_count"],
                    "extract_method": rec["extract_method"],
                    "status": "duplikat_teks",
                    "notes": f"Duplikat konten teks (MD5) dari {dup_id}",
                    "archive_date": rec.get("archive_date", ""),
                }
                failed_records.append(fail_row)
                bucket["gagal"] += 1
                bucket["rincian_gagal"]["duplikat_teks"] += 1
                summary["total_gagal"] += 1
                summary["rincian_gagal"]["duplikat_teks"] += 1
            else:
                doc_counter += 1
                doc_id = f"DOC_{doc_counter:05d}"
                if t_md5:
                    seen_text_md5[t_md5] = doc_id
                winning_doc_ids[(src, rec["filepath"])] = doc_id

                # 6 kolom pertama PERSIS sesuai metadata ringkas pilihan Anda,
                # diikuti 4 kolom audit otomatis ringan untuk memenuhi revisi dosen.
                valid_row = {
                    "doc_id": doc_id,
                    "source": src,
                    "filepath": rec["filepath"],
                    "page_count": rec["page_count"],
                    "char_count": rec["char_count"],
                    "word_count": rec["word_count"],
                    "extract_method": rec["extract_method"],
                    "ocr_pages": rec["ocr_pages"],
                    "source_url": rec.get("source_url", ""),
                    "archive_date": rec.get("archive_date", ""),
                    "pdf_path": "",
                    "text_path": "",
                }
                valid_records.append(valid_row)
                valid_record_by_key[(src, rec["filepath"])] = valid_row
                valid_file_md5_by_key[(src, rec["filepath"])] = rec.get("file_md5", "")

                # Perbaikan bug: tambahkan akumulasi metrik lolos ke bucket per kategori
                bucket["lolos"] += 1
                bucket["total_halaman_lolos"] += rec["page_count"]
                bucket["total_kata_lolos"] += rec["word_count"]
                bucket["rincian_metode_lolos"][rec["extract_method"]] += 1

                summary["total_lolos"] += 1
                summary["total_halaman_lolos"] += rec["page_count"]
                summary["total_kata_lolos"] += rec["word_count"]
                summary["total_karakter_lolos"] += rec["char_count"]
                summary["rincian_metode_lolos"][rec["extract_method"]] += 1
        else:
            fail_counter += 1
            status_val = rec["status"]
            fail_row = {
                "record_id": f"FAIL_{fail_counter:05d}",
                "source": src,
                "filepath": rec["filepath"],
                "page_count": rec["page_count"],
                "char_count": rec["char_count"],
                "word_count": rec["word_count"],
                "extract_method": rec["extract_method"],
                "status": status_val,
                "notes": rec.get("notes", ""),
                "archive_date": rec.get("archive_date", ""),
            }
            failed_records.append(fail_row)

            bucket["gagal"] += 1
            bucket["rincian_gagal"][status_val] += 1
            summary["total_gagal"] += 1
            summary["rincian_gagal"][status_val] += 1

    # Rapikan ringkasan per sumber
    for src, b in source_buckets.items():
        dates = b.pop("dates")
        b["min_archive_date"] = min(dates) if dates else ""
        b["max_archive_date"] = max(dates) if dates else ""
        b["rincian_gagal"] = dict(b["rincian_gagal"])
        b["rincian_metode_lolos"] = dict(b["rincian_metode_lolos"])
        summary["per_source"][src] = b

    summary["rincian_gagal"] = dict(summary["rincian_gagal"])
    summary["rincian_metode_lolos"] = dict(summary["rincian_metode_lolos"])

    # 1. Ekstrak berkas PDF fisik yang lolos validasi agar bisa ditampilkan di web perpustakaan
    pdf_stats: Dict[str, Any] = {"saved": 0, "reused": 0, "failed": 0, "total_bytes": 0}
    if SAVE_VALID_PDFS:
        print(f"\n--- Menyalin PDF Lolos Validasi ke {PDF_OUT_DIR} ---")
        source_to_zip = {
            cfg["source"]: (ZIP_DIR / cfg["zip_file"]).resolve()
            for cfg in ZIP_CONFIG
        }
        pdf_stats = extract_valid_pdfs(
            valid_record_by_key=valid_record_by_key,
            valid_file_md5_by_key=valid_file_md5_by_key,
            source_to_zip=source_to_zip,
        )

    # 2. Streaming penulisan extracted_docs.jsonl + file .txt per dokumen (opsional)
    final_jsonl_path = PROCESSED_DIR / "extracted_docs.jsonl"
    written_keys: Set[Tuple[str, str]] = set()
    txt_saved = 0
    txt_failed = 0
    disk_full_txt = False
    if SAVE_EXTRACTED_TEXT_FILES:
        DOCS_OUT_DIR.mkdir(parents=True, exist_ok=True)
        print(f"--- Menyimpan Dokumen Teks Bersih (.txt) ke {DOCS_OUT_DIR} ---")

    if pages_ckpt_path.exists():
        with (
            open(pages_ckpt_path, "r", encoding="utf-8") as f_in,
            open(final_jsonl_path, "w", encoding="utf-8") as f_out,
        ):
            for line in f_in:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                key = (rec.get("source", ""), rec.get("filepath", ""))
                doc_id = winning_doc_ids.get(key)
                if not doc_id or key in written_keys:
                    continue
                written_keys.add(key)

                row_ref = valid_record_by_key[key]

                # Simpan berkas teks individual agar mudah dicek/ditampilkan per dokumen
                if SAVE_EXTRACTED_TEXT_FILES and not disk_full_txt:
                    txt_dir = DOCS_OUT_DIR / rec["source"]
                    txt_dir.mkdir(parents=True, exist_ok=True)
                    target_txt = txt_dir / f"{doc_id}.txt"
                    try:
                        txt_content = format_extracted_doc_txt(row_ref, rec["pages"])
                        with open(target_txt, "w", encoding="utf-8") as f_txt:
                            f_txt.write(txt_content)
                        row_ref["text_path"] = target_txt.as_posix()
                        txt_saved += 1
                    except OSError as exc:
                        txt_failed += 1
                        if exc.errno == errno.ENOSPC:
                            print("[ERR] Ruang disk penuh saat menulis file .txt!")
                            disk_full_txt = True
                        else:
                            print(f"[ERR] Gagal menulis TXT {doc_id}: {exc}")

                # JSONL menyimpan path PDF, path TXT, dan metadata audit untuk Tahap 3 & MongoDB
                out_obj = {
                    "doc_id": doc_id,
                    "source": rec["source"],
                    "filepath": rec["filepath"],
                    "pdf_path": row_ref["pdf_path"],
                    "text_path": row_ref["text_path"],
                    "source_url": row_ref["source_url"],
                    "archive_date": row_ref["archive_date"],
                    "page_count": rec["page_count"],
                    "char_count": rec["char_count"],
                    "word_count": rec["word_count"],
                    "extract_method": rec["extract_method"],
                    "pages": rec["pages"],
                }
                f_out.write(json.dumps(out_obj, ensure_ascii=False) + "\n")

    # Tambahkan statistik output fisik ke ringkasan_korpus.json
    summary["total_pdf_terekstrak"] = pdf_stats["saved"] + pdf_stats["reused"]
    summary["total_pdf_gagal_salin"] = pdf_stats["failed"]
    summary["total_ukuran_pdf_mb"] = round(pdf_stats["total_bytes"] / (1024 * 1024), 2)
    summary["total_txt_terekstrak"] = txt_saved
    summary["total_txt_gagal"] = txt_failed

    # 3. Tulis bukti_korpus.csv & bukti_korpus.json (setelah pdf_path & text_path terisi)
    valid_fields = [
        "doc_id",
        "source",
        "filepath",
        "page_count",
        "char_count",
        "word_count",
        "extract_method",
        "ocr_pages",
        "source_url",
        "archive_date",
        "pdf_path",
        "text_path",
    ]
    csv_valid_path = EVIDENCE_DIR / "bukti_korpus.csv"
    with open(csv_valid_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=valid_fields)
        writer.writeheader()
        writer.writerows(valid_records)

    json_valid_path = EVIDENCE_DIR / "bukti_korpus.json"
    with open(json_valid_path, "w", encoding="utf-8") as f:
        json.dump(valid_records, f, ensure_ascii=False, indent=2)

    # 4. Tulis dokumen_gagal_ekstraksi.csv
    fail_fields = [
        "record_id",
        "source",
        "filepath",
        "page_count",
        "char_count",
        "word_count",
        "extract_method",
        "status",
        "notes",
        "archive_date",
    ]
    csv_fail_path = EVIDENCE_DIR / "dokumen_gagal_ekstraksi.csv"
    with open(csv_fail_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fail_fields)
        writer.writeheader()
        writer.writerows(failed_records)

    # 5. Tulis ringkasan_korpus.json
    summary_path = EVIDENCE_DIR / "ringkasan_korpus.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print("\n================ RINGKASAN FINAL KORPUS ================")
    print(f"Total mentah       : {summary['total_mentah']:,}")
    print(f"Total lolos        : {summary['total_lolos']:,}")
    print(f"Total gagal        : {summary['total_gagal']:,} {summary['rincian_gagal']}")
    print(f"Metode lolos       : {summary['rincian_metode_lolos']}")
    print(f"Total halaman lolos: {summary['total_halaman_lolos']:,}")
    print(f"Total kata lolos   : {summary['total_kata_lolos']:,}")
    print(f"Halaman JSONL tulis: {len(written_keys):,}")
    if SAVE_VALID_PDFS:
        print(
            f"PDF valid diekstrak: {summary['total_pdf_terekstrak']:,} "
            f"({summary['total_ukuran_pdf_mb']:,.2f} MB, gagal: {summary['total_pdf_gagal_salin']:,})"
        )
    if SAVE_EXTRACTED_TEXT_FILES:
        print(f"Dokumen TXT ditulis: {txt_saved:,} (gagal: {txt_failed:,})")
    print(f"Output bukti       : {EVIDENCE_DIR.resolve()}")
    print(f"Output teks bersih : {final_jsonl_path.resolve()}")
    if SAVE_VALID_PDFS:
        print(f"Output PDF web     : {PDF_OUT_DIR.resolve()}")
    if SAVE_EXTRACTED_TEXT_FILES:
        print(f"Output dokumen TXT : {DOCS_OUT_DIR.resolve()}")


# ==============================================================================
# EKSEKUSI UTAMA
# ==============================================================================

def main() -> None:
    # Dukungan flag --reset untuk membersihkan checkpoint bila konfigurasi diubah
    reset_ckpt = "--reset" in sys.argv[1:]

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)

    meta_ckpt_path = CHECKPOINT_DIR / "checkpoint_meta.jsonl"
    pages_ckpt_path = CHECKPOINT_DIR / "checkpoint_pages.jsonl"

    if reset_ckpt:
        for p in (meta_ckpt_path, pages_ckpt_path):
            if p.exists():
                p.unlink()
        print("[INFO] Checkpoint lama dihapus (--reset).")

    print("========================================================")
    print(f"MEMULAI EKSTRAKSI PARALEL ({NUM_WORKERS} WORKER)")
    print("========================================================")

    has_llm, has_ocr, active_lang = check_runtime_capabilities()
    start_time = time.perf_counter()

    # Tahap 1: Pindai ZIP & saring duplikat biner sebelum masuk antrean worker
    print("\n--- Tahap 1: Memindai ZIP & Deduplikasi Biner (L1) ---")
    all_tasks, l1_duplicates = scan_zips_and_dedup_l1()
    print(
        f"[INFO] Total unik L1 siap ekstrak: {len(all_tasks):,} | "
        f"Duplikat biner L1 dilewati: {len(l1_duplicates):,}"
    )

    # Cek checkpoint resume
    done_meta = load_checkpoint_meta(meta_ckpt_path)
    pending_tasks = [
        t for t in all_tasks if (t["source"], t["filepath"]) not in done_meta
    ]
    print(
        f"[INFO] Sudah selesai di checkpoint: {len(done_meta):,} | "
        f"Sisa untuk diproses sekarang: {len(pending_tasks):,}"
    )

    # Tahap 2: Eksekusi paralel 4 worker dengan antrean RAM terbatas
    if pending_tasks:
        print(
            f"\n--- Tahap 2: Ekstraksi Paralel ({NUM_WORKERS} worker, "
            f"max_in_flight={MAX_IN_FLIGHT}) ---"
        )
        task_iter = iter(pending_tasks)
        completed_now = 0
        total_pending = len(pending_tasks)
        interrupted = False

        # Hindari max_tasks_per_child > 1 pada Python 3.11 Linux karena ada bug CPython
        # (#115634) yang bisa membuat ProcessPoolExecutor hang saat restart worker.
        # Tetap gunakan start method 'spawn' agar bebas deadlock fork() setelah import library C/OpenMP.
        executor_kwargs: Dict[str, Any] = {
            "max_workers": NUM_WORKERS,
            "mp_context": multiprocessing.get_context("spawn"),
            "initializer": worker_init,
            "initargs": (has_llm, has_ocr, active_lang, TESSERACT_CMD),
        }

        with (
            open(meta_ckpt_path, "a", encoding="utf-8") as f_meta,
            open(pages_ckpt_path, "a", encoding="utf-8") as f_pages,
            ProcessPoolExecutor(**executor_kwargs) as executor,
        ):
            # Gunakan dict (Future -> task) agar PDF yang sedang dikerjakan/macet mudah dilacak
            in_flight: Dict[Any, Dict[str, Any]] = {}
            # Isi antrean awal hingga batas MAX_IN_FLIGHT
            for _ in range(MAX_IN_FLIGHT):
                nxt = next(task_iter, None)
                if nxt is None:
                    break
                in_flight[executor.submit(process_one_pdf, nxt)] = nxt

            last_progress_ts = time.perf_counter()
            try:
                while in_flight:
                    done_set, _ = wait(
                        list(in_flight.keys()),
                        timeout=30,
                        return_when=FIRST_COMPLETED,
                    )
                    # Heartbeat tiap 30 detik jika belum ada PDF yang selesai
                    if not done_set:
                        idle_sec = time.perf_counter() - last_progress_ts
                        active_names = [
                            f"{t['source']}/{Path(t['filepath']).name}"
                            for t in list(in_flight.values())[:NUM_WORKERS]
                        ]
                        print(
                            f"   [WAIT] {idle_sec:.0f} dtk menunggu hasil | "
                            f"antrean={len(in_flight)} | aktif: {', '.join(active_names)}",
                            flush=True,
                        )
                        continue

                    for fut in done_set:
                        task_info = in_flight.pop(fut, None)
                        try:
                            meta_rec, page_rec = fut.result()
                        except Exception as exc:
                            # Jaring pengaman bila proses worker crash tak terduga
                            label = (
                                f"{task_info['source']}/{Path(task_info['filepath']).name}"
                                if task_info
                                else "unknown"
                            )
                            print(f"[ERR] Worker exception ({label}): {exc}", flush=True)
                        else:
                            last_progress_ts = time.perf_counter()
                            key = (meta_rec["source"], meta_rec["filepath"])
                            done_meta[key] = meta_rec

                            # Tulis hasil ke checkpoint (hanya proses utama yang menulis -> aman!)
                            if page_rec is not None:
                                f_pages.write(json.dumps(page_rec, ensure_ascii=False) + "\n")
                            f_meta.write(json.dumps(meta_rec, ensure_ascii=False) + "\n")
                            # Flush tiap PDF selesai agar progres langsung aman & terbaca
                            f_meta.flush()
                            f_pages.flush()

                            completed_now += 1
                            if (
                                completed_now == 1
                                or completed_now == 5
                                or completed_now % 10 == 0
                                or completed_now == total_pending
                            ):
                                elapsed = time.perf_counter() - start_time
                                rate = completed_now / elapsed if elapsed > 0 else 0
                                eta_min = ((total_pending - completed_now) / rate / 60) if rate > 0 else 0
                                print(
                                    f"   [{completed_now:,}/{total_pending:,}] "
                                    f"{rate:.2f} pdf/dtk | ETA ~{eta_min:.1f} mnt | "
                                    f"terakhir: {meta_rec['source']}/{Path(meta_rec['filepath']).name} "
                                    f"({meta_rec['extract_method']} -> {meta_rec['status']})",
                                    flush=True,
                                )

                        # Isi ulang 1 slot kosong di antrean agar jumlah worker aktif tidak menyusut
                        nxt = next(task_iter, None)
                        if nxt is not None:
                            in_flight[executor.submit(process_one_pdf, nxt)] = nxt
            except KeyboardInterrupt:
                interrupted = True
                print("\n[STOP] Dihentikan pengguna (Ctrl+C). Checkpoint tersimpan!")
                executor.shutdown(wait=False, cancel_futures=True)
                f_meta.flush()
                f_pages.flush()

        if interrupted:
            print("Jalankan ulang skrip tanpa --reset untuk melanjutkan sisa PDF.")
            return

    # Tahap 3: Finalisasi deterministik, Dedup L2, dan Ekspor Bukti
    print("\n--- Tahap 3: Finalisasi, Deduplikasi Teks (L2), & Ekspor CSV/JSON ---")
    # Hanya sertakan record checkpoint yang masih sesuai isi ZIP saat ini
    valid_task_keys = {(t["source"], t["filepath"]) for t in all_tasks}
    scoped_meta = {k: v for k, v in done_meta.items() if k in valid_task_keys}

    elapsed_total = time.perf_counter() - start_time
    finalize_outputs(
        all_meta_by_key=scoped_meta,
        l1_duplicates=l1_duplicates,
        pages_ckpt_path=pages_ckpt_path,
        has_llm=has_llm,
        has_ocr=has_ocr,
        active_lang=active_lang,
        elapsed_seconds=elapsed_total,
    )


if __name__ == "__main__":
    # Wajib untuk multiprocessing di Windows (spawn)
    main()