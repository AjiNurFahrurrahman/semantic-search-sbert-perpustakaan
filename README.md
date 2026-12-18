# Pengembangan Sistem *Semantic Search* Berbasis *Sentence-BERT* untuk Koleksi Perpustakaan Digital

Repositori ini memuat *pipeline* ekstraksi dan audit kualitas korpus PDF, metadata bukti pengumpulan data (Bab III), konfigurasi Docker, serta nantinya kode indeks pencarian (*Sentence-BERT* + FAISS, *baseline* TF-IDF), skrip evaluasi, dan aplikasi web FastAPI untuk penelitian skripsi:

* **Penulis:** Aji Nur Fahrurrahman (`122203004`)
* **Program Studi:** Teknik Informatika, Fakultas Ilmu Rekayasa, Universitas Paramadina (2026)
* **Repositori:** `https://github.com/AjiNurFahrurrahman/semantic-search-sbert-perpustakaan`
* **Status Saat Ini:** **Tahap Bab III Selesai** (ekstraksi, pembersihan, audit korpus, dan pedoman penilaian relevansi). Tahap implementasi pencarian, pelabelan *golden dataset*, evaluasi, dan aplikasi web dikerjakan pada **Bab IV**.

> **Catatan sebelum *push* pertama (hapus blok kutipan ini setelah dicek):** pastikan teks penanda `[VERIFIKASI]` pada tabel sumber kategori `keuangan` (`kemenkeu.go.id` vs `idx.co.id`) dan subfolder `doaj_tambahan/` pada `artikel_ilmiah` sudah disesuaikan dengan isi arsip asli serta dengan `bukti_korpus.csv`, `bukti_korpus.json`, dan `ringkasan_korpus.json`.

---

## 1. Ringkasan Audit Korpus PDF (Bab III)

Seluruh **$12.297$** berkas PDF dari $5$ arsip kategori sumber diekstraksi dan diaudit secara otomatis menggunakan `scripts/extraksi_dan_cleaning.py` (audit tercatat: `2026-12-18 02:24:40`, durasi $29.466{,}04$ detik $\approx 8$ jam $11$ menit $6$ detik dengan $4$ *worker* paralel).

| Metrik Global | Hasil Resmi |
| :--- | ---: |
| Total arsip PDF mentah | **$12.297$** berkas |
| Total dokumen lolos validasi | **$11.316$** berkas ($92{,}02\%$) |
| Total dokumen gagal validasi | **$981$** berkas ($7{,}98\%$) |
| Total halaman lolos | **$305.017$** halaman (rata-rata $26{,}95$ halaman/dokumen) |
| Total kata bersih lolos | **$111.188.715$** kata (rata-rata $9.825{,}8$ kata/dokumen) |
| Total karakter bersih lolos | **$701.697.906$** karakter |

### 1.1 Sebaran per Kategori Sumber

| Kategori (`source`) | Portal Sumber (`source_url`) | Mentah | Lolos | Gagal | `%` Lolos | Total Halaman | Total Kata | Rentang `archive_date`\* |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| **Artikel Ilmiah** (`artikel_ilmiah`) | `garuda.kemdikbud.go.id; scholar.google.com` *(cek `doaj.org`)* | $5.828$ | $5.826$ | $2$ | $99{,}97\%$ | $63.795$ | $22.743.133$ | 11–18 Nov 2026 |
| **E-Book** (`ebook`) | `buku.kemdikbud.go.id` | $1.534$ | $840$ | $694$ | $54{,}76\%$ | $3.721$ | $1.260.468$ | 15–18 Nov 2026 |
| **Kebijakan Publik** (`kebijakan_publik`) | `jdihn.go.id; peraturan.bpk.go.id; mkri.id` | $4.085$ | $3.861$ | $224$ | $94{,}52\%$ | $144.669$ | $47.523.475$ | 15–18 Nov 2026 |
| **Laporan Keuangan** (`keuangan`) | `[VERIFIKASI: kemenkeu.go.id / idx.co.id]` | $450$ | $420$ | $30$ | $93{,}33\%$ | $72.089$ | $34.293.086$ | 19 Nov 2026 |
| **Majalah & Koran** (`majalah_koran`) | `mediakom.kemkes.go.id; jendela.kemdikbud.go.id; archive.org` | $400$ | $369$ | $31$ | $92{,}25\%$ | $20.743$ | $5.368.553$ | 19 Nov 2026 |
| **Total** | **5 Arsip ZIP** | **$12.297$** | **$11.316$** | **$981$** | **$92{,}02\%$** | **$305.017$** | **$111.188.715$** | **11–19 Nov 2026** |

