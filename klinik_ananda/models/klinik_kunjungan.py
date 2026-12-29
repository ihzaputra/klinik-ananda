from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command

MEDIS = 'klinik_ananda.group_klinik_medis'

# Permenkes 24/2022 Pasal 30 ayat (6): perbaikan data paling lama 2 x 24 jam sejak data diinput.
BATAS_KOREKSI = timedelta(hours=48)

# Butir lembar penapisan ibu bersalin yang dipakai klinik, sesuai urutan pada lembarnya.
FIELD_PENAPISAN = (
    'penapisan_sesar', 'penapisan_perdarahan', 'penapisan_kurang_bulan',
    'penapisan_mekonium', 'penapisan_ketuban_lama', 'penapisan_ketuban_kurang_bulan',
    'penapisan_ikterus', 'penapisan_anemia', 'penapisan_infeksi',
    'penapisan_preeklampsia', 'penapisan_tfu', 'penapisan_gawat_janin',
    'penapisan_kepala', 'penapisan_presentasi', 'penapisan_majemuk',
    'penapisan_gemeli', 'penapisan_tali_pusat', 'penapisan_syok',
    'penapisan_tki', 'penapisan_pelayaran', 'penapisan_tato',
    'penapisan_hiv', 'penapisan_pms', 'penapisan_anak_mahal',
)
# Isi klinis yang masih boleh dikoreksi selama batas waktu koreksi.
FIELD_KOREKSI = {
    'subjektif', 'objektif', 'pemeriksaan_penunjang', 'assessment', 'plan', 'diagnosa_ids',
    'berat_badan', 'tinggi_badan', 'tekanan_sistolik', 'tekanan_diastolik', 'suhu', 'nadi',
    'respirasi', 'lila', 'tanggal_kembali', 'tfu', 'djj', 'presentasi',
    'waktu_lahir', 'jenis_persalinan', 'bayi_jenis_kelamin', 'bayi_berat_lahir',
    'bayi_panjang_lahir', 'apgar_1', 'apgar_5', 'penapisan_dilakukan', *FIELD_PENAPISAN,
}
# Data yang tidak boleh berubah setelah kunjungan selesai (memengaruhi tagihan, stok, kartu).
FIELD_TERKUNCI = {
    'pasien_id', 'layanan_id', 'pemeriksa_id', 'tanggal', 'kehamilan_id', 'akseptor_id',
    'metode_kb_id', 'imunisasi_ids', 'tindakan_ids', 'resep_line_ids',
}
# Kategori layanan penunjang yang boleh ditambahkan sebagai tindakan pada kunjungan apa pun.
# Layanan program (ANC, KB, imunisasi, persalinan, dll.) hanya boleh pada kunjungan berkategori sama.
KATEGORI_PENUNJANG = ('lab', 'usg', 'konseling')
# Isi pemeriksaan yang baru boleh diisi setelah tombol Mulai Periksa (bukan saat masih antre).
FIELD_PEMERIKSAAN = FIELD_KOREKSI | {'metode_kb_id', 'imunisasi_ids', 'tindakan_ids', 'resep_line_ids'}


