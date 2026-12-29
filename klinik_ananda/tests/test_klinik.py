from datetime import timedelta

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time
from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install', 'klinik_ananda')
class TestKlinik(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env['klinik.kunjungan'])
        # Pengguna uji bawaan akuntansi diberi hak Pimpinan Klinik.
        cls.env.user.group_ids += cls.env.ref('klinik_ananda.group_klinik_manager')
        cls.user_admin = new_test_user(cls.env, login='petugas_admin', groups='klinik_ananda.group_klinik_admin')
        cls.user_bidan = new_test_user(cls.env, login='bidan_klinik', groups='klinik_ananda.group_klinik_medis')
        cls.bidan = cls.env['hr.employee'].sudo().create({
            'name': 'Bidan Uji', 'jenis_tenaga': 'bidan', 'no_sip': '446/0001/SIPB/2026',
            'user_id': cls.user_bidan.id,
        })
        cls.dokter = cls.env['hr.employee'].sudo().create({
            'name': 'dr. Uji', 'jenis_tenaga': 'dokter', 'no_sip': '446/0002/SIP/2026'})
        Partner = cls.env['res.partner']
        cls.ayah = Partner.create({'name': 'Budi Santoso', 'is_patient': True, 'jenis_kelamin': 'L',
                                   'tanggal_lahir': '1992-04-10', 'nik': '3404011004920001'})
        cls.ibu = Partner.create({'name': 'Siti Aminah', 'is_patient': True, 'jenis_kelamin': 'P',
                                  'tanggal_lahir': '1995-08-17', 'nik': '3404015708950002',
                                  'pasangan_id': cls.ayah.id, 'phone': '081234567890'})
        cls.layanan_umum = cls.env.ref('klinik_ananda.layanan_umum')
        cls.layanan_anc = cls.env.ref('klinik_ananda.layanan_anc')
        cls.layanan_kb = cls.env.ref('klinik_ananda.layanan_kb')
        cls.layanan_imun = cls.env.ref('klinik_ananda.layanan_imunisasi')
        cls.layanan_persalinan = cls.env.ref('klinik_ananda.layanan_persalinan')
        cls.layanan_hb = cls.env.ref('klinik_ananda.layanan_lab_hb')
        cls.paracetamol_500 = cls._varian('klinik_ananda.obat_paracetamol_tab', '500 mg')
        cls.paracetamol_syr = cls._varian('klinik_ananda.obat_paracetamol_syr', '120 mg/5 mL')
        cls.amoxicillin_500 = cls._varian('klinik_ananda.obat_amoxicillin_kap', '500 mg')
        cls.stock_location = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1).lot_stock_id
        for product in (cls.paracetamol_500, cls.paracetamol_syr, cls.amoxicillin_500):
            cls.env['stock.quant']._update_available_quantity(product, cls.stock_location, 100)

    @classmethod
    def _varian(cls, xmlid, kekuatan):
        template = cls.env.ref(xmlid)
        return template.product_variant_ids.filtered(lambda p: p.kekuatan == kekuatan)

    def _kunjungan(self, pasien, layanan, **vals):
        return self.env['klinik.kunjungan'].create({
            'pasien_id': pasien.id, 'layanan_id': layanan.id, 'pemeriksa_id': self.bidan.id, **vals})

    def _isi_soap(self, kunjungan, **vals):
        kunjungan.write({'subjektif': 'Keluhan pasien', 'assessment': 'Analisa bidan',
                         'plan': 'Edukasi dan terapi', **vals})

    def _periksa_sampai_selesai(self, kunjungan, **vals):
        kunjungan.action_mulai_periksa()
        self._isi_soap(kunjungan, **vals)
        kunjungan.action_selesai()
        return kunjungan

    # ------------------------------------------------------------------ pasien
    def test_01_nomor_rekam_medis_otomatis(self):
        self.assertTrue(self.ibu.no_rm.startswith('RM-'))
        self.assertNotEqual(self.ibu.no_rm, self.ayah.no_rm)
        kontak = self.env['res.partner'].create({'name': 'Pemasok Obat'})
        self.assertFalse(kontak.no_rm, 'Kontak non-pasien tidak mendapat nomor RM')

    def test_02_validasi_nik_bpjs_telepon(self):
        Partner = self.env['res.partner']
        with self.assertRaises(ValidationError):
            Partner.create({'name': 'NIK Pendek', 'is_patient': True, 'nik': '340401100492'})
        with self.assertRaises(ValidationError):
            Partner.create({'name': 'NIK Huruf', 'is_patient': True, 'nik': '34040110049200AB'})
        with self.assertRaises(ValidationError):
            Partner.create({'name': 'BPJS Salah', 'is_patient': True, 'no_bpjs': '12345'})
        with self.assertRaises(ValidationError):
            Partner.create({'name': 'HP Salah', 'is_patient': True, 'phone': '08abc'})
        with self.assertRaises(ValidationError):
            Partner.create({'name': 'Belum Lahir', 'is_patient': True,
                            'tanggal_lahir': self.today + timedelta(days=1)})
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError):
            Partner.create({'name': 'NIK Ganda', 'is_patient': True, 'nik': self.ibu.nik})
            self.env.flush_all()

    def test_03_relasi_keluarga_satu_tabel(self):
        self.assertEqual(self.ayah.pasangan_id, self.ibu, 'Relasi suami/istri harus dua arah')
        anak = self.env['res.partner'].create({
            'name': 'Anak Siti', 'is_patient': True, 'jenis_kelamin': 'P',
            'tanggal_lahir': self.today - relativedelta(months=7, days=3),
            'ibu_id': self.ibu.id, 'ayah_id': self.ayah.id})
        self.assertIn(anak, self.ibu.anak_ids)
        self.assertIn(anak, self.ayah.anak_ids)
        self.assertEqual(self.ibu.anak_count, 1)
        self.assertEqual(anak.umur, '7 bulan 3 hari')
        with self.assertRaises(ValidationError):
            anak.ibu_id = anak

    # --------------------------------------------------------------- kunjungan
    def test_04_nomor_antrean_harian(self):
        k1 = self._kunjungan(self.ibu, self.layanan_umum)
        k2 = self._kunjungan(self.ayah, self.layanan_umum)
        besok = self._kunjungan(self.ibu, self.layanan_umum, tanggal=fields.Datetime.now() + timedelta(days=1))
        self.assertEqual(k2.no_antrean, k1.no_antrean + 1)
        self.assertEqual(besok.no_antrean, 1, 'Antrean dimulai lagi dari 1 setiap hari')
        self.assertTrue(k1.name.startswith('KJ/'))

    def test_05_alur_pemeriksaan_soap_dan_penguncian(self):
        kunjungan = self._kunjungan(self.ayah, self.layanan_umum)
        self.assertEqual(kunjungan.state, 'antre')
        with self.assertRaises(UserError):
            kunjungan.action_selesai()
        kunjungan.action_mulai_periksa()
        self.assertEqual(kunjungan.state, 'periksa')
        with self.assertRaisesRegex(UserError, 'S - Subjektif'):
            kunjungan.action_selesai()
        self._isi_soap(kunjungan, berat_badan=70, tinggi_badan=170, tekanan_sistolik=120,
                       tekanan_diastolik=80, suhu=36.7, nadi=80, respirasi=18)
        kunjungan.action_selesai()
        self.assertEqual(kunjungan.state, 'selesai')
        self.assertAlmostEqual(kunjungan.imt, 24.2, places=1)
        # Koreksi isi klinis masih diizinkan dalam 2 x 24 jam (Permenkes 24/2022 Pasal 30)
        self.assertTrue(kunjungan.bisa_dikoreksi)
        kunjungan.assessment = 'Analisa bidan (dikoreksi)'
        with self.assertRaises(UserError):
            kunjungan.layanan_id = self.layanan_anc
        self.assertTrue(kunjungan.waktu_input_klinis, 'Waktu input data klinis tercatat')
        kunjungan.waktu_input_klinis = fields.Datetime.now() - timedelta(hours=49)
        self.assertFalse(kunjungan.bisa_dikoreksi)
        with self.assertRaisesRegex(UserError, '2 x 24 jam'):
            kunjungan.subjektif = 'Ubah rekam medis setelah batas koreksi'
        with self.assertRaises(UserError):
            kunjungan.action_batal()

    def test_06_validasi_tanda_vital(self):
        kunjungan = self._kunjungan(self.ayah, self.layanan_umum)
        kunjungan.action_mulai_periksa()
        with self.assertRaises(ValidationError):
            kunjungan.tekanan_sistolik = 300
        with self.assertRaises(ValidationError):
            kunjungan.write({'tekanan_sistolik': 110, 'tekanan_diastolik': 120})
        with self.assertRaises(ValidationError):
            kunjungan.suhu = 50
        with self.assertRaises(ValidationError):
            kunjungan.tanggal_kembali = self.today - timedelta(days=1)

    def test_07_anc_hpl_risiko_dan_kunjungan_ke(self):
        hpht = self.today - timedelta(weeks=20)
        kehamilan = self.env['klinik.kehamilan'].create({
            'pasien_id': self.ibu.id, 'hpht': hpht, 'gravida': 2, 'para': 1, 'tinggi_badan': 150, 'lila': 22.0})
        self.assertEqual(kehamilan.hpl, hpht + timedelta(days=280))
        self.assertEqual(kehamilan.usia_kehamilan, '20 minggu 0 hari')
        self.assertEqual(kehamilan.trimester, '2')
        self.assertTrue(kehamilan.risiko_tinggi)
        self.assertIn('LILA', kehamilan.faktor_risiko_otomatis)
        # Trimester limits of Permenkes 21/2021: 0-12 weeks, over 12 to 24 weeks, over 24 weeks.
        for hari, trimester in ((84, '1'), (85, '2'), (168, '2'), (169, '3')):
            kehamilan.hpht = self.today - timedelta(days=hari)
            self.assertEqual(kehamilan.trimester, trimester, f'{hari} hari')
        kehamilan.hpht = hpht
        k1 = self._kunjungan(self.ibu, self.layanan_anc)
        self.assertEqual(k1.kehamilan_id, kehamilan, 'Kartu ANC aktif tertaut otomatis')
        self._periksa_sampai_selesai(k1, tfu=20, djj=140)
        k2 = self._kunjungan(self.ibu, self.layanan_anc, tanggal=fields.Datetime.now() + timedelta(days=28))
        self._periksa_sampai_selesai(k2)
        self.assertEqual((k1.anc_ke, k2.anc_ke), (1, 2))
        self.assertEqual(k1.usia_kehamilan_minggu, 20)
        self.assertEqual(kehamilan.jumlah_anc, 2)
        with self.assertRaises(ValidationError):
            self.env['klinik.kehamilan'].create({'pasien_id': self.ibu.id, 'hpht': self.today - timedelta(weeks=4)})

    def test_08_kb_tanggal_kembali_otomatis(self):
        suntik3 = self.env.ref('klinik_ananda.metode_suntik_3')
        kunjungan = self._kunjungan(self.ibu, self.layanan_kb)
        kunjungan.action_mulai_periksa()
        self._isi_soap(kunjungan)
        with self.assertRaisesRegex(UserError, 'Metode KB'):
            kunjungan.action_selesai()
        kunjungan.metode_kb_id = suntik3
        self.assertEqual(kunjungan.tanggal_kembali, self.today + timedelta(days=84))
        kunjungan.action_selesai()
        akseptor = kunjungan.akseptor_id
        self.assertTrue(akseptor, 'Kartu akseptor dibuat otomatis pada kunjungan KB pertama')
        self.assertEqual(akseptor.metode_sekarang_id, suntik3)
        self.assertEqual(akseptor.tanggal_kembali, self.today + timedelta(days=84))

    def test_09_imunisasi_jadwal_berikutnya(self):
        bayi = self.env['res.partner'].create({
            'name': 'By. Ny. Siti', 'is_patient': True, 'jenis_kelamin': 'L',
            'tanggal_lahir': self.today - timedelta(days=35), 'ibu_id': self.ibu.id})
        self.assertEqual(bayi.imunisasi_berikutnya_id, self.env.ref('klinik_ananda.jadwal_hb0'))
        kunjungan = self._kunjungan(bayi, self.layanan_imun)
        kunjungan.action_mulai_periksa()
        self._isi_soap(kunjungan)
        with self.assertRaisesRegex(UserError, 'Vaksin'):
            kunjungan.action_selesai()
        kunjungan.imunisasi_ids = [
            fields.Command.create({'vaksin_id': self.env.ref('klinik_ananda.vaksin_hb0').id, 'dosis_ke': 1}),
            fields.Command.create({'vaksin_id': self.env.ref('klinik_ananda.vaksin_bcg').id, 'dosis_ke': 1}),
        ]
        kunjungan.action_selesai()
        self.assertEqual(kunjungan.imunisasi_ids.pasien_id, bayi)
        self.assertEqual(bayi.imunisasi_berikutnya_id, self.env.ref('klinik_ananda.jadwal_opv1'))
        self.assertEqual(bayi.tanggal_imunisasi_berikutnya, bayi.tanggal_lahir + relativedelta(months=1))
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError):
            self.env['klinik.imunisasi'].create({
                'pasien_id': bayi.id, 'vaksin_id': self.env.ref('klinik_ananda.vaksin_bcg').id, 'dosis_ke': 1})
            self.env.flush_all()
        with self.assertRaises(ValidationError):
            self.env['klinik.imunisasi'].create({
                'pasien_id': bayi.id, 'vaksin_id': self.env.ref('klinik_ananda.vaksin_bcg').id, 'dosis_ke': 2})

    def test_10_persalinan_mendaftarkan_bayi(self):
        kehamilan = self.env['klinik.kehamilan'].create({
            'pasien_id': self.ibu.id, 'hpht': self.today - timedelta(weeks=39)})
        kunjungan = self._kunjungan(self.ibu, self.layanan_persalinan)
        self.assertEqual(kunjungan.kehamilan_id, kehamilan)
        kunjungan.action_mulai_periksa()
        kunjungan.write({'waktu_lahir': fields.Datetime.now(), 'jenis_persalinan': 'spontan',
                         'bayi_jenis_kelamin': 'P', 'bayi_berat_lahir': 3100, 'apgar_1': 8, 'apgar_5': 9})
        kunjungan.action_daftarkan_bayi()
        bayi = kunjungan.bayi_id
        self.assertEqual(bayi.ibu_id, self.ibu)
        self.assertEqual(bayi.ayah_id, self.ayah)
        self.assertTrue(bayi.no_rm)
        self.assertEqual(kehamilan.state, 'bersalin')
        self.assertEqual(bayi.imunisasi_berikutnya_id, self.env.ref('klinik_ananda.jadwal_hb0'))
        with self.assertRaises(UserError):
            kunjungan.action_daftarkan_bayi()

    # ------------------------------------------------------------------- resep
    def test_11_resep_signa_dan_jumlah(self):
        kunjungan = self._kunjungan(self.ayah, self.layanan_umum)
        kunjungan.action_mulai_periksa()
        kunjungan.resep_line_ids = [
            fields.Command.create({'product_id': self.paracetamol_500.id, 'dosis': 1, 'frekuensi': 3,
                                   'durasi_hari': 3, 'waktu_minum': 'pc'}),
            fields.Command.create({'product_id': self.paracetamol_syr.id, 'dosis': 5, 'frekuensi': 3,
                                   'durasi_hari': 5, 'waktu_minum': 'pc'}),
        ]
        tab, syr = kunjungan.resep_line_ids
        self.assertEqual(tab.jumlah, 9)
        self.assertEqual(tab.signa, '3 x sehari 1 tablet sesudah makan, selama 3 hari')
        self.assertEqual(tab.signa_latin, 'S 3 dd 1 tab p.c.')
        self.assertEqual(syr.jumlah, 2, '75 mL dibagi 60 mL per botol dibulatkan ke atas menjadi 2 botol')
        self.assertEqual(kunjungan.resep_id.line_ids, tab | syr)
        self.assertEqual(tab.kekuatan, '500 mg')
        metil = self.env.ref('klinik_ananda.obat_metilergometrin').product_variant_id
        self.assertEqual(metil.nama_lengkap_obat, 'Metilergometrin Tablet 0,125 mg',
                         'Kekuatan wajib tampil walau obat hanya punya satu varian')
        self.assertEqual(tab.nama_obat, 'Paracetamol Tablet 500 mg')
        with self.assertRaises(ValidationError):
            tab.frekuensi = 0
        self._isi_soap(kunjungan)
        kunjungan.action_selesai()
        self.assertEqual(kunjungan.resep_id.state, 'ditulis')
        with self.assertRaises(UserError):
            tab.dosis = 2

    def test_12_resep_peringatan_alergi(self):
        self.ayah.alergi = 'Amoxicillin'
        kunjungan = self._kunjungan(self.ayah, self.layanan_umum, pemeriksa_id=self.dokter.id)
        kunjungan.action_mulai_periksa()
        kunjungan.resep_line_ids = [fields.Command.create({'product_id': self.amoxicillin_500.id})]
        self.assertTrue(kunjungan.resep_line_ids.peringatan_alergi)
        self._isi_soap(kunjungan)
        with self.assertRaisesRegex(UserError, 'alergi'):
            kunjungan.action_selesai()
        self.assertEqual(kunjungan.state, 'periksa')

    def test_13_penyerahan_obat_mengurangi_stok(self):
        kunjungan = self._kunjungan(self.ayah, self.layanan_umum)
        kunjungan.action_mulai_periksa()
        kunjungan.resep_line_ids = [fields.Command.create({
            'product_id': self.paracetamol_500.id, 'dosis': 1, 'frekuensi': 3, 'durasi_hari': 3})]
        self._isi_soap(kunjungan)
        kunjungan.action_selesai()
        resep = kunjungan.resep_id
        resep.action_serahkan_obat()
        self.assertEqual(resep.state, 'diserahkan')
        self.assertEqual(resep.picking_id.state, 'done')
        self.assertEqual(self.paracetamol_500.qty_available, 91)
        with self.assertRaises(UserError):
            resep.action_batal()

        kunjungan2 = self._kunjungan(self.ibu, self.layanan_umum)
        kunjungan2.action_mulai_periksa()
        kunjungan2.resep_line_ids = [fields.Command.create({
            'product_id': self.paracetamol_500.id, 'dosis': 2, 'frekuensi': 4, 'durasi_hari': 30})]
        self._isi_soap(kunjungan2)
        kunjungan2.action_selesai()
        with self.assertRaisesRegex(UserError, 'Stok obat tidak mencukupi'):
            kunjungan2.resep_id.action_serahkan_obat()

    # ----------------------------------------------------------------- tagihan
    def test_14_tagihan_pasien_umum_dan_bpjs(self):
        kunjungan = self._kunjungan(self.ibu, self.layanan_umum)
        kunjungan.action_mulai_periksa()
        kunjungan.tindakan_ids = [fields.Command.create({'layanan_id': self.layanan_hb.id})]
        kunjungan.resep_line_ids = [fields.Command.create({
            'product_id': self.paracetamol_500.id, 'dosis': 1, 'frekuensi': 3, 'durasi_hari': 3})]
        with self.assertRaises(UserError):
            kunjungan.action_buat_tagihan()
        self._isi_soap(kunjungan)
        kunjungan.action_selesai()
        harapan = self.layanan_umum.tarif + self.layanan_hb.tarif + 9 * self.paracetamol_500.lst_price
        self.assertEqual(kunjungan.total_tagihan, harapan)
        kunjungan.action_buat_tagihan()
        invoice = kunjungan.invoice_id
        self.assertEqual(invoice.state, 'posted')
        self.assertEqual(invoice.amount_total, harapan)
        self.assertEqual(len(invoice.invoice_line_ids), 3)
        self.assertEqual(kunjungan.status_bayar, 'ditagih')
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({})._create_payments()
        self.assertEqual(kunjungan.status_bayar, 'lunas')

        pasien_bpjs = self.env['res.partner'].create({
            'name': 'Pasien BPJS', 'is_patient': True, 'jenis_pembayaran': 'bpjs', 'no_bpjs': '0001234567890'})
        kunjungan_bpjs = self._kunjungan(pasien_bpjs, self.layanan_persalinan)
        self.assertEqual(kunjungan_bpjs.jenis_pembayaran, 'bpjs')
        self._periksa_sampai_selesai(kunjungan_bpjs, waktu_lahir=fields.Datetime.now(), jenis_persalinan='spontan')
        self.assertEqual(kunjungan_bpjs.status_bayar, 'bpjs')
        with self.assertRaises(UserError):
            kunjungan_bpjs.action_buat_tagihan()

    # -------------------------------------------------------------- hak akses
    def test_15_hak_akses_rekam_medis(self):
        Kunjungan = self.env['klinik.kunjungan']
        kunjungan = Kunjungan.with_user(self.user_admin).create({
            'pasien_id': self.ibu.id, 'layanan_id': self.layanan_umum.id})
        self.assertEqual(kunjungan.state, 'antre', 'Petugas administrasi dapat mendaftarkan kunjungan')
        with self.assertRaises(AccessError):
            kunjungan.with_user(self.user_admin).read(['subjektif'])
        with self.assertRaises(AccessError):
            self.env['klinik.layanan'].with_user(self.user_admin).create({'name': 'X', 'kode': 'X'})
        kunjungan_bidan = kunjungan.with_user(self.user_bidan)
        kunjungan_bidan.action_mulai_periksa()
        self.assertEqual(kunjungan.pemeriksa_id, self.bidan, 'Pemeriksa terisi dari pegawai yang login')
        self._isi_soap(kunjungan_bidan)
        # Bidan tanpa hak HR tetap dapat menulis dan menyerahkan obat (cek kewenangan membaca jenis tenaga).
        kunjungan_bidan.resep_line_ids = [fields.Command.create({
            'product_id': self.paracetamol_500.id, 'dosis': 1, 'frekuensi': 3, 'durasi_hari': 3})]
        kunjungan_bidan.action_selesai()
        self.assertEqual(kunjungan.state, 'selesai')
        kunjungan_bidan.resep_id.action_serahkan_obat()
        self.assertEqual(kunjungan.resep_id.state, 'diserahkan')
        pemeriksa = self.env['klinik.kunjungan'].with_user(self.user_bidan)._fields['pemeriksa_id'].domain
        self.assertTrue(self.env['hr.employee'].with_user(self.user_bidan).search(pemeriksa))

    def test_16_kewenangan_obat_bidan(self):
        mpa = self.env.ref('klinik_ananda.obat_mpa_inj').product_variant_id
        self.env['stock.quant']._update_available_quantity(mpa, self.stock_location, 10)
        kunjungan = self._kunjungan(self.ibu, self.layanan_umum)
        kunjungan.action_mulai_periksa()
        kunjungan.resep_line_ids = [fields.Command.create({'product_id': self.amoxicillin_500.id})]
        self._isi_soap(kunjungan)
        with self.assertRaisesRegex(UserError, 'kewenangan bidan'):
            kunjungan.action_selesai()
        kunjungan.resep_line_ids = [fields.Command.clear()]
        kunjungan.resep_line_ids = [fields.Command.create(
            {'product_id': mpa.id, 'frekuensi': 1, 'durasi_hari': 1, 'rute': 'im'})]
        kunjungan.action_selesai()
        self.assertEqual(kunjungan.resep_id.state, 'ditulis', 'Suntik KB termasuk kewenangan bidan')
        oleh_dokter = self._kunjungan(self.ayah, self.layanan_umum, pemeriksa_id=self.dokter.id)
        oleh_dokter.action_mulai_periksa()
        oleh_dokter.resep_line_ids = [fields.Command.create({'product_id': self.amoxicillin_500.id})]
        self._isi_soap(oleh_dokter)
        oleh_dokter.action_selesai()
        self.assertEqual(oleh_dokter.resep_id.state, 'ditulis')

    # ------------------------------------------------- boundary value analysis
    def test_17_bva_panjang_nik(self):
        Partner = self.env['res.partner']
        with self.assertRaisesRegex(ValidationError, '16 digit'):
            Partner.create({'name': 'NIK 15 Digit', 'is_patient': True, 'nik': '340401100492000'})
        with self.assertRaisesRegex(ValidationError, '16 digit'):
            Partner.create({'name': 'NIK 17 Digit', 'is_patient': True, 'nik': '34040110049200031'})
        pasien = Partner.create({'name': 'NIK 16 Digit', 'is_patient': True, 'nik': '3404011004920003'})
        self.assertEqual(len(pasien.nik), 16)
        with self.assertRaisesRegex(ValidationError, '13 digit'):
            Partner.create({'name': 'BPJS 14 Digit', 'is_patient': True, 'no_bpjs': '00012345678901'})

    def test_18_bva_batas_koreksi_48_jam(self):
        sekarang = fields.Datetime.to_datetime('2026-11-10 10:00:00')
        with freeze_time(sekarang):
            kunjungan = self._periksa_sampai_selesai(self._kunjungan(self.ayah, self.layanan_umum))
            self.assertEqual(kunjungan.waktu_input_klinis, sekarang)
            kunjungan.waktu_input_klinis = sekarang - timedelta(hours=47, minutes=59)
            self.assertTrue(kunjungan.bisa_dikoreksi, '47 jam 59 menit: masih dapat dikoreksi')
            kunjungan.assessment = 'Koreksi pada 47 jam 59 menit'
            kunjungan.waktu_input_klinis = sekarang - timedelta(hours=48)
            self.assertTrue(kunjungan.bisa_dikoreksi, 'Tepat 48 jam: batas terakhir koreksi')
            kunjungan.assessment = 'Koreksi tepat 48 jam'
            kunjungan.waktu_input_klinis = sekarang - timedelta(hours=48, minutes=1)
            self.assertFalse(kunjungan.bisa_dikoreksi, '48 jam 1 menit: melewati batas')
            with self.assertRaisesRegex(UserError, 'sejak data diinput'):
                kunjungan.assessment = 'Koreksi setelah 48 jam'
        self.assertEqual(kunjungan.assessment, 'Koreksi tepat 48 jam')

    def test_19_bva_frekuensi_obat(self):
        kunjungan = self._kunjungan(self.ayah, self.layanan_umum)
        kunjungan.action_mulai_periksa()
        kunjungan.resep_line_ids = [
            fields.Command.create({'product_id': self.paracetamol_500.id, 'frekuensi': 1, 'durasi_hari': 1}),
            fields.Command.create({'product_id': self.paracetamol_500.id, 'frekuensi': 6, 'durasi_hari': 1}),
        ]
        satu, enam = kunjungan.resep_line_ids
        self.assertEqual((satu.jumlah, enam.jumlah), (1, 6))
        with self.assertRaises(ValidationError):
            satu.frekuensi = 0
        with self.assertRaises(ValidationError):
            enam.frekuensi = 7

    def _serahkan(self, pasien, jumlah):
        kunjungan = self._kunjungan(pasien, self.layanan_umum)
        kunjungan.action_mulai_periksa()
        kunjungan.resep_line_ids = [fields.Command.create({
            'product_id': self.paracetamol_500.id, 'dosis': 1, 'frekuensi': 1, 'durasi_hari': jumlah})]
        self._isi_soap(kunjungan)
        kunjungan.action_selesai()
        kunjungan.resep_id.action_serahkan_obat()
        return kunjungan.resep_id

    def test_20_bva_ketersediaan_stok(self):
        self.assertEqual(self.paracetamol_500.qty_available, 100)
        with self.assertRaisesRegex(UserError, 'Stok obat tidak mencukupi'):
            self._serahkan(self.ayah, 101)
        self.assertEqual(self.paracetamol_500.qty_available, 100, 'Permintaan 101 gagal tanpa mengurangi stok')
        self.assertEqual(self._serahkan(self.ayah, 99).state, 'diserahkan')
        self.assertEqual(self.paracetamol_500.qty_available, 1)
        self.env['stock.quant']._update_available_quantity(self.paracetamol_500, self.stock_location, 99)
        self.assertEqual(self._serahkan(self.ibu, 100).state, 'diserahkan')
        self.assertEqual(self.paracetamol_500.qty_available, 0)

    # ------------------------------------------------------ integritas data
    def test_21_tidak_ada_penyerahan_atau_faktur_ganda(self):
        resep = self._serahkan(self.ibu, 9)
        with self.assertRaises(UserError):
            resep.action_serahkan_obat()
        self.assertEqual(self.paracetamol_500.qty_available, 91, 'Stok hanya berkurang satu kali')
        kunjungan = resep.kunjungan_id
        kunjungan.action_buat_tagihan()
        faktur = kunjungan.invoice_id
        kunjungan.action_buat_tagihan()
        self.assertEqual(kunjungan.invoice_id, faktur)
        self.assertEqual(self.env['account.move'].search_count([('invoice_origin', '=', kunjungan.name)]), 1)

    def test_22_riwayat_koreksi_rekam_medis(self):
        kunjungan = self._kunjungan(self.ibu, self.layanan_umum).with_user(self.user_bidan)
        self._periksa_sampai_selesai(kunjungan)
        self.assertFalse(kunjungan.koreksi_ids, 'Pengisian selama pemeriksaan bukan koreksi')
        kunjungan.write({'assessment': 'Analisa bidan (dikoreksi)', 'plan': 'Edukasi dan terapi'})
        log = kunjungan.koreksi_ids
        self.assertEqual(len(log), 1, 'Hanya data yang benar-benar berubah yang dicatat')
        self.assertEqual((log.nilai_lama, log.nilai_baru), ('Analisa bidan', 'Analisa bidan (dikoreksi)'))
        self.assertEqual(log.user_id, self.user_bidan)
        with self.assertRaises(AccessError):
            self.env['klinik.koreksi.rm'].with_user(self.user_admin).search([])
        with self.assertRaises(AccessError):
            log.with_user(self.user_bidan).write({'nilai_baru': 'Diubah'})

    def test_23_nomor_antrean_unik(self):
        k1 = self._kunjungan(self.ibu, self.layanan_umum)
        k2 = self._kunjungan(self.ayah, self.layanan_umum)
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError):
            k2.no_antrean = k1.no_antrean
            self.env.flush_all()

    def test_24_relasi_keluarga_melingkar(self):
        anak = self.env['res.partner'].create({
            'name': 'Anak Siti', 'is_patient': True, 'jenis_kelamin': 'P', 'ibu_id': self.ibu.id})
        with self.assertRaisesRegex(ValidationError, 'melingkar'):
            self.ibu.ibu_id = anak
        with self.assertRaises(ValidationError):
            self.ibu.ayah_id = self.ayah

    # ------------------------------------------- cetak, data master, laporan
    def test_25_cetak_resep_dan_ringkasan(self):
        Report = self.env['ir.actions.report']
        oleh_dokter = self._kunjungan(self.ayah, self.layanan_umum, pemeriksa_id=self.dokter.id)
        oleh_dokter.action_mulai_periksa()
        oleh_dokter.resep_line_ids = [fields.Command.create({
            'product_id': self.paracetamol_500.id, 'dosis': 1, 'frekuensi': 3, 'durasi_hari': 3, 'waktu_minum': 'pc'})]
        self._isi_soap(oleh_dokter)
        oleh_dokter.action_selesai()
        html = str(Report._render_qweb_html('klinik_ananda.action_report_klinik_resep', oleh_dokter.resep_id.ids)[0])
        for isi in ('RESEP', 'dr. Uji', '446/0002/SIP/2026', 'Paracetamol Tablet 500 mg',
                    'S 3 dd 1 tab p.c.', 'Budi Santoso', oleh_dokter.resep_id.name):
            self.assertIn(isi, html)
        self.assertNotIn('PEMBERIAN OBAT OLEH BIDAN', html)
        oleh_bidan = self._kunjungan(self.ibu, self.layanan_umum)
        oleh_bidan.action_mulai_periksa()
        oleh_bidan.resep_line_ids = [fields.Command.create({'product_id': self.paracetamol_500.id})]
        self._isi_soap(oleh_bidan)
        oleh_bidan.action_selesai()
        html = str(Report._render_qweb_html('klinik_ananda.action_report_klinik_resep', oleh_bidan.resep_id.ids)[0])
        self.assertIn('PEMBERIAN OBAT OLEH BIDAN', html)
        html = str(Report._render_qweb_html('klinik_ananda.action_report_klinik_kunjungan', oleh_bidan.ids)[0])
        for isi in (oleh_bidan.name, 'Keluhan pasien', 'Analisa bidan', 'Edukasi dan terapi'):
            self.assertIn(isi, html)

    def test_26_pengelolaan_data_master(self):
        layanan = self.env['klinik.layanan'].create({'name': 'Konsultasi Laktasi', 'kode': 'LAK', 'tarif': 50000})
        self.assertEqual(layanan.tarif, 50000, 'Pimpinan klinik dapat menambah layanan dan tarif')
        layanan.tarif = 60000
        for user in (self.user_admin, self.user_bidan):
            with self.assertRaises(AccessError):
                self.env['klinik.layanan'].with_user(user).create({'name': 'X', 'kode': 'X'})
            with self.assertRaises(AccessError):
                layanan.with_user(user).write({'tarif': 1})
            with self.assertRaises(AccessError):
                self.env.ref('klinik_ananda.metode_suntik_3').with_user(user).write({'name': 'X'})
            self.assertTrue(self.env['klinik.layanan'].with_user(user).search([('id', '=', layanan.id)]),
                            'Data master tetap dapat dibaca untuk pelayanan')

    def test_27_laporan_analisis(self):
        umum = self._periksa_sampai_selesai(self._kunjungan(self.ayah, self.layanan_umum),
                                            tanggal_kembali=self.today + timedelta(days=7))
        kb = self._kunjungan(self.ibu, self.layanan_kb)
        kb.action_mulai_periksa()
        self._isi_soap(kb, metode_kb_id=self.env.ref('klinik_ananda.metode_suntik_3').id)
        kb.action_selesai()
        kunjungan = umum | kb
        per_kategori = dict(self.env['klinik.kunjungan']._read_group(
            [('id', 'in', kunjungan.ids)], ['kategori'], ['__count']))
        self.assertEqual(per_kategori, {umum.kategori: 1, kb.kategori: 1})
        self.assertEqual(kunjungan.filtered('tanggal_kembali'), kunjungan, 'Kunjungan ulang tampil di kalender')
        resep = self._serahkan(self.ayah, 9)
        pemakaian = dict(self.env['klinik.resep.line']._read_group(
            [('resep_id', '=', resep.id)], ['product_id'], ['jumlah:sum']))
        self.assertEqual(pemakaian, {self.paracetamol_500: 9})
        menu = self.env.ref('klinik_ananda.menu_klinik_laporan')
        self.assertEqual(menu.group_ids, self.env.ref('klinik_ananda.group_klinik_manager'))

    def test_28_isi_pemeriksaan_terkunci_sebelum_mulai_periksa(self):
        kunjungan = self._kunjungan(self.ibu, self.layanan_anc)
        self.assertFalse(kunjungan.bisa_dikoreksi, 'Isi klinis belum dapat diisi saat masih antre')
        for vals in ({'subjektif': 'Keluhan'}, {'tekanan_sistolik': 120}, {'tfu': 24},
                     {'tindakan_ids': [(0, 0, {'layanan_id': self.layanan_hb.id})]},
                     {'resep_line_ids': [(0, 0, {'product_id': self.paracetamol_500.id, 'jumlah': 10})]}):
            with self.assertRaisesRegex(UserError, 'Mulai Periksa'):
                kunjungan.write(vals)
        with self.assertRaisesRegex(UserError, 'Mulai Periksa'):
            self._kunjungan(self.ayah, self.layanan_umum, subjektif='Diisi saat pendaftaran')
        # Data pendaftaran tetap dapat diubah selama antre.
        kunjungan.write({'pemeriksa_id': self.dokter.id, 'jenis_pembayaran': 'bpjs'})
        self.assertEqual(kunjungan.pemeriksa_id, self.dokter)
        kunjungan.action_mulai_periksa()
        self.assertTrue(kunjungan.bisa_dikoreksi)
        self._isi_soap(kunjungan, tfu=24, tindakan_ids=[(0, 0, {'layanan_id': self.layanan_hb.id})])
        self.assertEqual(kunjungan.tfu, 24)
        self.assertEqual(len(kunjungan.tindakan_ids), 1)

    def test_29_tindakan_tidak_boleh_sama_dengan_layanan_utama(self):
        kunjungan = self._kunjungan(self.ibu, self.layanan_anc)
        kunjungan.action_mulai_periksa()
        with self.assertRaisesRegex(ValidationError, 'layanan utama'), self.env.cr.savepoint():
            kunjungan.write({'tindakan_ids': [(0, 0, {'layanan_id': self.layanan_anc.id})]})
        self.env.invalidate_all()
        self.assertFalse(kunjungan.tindakan_ids, 'Baris tindakan ganda tidak tersimpan')
        kunjungan.write({'tindakan_ids': [(0, 0, {'layanan_id': self.layanan_hb.id})]})
        self.assertEqual(kunjungan.total_tagihan, self.layanan_anc.tarif + self.layanan_hb.tarif)
        # Mengganti layanan utama menjadi layanan yang sudah ada di tindakan juga ditolak.
        with self.assertRaisesRegex(ValidationError, 'layanan utama'), self.env.cr.savepoint():
            kunjungan.layanan_id = self.layanan_hb

    def test_30_tindakan_hanya_penunjang_atau_kategori_sama(self):
        anc = self._kunjungan(self.ibu, self.layanan_anc)
        anc.action_mulai_periksa()
        with self.assertRaisesRegex(ValidationError, 'kunjungan terpisah'), self.env.cr.savepoint():
            anc.write({'tindakan_ids': [(0, 0, {'layanan_id': self.layanan_kb.id})]})
        self.env.invalidate_all()
        self.assertFalse(anc.tindakan_ids, 'Layanan program lain tidak tersimpan sebagai tindakan')
        usg = self.env.ref('klinik_ananda.layanan_usg')
        konseling = self.env.ref('klinik_ananda.layanan_konseling')
        anc.write({'tindakan_ids': [(0, 0, {'layanan_id': self.layanan_hb.id}),
                                    (0, 0, {'layanan_id': usg.id}),
                                    (0, 0, {'layanan_id': konseling.id})]})
        self.assertEqual(len(anc.tindakan_ids), 3, 'Layanan penunjang boleh pada kunjungan apa pun')
        # Tindakan dari program yang sama dengan layanan utama tetap boleh.
        kb = self._kunjungan(self.ibu, self.layanan_kb)
        kb.action_mulai_periksa()
        implan = self.env.ref('klinik_ananda.layanan_pasang_implant')
        kb.write({'tindakan_ids': [(0, 0, {'layanan_id': implan.id})]})
        self.assertEqual(kb.tindakan_ids.layanan_id, implan)
        # Mengganti layanan utama sehingga tindakan menjadi program lain juga ditolak.
        with self.assertRaisesRegex(ValidationError, 'kunjungan terpisah'), self.env.cr.savepoint():
            kb.layanan_id = self.layanan_umum


    def test_31_kb_ditolak_untuk_anak(self):
        def pasien(nama, tanggal_lahir):
            return self.env['res.partner'].create({
                'name': nama, 'is_patient': True, 'jenis_kelamin': 'P', 'tanggal_lahir': tanggal_lahir})

        bayi = pasien('By. Ny. Siti Aminah', self.today)
        with self.assertRaisesRegex(ValidationError, '15 tahun'), self.env.cr.savepoint():
            self._kunjungan(bayi, self.layanan_kb)
        with self.assertRaisesRegex(ValidationError, '15 tahun'), self.env.cr.savepoint():
            self.env['klinik.akseptor'].create({'pasien_id': bayi.id})
        # Mengganti pasien atau layanan pada kunjungan yang sudah ada juga ditolak.
        kb = self._kunjungan(self.ibu, self.layanan_kb)
        with self.assertRaisesRegex(ValidationError, '15 tahun'), self.env.cr.savepoint():
            kb.pasien_id = bayi
        self.env.invalidate_all()
        umum = self._kunjungan(bayi, self.layanan_umum)
        with self.assertRaisesRegex(ValidationError, '15 tahun'), self.env.cr.savepoint():
            umum.layanan_id = self.layanan_kb
        self.env.invalidate_all()
        # Batas: tepat 15 tahun pada hari kunjungan diterima, kurang satu hari ditolak.
        batas = self.today - relativedelta(years=15)
        self.assertTrue(self._kunjungan(pasien('Remaja Lima Belas', batas), self.layanan_kb))
        with self.assertRaisesRegex(ValidationError, '15 tahun'), self.env.cr.savepoint():
            self._kunjungan(pasien('Remaja Kurang Sehari', batas + relativedelta(days=1)), self.layanan_kb)

    def test_32_faktor_risiko_permenkes_21(self):
        hpht = self.today - timedelta(weeks=10)

        def pasien(umur):
            return self.env['res.partner'].create({
                'name': f'Ibu {umur} Tahun', 'is_patient': True, 'jenis_kelamin': 'P',
                'tanggal_lahir': hpht - relativedelta(years=umur)})

        def kartu(ibu, **vals):
            return self.env['klinik.kehamilan'].create({'pasien_id': ibu.id, 'hpht': hpht, **vals})

        # Usia pada HPHT: 16 tahun atau kurang dan 35 tahun atau lebih.
        for umur, berisiko in ((16, True), (17, False), (34, False), (35, True)):
            self.assertEqual(kartu(pasien(umur)).risiko_tinggi, berisiko, f'{umur} tahun')
        kehamilan = kartu(pasien(25), gravida=4, para=3)
        self.assertFalse(kehamilan.risiko_tinggi, 'Bersalin 3 kali belum berisiko, berapa pun gravidanya')
        kehamilan.para = 4
        self.assertIn('4 kali', kehamilan.faktor_risiko_otomatis)
        kehamilan.write({'para': 1, 'abortus': 1})
        self.assertIn('keguguran', kehamilan.faktor_risiko_otomatis)
        kehamilan.abortus = 0
        # Jarak dari persalinan terakhir: 2 tahun atau kurang, atau lebih dari 10 tahun.
        dua, sepuluh, hari = relativedelta(years=2), relativedelta(years=10), relativedelta(days=1)
        for terakhir, berisiko in ((hpht - dua, True), (hpht - dua - hari, False),
                                   (hpht - sepuluh, False), (hpht - sepuluh - hari, True)):
            kehamilan.tanggal_persalinan_terakhir = terakhir
            self.assertEqual(kehamilan.risiko_tinggi, berisiko, f'persalinan terakhir {terakhir}')
        kehamilan.tanggal_persalinan_terakhir = False
        with self.assertRaisesRegex(ValidationError, 'sebelum HPHT'), self.env.cr.savepoint():
            kehamilan.tanggal_persalinan_terakhir = hpht
        self.env.invalidate_all()
        for name in ('hamil_pertama_lama', 'riwayat_sesar', 'riwayat_vakum_forsep', 'riwayat_perdarahan_nifas',
                     'kehamilan_ganda', 'kelainan_letak', 'kelainan_besar_janin', 'hipertensi'):
            kehamilan[name] = True
            self.assertEqual(kehamilan.faktor_risiko_otomatis, kehamilan._fields[name].string)
            self.assertTrue(kehamilan.risiko_tinggi)
            kehamilan[name] = False
            self.assertFalse(kehamilan.risiko_tinggi)
        # Lebih dari 40 minggu dinilai dari tanggal kunjungan ANC.
        kehamilan.hpht = self.today - timedelta(days=280)
        self._kunjungan(kehamilan.pasien_id, self.layanan_anc)
        self.assertFalse(kehamilan.risiko_tinggi, 'Tepat 40 minggu')
        kehamilan.hpht = self.today - timedelta(days=281)
        self.assertEqual(kehamilan.faktor_risiko_otomatis, 'Kehamilan lebih dari 40 minggu')

    def test_33_penapisan_ibu_bersalin(self):
        butir = [name for name in self.env['klinik.kunjungan']._fields
                 if name.startswith('penapisan_') and name not in ('penapisan_dilakukan', 'penapisan_hasil')]
        self.assertEqual(len(butir), 24)
        kunjungan = self._kunjungan(self.ibu, self.layanan_persalinan).with_user(self.user_bidan)
        self.assertEqual(kunjungan.penapisan_hasil, 'belum')
        with self.assertRaisesRegex(UserError, 'Mulai Periksa'):
            kunjungan.penapisan_sesar = True
        kunjungan.action_mulai_periksa()
        kunjungan.penapisan_dilakukan = True
        self.assertEqual(kunjungan.penapisan_hasil, 'normal')
        for name in butir:
            kunjungan[name] = True
            self.assertEqual(kunjungan.penapisan_hasil, 'rujuk', name)
            kunjungan[name] = False
        self.assertTrue(kunjungan.waktu_input_klinis, 'Penapisan adalah data klinis')
        with self.assertRaises(AccessError):
            kunjungan.with_user(self.user_admin).read(['penapisan_sesar'])
        self._isi_soap(kunjungan, waktu_lahir=fields.Datetime.now(), jenis_persalinan='spontan')
        kunjungan.action_selesai()
        kunjungan.penapisan_perdarahan = True
        log = kunjungan.koreksi_ids
        self.assertEqual((log.field, log.nilai_lama, log.nilai_baru), ('2. Perdarahan pervaginam', 'Tidak', 'Ya'))
        kunjungan.sudo().waktu_input_klinis = fields.Datetime.now() - timedelta(hours=49)
        with self.assertRaisesRegex(UserError, '2 x 24 jam'):
            kunjungan.penapisan_perdarahan = False

    def test_34_bpjs_hanya_untuk_persalinan(self):
        pasien = self.env['res.partner'].create({
            'name': 'Ibu BPJS', 'is_patient': True, 'jenis_kelamin': 'P', 'tanggal_lahir': '1996-01-01',
            'jenis_pembayaran': 'bpjs', 'no_bpjs': '0001234567891'})
        kunjungan = self._kunjungan(pasien, self.layanan_kb)
        self.assertEqual(kunjungan.jenis_pembayaran, 'umum')
        kunjungan.layanan_id = self.layanan_persalinan
        self.assertEqual(kunjungan.jenis_pembayaran, 'bpjs')
        kunjungan.layanan_id = self.layanan_umum
        self.assertEqual(kunjungan.jenis_pembayaran, 'umum')
        kunjungan.jenis_pembayaran = 'bpjs'
        self.assertEqual(kunjungan.status_bayar, 'bpjs', 'Petugas tetap dapat memilih BPJS')
        self.assertEqual(self._kunjungan(self.ibu, self.layanan_persalinan).jenis_pembayaran, 'umum')
