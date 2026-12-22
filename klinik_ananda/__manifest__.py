{
    'name': 'Klinik Ananda',
    'version': '19.0.1.0.0',
    'summary': 'Sistem Informasi Kesehatan Klinik: pendaftaran, rekam medis SOAP, '
               'ANC, KB, imunisasi, persalinan, resep, farmasi dan tagihan',
    'description': """
Sistem Informasi Kesehatan Klinik Ananda
========================================
Modul kustom Odoo 19 untuk mengotomasi alur bisnis klinik pratama / praktik bidan:

* Data pasien terpadu (satu tabel res.partner) dengan relasi keluarga.
* Pendaftaran kunjungan dengan nomor antrean harian dan pemilihan layanan.
* Pemeriksaan bidan/dokter format SOAP, tanda vital, diagnosis ICD-10.
* Kartu Status ANC, Kartu Akseptor KB dan Kartu Imunisasi Bayi.
* Pencatatan persalinan dan pendaftaran bayi baru lahir otomatis.
* Resep elektronik dengan varian kekuatan obat, signa dan peringatan alergi.
* Penyerahan obat yang mengurangi stok serta tagihan pasien umum.
""",
    'category': 'Services',
    'author': 'Muhammad Ihza Putra Handayani',
    'license': 'LGPL-3',
    'depends': ['mail', 'hr', 'product', 'stock', 'account'],
    'data': [
        'security/klinik_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/klinik_master_data.xml',
        'data/klinik_vaksin_data.xml',
        'data/klinik_diagnosa_data.xml',
        'data/klinik_obat_data.xml',
        'report/klinik_report.xml',
        'report/klinik_resep_template.xml',
        'report/klinik_kunjungan_template.xml',
        'views/res_partner_views.xml',
        'views/hr_employee_views.xml',
        'views/klinik_layanan_views.xml',
        'views/klinik_diagnosa_views.xml',
        'views/klinik_kunjungan_views.xml',
        'views/klinik_kehamilan_views.xml',
        'views/klinik_akseptor_views.xml',
        'views/klinik_imunisasi_views.xml',
        'views/klinik_resep_views.xml',
        'views/product_views.xml',
        'views/klinik_menus.xml',
    ],
    'application': True,
    'installable': True,
}
