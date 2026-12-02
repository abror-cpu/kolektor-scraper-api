"""
Built-in local demo target pages with explicit robots.txt rules.
Allows immediate end-to-end testing of legal scraping, pagination, data cleaning,
and robots.txt permission enforcement even in offline/sandboxed environments.
"""

import urllib.parse
from typing import Optional, Tuple

DEMO_ROBOTS_TXT = """# Kebijakan Crawler Portal Riset & Katalog Publik
User-agent: *
Allow: /demo-site/catalog
Allow: /demo-site/news-feed.xml
Allow: /demo-site/article
Disallow: /demo-site/private-internal
Crawl-delay: 0.2

Sitemap: http://127.0.0.1:8080/demo-site/sitemap.xml
"""

CATALOG_PAGES = {
    1: [
        {
            "title": "  Rekayasa Pipeline Data &amp; ETL Terdistribusi \n",
            "category": "  DATA ENGINEERING  ",
            "price": "\n   Rp 185.000,-  ",
            "stock": "\n    Tersedia (14 stok tersedia)\n  ",
            "rating_cls": "rating Five",
            "href": "/demo-site/book/rekayasa-pipeline-data?utm_source=homepage&fbclid=xyz99",
        },
        {
            "title": "   Statistika Terapan untuk   Analisis Deret Waktu  ",
            "category": " STATISTIKA ",
            "price": "  Rp 142.500,- ",
            "stock": "   Tersedia (7 stok tersedia) ",
            "rating_cls": "rating Four",
            "href": "/demo-site/book/statistika-deret-waktu?utm_medium=grid",
        },
        {
            "title": "Arsitektur Basis Data Relasional &amp; Optimasi Indeks",
            "category": "DATABASE",
            "price": "\tRp 210.000,-\n",
            "stock": "Tersedia (22 stok tersedia)",
            "rating_cls": "rating Five",
            "href": "/demo-site/book/arsitektur-basis-data",
        },
        {
            # Corrupt/incomplete promo card to demonstrate Drop Empty Required cleaning
            "title": "   ",
            "category": "PROMO",
            "price": "",
            "stock": "",
            "rating_cls": "rating Zero",
            "href": "",
        },
        {
            "title": "  Etika Pengumpulan Data Publik &amp; Kepatuhan Web  ",
            "category": "  GOVERNANCE ",
            "price": " Rp 128.000,- ",
            "stock": "  Tersedia (9 stok tersedia) ",
            "rating_cls": "rating Four",
            "href": "/demo-site/book/etika-data-publik?utm_campaign=q4",
        },
    ],
    2: [
        {
            # Intentional duplicate across pages to demonstrate deduplication
            "title": "  Etika Pengumpulan Data Publik &amp; Kepatuhan Web  ",
            "category": "  GOVERNANCE ",
            "price": " Rp 128.000,- ",
            "stock": "  Tersedia (9 stok tersedia) ",
            "rating_cls": "rating Four",
            "href": "/demo-site/book/etika-data-publik",
        },
        {
            "title": "Pemrosesan Bahasa Alami untuk Dokumen Bahasa Indonesia",
            "category": "  NLP & TEKS ",
            "price": "\n  Rp 195.000,-  ",
            "stock": "  Tersedia (5 stok tersedia)  ",
            "rating_cls": "rating Five",
            "href": "/demo-site/book/nlp-bahasa-indonesia?utm_source=page2",
        },
        {
            "title": "  Visualisasi Informasi &amp; Desain Tabel Analitik ",
            "category": " ANALITIK ",
            "price": " Rp 160.000,- ",
            "stock": "\n   Habis (0 stok)\n ",
            "rating_cls": "rating Three",
            "href": "/demo-site/book/visualisasi-informasi",
        },
        {
            "title": " Otomasi Penjadwalan Tugas pada Sistem Linux ",
            "category": " INFRASTRUKTUR ",
            "price": " Rp 134.000,- ",
            "stock": " Tersedia (18 stok tersedia) ",
            "rating_cls": "rating Four",
            "href": "/demo-site/book/otomasi-penjadwalan-linux",
        },
    ],
}