*\*Tanggal direkonstruksi secara otomatis dari metadata timestamp entri berkas di dalam masing-masing arsip ZIP (`ZipInfo.date_time`). URL portal dicantumkan pada tingkat kategori sumber.*

### 1.2 Rincian Dokumen Gagal ($n = 981$)

| Status Gagal | Jumlah | Persentase | Keterangan |
| :--- | ---: | ---: | :--- |
| `below_min_words` | $823$ | $83{,}89\%$ | Jumlah kata bersih $< 500$ kata (dominan pada `ebook`: $692$ berkas) |
| `ocr_page_limit_exceeded` | $91$ | $9{,}28\%$ | Halaman *scan* yang memerlukan OCR melebihi batas $50$ halaman/dokumen |
| `rusak_terkunci` | $26$ | $2{,}65\%$ | Berkas PDF rusak atau terkunci kata sandi |
| `duplikat_file` | $26$ | $2{,}65\%$ | Duplikat biner lapis 1 (ukuran + `CRC32` $\rightarrow$ `MD5`) |
| `duplikat_teks` | $11$ | $1{,}12\%$ | Duplikat teks bersih ternormalisasi lapis 2 (`MD5`) lintas kategori |
| `empty_or_scanned` | $4$ | $0{,}41\%$ | Tidak ada teks yang berhasil diekstrak setelah *fallback* OCR |

### 1.3 Distribusi Metode Ekstraksi *Cascade* pada Dokumen Lolos ($n = 11.316$)

| Metode Akhir (`extract_method`) | Jumlah | Persentase |
| :--- | ---: | ---: |
| `pymupdf4llm` | $5.578$ | $49{,}29\%$ |
| `pymupdf` | $3.369$ | $29{,}77\%$ |
| `ocr_tesseract` | $1.528$ | $13{,}50\%$ |
| `pymupdf+ocr_hybrid` | $754$ | $6{,}66\%$ |
| `pymupdf4llm+ocr_hybrid` | $87$ | $0{,}77\%$ |

*(Total $2.369$ dokumen atau $20{,}93\%$ korpus lolos berhasil diselamatkan melalui jalur OCR penuh maupun hybrid.)*

---

## 2. Metodologi Ekstraksi & Kontrol Kualitas

Untuk menjaga keseimbangan kecepatan komputasi, mutu teks, dan keterlacakan (*reproducibility*), proses ekstraksi menerapkan aturan bertingkat (*cascade*):

1. **Deduplikasi Lapis 1 (Pra-Ekstraksi):** menyaring berkas duplikat identik memakai `(file_size, CRC32)` dan verifikasi `MD5` biner langsung dari header arsip ZIP.
2. **Tingkat 1 — `pymupdf` (`fitz`):** ekstraksi *default* cepat untuk seluruh berkas PDF yang lolos cek rusak/terkunci.
3. **Tingkat 2 — `pymupdf4llm` (Selektif):** hanya dipicu untuk kategori `artikel_ilmiah` ($\le 30$ halaman dengan teks digital) guna menjaga urutan baca multi-kolom. Simbol Markdown dibersihkan sebelum perhitungan panjang teks dan *chunking*; apabila panjang teks turun di bawah $70\%$ dibanding `pymupdf`, hasil otomatis kembali ke Tingkat 1.
4. **Tingkat 3 — OCR Tesseract (`ind+eng`):** hanya dipicu pada halaman dengan karakter alfanumerik $< 80$ menggunakan citra *grayscale* $150$ DPI, batas waktu $25$ detik/halaman, dan batas maksimum $50$ halaman OCR per dokumen.
5. **Penyaringan & Deduplikasi Lapis 2:** pemangkasan bagian daftar pustaka (khusus `artikel_ilmiah`), filter minimum $500$ kata bermakna, serta pengecekan `MD5` atas teks bersih lintas kategori.

---

## 3. Gambaran Arsitektur & Rencana Tahap Bab IV