class KlinikKunjungan(models.Model):
    """Kunjungan pasien: pendaftaran, antrean, pemeriksaan SOAP dan tagihan."""
    _name = 'klinik.kunjungan'
    _description = 'Kunjungan Pasien'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'tanggal desc, no_antrean desc, id desc'

    name = fields.Char('No. Kunjungan', readonly=True, copy=False, default='Baru')
    tanggal = fields.Datetime('Waktu Daftar', required=True, default=fields.Datetime.now, index=True)
    tanggal_kunjungan = fields.Date('Tanggal Kunjungan', compute='_compute_tanggal_kunjungan',
                                    store=True, index=True)
    no_antrean = fields.Integer('No. Antrean', readonly=True, copy=False)
    state = fields.Selection([
        ('antre', 'Menunggu'),
        ('periksa', 'Diperiksa'),
        ('selesai', 'Selesai'),
        ('batal', 'Batal'),
    ], string='Status', default='antre', required=True, tracking=True, copy=False)

    pasien_id = fields.Many2one('res.partner', 'Pasien', required=True, index=True, ondelete='restrict',
                                domain=[('is_patient', '=', True)], tracking=True)
    no_rm = fields.Char(related='pasien_id.no_rm', string='No. RM')
    umur = fields.Char(related='pasien_id.umur')
    jenis_kelamin = fields.Selection(related='pasien_id.jenis_kelamin')
    alergi = fields.Text(related='pasien_id.alergi', string='Alergi')
    layanan_id = fields.Many2one('klinik.layanan', 'Layanan', required=True, ondelete='restrict',
                                 tracking=True)
    kategori = fields.Selection(related='layanan_id.kategori', store=True)
    pemeriksa_id = fields.Many2one('hr.employee', 'Pemeriksa (Bidan/Dokter)', tracking=True,
                                   domain=[('is_tenaga_medis', '=', True)])
    jenis_pembayaran = fields.Selection(
        [('umum', 'Umum'), ('bpjs', 'BPJS')], string='Pembayaran', required=True,
        compute='_compute_jenis_pembayaran', store=True, readonly=False, precompute=True)
    waktu_mulai_periksa = fields.Datetime('Mulai Diperiksa', readonly=True, copy=False)
    waktu_selesai = fields.Datetime('Selesai Diperiksa', readonly=True, copy=False)
    waktu_input_klinis = fields.Datetime('Data Klinis Diinput', readonly=True, copy=False,
                                         help='Waktu isi klinis pertama kali diinput; awal batas koreksi.')
    batas_koreksi = fields.Datetime('Batas Koreksi', compute='_compute_bisa_dikoreksi')
    bisa_dikoreksi = fields.Boolean('Dapat Dikoreksi', compute='_compute_bisa_dikoreksi',
                                    help='Isi klinis dapat diisi selama pemeriksaan dan dikoreksi '
                                         'paling lama 2 x 24 jam sejak data klinis diinput.')
    koreksi_ids = fields.One2many('klinik.koreksi.rm', 'kunjungan_id', 'Riwayat Koreksi', readonly=True,
                                  groups=MEDIS)
    lama_tunggu = fields.Float('Lama Tunggu (menit)', compute='_compute_durasi', store=True,
                               aggregator='avg')
    lama_periksa = fields.Float('Lama Periksa (menit)', compute='_compute_durasi', store=True,
                                aggregator='avg')

    # Tanda vital (bagian O pada SOAP)
    berat_badan = fields.Float('BB (kg)', digits=(5, 2))
    tinggi_badan = fields.Float('TB (cm)', digits=(5, 1))
    imt = fields.Float('IMT', compute='_compute_imt', digits=(4, 1))
    tekanan_sistolik = fields.Integer('TD Sistolik (mmHg)')
    tekanan_diastolik = fields.Integer('TD Diastolik (mmHg)')
    suhu = fields.Float('Suhu (°C)', digits=(3, 1))
    nadi = fields.Integer('Nadi (x/menit)')
    respirasi = fields.Integer('Respirasi (x/menit)')
    lila = fields.Float('LILA (cm)', digits=(3, 1))

    # SOAP: isi klinis hanya dapat dibaca tenaga medis
    subjektif = fields.Text('S - Subjektif', groups=MEDIS,
                            help='Anamnesis: keluhan utama dan riwayat yang disampaikan pasien.')
    objektif = fields.Text('O - Objektif', groups=MEDIS,
                           help='Hasil pemeriksaan fisik oleh bidan/dokter.')
    pemeriksaan_penunjang = fields.Text('Pemeriksaan Penunjang', groups=MEDIS,
                                        help='Hasil laboratorium/USG.')
    assessment = fields.Text('A - Analisa', groups=MEDIS)
    diagnosa_ids = fields.Many2many('klinik.diagnosa', string='Diagnosis (ICD-10)', groups=MEDIS)
    plan = fields.Text('P - Penatalaksanaan', groups=MEDIS)
    tanggal_kembali = fields.Date('Tanggal Kembali', compute='_compute_tanggal_kembali',
                                  store=True, readonly=False, tracking=True)

    # ANC
    kehamilan_id = fields.Many2one('klinik.kehamilan', 'Kehamilan (Status ANC)', index='btree_not_null',
                                   compute='_compute_kartu', store=True, readonly=False)
    usia_kehamilan_minggu = fields.Integer('Usia Kehamilan (minggu)', compute='_compute_anc', store=True)
    anc_ke = fields.Integer('Kunjungan ANC ke-', compute='_compute_anc', store=True)
    tfu = fields.Float('TFU (cm)', digits=(4, 1))
    djj = fields.Integer('DJJ (x/menit)')
    presentasi = fields.Selection([
        ('kepala', 'Kepala'), ('bokong', 'Bokong/Sungsang'), ('lintang', 'Lintang'),
        ('belum', 'Belum teraba'),
    ], string='Presentasi Janin')

    # KB
    akseptor_id = fields.Many2one('klinik.akseptor', 'Kartu Akseptor', index='btree_not_null',
                                  compute='_compute_kartu', store=True, readonly=False)
    metode_kb_id = fields.Many2one('klinik.metode.kb', 'Metode KB')

    # Imunisasi
    imunisasi_ids = fields.One2many('klinik.imunisasi', 'kunjungan_id', 'Imunisasi Diberikan')
    imunisasi_berikutnya_id = fields.Many2one(related='pasien_id.imunisasi_berikutnya_id')
    tanggal_imunisasi_berikutnya = fields.Date(related='pasien_id.tanggal_imunisasi_berikutnya')

    # Penapisan ibu bersalin: satu butir "Ya" berarti ibu perlu dirujuk.
    penapisan_dilakukan = fields.Boolean('Penapisan sudah dilakukan', groups=MEDIS)
    penapisan_hasil = fields.Selection([
        ('belum', 'Belum dilakukan'), ('normal', 'Tidak ada penyulit'), ('rujuk', 'Perlu dirujuk'),
    ], string='Hasil Penapisan', compute='_compute_penapisan_hasil', groups=MEDIS)
    penapisan_sesar = fields.Boolean('1. Riwayat bedah sesar', groups=MEDIS)
    penapisan_perdarahan = fields.Boolean('2. Perdarahan pervaginam', groups=MEDIS)
    penapisan_kurang_bulan = fields.Boolean('3. Kehamilan kurang bulan', groups=MEDIS)
    penapisan_mekonium = fields.Boolean('4. Ketuban pecah dengan mekonium kental', groups=MEDIS)
    penapisan_ketuban_lama = fields.Boolean('5. Ketuban pecah lama (lebih dari 24 jam)', groups=MEDIS)
    penapisan_ketuban_kurang_bulan = fields.Boolean('6. Ketuban pecah pada kehamilan kurang bulan', groups=MEDIS)
    penapisan_ikterus = fields.Boolean('7. Ikterus', groups=MEDIS)
    penapisan_anemia = fields.Boolean('8. Anemia berat', groups=MEDIS)
    penapisan_infeksi = fields.Boolean('9. Tanda/gejala infeksi', groups=MEDIS)
    penapisan_preeklampsia = fields.Boolean('10. Preeklampsia/hipertensi dalam kehamilan', groups=MEDIS)
    penapisan_tfu = fields.Boolean('11. Tinggi fundus uteri 40 cm atau lebih', groups=MEDIS)
    penapisan_gawat_janin = fields.Boolean('12. Gawat janin', groups=MEDIS)
    penapisan_kepala = fields.Boolean('13. Primipara fase aktif dengan kepala janin masih 5/5', groups=MEDIS)
    penapisan_presentasi = fields.Boolean('14. Presentasi bukan belakang kepala', groups=MEDIS)
    penapisan_majemuk = fields.Boolean('15. Presentasi majemuk', groups=MEDIS)
    penapisan_gemeli = fields.Boolean('16. Kehamilan gemeli', groups=MEDIS)
    penapisan_tali_pusat = fields.Boolean('17. Tali pusat menumbung', groups=MEDIS)
    penapisan_syok = fields.Boolean('18. Syok', groups=MEDIS)
    penapisan_tki = fields.Boolean('19. Bumil TKI', groups=MEDIS)
    penapisan_pelayaran = fields.Boolean('20. Bumil suami pelayaran', groups=MEDIS)
    penapisan_tato = fields.Boolean('21. Suami/bumil bertato', groups=MEDIS)
    penapisan_hiv = fields.Boolean('22. HIV/AIDS', groups=MEDIS)
    penapisan_pms = fields.Boolean('23. PMS', groups=MEDIS)
    penapisan_anak_mahal = fields.Boolean('24. Anak mahal', groups=MEDIS)

    # Persalinan
    waktu_lahir = fields.Datetime('Waktu Lahir')
    jenis_persalinan = fields.Selection([
        ('spontan', 'Spontan'), ('ve', 'Vakum Ekstraksi'), ('rujuk_sc', 'Dirujuk (SC)'),
    ], string='Jenis Persalinan')
    bayi_jenis_kelamin = fields.Selection([('L', 'Laki-laki'), ('P', 'Perempuan')],
                                          string='Jenis Kelamin Bayi')
    bayi_berat_lahir = fields.Integer('Berat Lahir (gram)')
    bayi_panjang_lahir = fields.Float('Panjang Lahir (cm)', digits=(3, 1))
    apgar_1 = fields.Integer('APGAR 1 menit')
    apgar_5 = fields.Integer('APGAR 5 menit')
    bayi_id = fields.Many2one('res.partner', 'Data Bayi', readonly=True, copy=False)

    # Tindakan, resep, tagihan
    tindakan_ids = fields.One2many('klinik.kunjungan.tindakan', 'kunjungan_id', 'Tindakan/Layanan Tambahan')
    resep_line_ids = fields.One2many('klinik.resep.line', 'kunjungan_id', 'Resep Obat')
    resep_id = fields.Many2one('klinik.resep', 'Resep', compute='_compute_resep_id')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    total_tagihan = fields.Monetary('Total Tagihan', compute='_compute_total_tagihan', store=True)
    invoice_id = fields.Many2one('account.move', 'Faktur', readonly=True, copy=False)
    status_bayar = fields.Selection([
        ('belum', 'Belum Ditagih'), ('ditagih', 'Belum Lunas'), ('lunas', 'Lunas'), ('bpjs', 'BPJS'),
    ], string='Status Bayar', compute='_compute_status_bayar', store=True)

    _nilai_tanda_vital = models.Constraint(
        'CHECK (apgar_1 BETWEEN 0 AND 10 AND apgar_5 BETWEEN 0 AND 10)',
        'Nilai APGAR harus di antara 0 dan 10.')
    _antrean_uniq = models.Constraint(
        'unique (company_id, tanggal_kunjungan, no_antrean)',
        'Nomor antrean sudah digunakan pada tanggal yang sama.')

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------
    @api.depends('tanggal')
    def _compute_tanggal_kunjungan(self):
        for rec in self:
            rec.tanggal_kunjungan = fields.Datetime.context_timestamp(rec, rec.tanggal).date() if rec.tanggal else False

    @api.depends('pasien_id', 'layanan_id.kategori')
    def _compute_jenis_pembayaran(self):
        # Di klinik ini BPJS hanya dipakai untuk persalinan; petugas tetap dapat mengubahnya.
        for rec in self:
            bpjs = rec.layanan_id.kategori == 'persalinan' and rec.pasien_id.jenis_pembayaran == 'bpjs'
            rec.jenis_pembayaran = 'bpjs' if bpjs else 'umum'

    @api.depends('penapisan_dilakukan', *FIELD_PENAPISAN)
    def _compute_penapisan_hasil(self):
        for rec in self:
            if any(rec[name] for name in FIELD_PENAPISAN):
                rec.penapisan_hasil = 'rujuk'
            else:
                rec.penapisan_hasil = 'normal' if rec.penapisan_dilakukan else 'belum'

    @api.depends('tanggal', 'waktu_mulai_periksa', 'waktu_selesai')
    def _compute_durasi(self):
        for rec in self:
            rec.lama_tunggu = ((rec.waktu_mulai_periksa - rec.tanggal).total_seconds() / 60
                               if rec.waktu_mulai_periksa and rec.tanggal else 0.0)
            rec.lama_periksa = ((rec.waktu_selesai - rec.waktu_mulai_periksa).total_seconds() / 60
                                if rec.waktu_selesai and rec.waktu_mulai_periksa else 0.0)

    @api.depends('state', 'waktu_input_klinis', 'waktu_selesai')
    def _compute_bisa_dikoreksi(self):
        now = fields.Datetime.now()
        for rec in self:
            awal = rec.waktu_input_klinis or rec.waktu_selesai
            rec.batas_koreksi = awal + BATAS_KOREKSI if awal else False
            rec.bisa_dikoreksi = rec.state == 'periksa' or (
                rec.state == 'selesai' and bool(awal) and now <= rec.batas_koreksi)

    @api.depends('berat_badan', 'tinggi_badan')
    def _compute_imt(self):
        for rec in self:
            tb_m = rec.tinggi_badan / 100
            rec.imt = rec.berat_badan / (tb_m * tb_m) if rec.berat_badan and tb_m else 0.0

    @api.depends('pasien_id', 'kategori')
    def _compute_kartu(self):
        """Menautkan otomatis kartu ANC/akseptor yang aktif milik pasien."""
        for rec in self:
            if rec.kategori in ('anc', 'persalinan', 'nifas') and not rec.kehamilan_id:
                rec.kehamilan_id = self.env['klinik.kehamilan'].search([
                    ('pasien_id', '=', rec.pasien_id.id), ('state', '=', 'hamil')], limit=1)
            elif rec.kehamilan_id and rec.kehamilan_id.pasien_id != rec.pasien_id:
                rec.kehamilan_id = False
            if rec.kategori == 'kb' and not rec.akseptor_id:
                rec.akseptor_id = self.env['klinik.akseptor'].search(
                    [('pasien_id', '=', rec.pasien_id.id)], limit=1)
            elif rec.akseptor_id and rec.akseptor_id.pasien_id != rec.pasien_id:
                rec.akseptor_id = False

    @api.depends('kehamilan_id.hpht', 'tanggal_kunjungan', 'state', 'kehamilan_id.kunjungan_ids.state')
    def _compute_anc(self):
        for rec in self:
            rec.usia_kehamilan_minggu = 0
            rec.anc_ke = 0
            if rec.kehamilan_id and rec.tanggal_kunjungan and rec.kategori == 'anc':
                rec.usia_kehamilan_minggu = (rec.tanggal_kunjungan - rec.kehamilan_id.hpht).days // 7
                sebelumnya = rec.kehamilan_id.kunjungan_ids.filtered(
                    lambda k: k.kategori == 'anc' and k.state != 'batal'
                    and (k.tanggal, k.id) <= (rec.tanggal, rec.id or 0))
                rec.anc_ke = len(sebelumnya) or 1

    @api.depends('metode_kb_id', 'tanggal_kunjungan')
    def _compute_tanggal_kembali(self):
        for rec in self:
            interval = rec.metode_kb_id.interval_kembali_hari
            if rec.kategori == 'kb' and interval and rec.tanggal_kunjungan:
                rec.tanggal_kembali = fields.Date.add(rec.tanggal_kunjungan, days=interval)
            else:
                rec.tanggal_kembali = rec.tanggal_kembali

    def _compute_resep_id(self):
        reseps = self.env['klinik.resep'].search([('kunjungan_id', 'in', self.ids)])
        for rec in self:
            rec.resep_id = reseps.filtered(lambda r: r.kunjungan_id == rec)[:1]

    @api.depends('layanan_id.tarif', 'tindakan_ids.subtotal', 'resep_line_ids.subtotal',
                 'resep_line_ids.resep_id.state')
    def _compute_total_tagihan(self):
        for rec in self:
            obat = rec.resep_line_ids.filtered(lambda l: l.resep_id.state != 'batal')
            rec.total_tagihan = (rec.layanan_id.tarif + sum(rec.tindakan_ids.mapped('subtotal'))
                                 + sum(obat.mapped('subtotal')))

    @api.depends('jenis_pembayaran', 'invoice_id', 'invoice_id.payment_state', 'invoice_id.state')
    def _compute_status_bayar(self):
        for rec in self:
            if rec.jenis_pembayaran == 'bpjs':
                rec.status_bayar = 'bpjs'
            elif not rec.invoice_id or rec.invoice_id.state == 'cancel':
                rec.status_bayar = 'belum'
            elif rec.invoice_id.payment_state in ('paid', 'in_payment'):
                rec.status_bayar = 'lunas'
            else:
                rec.status_bayar = 'ditagih'

    # ------------------------------------------------------------------
    # Constraint
    # ------------------------------------------------------------------
    @api.constrains('berat_badan', 'tinggi_badan', 'tekanan_sistolik', 'tekanan_diastolik',
                    'suhu', 'nadi', 'respirasi')
    def _check_tanda_vital(self):
        batas = {
            'berat_badan': (0.3, 300, 'Berat badan'), 'tinggi_badan': (20, 250, 'Tinggi badan'),
            'tekanan_sistolik': (50, 260, 'Tekanan darah sistolik'),
            'tekanan_diastolik': (30, 160, 'Tekanan darah diastolik'),
            'suhu': (30, 45, 'Suhu tubuh'), 'nadi': (30, 220, 'Nadi'), 'respirasi': (5, 80, 'Respirasi'),
        }
        for rec in self:
            for field, (minimum, maksimum, label) in batas.items():
                nilai = rec[field]
                if nilai and not minimum <= nilai <= maksimum:
                    raise ValidationError(f'{label} di luar batas wajar ({minimum}-{maksimum}): {nilai}.')
            if rec.tekanan_sistolik and rec.tekanan_diastolik and rec.tekanan_diastolik >= rec.tekanan_sistolik:
                raise ValidationError('Tekanan diastolik harus lebih kecil dari tekanan sistolik.')

    @api.constrains('layanan_id')
    def _check_layanan_tambahan(self):
        self.tindakan_ids._check_layanan_tambahan()

    @api.constrains('layanan_id', 'pasien_id', 'tanggal')
    def _check_usia_kb(self):
        for rec in self:
            if rec.kategori == 'kb':
                rec.pasien_id._check_usia_kb(rec.tanggal_kunjungan)

    @api.constrains('tanggal_kembali', 'tanggal_kunjungan')
    def _check_tanggal_kembali(self):
        for rec in self:
            if rec.tanggal_kembali and rec.tanggal_kunjungan and rec.tanggal_kembali <= rec.tanggal_kunjungan:
                raise ValidationError('Tanggal kembali harus setelah tanggal kunjungan.')

    # ------------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('state', 'antre') == 'antre' and FIELD_PEMERIKSAAN.intersection(vals):
                raise UserError('Isi pemeriksaan baru dapat diisi setelah menekan Mulai Periksa.')
            if vals.get('name', 'Baru') == 'Baru':
                vals['name'] = self.env['ir.sequence'].next_by_code('klinik.kunjungan') or 'Baru'
            if FIELD_KOREKSI.intersection(vals) and not vals.get('waktu_input_klinis'):
                vals['waktu_input_klinis'] = fields.Datetime.now()
        records = super().create(vals_list)
        for rec in records:
            rec.no_antrean = rec._nomor_antrean_berikutnya()
        return records

    def _nomor_antrean_berikutnya(self):
        """Nomor antrean harian dimulai dari 1 setiap hari."""
        self.ensure_one()
        self.flush_model(['tanggal_kunjungan', 'no_antrean', 'company_id'])
        # Kunci transaksi per klinik dan tanggal agar dua pendaftaran bersamaan tidak
        # membaca nomor terbesar yang sama; indeks unik menjadi pengaman terakhir.
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s, %s)",
                            (self.company_id.id, self.tanggal_kunjungan.toordinal()))
        self.env.cr.execute(
            "SELECT COALESCE(MAX(no_antrean), 0) FROM klinik_kunjungan "
            "WHERE tanggal_kunjungan = %s AND company_id = %s AND id != %s",
            (self.tanggal_kunjungan, self.company_id.id, self.id))
        return self.env.cr.fetchone()[0] + 1

    def write(self, vals):
        terkunci = FIELD_TERKUNCI.intersection(vals)
        koreksi = FIELD_KOREKSI.intersection(vals)
        pemeriksaan = FIELD_PEMERIKSAAN.intersection(vals)
        for rec in self:
            if rec.state == 'antre' and pemeriksaan and vals.get('state', 'antre') == 'antre':
                raise UserError(f'Kunjungan {rec.name} masih menunggu. Isi pemeriksaan baru dapat diisi '
                                'setelah menekan Mulai Periksa.')
            if rec.state == 'batal' and (terkunci or koreksi):
                raise UserError(f'Kunjungan {rec.name} sudah dibatalkan dan tidak dapat diubah.')
            if rec.state == 'selesai' and terkunci:
                raise UserError(f'Data layanan, pemeriksa, tindakan, resep dan imunisasi pada kunjungan '
                                f'{rec.name} tidak dapat diubah setelah pemeriksaan selesai.')
            if rec.state == 'selesai' and koreksi and not rec.bisa_dikoreksi:
                raise UserError(f'Rekam medis kunjungan {rec.name} sudah melewati batas koreksi 2 x 24 jam '
                                'sejak data diinput (Permenkes 24/2022 Pasal 30). '
                                'Tambahkan catatan pada kunjungan berikutnya.')
        dikoreksi = self.filtered(lambda r: r.state == 'selesai') if koreksi else self.browse()
        nilai_lama = {rec.id: {name: rec._nilai_teks(name) for name in koreksi} for rec in dikoreksi}
        res = super().write(vals)
        if koreksi:
            belum_input = self.filtered(lambda r: not r.waktu_input_klinis)
            if belum_input:
                super(KlinikKunjungan, belum_input).write({'waktu_input_klinis': fields.Datetime.now()})
        log = []
        for rec in dikoreksi:
            for name in sorted(koreksi):
                baru = rec._nilai_teks(name)
                if baru != nilai_lama[rec.id][name]:
                    log.append({'kunjungan_id': rec.id, 'field': rec._fields[name].string,
                                'nilai_lama': nilai_lama[rec.id][name], 'nilai_baru': baru})
        if log:
            self.env['klinik.koreksi.rm'].sudo().create(log)
        return res

    def _nilai_teks(self, name):
        """Nilai field dalam bentuk teks untuk riwayat koreksi rekam medis."""
        nilai = self[name]
        field = self._fields[name]
        if field.type in ('many2one', 'many2many', 'one2many'):
            return ', '.join(nilai.mapped('display_name'))
        if field.type == 'boolean':
            return 'Ya' if nilai else 'Tidak'
        if field.type == 'selection':
            return dict(field._description_selection(self.env)).get(nilai, '') if nilai else ''
        return '' if nilai is False or nilai is None else str(nilai)

    def unlink(self):
        if any(rec.state != 'antre' for rec in self):
            raise UserError('Hanya kunjungan berstatus Menunggu yang dapat dihapus; gunakan Batal.')
        return super().unlink()

    # ------------------------------------------------------------------
    # Alur kerja
    # ------------------------------------------------------------------
    def action_mulai_periksa(self):
        for rec in self:
            if rec.state != 'antre':
                raise UserError(f'Kunjungan {rec.name} tidak sedang menunggu.')
            vals = {'state': 'periksa', 'waktu_mulai_periksa': fields.Datetime.now()}
            pegawai = self.env.user.employee_id
            if not rec.pemeriksa_id and pegawai.is_tenaga_medis:
                vals['pemeriksa_id'] = pegawai.id
            rec.write(vals)

    def action_selesai(self):
        for rec in self:
            if rec.state != 'periksa':
                raise UserError(f'Kunjungan {rec.name} belum dalam proses pemeriksaan.')
            rec._validasi_pemeriksaan()
            if rec.kategori == 'kb' and not rec.akseptor_id:
                rec.akseptor_id = self.env['klinik.akseptor'].create({'pasien_id': rec.pasien_id.id})
            rec.resep_id.filtered(lambda r: r.state == 'draft').action_tulis()
            rec.write({'state': 'selesai', 'waktu_selesai': fields.Datetime.now()})

    def _validasi_pemeriksaan(self):
        self.ensure_one()
        kurang = []
        if not self.pemeriksa_id:
            kurang.append('Pemeriksa')
        if not (self.subjektif or '').strip():
            kurang.append('S - Subjektif')
        if not (self.assessment or '').strip():
            kurang.append('A - Analisa')
        if not (self.plan or '').strip():
            kurang.append('P - Penatalaksanaan')
        if self.kategori == 'anc' and not self.kehamilan_id:
            kurang.append('Kartu Status ANC (buat data kehamilan terlebih dahulu)')
        if self.kategori == 'kb' and not self.metode_kb_id:
            kurang.append('Metode KB')
        if self.kategori == 'imunisasi' and not self.imunisasi_ids:
            kurang.append('Vaksin yang diberikan')
        if self.kategori == 'persalinan' and not (self.waktu_lahir and self.jenis_persalinan):
            kurang.append('Waktu lahir dan jenis persalinan')
        if kurang:
            raise UserError('Lengkapi data pemeriksaan berikut sebelum menyelesaikan kunjungan:\n- '
                            + '\n- '.join(kurang))

    def action_batal(self):
        for rec in self:
            if rec.state == 'selesai':
                raise UserError('Kunjungan yang sudah selesai tidak dapat dibatalkan.')
            rec.resep_id.filtered(lambda r: r.state != 'diserahkan').write({'state': 'batal'})
            rec.state = 'batal'

    def action_buat_tagihan(self):
        self.ensure_one()
        if self.state != 'selesai':
            raise UserError('Tagihan hanya dapat dibuat untuk kunjungan yang sudah selesai diperiksa.')
        if self.jenis_pembayaran == 'bpjs':
            raise UserError('Pasien BPJS tidak ditagihkan langsung; kunjungan dicatat untuk klaim BPJS.')
        if self.invoice_id and self.invoice_id.state != 'cancel':
            return self.action_lihat_tagihan()
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.pasien_id.id,
            'invoice_date': self.tanggal_kunjungan,
            'invoice_origin': self.name,
            'invoice_line_ids': self._siapkan_baris_tagihan(),
        })
        invoice.action_post()
        self.invoice_id = invoice
        return self.action_lihat_tagihan()

    def _siapkan_baris_tagihan(self):
        self.ensure_one()
        lines = [Command.create({
            'product_id': self.layanan_id.product_id.id,
            'name': self.layanan_id.name,
            'quantity': 1,
            'price_unit': self.layanan_id.tarif,
            'tax_ids': [Command.clear()],
        })]
        for tindakan in self.tindakan_ids:
            lines.append(Command.create({
                'product_id': tindakan.layanan_id.product_id.id,
                'name': tindakan.layanan_id.name,
                'quantity': tindakan.jumlah,
                'price_unit': tindakan.harga,
                'tax_ids': [Command.clear()],
            }))
        for obat in self.resep_line_ids.filtered(lambda l: l.resep_id.state != 'batal'):
            lines.append(Command.create({
                'product_id': obat.product_id.id,
                'name': f'{obat.nama_obat} ({obat.signa})',
                'quantity': obat.jumlah,
                'price_unit': obat.harga_satuan,
                'tax_ids': [Command.clear()],
            }))
        return lines

    def action_lihat_tagihan(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.invoice_id.id,
            'view_mode': 'form',
        }

    def action_lihat_resep(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'klinik.resep',
            'res_id': self.resep_id.id,
            'view_mode': 'form',
        }

    def action_daftarkan_bayi(self):
        """Membuat data pasien bayi baru lahir yang tertaut ke ibu dan ayah."""
        self.ensure_one()
        if self.kategori != 'persalinan':
            raise UserError('Pendaftaran bayi hanya dari kunjungan persalinan.')
        if self.bayi_id:
            raise UserError('Bayi dari persalinan ini sudah didaftarkan.')
        if not (self.waktu_lahir and self.bayi_jenis_kelamin):
            raise UserError('Isi waktu lahir dan jenis kelamin bayi terlebih dahulu.')
        ibu = self.pasien_id
        bayi = self.env['res.partner'].create({
            'name': f'By. Ny. {ibu.name}',
            'is_patient': True,
            'tanggal_lahir': fields.Datetime.context_timestamp(self, self.waktu_lahir).date(),
            'jenis_kelamin': self.bayi_jenis_kelamin,
            'ibu_id': ibu.id,
            'ayah_id': ibu.pasangan_id.id,
            'street': ibu.street,
            'city': ibu.city,
            'phone': ibu.phone,
            'jenis_pembayaran': ibu.jenis_pembayaran,
            'golongan_darah': False,
        })
        self.bayi_id = bayi
        if self.kehamilan_id.state == 'hamil':
            self.kehamilan_id.state = 'bersalin'
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'res.partner',
            'res_id': bayi.id,
            'view_mode': 'form',
            'views': [(self.env.ref('klinik_ananda.view_klinik_pasien_form').id, 'form')],
        }


