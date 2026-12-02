# Kolektor — Platform Website Web Scraping & Data Collection

Platform web mandiri untuk mengumpulkan data dari situs publik yang mengizinkan scraping, membersihkan data mentah, menyimpannya ke database **SQLite**, dan menjadwalkan pengambilan berkala secara otomatis.

Dibangun menggunakan pustaka standar **Python 3.13** tanpa ketergantungan paket eksternal (`zero external dependencies`), sehingga dapat langsung dijalankan tanpa instalasi tambahan.

## Fitur Utama

1. **Pengumpulan Data Patuh `robots.txt` (`backend/robots_guard.py` & `backend/scraper_engine.py`)**
   - Memeriksa `/robots.txt` secara otomatis sebelum setiap pengambilan halaman dan paginasi.
   - Menolak pengambilan apabila path dilarang (`Disallow`) serta mematuhi jeda `Crawl-delay` server.
   - Mendukung ekstraksi **HTML berbasis CSS Selector** (termasuk paginasi multi-halaman), **RSS / Atom XML Feed**, dan **JSON API**.
   - Dilengkapi fitur **Uji Ekstraksi (Dry-Run Preview)** sebelum menyimpan konfigurasi sumber.

2. **Pipeline Pembersihan Data (`backend/cleaner.py`)**
   - Menghapus tag HTML tersisa (`<p>`, `<b>`, `<script>`) dan mendekode entitas HTML (`&amp;`, `&nbsp;`).
   - Menormalisasi spasi berlebih, tab, dan baris baru.
   - Mengonversi format mata uang/angka (`"Rp 185.000,-"` → `185000`, `"£51.77"` → `51.77`), skor rating, status ketersediaan stok, dan tanggal ke standar **ISO-8601**.
   - Mengubah URL relatif menjadi absolut dan membersihkan parameter pelacak (`utm_source`, `utm_medium`, `fbclid`, dll.).
   - Membuang baris rusak/kosong serta melakukan **deduplikasi otomatis berbasis SHA-256 hash**.
   - Menyimpan versi `raw_data` dan `cleaned_data` untuk perbandingan berdampingan di antarmuka web.

3. **Penyimpanan Database SQLite & Ekspor (`backend/database.py`)**
   - Menyimpan sumber, jadwal, riwayat eksekusi beserta log tahapan, dan data bersih di `storage/scraper_platform.db` (mode WAL).
   - Penjelajah database dengan filter per sumber, pencarian kata kunci, inspeksi perubahan per kolom, serta ekspor ke **CSV**, **JSON**, dan **JSONL**.

4. **Penjadwalan Otomatis (`backend/scheduler.py`)**
   - Worker latar belakang terintegrasi yang mendukung **Interval Menit** (misal setiap 15/30/60 menit) maupun **Ekspresi Cron 5 Kolom** (misal `0 */6 * * *` atau `0 8 * * 1-5`).
   - Dilengkapi proteksi konkurensi agar sumber yang sedang berjalan tidak tereksekusi ganda.

## Cara Menjalankan

Jalankan server langsung menggunakan Python 3:

```bash
python3 server.py --host 127.0.0.1 --port 8080
```

Kemudian buka browser di:

```text
http://127.0.0.1:8080
```

## Struktur Proyek

- `server.py` — HTTP Server multi-thread, router REST API, dan inisialisasi penjadwal latar belakang.
- `backend/database.py` — Skema SQLite, query analitik, deduplikasi upsert, dan generator ekspor CSV/JSON/JSONL.
- `backend/robots_guard.py` — Pemeriksa izin `robots.txt` sesuai standar RFC 9309.
- `backend/dom_parser.py` — Parser HTML toleran dan mesin evaluasi CSS Selector.
- `backend/cleaner.py` — Pipeline pembersihan, transformasi tipe data, normalisasi URL, dan hashing deduplikasi.
- `backend/scraper_engine.py` — Orkestrator ekstraksi multi-halaman, pembersihan, dan pencatatan log eksekusi.
- `backend/scheduler.py` — Parser ekspresi Cron 5 kolom dan layanan penjadwal latar belakang.
- `backend/presets.py` & `backend/sandbox_target.py` — Template situs publik terbuka (`books.toscrape.com`, `quotes.toscrape.com`) serta halaman target lokal untuk pengujian instan.
- `static/` — Antarmuka web dashboard (`index.html`, `styles.css`, `app.js`).
- `tests/verify_platform.py` — Pengujian otomatis seluruh alur pipeline.
