# Pedoman Penilaian Relevansi Dokumen (*Relevance Judgment Guidelines*)

**Penelitian:** Pengembangan Sistem *Semantic Search* Berbasis *Sentence-BERT* untuk Pencarian Koleksi Perpustakaan Digital Menggunakan Kueri Bahasa Natural  
**Penyusun:** Aji Nur Fahrurrahman (`122203004`) — Teknik Informatika, Universitas Paramadina (2026)  
**Cakupan Korpus:** $11.316$ dokumen PDF lolos validasi ($5$ kategori: Artikel Ilmiah, *E-Book*, Kebijakan Publik, Laporan Keuangan, serta Majalah dan Koran)  
**Skala Label:** Biner (`1` = Relevan, `0` = Tidak Relevan)  
**Protokol:** *Blind pooling*, $2$ penilai independen, uji kesepakatan *Cohen's Kappa* (target $\kappa \ge 0{,}61$), dan *adjudication*

---

## 1. Tujuan dan Prinsip Dasar

Pedoman ini menjadi satu-satunya acuan tertulis bagi **Penilai 1** dan **Penilai 2** saat menyusun *golden dataset* evaluasi dari $40$ kueri bahasa natural. Tujuannya adalah menekan subjektivitas individu sehingga penilaian konsisten, dapat diukur secara objektif dengan *Cohen's Kappa* ($\kappa$), dan dapat dipertanggungjawabkan secara ilmiah.

Empat prinsip wajib bagi setiap penilai:

1. **Penilaian berbasis makna (*intent-based*), bukan kecocokan kata persis:** sebuah dokumen tetap relevan (`1`) meskipun memakai sinonim, parafrase, atau istilah berbahasa Inggris yang setara makna dengan kueri.
2. **Penilaian di tingkat dokumen (`doc_id`):** pertanyaan utama yang dijawab penilai adalah *"Apakah dokumen ini benar-benar bermanfaat untuk dibaca oleh pencari informasi yang mengetikkan kueri tersebut?"*
3. **Independen dan buta sistem (*blind pooling*):** setiap pasangan `(query_id, doc_id)` diacak dan disembunyikan asal sistemnya (tidak diketahui berasal dari *Sentence-BERT* atau *TF-IDF*, beserta peringkat dan skornya). Kedua penilai dilarang berdiskusi selama tahap penilaian independen berlangsung.
4. **Hanya memakai $2$ nilai (`1` atau `0`):** tidak diperkenankan memberi label ragu-ragu seperti `0.5` atau mengosongkan sel. Bila ragu, baca bagian isi dokumen terkait lalu gunakan aturan pemutus pada Bagian 2 dan Bagian 6.

---

## 2. Rubrik Skala Biner (`1` vs `0`)

| Label | Kategori | Definisi Operasional | Kriteria Bukti Minimal |
| :---: | :--- | :--- | :--- |
| **`1`** | **Relevan** | Dokumen secara substantif menjawab, menjelaskan, mengatur, melaporkan, atau membahas **inti topik** yang diminta kueri. | Terdapat minimal **satu bagian/paragraf substantif** (misalnya abstrak, pasal, subbab, bagian analisis, tabel keuangan disertai uraian, atau paragraf artikel) yang langsung membahas konsep utama kueri sehingga layak masuk daftar bacaan $5$ hasil teratas. |
| **`0`** | **Tidak Relevan** | Dokumen **tidak** menjawab inti kebutuhan informasi kueri, meskipun kebetulan memuat satu atau beberapa kata yang sama. | Kata dari kueri tidak ada sama sekali, hanya disebut sepintas ($\le 1$ kalimat pengantar/contoh tanpa pembahasan), berada di daftar isi/catatan kaki/judul tabel tak berkaitan, atau membahas konteks/entitas yang berbeda jauh dari maksud kueri. |