class KlinikKunjunganTindakan(models.Model):
    _name = 'klinik.kunjungan.tindakan'
    _description = 'Tindakan/Layanan Tambahan Kunjungan'

    kunjungan_id = fields.Many2one('klinik.kunjungan', required=True, ondelete='cascade', index=True)
    layanan_id = fields.Many2one('klinik.layanan', 'Tindakan/Layanan', required=True, ondelete='restrict')
    jumlah = fields.Float('Jumlah', default=1.0)
    harga = fields.Float('Harga', compute='_compute_harga', store=True, readonly=False)
    currency_id = fields.Many2one(related='kunjungan_id.currency_id')
    subtotal = fields.Monetary('Subtotal', compute='_compute_subtotal', store=True)
    catatan = fields.Char('Catatan')

    @api.constrains('layanan_id', 'kunjungan_id')
    def _check_layanan_tambahan(self):
        for rec in self:
            layanan, kunjungan = rec.layanan_id, rec.kunjungan_id
            if layanan == kunjungan.layanan_id:
                raise ValidationError(
                    f'{layanan.name} sudah menjadi layanan utama kunjungan {kunjungan.name} '
                    'dan sudah masuk tagihan; jangan ditambahkan lagi sebagai tindakan.')
            if layanan.kategori not in KATEGORI_PENUNJANG and layanan.kategori != kunjungan.kategori:
                raise ValidationError(
                    f'{layanan.name} tidak dapat ditambahkan sebagai tindakan pada kunjungan '
                    f'{kunjungan.layanan_id.name}. Daftarkan sebagai kunjungan terpisah agar datanya '
                    'tercatat pada kartu dan laporan yang sesuai.')

    @api.depends('layanan_id')
    def _compute_harga(self):
        for rec in self:
            rec.harga = rec.layanan_id.tarif

    @api.depends('jumlah', 'harga')
    def _compute_subtotal(self):
        for rec in self:
            rec.subtotal = rec.jumlah * rec.harga


class KlinikKoreksiRm(models.Model):
    """Jejak audit koreksi isi klinis rekam medis setelah pemeriksaan selesai."""
    _name = 'klinik.koreksi.rm'
    _description = 'Riwayat Koreksi Rekam Medis'
    _order = 'waktu desc, id desc'

    kunjungan_id = fields.Many2one('klinik.kunjungan', 'Kunjungan', required=True, ondelete='cascade',
                                   index=True)
    waktu = fields.Datetime('Waktu Koreksi', required=True, default=fields.Datetime.now, readonly=True)
    user_id = fields.Many2one('res.users', 'Dikoreksi oleh', required=True,
                              default=lambda self: self.env.user, readonly=True)
    field = fields.Char('Data', required=True, readonly=True)
    nilai_lama = fields.Text('Nilai Lama', readonly=True)
    nilai_baru = fields.Text('Nilai Baru', readonly=True)
