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
- **Event**: mencatat penjualan terpisah dari SPG reguler melalui kanal SPG Mobile
  dan Booth, mengelola stok, bon kembalian, pembinaan, dan rekonsiliasi event.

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
| Aplikasi, komponen UI, halaman admin, autentikasi, penyimpanan, backup, geografi, dan aturan domain | `reportspg.py` | Seluruh alur aplikasi utama dan halaman admin dalam satu file |
| Form dan master jadwal | `schedule_entry.py` | Entry jadwal, alokasi kendaraan/merek, dan detail penugasan beserta helper yang dibutuhkan |
| Sinkronisasi team dan brand | `team_brand_sync.py` | Pencocokan brand dan sinkronisasi master team |
| Filter Dashboard Utama | Admin → Dashboard | Rentang tanggal dan dropdown brand dengan Pilih Semua untuk ringkasan, tabel penjualan, dan grafik batang |
| Pengaturan geotag | Admin → Pengaturan Geotag | Mengatur apakah laporan penjualan SPG wajib berada di dalam poligon |
| Jadwal hari ini | Admin → Hari Ini | Menambah atau mengedit jadwal, serta melihat ringkasan dan grafik penjualan hari ini untuk team yang terjadwal |
| Leaderboard SPG | Admin → Leaderboard SPG | Filter rentang tanggal dan dropdown Nama SPG dengan Pilih Semua; pencapaian membandingkan total bungkus dan target per SPG hanya pada shift yang sudah berjalan (jadwal hari ini masuk setelah ada data; jadwal mendatang dikecualikan), dengan satu target per grup merek per shift |
| Penyimpanan operasional | `*.csv`, `*.xlsx`, `*.json` | Menyimpan rekap laporan, kontak supervisi, jadwal, master data, dan detail penugasan |
| Batas geografis | `Surabaya Barat.geojson`, `Gresik.geojson` | Memvalidasi posisi pengguna terhadap wilayah kerja |
| Sinkronisasi awan | Google Apps Script + Google Spreadsheet; Supabase REST API | Backup dan pemuatan data melalui Google Sheets, serta snapshot backup ke Supabase |

Alur SPG dan supervisi, rekap laporan, serta seluruh halaman admin berada di
`reportspg.py`. File aplikasi utama hanya bergantung pada dua modul Python lain:
`schedule_entry.py` dan `team_brand_sync.py`.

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
2. Saat supervisor menambahkan LKK baru, browser mengambil koordinat GPS dan
   menyimpannya bersama titik tersebut di master lokasi. Nama yang sama atau
   mirip dengan master akan memunculkan peringatan dan meminta konfirmasi.
3. Sistem mencatat jumlah kontak manual ke
   `rekap_kontak_supervisi.csv`.
4. Dashboard menggabungkan data supervisi dengan laporan SPG berdasarkan
   kecamatan dan warkop/LKK.
5. Rekap menampilkan jumlah kontak, konsumen beli, jumlah SPG, dan total bungkus.

### Penjualan Event

1. Navigasi Streamlit menampilkan **SPG Reguler** dan **Penjualan Event**; sidebar
   dimulai dalam keadaan tertutup. Halaman Event terpisah dari `reportspg.py` dan
   dari login/penjualan SPG reguler.
2. Admin masuk dengan password admin dan membuat event dengan memilih brand dari
   master rokok. Pada tab **Konfigurasi**, admin memilih brand dari daftar, mengatur
   harga mobile dan stok awal gudang, lalu menambahkan merchandise dan paket Booth.
3. Pada tab **Team & stok**, admin mendaftarkan nama team, anggota, dan PIN.
   Pengaturan stok awal event tetap dilakukan admin pada **Konfigurasi**. Admin juga
   mencatat rokok pembinaan sebagai pengeluaran non-penjualan dari stok gudang,
   serta mencatat dana tunai admin yang tersedia untuk bon kembalian.
4. Team Event masuk menggunakan PIN, lalu mengajukan stok awal per item dan/atau bon
   uang kembalian awal. Pengajuan tampil sebagai menunggu persetujuan; team dapat
   mengedit atau menghapusnya selama belum diproses admin. Admin Event mendapat
   notifikasi jelas dan popup otomatis saat ada permintaan baru (pemeriksaan berkala
   setiap 10 detik), serta dapat menyetujui atau menolak; stok gudang baru berkurang
   dan bon hanya disetujui jika dana tunai admin
   mencukupi. Dana berkurang setelah bon diserahkan, dan bon yang dikembalikan saat
   rekonsiliasi menambah saldo dana kembali. Admin dapat mencatat penambahan dana
   selama event berjalan. Pengajuan stok dan bon tambahan berjalan dengan alur
   persetujuan yang sama. Setelah disetujui, team Mobile membagikan stok dan bon
   tersebut kepada masing-masing SPG; stok yang belum dibagikan tetap tercatat
   sebagai saldo team. Setelah form Event dikirim, kolom input kembali ke nilai
   default agar data entry sebelumnya tidak tertinggal.