### Uji Cepat *"Pencari Informasi"* (Aturan Pemutus Kasus Ragu)
Tanyakan pada diri sendiri:
> *"Jika saya pengguna perpustakaan yang mengetik kueri ini, apakah saya merasa terbantu apabila dokumen ini muncul di posisi $1\text{--}5$?"*
* Jika **ya** karena berisi informasi/jawaban yang langsung bisa dikutip atau dipelajari $\rightarrow$ beri **`1`**.
* Jika **tidak** karena terlalu umum, melenceng konteks, atau hanya kebetulan menyebut istilah serupa $\rightarrow$ beri **`0`**.

---

## 3. Aturan Khusus untuk $3$ Variasi Kueri Bahasa Natural

Setiap dari $40$ kueri termasuk ke dalam salah satu dari $3$ tipe berikut:

1. **Tipe A — Parafrase / Sinonim:** kueri dirumuskan dengan kosakata sehari-hari atau sinonim dari istilah teknis/resmi.
   * *Aturan:* terima padanan resmi atau istilah baku sebagai relevan (`1`). Contoh: kueri *"bantuan uang kuliah mahasiswa kurang mampu"* relevan terhadap dokumen tentang *"Kartu Indonesia Pintar (KIP) Kuliah"* atau *"beasiswa bidikmisi"*.
2. **Tipe B — Konseptual Panjang:** kueri berbentuk kalimat tanya atau deskripsi hubungan dua konsep (sebab–akibat, dampak, strategi, perbandingan).
   * *Aturan:* dokumen **harus mencakup inti hubungan/masalah utama** yang ditanyakan. Jika dokumen hanya membahas salah satu kata umum di dalam kalimat tanpa mengaitkannya dengan maksud pertanyaan, beri **`0`**. Contoh: kueri *"dampak perubahan iklim terhadap ketahanan pangan nasional"* — dokumen yang hanya membahas *teknik pemupukan padi* tanpa kaitan perubahan iklim/risiko cuaca bernilai **`0`**.
3. **Tipe C — Istilah Campuran Indonesia–Inggris (*Code-Mixing*):** kueri memadukan kalimat bahasa Indonesia dengan istilah teknis berbahasa Inggris (mis. *inflation*, *machine learning*, *good governance*, *carbon tax*).
   * *Aturan:* perlakukan istilah bahasa Inggris dan terjemahan bahasa Indonesianya secara setara. Artikel berbahasa Inggris maupun Indonesia yang membahas konsep tersebut sama-sama dinilai **`1`** bila isinya substantif.

---

## 4. Prosedur Operasional Penilaian (Langkah demi Langkah)

1. **Sesi Kalibrasi (Pra-Penilaian):** sebelum membuka *pool* resmi, Penilai 1 dan Penilai 2 menilai bersama $5\text{--}10$ pasangan contoh (di luar *dataset* utama atau terpisah dari *scoring* final) untuk menyamakan pemahaman atas rubrik.
2. **Baca Kueri secara Utuh:** perhatikan maksud inti, ruang lingkup topik, serta apakah kueri menyebut tahun/entitas/jenis aturan tertentu.
3. **Periksa Cuplikan dan Dokumen:**
   * Baca `judul/nama file`, `kategori sumber`, dan cuplikan teks awal (*snippet*) yang disediakan pada lembar `blind_pool.csv`.
   * Apabila cuplikan sudah sangat jelas (baik jelas relevan maupun jelas melenceng), penilai dapat langsung memutuskan label.
   * Apabila cuplikan masih **meragukan/terpotong**, penilai **wajib** membuka berkas teks (`data/docs_extracted/<source>/<doc_id>.txt`) atau PDF asli (`data/pdfs_valid/<source>/<doc_id>.pdf`) dan mencari bagian yang memuat topik kueri sebelum menetapkan label.
4. **Isi Label & Catatan Singkat:** isi kolom `label` (`1` atau `0`). Untuk kasus yang semula ragu (*borderline*), tulis $1$ kalimat alasan pada kolom `catatan` agar memudahkan tahap *adjudication* bila kelak muncul perbedaan antarpenilai.
5. **Kunci Berkas:** simpan file masing-masing (`label_p1.csv` dan `label_p2.csv`) lalu serahkan secara terpisah tanpa saling membandingkan isi terlebih dahulu.

