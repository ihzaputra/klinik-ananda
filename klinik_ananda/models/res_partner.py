from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

# Batas bawah usia reproduksi pada pendataan Pasangan Usia Subur (15-49 tahun).
USIA_MINIMAL_KB = 15


class ResPartner(models.Model):
    """Pasien disimpan pada tabel res.partner (satu tabel untuk ibu, ayah dan anak).

    Hubungan keluarga dimodelkan sebagai relasi rekursif (self-referencing):
    ibu_id, ayah_id dan pasangan_id menunjuk ke res.partner lain.
    """
    _inherit = 'res.partner'
    _rec_names_search = ['complete_name', 'email', 'ref', 'vat', 'company_registry', 'no_rm', 'nik']

    is_patient = fields.Boolean('Pasien', index=True, tracking=True)
    no_rm = fields.Char('No. Rekam Medis', copy=False, readonly=True, index=True)
    # Tanpa atribut size: nilai yang terlalu panjang harus ditolak validasi, bukan dipotong diam-diam.
    nik = fields.Char('NIK', copy=False, tracking=True)
    no_bpjs = fields.Char('No. BPJS', copy=False)
    tempat_lahir = fields.Char('Tempat Lahir')
    tanggal_lahir = fields.Date('Tanggal Lahir', tracking=True)
    umur = fields.Char('Umur', compute='_compute_umur')
    jenis_kelamin = fields.Selection(
        [('L', 'Laki-laki'), ('P', 'Perempuan')], string='Jenis Kelamin', tracking=True)
    golongan_darah = fields.Selection([
        ('A+', 'A+'), ('A-', 'A-'), ('B+', 'B+'), ('B-', 'B-'),
        ('AB+', 'AB+'), ('AB-', 'AB-'), ('O+', 'O+'), ('O-', 'O-'),
    ], string='Golongan Darah')
    agama = fields.Selection([
        ('islam', 'Islam'), ('kristen', 'Kristen'), ('katolik', 'Katolik'),
        ('hindu', 'Hindu'), ('buddha', 'Buddha'), ('konghucu', 'Konghucu'),
        ('lainnya', 'Lainnya'),
    ], string='Agama')
    pendidikan = fields.Selection([
        ('belum', 'Belum/Tidak Sekolah'), ('sd', 'SD'), ('smp', 'SMP'), ('sma', 'SMA/SMK'),
        ('diploma', 'Diploma'), ('s1', 'S1'), ('s2', 'S2'), ('s3', 'S3'),
    ], string='Pendidikan')
    pekerjaan = fields.Char('Pekerjaan')
    status_pernikahan = fields.Selection([
        ('belum', 'Belum Menikah'), ('menikah', 'Menikah'),
        ('cerai_hidup', 'Cerai Hidup'), ('cerai_mati', 'Cerai Mati'),
    ], string='Status Pernikahan')
    alergi = fields.Text('Riwayat Alergi Obat',
                         help='Tuliskan nama zat aktif obat penyebab alergi, dipisahkan koma.')
    jenis_pembayaran = fields.Selection(
        [('umum', 'Umum'), ('bpjs', 'BPJS')], string='Jenis Pembayaran', default='umum')

    # Relasi keluarga (rekursif ke res.partner)
    ibu_id = fields.Many2one('res.partner', 'Ibu', index='btree_not_null',
                             domain=[('jenis_kelamin', '=', 'P')])
    ayah_id = fields.Many2one('res.partner', 'Ayah', index='btree_not_null',
                              domain=[('jenis_kelamin', '=', 'L')])
    pasangan_id = fields.Many2one('res.partner', 'Suami/Istri', index='btree_not_null')
    anak_ids = fields.Many2many('res.partner', string='Anak', compute='_compute_anak_ids')
    anak_count = fields.Integer('Jumlah Anak', compute='_compute_anak_ids')

    kunjungan_ids = fields.One2many('klinik.kunjungan', 'pasien_id', 'Kunjungan')
    kunjungan_count = fields.Integer('Jumlah Kunjungan', compute='_compute_kunjungan_count')
    kehamilan_ids = fields.One2many('klinik.kehamilan', 'pasien_id', 'Riwayat Kehamilan')
    akseptor_ids = fields.One2many('klinik.akseptor', 'pasien_id', 'Kartu Akseptor KB')
    imunisasi_ids = fields.One2many('klinik.imunisasi', 'pasien_id', 'Riwayat Imunisasi')
    imunisasi_berikutnya_id = fields.Many2one(
        'klinik.jadwal.imunisasi', 'Imunisasi Berikutnya',
        compute='_compute_imunisasi_berikutnya', store=True)
    tanggal_imunisasi_berikutnya = fields.Date(
        'Jadwal Imunisasi Berikutnya', compute='_compute_imunisasi_berikutnya', store=True)

    _nik_uniq = models.Constraint('unique (nik)', 'NIK sudah terdaftar pada pasien lain.')
    _no_rm_uniq = models.Constraint('unique (no_rm)', 'Nomor rekam medis harus unik.')

    @api.depends('tanggal_lahir')
    def _compute_umur(self):
        today = fields.Date.context_today(self)
        for partner in self:
            if not partner.tanggal_lahir or partner.tanggal_lahir > today:
                partner.umur = False
                continue
            delta = relativedelta(today, partner.tanggal_lahir)
            if delta.years:
                partner.umur = f'{delta.years} tahun {delta.months} bulan'
            elif delta.months:
                partner.umur = f'{delta.months} bulan {delta.days} hari'
            else:
                partner.umur = f'{delta.days} hari'

    def _compute_anak_ids(self):
        children = self.env['res.partner'].search([
            '|', ('ibu_id', 'in', self.ids), ('ayah_id', 'in', self.ids)])
        for partner in self:
            anak = children.filtered(lambda c: partner in (c.ibu_id | c.ayah_id))
            partner.anak_ids = anak
            partner.anak_count = len(anak)

    def _compute_kunjungan_count(self):
        data = self.env['klinik.kunjungan']._read_group(
            [('pasien_id', 'in', self.ids)], ['pasien_id'], ['__count'])
        counts = {partner.id: count for partner, count in data}
        for partner in self:
            partner.kunjungan_count = counts.get(partner.id, 0)

    @api.depends('tanggal_lahir', 'is_patient', 'imunisasi_ids.vaksin_id', 'imunisasi_ids.dosis_ke')
    def _compute_imunisasi_berikutnya(self):
        jadwal = self.env['klinik.jadwal.imunisasi'].search([], order='usia_bulan, sequence, id')
        for partner in self:
            partner.imunisasi_berikutnya_id = False
            partner.tanggal_imunisasi_berikutnya = False
            if not partner.is_patient or not partner.tanggal_lahir:
                continue
            # Imunisasi dasar dan lanjutan baduta hanya untuk anak usia < 5 tahun.
            if partner.tanggal_lahir < fields.Date.context_today(partner) - relativedelta(years=5):
                continue
            sudah = {(i.vaksin_id.id, i.dosis_ke) for i in partner.imunisasi_ids}
            for baris in jadwal:
                if (baris.vaksin_id.id, baris.dosis_ke) not in sudah:
                    partner.imunisasi_berikutnya_id = baris
                    partner.tanggal_imunisasi_berikutnya = (
                        partner.tanggal_lahir + relativedelta(months=baris.usia_bulan))
                    break

    def _check_usia_kb(self, tanggal):
        """Menolak pelayanan KB bila pasien belum berusia USIA_MINIMAL_KB pada tanggal tersebut."""
        for partner in self:
            lahir = partner.tanggal_lahir
            if lahir and tanggal < lahir + relativedelta(years=USIA_MINIMAL_KB):
                raise ValidationError(
                    f'Pelayanan KB hanya untuk pasien berusia minimal {USIA_MINIMAL_KB} tahun. '
                    f'{partner.name} belum mencapai usia tersebut; periksa kembali pasien yang dipilih.')

    @api.constrains('nik')
    def _check_nik(self):
        for partner in self:
            if partner.nik and (not partner.nik.isdigit() or len(partner.nik) != 16):
                raise ValidationError('NIK harus terdiri dari 16 digit angka.')

    @api.constrains('no_bpjs')
    def _check_no_bpjs(self):
        for partner in self:
            if partner.no_bpjs and (not partner.no_bpjs.isdigit() or len(partner.no_bpjs) != 13):
                raise ValidationError('Nomor BPJS harus terdiri dari 13 digit angka.')

    @api.constrains('phone')
    def _check_phone_pasien(self):
        for partner in self.filtered('is_patient'):
            if not partner.phone:
                continue
            digits = partner.phone.replace(' ', '').replace('-', '').lstrip('+')
            if not digits.isdigit() or not 9 <= len(digits) <= 15:
                raise ValidationError('Nomor telepon pasien tidak valid (9-15 digit angka).')

    @api.constrains('tanggal_lahir')
    def _check_tanggal_lahir(self):
        today = fields.Date.context_today(self)
        for partner in self:
            if partner.tanggal_lahir and partner.tanggal_lahir > today:
                raise ValidationError('Tanggal lahir tidak boleh melebihi tanggal hari ini.')

    @api.constrains('ibu_id', 'ayah_id', 'pasangan_id')
    def _check_relasi_keluarga(self):
        for partner in self:
            if partner in (partner.ibu_id | partner.ayah_id | partner.pasangan_id):
                raise ValidationError('Pasien tidak dapat direlasikan dengan dirinya sendiri.')
            if partner.pasangan_id and partner.pasangan_id in (partner.ibu_id | partner.ayah_id):
                raise ValidationError('Suami/istri tidak boleh sekaligus tercatat sebagai ibu atau ayah pasien.')
        # Relasi melingkar, misalnya anak tercatat sebagai ibu dari ibunya sendiri.
        if self._has_cycle('ibu_id') or self._has_cycle('ayah_id'):
            raise ValidationError('Relasi keluarga melingkar: periksa kembali data ibu dan ayah.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('is_patient') and not vals.get('no_rm'):
                vals['no_rm'] = self.env['ir.sequence'].next_by_code('klinik.pasien')
        partners = super().create(vals_list)
        partners._sync_pasangan()
        return partners

    def write(self, vals):
        res = super().write(vals)
        if vals.get('is_patient'):
            for partner in self.filtered(lambda p: not p.no_rm):
                partner.no_rm = self.env['ir.sequence'].next_by_code('klinik.pasien')
        if 'pasangan_id' in vals and not self.env.context.get('klinik_sync_pasangan'):
            self._sync_pasangan()
        return res

    def _sync_pasangan(self):
        """Menjaga relasi suami/istri tetap dua arah."""
        for partner in self.filtered('pasangan_id'):
            if partner.pasangan_id.pasangan_id != partner:
                partner.pasangan_id.with_context(klinik_sync_pasangan=True).pasangan_id = partner

    def action_lihat_kunjungan(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('klinik_ananda.action_klinik_kunjungan')
        action['domain'] = [('pasien_id', '=', self.id)]
        action['context'] = {'default_pasien_id': self.id}
        return action

    def action_lihat_anak(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('klinik_ananda.action_klinik_pasien')
        action['domain'] = [('id', 'in', self.anak_ids.ids)]
        ctx = {'default_is_patient': True}
        if self.jenis_kelamin == 'P':
            ctx.update(default_ibu_id=self.id, default_ayah_id=self.pasangan_id.id)
        elif self.jenis_kelamin == 'L':
            ctx.update(default_ayah_id=self.id, default_ibu_id=self.pasangan_id.id)
        action['context'] = ctx
        return action
