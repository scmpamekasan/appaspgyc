# Laporan SPG

Dokumentasi arsitektur sistem monitoring, jadwal, dan pelaporan SPG.

## Gambaran Sistem

Laporan SPG adalah aplikasi berbasis Streamlit yang dijalankan sebagai satu proses
web aplikasi. Sistem memiliki tiga peran utama:

- **SPG**: memilih lokasi berdasarkan jadwal, mengisi laporan konsumen, dan melihat
  rekap evaluasi.
- **Supervisi**: mencatat jumlah kontak manual serta memantau konsumen dan omset
  per titik Warkop/LKK.
- **Admin**: mengelola master team, SPG, kendaraan, merek, lokasi, jadwal, analitik,
  peta rute, dan backup data.

## Diagram Arsitektur

```mermaid
flowchart TB
    SPG["Pengguna SPG\nBrowser Mobile/Desktop"]
    SUP["Supervisor Lapangan\nBrowser Mobile/Desktop"]
    ADM["Admin\nBrowser"]
    GPS["Browser Geolocation API"]
    ST["Streamlit Application\nreportspg.py"]
    GEO["GeoJSON Wilayah\nSurabaya Barat / Gresik"]
    LOCAL["Penyimpanan Lokal\nCSV, Excel, dan JSON"]
    SHEET["Google Spreadsheet"]
    GAS["Google Apps Script\nWeb App"]
    SUPABASE["Supabase\nPostgreSQL JSONB"]

    SPG --> ST
    SUP --> ST
    ADM --> ST
    SPG --> GPS
    SUP --> GPS
    GPS --> ST
    ST --> GEO
    ST <--> LOCAL
    ST --> GAS
    GAS <--> SHEET
    ST --> SUPABASE
```

## Komponen Utama

| Komponen | Lokasi | Tanggung Jawab |
|---|---|---|
| Entry point | `reportspg.py` | Mengatur konfigurasi Streamlit lalu memanggil aplikasi |
| Aplikasi, komponen UI, autentikasi, penyimpanan, backup, geografi, dan aturan domain | `reportspg.py` | Alur utama aplikasi dan routing halaman admin |
| Form dan master jadwal | `schedule_entry.py` | Entry jadwal, alokasi kendaraan/merek, dan detail penugasan beserta helper yang dibutuhkan |
| Sinkronisasi team dan brand | `team_brand_sync.py` | Pencocokan brand dan sinkronisasi master team |
| Helper bersama | `shared_helpers.py` | Pembacaan/penulisan file atomik, normalisasi, dan konstanta brand |
| Halaman evaluasi | `pages/admin/evaluation.py`, `pages/admin/evaluation_advanced.py` | Laporan compliance, integritas data, dan evaluasi lanjutan |
| Filter Dashboard Utama | Admin → Dashboard | Rentang tanggal dan dropdown brand dengan Pilih Semua untuk ringkasan, tabel penjualan, dan grafik batang |
| Pengaturan geotag | Admin → Pengaturan Geotag | Mengatur apakah laporan penjualan SPG wajib berada di dalam poligon |
| Jadwal hari ini | Admin → Hari Ini | Menambah jadwal mendadak untuk sektor yang belum terisi serta mengedit team, personel, supervisi, dan brand |
| Leaderboard SPG | Admin → Leaderboard SPG | Filter rentang tanggal dan dropdown Nama SPG dengan Pilih Semua; kartu capaian diikuti daftar lengkap penilaian, dengan pencapaian berdasarkan target SPG untuk brand yang terjual serta total omset dan konsumen sesuai rentang tanggal |
| Success Rate LKK | Admin → Evaluasi → Success Rate LKK | Membandingkan transaksi pembelian dan total bungkus seluruh brand dengan kontak konsumen Supervisi per team dan titik LKK; tampilkan Top 10 serta tabel lengkap tersembunyi dengan filter kota/kabupaten dan kecamatan/sektor |
| Penyimpanan operasional | `*.csv`, `*.xlsx`, `*.json` | Menyimpan rekap laporan, kontak supervisi, jadwal, master data, dan detail penugasan |
| Batas geografis | `Surabaya Barat.geojson`, `Gresik.geojson` | Memvalidasi posisi pengguna terhadap wilayah kerja |
| Sinkronisasi awan | Google Apps Script + Google Spreadsheet; Supabase REST API | Backup dan pemuatan data melalui Google Sheets, serta snapshot backup ke Supabase |

