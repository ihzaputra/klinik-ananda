from odoo import api, fields, models


class KlinikMetodeKb(models.Model):
    _name = 'klinik.metode.kb'
    _description = 'Metode Kontrasepsi (KB)'
    _order = 'sequence, id'

    name = fields.Char('Metode', required=True)
    kode = fields.Char('Kode', required=True)
    sequence = fields.Integer(default=10)
    jangka = fields.Selection([('pendek', 'Jangka Pendek'), ('panjang', 'Jangka Panjang (MKJP)')],
                              string='Jangka Waktu', default='pendek')
    interval_kembali_hari = fields.Integer(
        'Masa Efektif / Interval Kembali (hari)',
        help='Dipakai untuk menghitung tanggal kembali otomatis pada kunjungan KB: '
             'pil dan suntik 1 bulan tiap 4 minggu, suntik 3 bulan tiap 12 minggu, '
             'implan 3 tahun, IUD tembaga sampai 10 tahun.')
    product_id = fields.Many2one('product.product', 'Produk Alat/Obat KB')
    active = fields.Boolean(default=True)

    _kode_uniq = models.Constraint('unique (kode)', 'Kode metode KB harus unik.')


class KlinikAkseptor(models.Model):
    """Kartu Status Akseptor KB (satu kartu per ibu)."""
    _name = 'klinik.akseptor'
    _description = 'Akseptor KB'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char('Nomor', readonly=True, copy=False, default='Baru')
    pasien_id = fields.Many2one('res.partner', 'Nama Akseptor', required=True, index=True,
                                ondelete='restrict', tracking=True,
                                domain=[('is_patient', '=', True), ('jenis_kelamin', '=', 'P')])
    suami_id = fields.Many2one(related='pasien_id.pasangan_id', string='Nama Suami')
    umur = fields.Char(related='pasien_id.umur')
    anak_hidup_laki = fields.Integer('Anak Hidup Laki-laki')
    anak_hidup_perempuan = fields.Integer('Anak Hidup Perempuan')
    riwayat_haid = fields.Char('Riwayat Haid')
    riwayat_penyakit = fields.Text('Riwayat Penyakit')
    metode_sebelumnya_id = fields.Many2one('klinik.metode.kb', 'Alkon Sebelumnya')
    metode_sekarang_id = fields.Many2one('klinik.metode.kb', 'Alkon Sekarang',
                                         compute='_compute_kunjungan_terakhir', store=True)
    tanggal_pemberian_pertama = fields.Date('Tanggal Pemberian I',
                                            compute='_compute_kunjungan_terakhir', store=True)
    tanggal_kembali = fields.Date('Jadwal Kembali Berikutnya',
                                  compute='_compute_kunjungan_terakhir', store=True)
    persetujuan_tindakan = fields.Boolean(
        'Informed Consent Ditandatangani',
        help='Persetujuan tindakan medis KB oleh akseptor dan suami sudah ditandatangani.')
    kunjungan_ids = fields.One2many('klinik.kunjungan', 'akseptor_id', 'Kunjungan KB')

    _pasien_uniq = models.Constraint('unique (pasien_id)', 'Pasien ini sudah memiliki kartu akseptor KB.')

    @api.constrains('pasien_id')
    def _check_usia_kb(self):
        for rec in self:
            rec.pasien_id._check_usia_kb(fields.Date.context_today(rec))

    @api.depends('kunjungan_ids.state', 'kunjungan_ids.metode_kb_id', 'kunjungan_ids.tanggal_kembali')
    def _compute_kunjungan_terakhir(self):
        for rec in self:
            kunjungan = rec.kunjungan_ids.filtered(
                lambda k: k.state == 'selesai' and k.metode_kb_id
            ).sorted(lambda k: (k.tanggal, k.id))
            rec.metode_sekarang_id = kunjungan[-1:].metode_kb_id
            rec.tanggal_kembali = kunjungan[-1:].tanggal_kembali
            rec.tanggal_pemberian_pertama = kunjungan[:1].tanggal.date() if kunjungan else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Baru') == 'Baru':
                vals['name'] = self.env['ir.sequence'].next_by_code('klinik.akseptor') or 'Baru'
        return super().create(vals_list)

    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f'{rec.name} - {rec.pasien_id.name or ""}'