---

## 5. Contoh Konkret Penilaian per Kategori Koleksi

Contoh berikut bersifat **ilustratif** untuk menyamakan standar penilaian di kelima kategori korpus.

| Kategori | Contoh Kueri | Contoh Dokumen Relevan (**`1`**) | Contoh Dokumen Tidak Relevan (**`0`**) | Alasan Penilaian |
| :--- | :--- | :--- | :--- | :--- |
| **Artikel Ilmiah** | *"pengaruh pembelajaran daring terhadap motivasi belajar siswa"* | Jurnal pendidikan yang meneliti korelasi metode *online learning* / PJJ dengan skor motivasi siswa (melalui survei atau eksperimen). | Artikel informatika tentang pembangunan aplikasi *e-learning* berbasis web yang hanya menulis $1$ kalimat *"pembelajaran daring semakin populer"* di Pendahuluan. | Dokumen `1` menjawab hubungan kedua konsep; dokumen `0` hanya kebetulan memuat istilah *"pembelajaran daring"* dengan fokus teknis berbeda. |
| ***E-Book*** | *"panduan dasar pengolahan sampah rumah tangga menjadi kompos"* | Buku saku atau bab panduan langkah demi langkah pemilahan sampah organik dan proses pengomposan skala rumah tangga. | Buku teks IPA atau modul lingkungan hidup yang hanya menyebut kata *"sampah"* dan *"kompos"* dalam $1$ paragraf pengantar pencemaran tanpa panduan pengolahan. | Kueri meminta panduan praktis; penyebutan definisi singkat saja belum memenuhi maksud pencari informasi. |
| **Kebijakan Publik** | *"aturan perlindungan data pribadi di Indonesia dan sanksinya"* | Undang-undang atau regulasi pemerintah yang mengatur hak subjek data, kewajiban pengendali data, serta ketentuan pidana/denda kebocoran data pribadi. | Peraturan daerah tentang tata cara pengarsipan surat menyurat dinas yang hanya mencantumkan *"kerahasiaan data"* secara umum tanpa membahas perlindungan data pribadi warga. | Dokumen `1` memuat norma hukum dan sanksi relevan; dokumen `0` sekadar berbagi kata *"data"* dalam konteks administrasi berbeda. |
| **Laporan Keuangan** | *"pertumbuhan realisasi belanja negara dan defisit APBN"* | Laporan keuangan pemerintah atau nota keuangan yang memuat tabel/uraian realisasi pendapatan, belanja negara, dan besaran defisit anggaran (mis. persentase terhadap PDB). | Laporan kinerja atau dokumen anggaran yang hanya membahas jadwal penyusunan rapat keuangan internal atau menyebutkan kata *"anggaran"* tanpa data belanja negara/defisit APBN. | Untuk dokumen panjang ($> 100$ halaman), keberadaan minimal $1$ subbab/tabel substantif yang memuat analisis belanja & defisit sudah cukup bernilai **`1`**. |
| **Majalah & Koran** | *"dampak polusi udara terhadap penyakit pernapasan masyarakat kota"* | Artikel majalah kesehatan/edisi koran yang mengulas peningkatan kasus ISPA/asma akibat memburuknya kualitas udara (PM2.5) di wilayah perkotaan. | Buletin yang memuat berita program vaksinasi atau kampanye olahraga pagi di taman kota dengan $1$ kalimat selingan tentang *"udara segar bebas polusi"*. | Dokumen `1` membahas inti dampak kesehatan akibat polusi udara; dokumen `0` hanya mengandung jebakan leksikal (*false positive*). |

---

## 6. Penanganan Kasus Khusus (*Edge Cases*)