Alur SPG dan supervisi, rekap laporan, serta seluruh halaman admin berada di
`reportspg.py` dan memakai modul `schedule_entry.py`, `team_brand_sync.py`,
`shared_helpers.py`, serta halaman evaluasi di `pages/admin/`.

## Alur Data

### Login dan Penentuan Jadwal

1. Pengguna memilih mode SPG atau Supervisi.
2. Sistem memilih nama team dari master nama team.
3. Sistem membaca jadwal harian untuk mendapatkan kota, kecamatan, kendaraan, dan
   penugasan team.
4. Login hanya dilanjutkan jika team memiliki jadwal pada hari berjalan. Mode
   Supervisi memerlukan satu plat kendaraan yang konsisten pada jadwal.

### Pelaporan SPG

1. Browser mengambil koordinat melalui `streamlit-js-eval`.
2. Koordinat dicek terhadap GeoJSON wilayah kota.
3. SPG memilih kecamatan, warkop/LKK, nama SPG, dan data konsumen.
4. Data laporan disimpan ke `rekap_laporan_spg.csv`.
5. Rekap per tim, merek, periode, dan lokasi dihitung dari DataFrame Pandas.

### Pelaporan Supervisi

1. Supervisor memilih lokasi dari penugasan jadwal.
2. Sistem mencatat jumlah kontak manual ke
   `rekap_kontak_supervisi.csv`.
3. Dashboard menggabungkan data supervisi dengan laporan SPG berdasarkan
   kecamatan dan warkop/LKK.
4. Rekap menampilkan jumlah kontak, konsumen beli, jumlah SPG, dan total bungkus.

### Upload Laporan Supervisi

Admin dapat mengimpor CSV atau Excel dari menu **Operasional → Upload Laporan
Supervisi**. Kolom wajib: `Waktu`, `Promotor`, `Kota_Kab`, `Kecamatan`,
`Warkop_LKK`, dan `Jumlah_Kontak_Manual`. Excel memakai sheet
`Rekap_Kontak_Supervisi` jika tersedia, atau sheet pertama. Mode gabung
menghapus duplikasi berdasarkan waktu, team, wilayah, titik LKK, dan jumlah
kontak; data disimpan ke `rekap_kontak_supervisi.csv`.

### Template Jadwal SPG

1. Pada tab **Download / Upload Excel**, pilih tanggal acuan untuk minggu template
   lalu unduh file Excel.
2. Template berisi daftar kecamatan Surabaya dan Gresik, kolom Nama Team serta
   Kendaraan/Plat Nomor untuk Senin–Jumat, dan pilihan team/plat dari master data.
3. Pada entry jadwal manual, pilihan SPG dan Supervisi hanya berasal dari Master
   Data. Upload format personel juga menolak nama SPG/Supervisi yang tidak terdaftar.
4. Isi jadwal pada file tersebut lalu unggah melalui menu yang sama. Format header
   template sudah sesuai dengan validator upload jadwal.

### Sinkronisasi Google Sheets

1. Tombol backup mengirim rekap laporan, rekap supervisi, jadwal, dan master warkop
   melalui HTTP POST ke Google Apps Script.
2. Tombol load menerima data hasil bacaan Sheet, lalu menulisnya kembali ke CSV/Excel
   lokal.
3. Operasi sinkronisasi terjadi atas permintaan pengguna melalui kontrol admin.

### Password Admin

Atur `ADMIN_PASSWORD` pada Streamlit secrets atau environment sebelum menjalankan
aplikasi. Password admin bawaan tidak digunakan.

```toml
ADMIN_PASSWORD = "<strong-random-password>"
```

### Backup Supabase

1. Tombol **Backup ke Supabase** menyimpan snapshot ke tabel
   `public.app_backups` melalui Supabase REST API. Snapshot mencakup rekap laporan,
   rekap supervisi, jadwal, master warkop, dan file master JSON.
2. Buat tabel berikut di SQL Editor Supabase:

   ```sql
   create table if not exists public.app_backups (
       id bigint generated always as identity primary key,
       created_at timestamptz not null default now(),
       data jsonb not null
   );

   alter table public.app_backups enable row level security;
   ```

3. Atur `SUPABASE_URL` dan `SUPABASE_KEY` pada Streamlit secrets atau environment.
   `SUPABASE_KEY` harus berupa service-role key karena tabel tidak membuka akses
   insert publik; simpan hanya di server dan jangan masukkan ke source code.

   Contoh `.streamlit/secrets.toml`:

   ```toml
   SUPABASE_URL = "https://<project-ref>.supabase.co"
   SUPABASE_KEY = "<service-role-key>"
   ```

