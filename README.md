# Klinik Ananda: Sistem Informasi Kesehatan berbasis Odoo 19

Kode sumber modul `klinik_ananda` untuk skripsi *Sistem Informasi Kesehatan Menggunakan Odoo dengan Metode RAD (Studi Kasus: Klinik Ananda)*, Program Studi Teknologi Informasi, Universitas 'Aisyiyah Yogyakarta.

## Fitur
- Data pasien terpadu (`res.partner`) dengan nomor rekam medis otomatis dan relasi keluarga.
- Pendaftaran kunjungan dengan nomor antrean harian.
- Pemeriksaan format SOAP, tanda vital dan diagnosis ICD-10. Isi pemeriksaan baru dapat diisi setelah **Mulai Periksa** dan dapat dikoreksi paling lama 2 x 24 jam setelah selesai (Permenkes 24/2022 Pasal 30), dengan riwayat koreksi.
- Kartu Status ANC (HPL, usia kehamilan, faktor risiko), Kartu Akseptor KB (tanggal kembali otomatis) dan Kartu Imunisasi Bayi.
- Pencatatan persalinan dan pendaftaran bayi baru lahir.
- Resep elektronik dengan varian kekuatan obat, signa dan peringatan alergi; penyerahan obat mengurangi stok.
- Tagihan pasien umum, laporan kunjungan, serta cetak resep dan ringkasan kunjungan.
- Hak akses per peran: Pimpinan, Petugas Administrasi dan Tenaga Medis (bidan/dokter).

## Kebutuhan
Odoo 19 Community, dengan modul `mail`, `hr`, `product`, `stock` dan `account`.

## Instalasi
1. Salin folder `klinik_ananda` ke salah satu folder `addons_path`, atau tambahkan folder repositori ini ke `addons_path` pada `odoo.conf`.
2. Mulai ulang server Odoo, aktifkan mode pengembang, lalu **Apps > Update Apps List**.
3. Cari "Klinik Ananda" dan klik **Install**.

## Pengujian
```
./odoo-bin -d <database_uji_baru> -i klinik_ananda --test-tags /klinik_ananda --stop-after-init
```

## Lisensi
LGPL-3.