1. **Dokumen Sangat Panjang (Laporan Keuangan / Undang-Undang):** tidak seluruh isi dokumen harus membahas kueri. Selama terdapat **minimal satu pasal, subbab, atau uraian analisis yang lengkap dan substantif** menjawab kueri, beri **`1`**.
2. **Penyebutan di Daftar Isi, Daftar Pustaka, atau Catatan Kaki:** jika istilah kueri hanya muncul pada bagian daftar isi, kepala halaman (*header/footer*), glosarium satu baris, atau daftar rujukan tanpa penjelasan isi, wajib beri **`0`**.
3. **Dokumen Berbahasa Inggris atau Mengandung Istilah Asing/Non-Latin:** apabila dokumen berbahasa Inggris (terdapat sebagian kecil pada `artikel_ilmiah`) membahas langsung inti kueri secara substantif, beri **`1`** selama penilai memahami maknanya (boleh dibantu terjemahan verifikasi).
4. **Dokumen Pendek yang Lolos Filter ($500\text{--}800$ kata):** terutama pada kategori `ebook` atau `majalah_koran`, nilai murni dari kecukupan informasi yang menjawab kueri; panjang dokumen tidak otomatis menggugurkan relevansi jika isinya padat dan tepat sasaran.
5. **Teks Hasil OCR dengan *Typo* Ringan:** sebagian dokumen `kebijakan_publik`, `keuangan`, dan `majalah_koran` diekstrak melalui OCR. Salah baca minor (mis. `l` menjadi `1`) **tidak** menggugurkan relevansi apabila maksud kalimatnya tetap dapat dipahami jelas (atau sudah diverifikasi pada PDF asli).
6. **Duplikat Topik / Dokumen Edisi Revisi:** jika terdapat dua peraturan/artikel berbeda `doc_id` namun sama-sama relevan (mis. regulasi awal dan regulasi perubahannya yang masih memuat substansi kueri), nilai masing-masing dokumen secara independen sesuai isinya terhadap kueri (`1` bila memang menjawab kueri).
7. **Kueri Tidak Menyebut Tahun Spesifik vs Menyebut Tahun Spesifik:**
   * Jika kueri **tidak** menyebut tahun, dokumen relevan dari tahun mana pun bernilai **`1`** selama masih membahas konsep tersebut.
   * Jika kueri **secara eksplisit** menyebut tahun tertentu (mis. *"tahun 2023"*), dokumen yang hanya menyajikan data tahun lain tanpa membahas tahun yang diminta bernilai **`0`**.

---

## 7. Uji Kesepakatan (*Cohen's Kappa*) dan Mekanisme *Adjudication*

### 7.1 Cakupan dan Perhitungan
Penilai 1 dan Penilai 2 menilai **$100\%$ seluruh pasangan kueri–dokumen hasil *blind pooling*** (bukan hanya sampel sebagian). Tingkat kesepakatan dihitung menggunakan koefisien *Cohen's Kappa* ($\kappa$):

$$\kappa = \frac{P_o - P_e}{1 - P_e}$$

di mana:
* $P_o$ adalah proporsi kesepakatan aktual yang diamati antara Penilai 1 dan Penilai 2.
* $P_e$ adalah proporsi kesepakatan yang diharapkan terjadi secara kebetulan (*chance agreement*).

### 7.2 Interpretasi Nilai $\kappa$ (Landis & Koch, 1977)

| Rentang Nilai $\kappa$ | Kategori Kesepakatan | Tindak Lanjut Penelitian |
| :---: | :--- | :--- |
| $< 0{,}00$ | Kurang dari kebetulan (*poor*) | Hentikan pelabelan; audit dan revisi menyeluruh pedoman. |
| $0{,}00\text{--}0{,}20$ | Sangat rendah (*slight*) | Revisi pedoman dan ulangi sesi kalibrasi bersama penilai. |
| $0{,}21\text{--}0{,}40$ | Cukup (*fair*) | Diskusikan sumber perbedaan utama, perjelas rubrik, lalu nilai ulang. |
| $0{,}41\text{--}0{,}60$ | Sedang (*moderate*) | Perketat aturan *edge case* pada pedoman dan lakukan kalibrasi ulang hingga stabil. |
| **$0{,}61\text{--}0{,}80$** | **Kuat (*substantial*)** | **Memenuhi target minimum penelitian**; lanjut ke tahap *adjudication*. |
| $0{,}81\text{--}1{,}00$ | Hampir sempurna (*almost perfect*) | Sangat reliabel; lanjut ke tahap *adjudication* untuk sisa konflik. |