4. Backup disimpan sebagai satu baris per operasi. Tombol **Load dari Supabase**
   mengambil backup terbaru lalu mengganti seluruh data lokal yang tercakup dalam
   snapshot, termasuk CSV, Excel, dan master JSON. Pemuatan Google Sheets tetap
   tersedia secara terpisah.

### Sinkronisasi Entry SPG dan Supervisi

Entry baru penjualan SPG dan laporan Supervisi dikirim satu per satu ke
`public.app_entries`; entry lama tidak ditulis ulang. Buat tabel ini di Supabase
SQL Editor satu kali:

```sql
create table if not exists public.app_entries (
    id uuid primary key,
    entry_type text not null check (entry_type in ('spg_sale', 'supervisor_report')),
    created_at timestamptz not null default now(),
    data jsonb not null
);

alter table public.app_entries enable row level security;
```

Sinkronisasi menggunakan `SUPABASE_URL` dan `SUPABASE_KEY` yang sama dengan
snapshot backup. Kunci service-role tetap hanya disimpan di Streamlit secrets atau
environment. Jika Supabase tidak tersedia, entry tetap tersimpan lokal dan menunggu
pengiriman ulang; ID unik mencegah duplikasi saat pengiriman dicoba kembali.

## Penyimpanan dan Entitas

| Entitas | Sumber Penyimpanan |
|---|---|
| Rekap laporan konsumen | `rekap_laporan_spg.csv` |
| Rekap kontak supervisi | `rekap_kontak_supervisi.csv` |
| Jadwal SPG | `Jadwal SPG AA.xlsx` |
| Detail penugasan jadwal | `jadwal_spg_detail.json` |
| Nama team | `master_nama_team.json` |
| Nama Supervisi | `master_nama_supervisi.json` |
| Alokasi team dan merek | `master_team_brand.json` |
| Master merek | `master_brand_rokok.json` |
| Master target merek | `master_target_brand.json` |
| Master kendaraan | `master_plat_kendaraan.json` |
| Master Warkop/LKK | `WarkopLKK_Sudah_Validasi_Geotag.xlsx` |

Laporan konsumen memiliki data waktu, promotor/team, plat kendaraan, nama SPG,
wilayah, kecamatan, warkop/LKK, konsumen, demografi, merek, jumlah bungkus,
produktivitas, serta koordinat GPS.

## Lapisan Arsitektur

```text
Browser
  |
  v
Streamlit UI & Session State
  |
  v
Layanan Aplikasi/Pandas
  - validasi jadwal
  - geofencing
  - agregasi rekap
  - analitik dan peta
  |
  v
File-based Data Store
  - CSV
  - XLSX
  - JSON
  | \
  |  +--> Google Apps Script / Google Sheets (sinkronisasi opsional)
  +-----> Supabase PostgreSQL (snapshot backup opsional)
```

## Keamanan dan Operasional

Implementasi saat ini menyimpan status login pada Streamlit session state dan
mengambil password admin dari `ADMIN_PASSWORD` di secrets atau environment. Untuk
deployment produksi, rekomendasi minimum:

- Pindahkan autentikasi ke penyedia identity atau database akun dengan pembatasan
  per role.
- Jangan menyimpan password atau secrets langsung pada source code.
- Gunakan Google Secret Manager, environment variables, atau secret manager platform
  Streamlit.
- Tambahkan database relasional yang mendukung concurrent write dan audit trail.
- Batasi akses Sheet dan Web App Google Apps Script.
- Enkripsi backup dan koneksi; jangan menyimpan data pribadi berlebihan tanpa
  kebijakan retention.
- Tambahkan validasi server-side untuk GPS, jadwal, dan role meskipun lokasi sudah
  dipilih melalui UI.

## Arsitektur Target

Untuk skala lapangan yang lebih besar, batas yang disarankan adalah:

```mermaid
flowchart LR
    UI["Streamlit / Web Mobile"]
    API["REST API / FastAPI"]
    AUTH["Identity & RBAC"]
    APP["Business Services"]
    DB["PostgreSQL"]
    STORE["Object Storage"]
    GEO["Spatial Queries / PostGIS"]
    BI["Analytics / Export"]

    UI --> AUTH
    UI --> API
    API --> APP
    APP --> DB
    APP --> GEO
    APP --> STORE
    DB --> BI
```

Arsitektur target memisahkan presentation, authorization, business logic, dan data
store. PostgreSQL/PostGIS dapat menggantikan file lokal sebagai sumber kebenaran
utama, sementara Google Sheets dipertahankan sebagai saluran integrasi atau
backup, bukan database operasional utama.