def render_catalog_html(page: int) -> str:
    items = CATALOG_PAGES.get(page, [])
    cards = []
    for it in items:
        cards.append(
            f"""
            <article class="book-card">
                <span class="badge-cat">{it['category']}</span>
                <h3 class="book-title"><a href="{it['href']}">{it['title']}</a></h3>
                <div class="meta-row">
                    <p class="price-raw">{it['price']}</p>
                    <p class="stock-raw">{it['stock']}</p>
                    <span class="{it['rating_cls']}">Rating {it['rating_cls'].split()[-1]}</span>
                </div>
            </article>
            """
        )
    next_link = (
        f'<div class="pager"><a class="next-page" href="/demo-site/catalog?page={page + 1}">Halaman Berikutnya</a></div>'
        if (page + 1) in CATALOG_PAGES
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="id">
<head><meta charset="utf-8"><title>Katalog Pustaka Data Terbuka - Halaman {page}</title></head>
<body>
  <main id="catalog-list">
    {''.join(cards)}
  </main>
  {next_link}
</body>
</html>"""


DEMO_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Buletin Data Terbuka Nusantara</title>
    <link>http://127.0.0.1:8080/demo-site/news-feed.xml</link>
    <description>Umpan berita riset terbuka yang mengizinkan pengumpulan terindeks</description>
    <item>
      <title>  Standarisasi Format CSV dan JSON untuk Portal Satu Data Daerah  </title>
      <link>http://127.0.0.1:8080/demo-site/news/standarisasi-satu-data?utm_source=rss</link>
      <pubDate>Wed, 02 Dec 2026 08:15:00 +0700</pubDate>
      <category> Kebijakan Data </category>
      <description><![CDATA[<p>Pemerintah daerah mulai menerapkan <b>validasi skema otomatis</b> &amp; pembersihan spasi pada publikasi tabel terbuka.</p>]]></description>
    </item>
    <item>
      <title> Indeks Kualitas Udara Harian 14 Kota Besar Dirilis dalam Format Terbuka </title>
      <link>http://127.0.0.1:8080/demo-site/news/indeks-kualitas-udara?fbclid=12345</link>
      <pubDate>Tue, 01 Dec 2026 16:40:00 +0700</pubDate>
      <category> Lingkungan </category>
      <description><![CDATA[<div>Dataset mencakup pengukuran <span>PM2.5</span>, SO2, dan kelembaban per jam dengan pembaruan terjadwal.</div>]]></description>
    </item>
    <item>
      <title> Panduan Kepatuhan robots.txt bagi Peneliti Akademik &amp; Jurnalis Data </title>
      <link>http://127.0.0.1:8080/demo-site/news/panduan-kepatuhan-robots</link>
      <pubDate>Mon, 30 Nov 2026 11:05:00 +0700</pubDate>
      <category> Etika Web </category>
      <description><![CDATA[<p>Memeriksa aturan <code>Crawl-delay</code> dan <code>Disallow</code> menjaga stabilitas server publik.</p>]]></description>
    </item>
  </channel>
</rss>
"""


DEMO_ARTICLE_HTML = """<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="utf-8">
  <title>Prinsip Pengumpulan Data Publik yang Bersih &amp; Terstruktur — Jurnal Data Nusantara</title>
  <meta name="author" content="Raka Pratama">
  <meta property="og:site_name" content="Jurnal Data Nusantara">
  <meta property="article:published_time" content="2026-12-02T09:30:00+07:00">
</head>
<body>
  <nav class="navbar">
    <a href="/">Beranda</a> | <a href="/topik">Topik</a> | <a href="/langganan">Langganan Newsletter</a>
  </nav>
  <div class="cookie-banner">Kami menggunakan cookie analitik untuk meningkatkan layanan situs ini. Setuju / Pengaturan</div>

  <main>
    <article class="post-content">
      <h1>Prinsip Pengumpulan Data Publik yang Bersih &amp; Terstruktur</h1>
      <p class="byline">Oleh <span rel="author">Raka Pratama</span> · <time datetime="2026-12-02">2 Desember 2026</time></p>

      <p>Pengumpulan data dari sumber terbuka membutuhkan keseimbangan antara ketepatan teknis dan kepatuhan etika web. Setiap sistem pengambil otomatis wajib memeriksa berkas robots.txt sebelum membaca halaman apa pun agar beban server publik tetap terjaga.</p>

      <h2>Tahapan Sanitasi Konten Teks</h2>
      <p>Halaman web modern umumnya memuat banyak elemen antarmuka seperti bilah navigasi, iklan samping, dan pengumuman pop-up. Mode pembaca bekerja dengan memisahkan isi utama artikel dari elemen dekoratif tersebut sehingga teks siap dianalisis atau diarsipkan.</p>

      <ul>
        <li>Menghapus skrip pelacak, gaya CSS, dan komponen navigasi berulang.</li>
        <li>Menjaga struktur subjudul, paragraf, dan daftar poin agar tetap mudah dibaca.</li>
        <li>Menyimpan metadata penulis, waktu terbit, dan tautan sumber asli sebagai referensi.</li>
      </ul>

      <blockquote>Data yang bersih sejak tahap pengumpulan memangkas lebih dari separuh waktu persiapan analisis di tahap hilir.</blockquote>

      <h2>Format Penyimpanan Jangka Panjang</h2>
      <p>Menyimpan hasil salinan dalam format teks murni maupun Markdown memastikan dokumen tetap ringan, mudah dicari di dalam basis data SQLite, dan dapat dipindahkan ke berbagai perangkat kerja tanpa kehilangan struktur paragrafnya.</p>
    </article>
  </main>

  <aside class="sidebar-ads">
    <h3>Iklan Sponsor &amp; Artikel Terkait</h3>
    <p>Diskon 50% Kursus Cloud Server! Klik di sini sekarang!</p>
  </aside>

  <footer class="site-footer">
    <p>Hak Cipta 2026 Portal Demo Lokal · Syarat Ketentuan · Kebijakan Privasi</p>
  </footer>
</body>
</html>"""


def resolve_local_demo_url(url: str, local_port: int = 8080) -> Optional[Tuple[int, str]]:
    """
    If `url` points to this local server's `/robots.txt` or `/demo-site/*`,
    resolve directly in-memory so scraping never deadlocks or fails offline.
    """
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    is_local = host in ("127.0.0.1", "localhost", "0.0.0.0") and port == local_port
    if not is_local:
        return None

    path = parsed.path or "/"
    if path == "/robots.txt":
        return 200, DEMO_ROBOTS_TXT
    if path == "/demo-site/catalog":
        qs = urllib.parse.parse_qs(parsed.query)
        page = int(qs.get("page", ["1"])[0])
        if page not in CATALOG_PAGES:
            return 404, "Not Found"
        return 200, render_catalog_html(page)
    if path == "/demo-site/news-feed.xml":
        return 200, DEMO_RSS_XML
    if path.startswith("/demo-site/article"):
        return 200, DEMO_ARTICLE_HTML
    if path.startswith("/demo-site/private-internal"):
        return 200, "<html><body><h1>Internal Area</h1></body></html>"
    return None