* **Model Embedding:** `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` ($384$ dimensi, *mean pooling*, maks. $128$ token).
* ***Chunking* & Indeks Vektor:** *fixed-size chunking* maks. $100$ token (*overlap* $20$ token), normalisasi L2 ($\Vert v \Vert = 1$), indeks eksak **FAISS `IndexFlatIP`**, dan pemetaan metadata pada **MongoDB** (`documents`, `chunks`).
* **Metode Pembanding (*Baseline*):** **TF-IDF** dengan prapemrosesan Sastrawi dan *cosine similarity*.
* **Evaluasi & *Golden Dataset*:** $40$ kueri bahasa natural ($3$ variasi kueri), *blind pooling*, penilaian independen oleh $2$ penilai menggunakan [`data/evaluation/pedoman_penilaian_relevansi.md`](data/evaluation/pedoman_penilaian_relevansi.md), uji reliabilitas *Cohen's Kappa* (target $\kappa \ge 0{,}61$), *adjudication*, metrik `Precision@5`, `NDCG@5`, latensi $p50$/$p95$, serta uji *Wilcoxon signed-rank test* ($\alpha = 0{,}05$).
* **Aplikasi Web:** prototipe pencarian koleksi berbasis **FastAPI**, Uvicorn, HTML5, CSS3, dan JavaScript.

---

## 4. Struktur Repositori & Kebijakan Hak Cipta

```text
semantic-search-sbert-perpustakaan/
├── data/
│   ├── evidence/
│   │   ├── bukti_korpus.csv                  # Metadata 12 kolom (11.316 dokumen lolos)
│   │   ├── bukti_korpus.json                 # Versi JSON dari bukti_korpus.csv
│   │   ├── dokumen_gagal_ekstraksi.csv       # Log 981 dokumen gagal beserta alasannya
│   │   ├── ringkasan_korpus.json             # Ringkasan statistik resmi & konfigurasi audit
│   │   └── visualizations/                   # 6 grafik audit (300 DPI) + tabel CSV ringkasan
│   └── evaluation/
│       └── pedoman_penilaian_relevansi.md    # Rubrik biner (1 vs 0) untuk 2 penilai
├── scripts/
│   ├── extraksi_dan_cleaning.py              # Pipeline ekstraksi paralel & audit korpus
│   └── 02b_visualize_corpus_audit.py         # Generator grafik audit 300 DPI (Matplotlib)
├── Dockerfile                                # Python 3.11 + Tesseract OCR (ind + eng)
├── docker-compose.yml                        # Service `extract` dan `visualize` (profile: viz)
├── requirements-audit.txt                    # Dependensi khusus tahap Bab III
├── .dockerignore
├── .gitignore
└── README.md
```

**Skema Kolom `data/evidence/bukti_korpus.csv` (12 kolom):**
`doc_id`, `source`, `filepath`, `page_count`, `char_count`, `word_count`, `extract_method`, `ocr_pages`, `source_url`, `archive_date`, `pdf_path`, `text_path`.

**Mengapa berkas PDF mentah tidak diunggah?**
Folder `data/raw_zips/`, `data/pdfs_valid/` ($\approx 26{,}26$ GB), `data/docs_extracted/`, `data/processed/`, serta folder lokal `data/evidence/_checkpoint/` sengaja dikecualikan melalui `.gitignore` demi menghormati hak cipta sumber asli dan keterbatasan ukuran penyimpanan publik.

---

## 5. Cara Menjalankan *Pipeline* Audit (Reproduksibilitas)

Letakkan $5$ berkas arsip PDF sumber (`artikel_ilmiah.zip`, `ebook.zip`, `dokumen_pemerintahan.zip`, `Kemenkeu.zip`, `majalah_koran.zip`) di dalam `data/raw_zips/`, lalu jalankan dari *root folder* repositori.

### Menggunakan Docker (Direkomendasikan)

```bash
# 1. Bangun image Python 3.11 + Tesseract (ind + eng)
docker compose build

# 2. Jalankan ekstraksi & audit paralel (aman di-pause Ctrl+C dan di-resume)
docker compose up extract

# 3. Buat 6 grafik audit 300 DPI + tabel ringkasan statistik CSV
docker compose --profile viz run --rm visualize
```

### Tanpa Docker (Lokal)

Pastikan Tesseract OCR beserta paket bahasa `ind` dan `eng` telah terpasang, lalu jalankan:

```bash
pip install -r requirements-audit.txt
python scripts/extraksi_dan_cleaning.py
python scripts/02b_visualize_corpus_audit.py
```

---

## 6. Lisensi

Kode sumber, konfigurasi Docker, dan dokumentasi di repositori ini dilisensikan di bawah **MIT License**. Lisensi ini **tidak** berlaku untuk berkas PDF maupun teks konten asli milik masing-masing penerbit/portal sumber.