### 7.3 Prosedur *Adjudication* (Penyelesaian Perbedaan Label)
Untuk setiap pasangan `(query_id, doc_id)` di mana `label_p1` $\neq$ `label_p2`:

1. Daftar konflik diekspor secara otomatis ke `data/evaluation/adjudication_log.csv`.
2. Penilai 1 dan Penilai 2 **membuka kembali dokumen asli** (`.pdf` atau `.txt`) secara bersama-sama, lalu menyampaikan bukti paragraf/halaman pendukung masing-masing merujuk pada Bagian 2, 3, dan 6 pedoman ini.
3. Label final (`final_label`: `1` atau `0`) ditetapkan melalui konsensus berbasis bukti teks. Apabila masih menemui jalan buntu pada suatu kasus, keputusan merujuk ke aturan pemutus Bagian 2 (atau ditinjau pihak ketiga/pembimbing bila diperlukan).
4. **Seluruh** perubahan dan alasan keputusan akhir **wajib dicatat** pada kolom `alasan_adjudication` sebagai jejak audit transparansi menuju `golden_dataset_final.csv`.

---

## 8. Format Berkas Lembar Kerja Pelabelan

### 8.1 Format `label_p1.csv` dan `label_p2.csv`

| Kolom | Tipe / Nilai | Keterangan |
| :--- | :--- | :--- |
| `pair_id` | Teks (`P0001`, ...) | ID unik pasangan `(query_id, doc_id)` dari `blind_pool.csv`. |
| `query_id` | Teks (`Q01`–`Q40`) | ID kueri evaluasi. |
| `query_text` | Teks | Kalimat kueri bahasa natural. |
| `query_type` | `A` / `B` / `C` | Variasi kueri (parafrase, konseptual panjang, campuran ID–EN). |
| `doc_id` | Teks (`DOC_xxxxx`) | ID unik dokumen korpus lolos. |
| `source` | Kategori | Salah satu dari $5$ kategori sumber koleksi. |
| `label` | **`1` atau `0`** | Wajib diisi salah satu (tidak boleh kosong). |
| `catatan` | Teks (opsional) | Alasan singkat, terutama untuk kasus *borderline* atau nomor halaman bukti. |

### 8.2 Format `adjudication_log.csv` (Khusus Pasangan Berbeda Label)

| Kolom | Keterangan |
| :--- | :--- |
| `pair_id`, `query_id`, `doc_id` | Identitas pasangan yang berkonflik. |
| `label_p1`, `label_p2` | Label awal masing-masing penilai sebelum diskusi. |
| `final_label` | Label akhir hasil kesepakatan (`1` atau `0`). |
| `halaman_bukti` | Nomor halaman PDF yang mendasari keputusan akhir (bila relevan). |
| `alasan_adjudication` | Ringkasan objektif dasar penetapan label akhir merujuk pedoman ini. |

---

## 9. Lembar Pernyataan Kalibrasi Penilai

*(Diisi saat memasuki tahap pelabelan pada Bab IV dan disimpan sebagai lampiran skripsi.)*

| Peran | Nama Lengkap | Latar Belakang / Kualifikasi Singkat | Tanggal Kalibrasi | Paraf |
| :--- | :--- | :--- | :--- | :--- |
| Penilai 1 | *(isi saat Bab IV)* | *(mis. Mahasiswa TI / Penulis)* | `.../ ... / 2027` | |
| Penilai 2 | *(isi saat Bab IV)* | *(mis. Rekan sejawat / domain terkait)* | `.../ ... / 2027` | |

> *Dengan menandatangani tabel di atas, kedua penilai menyatakan telah membaca, memahami, dan melakukan kalibrasi menggunakan pedoman ini serta melaksanakan penilaian independen tanpa mengetahui sistem asal dokumen.*