5. Di akhir penjualan, setiap SPG Mobile memasukkan stok akhir rokok dan
   merchandise, total QRIS kumulatif, serta jumlah uang tunai fisik kumulatif.
   Laporan Mobile hanya dapat dikirim jika QRIS ditambah tunai aktual sama dengan
   omzet yang dihitung sistem. Booth tetap memakai satu laporan gabungan dengan
   input stok akhir per rokok dan jumlah paket terjual per jenis; sistem menghitung
   komponen paket memakai harga paket. Rokok yang terjual di luar paket dihitung
   dari selisih stok dan memakai harga mobile. Sistem menampilkan tunai yang
   seharusnya disetor dan selisihnya untuk laporan Mobile. SPG dapat merevisi
   laporannya sebelum admin menyelesaikan rekonsiliasi.
   Tidak perlu mencatat transaksi satu per satu.
6. Ringkasan admin menampilkan rincian stok awal/tambahan yang dibawa tiap SPG
   Mobile (Booth tetap gabungan), jumlah rokok terjual satuan/paket, merchandise
   yang terpakai, sisa dan pengembalian, serta setoran tunai/QRIS dan bon yang
   dibagikan/dikembalikan. Admin merekonsiliasi setiap SPG secara terpisah; event
   hanya dapat ditutup setelah laporan dan rekonsiliasi selesai serta semua
   permintaan tambahan diproses.
7. Setiap perubahan Event disimpan lokal dan otomatis dicadangkan sebagai snapshot
   ke tabel khusus Supabase `public.app_event_backups`. Admin juga dapat membuat
   backup manual atau memuat snapshot terbaru lewat tombol **Backup ke Supabase**
   dan **Load dari Supabase** di halaman Admin Event. Load mengganti seluruh data
   Event lokal setelah konfirmasi; perubahan yang dimuat otomatis dicadangkan lagi.
   Jika koneksi gagal, aplikasi menampilkan peringatan; perubahan lokal tetap tersimpan.
8. Jika event batal, admin dapat menghapus event dari bagian awal halaman Admin,
   setelah memilih event, dengan mengetik nama event dan mencentang konfirmasi.
   Data event aktif terhapus; snapshot backup terdahulu tetap tersimpan.
   Backup Google Sheets dan snapshot reguler `public.app_backups` tidak mencakup data
   Event.
9. Admin dapat mereset seluruh data Event dari tab **Ringkasan** melalui konfirmasi
   dua tahap. Reset mengosongkan konfigurasi, stok, team, transaksi, dan rekonsiliasi,
   tetapi mempertahankan nama/tanggal Event; snapshot backup lama tidak dihapus.
10. Tab **Download laporan** menyediakan file Excel dengan rekap serta rincian stok
    rokok dan merchandise, rokok pembinaan, stok akhir gudang/team, serta setoran
    tunai, QRIS, dan pengembalian bon.

### Template Jadwal SPG

1. Pada tab **Download / Upload Excel**, pilih tanggal acuan untuk minggu template
   lalu unduh file Excel.
2. Template berisi daftar kecamatan Surabaya dan Gresik, kolom Nama Team serta
   Kendaraan/Plat Nomor untuk Senin–Jumat, dan pilihan team/plat dari master data.
3. Isi jadwal pada file tersebut lalu unggah melalui menu yang sama. Format header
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
Penjualan SPG dan laporan kontak Supervisi otomatis dikirim saat disimpan. Saat
Supervisi menambahkan LKK baru, snapshot master lokasi juga otomatis dikirim ke
`public.app_backups`; jika gagal, aplikasi menampilkan peringatan agar backup dapat
diulang setelah koneksi pulih.

## Penyimpanan dan Entitas

| Entitas | Sumber Penyimpanan |
|---|---|
| Rekap laporan konsumen | `rekap_laporan_spg.csv` |
| Rekap kontak supervisi | `rekap_kontak_supervisi.csv` |
| Jadwal SPG | `Jadwal SPG 1.1.xlsx` |
| Detail penugasan jadwal | `jadwal_spg_detail.json` |
| Nama team | `master_nama_team.json` |
| Alokasi team dan merek | `master_team_brand.json` |
| Master merek | `master_brand_rokok.json` |
| Master target merek | `master_target_brand.json` |
| Master kendaraan | `master_plat_kendaraan.json` |
| Master Warkop/LKK | `WarkopLKK_Sudah_Validasi_Geotag.xlsx` (sheet `Data LKK Rapih`, including validated coordinates) |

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