from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

# Faktor risiko Permenkes 21/2021 yang dinilai bidan (tidak dapat dihitung dari data lain).
FIELD_FAKTOR_RISIKO = (
    'hamil_pertama_lama', 'riwayat_sesar', 'riwayat_vakum_forsep', 'riwayat_perdarahan_nifas',
    'kehamilan_ganda', 'kelainan_letak', 'kelainan_besar_janin', 'hipertensi',
)


class KlinikKehamilan(models.Model):
    """Kartu Status ANC: satu record untuk satu episode kehamilan."""
    _name = 'klinik.kehamilan'
    _description = 'Kehamilan (Status ANC)'
    _inherit = ['mail.thread']
    _order = 'hpht desc, id desc'

    name = fields.Char('Nomor', readonly=True, copy=False, default='Baru')
    pasien_id = fields.Many2one('res.partner', 'Ibu', required=True, index=True, ondelete='restrict',
                                domain=[('is_patient', '=', True), ('jenis_kelamin', '=', 'P')],
                                tracking=True)
    suami_id = fields.Many2one(related='pasien_id.pasangan_id', string='Suami')
    umur_ibu = fields.Char(related='pasien_id.umur', string='Umur Ibu')
    golongan_darah = fields.Selection(related='pasien_id.golongan_darah', readonly=False)
    hpht = fields.Date('HPHT', required=True, tracking=True,
                       help='Hari Pertama Haid Terakhir')
    hpl = fields.Date('HPL', compute='_compute_hpl', store=True,
                      help='Hari Perkiraan Lahir (rumus Naegele: HPHT + 280 hari)')
    usia_kehamilan = fields.Char('Usia Kehamilan', compute='_compute_usia_kehamilan')
    trimester = fields.Selection([('1', 'Trimester I'), ('2', 'Trimester II'), ('3', 'Trimester III')],
                                 compute='_compute_usia_kehamilan')
    gravida = fields.Integer('G (Gravida)', default=1)
    para = fields.Integer('P (Para)')
    abortus = fields.Integer('A (Abortus)')
    anak_hidup = fields.Integer('Ah (Anak Hidup)')
    anak_mati = fields.Integer('Am (Anak Mati)')
    tanggal_persalinan_terakhir = fields.Date('Persalinan Terakhir',
                                              help='Tanggal persalinan sebelumnya, untuk menilai jarak kehamilan.')
    hamil_pertama_lama = fields.Boolean('Hamil pertama setelah menikah 4 tahun atau lebih')
    riwayat_sesar = fields.Boolean('Riwayat bedah sesar')
    riwayat_vakum_forsep = fields.Boolean('Riwayat persalinan dengan vakum/forsep')
    riwayat_perdarahan_nifas = fields.Boolean('Riwayat perdarahan pascapersalinan/transfusi')
    kehamilan_ganda = fields.Boolean('Gemeli/kehamilan ganda')
    kelainan_letak = fields.Boolean('Kelainan letak/posisi janin')
    kelainan_besar_janin = fields.Boolean('Kelainan besar janin')
    hipertensi = fields.Boolean('Hipertensi')
    tinggi_badan = fields.Float('TB (cm)')
    lila = fields.Float('LILA (cm)')
    status_tt = fields.Selection([
        ('t0', 'T0'), ('t1', 'T1'), ('t2', 'T2'), ('t3', 'T3'), ('t4', 'T4'), ('t5', 'T5'),
    ], string='Status Imunisasi T')
    riwayat_persalinan = fields.Text('Riwayat Persalinan Sebelumnya')
    faktor_risiko = fields.Text('Faktor Risiko (catatan bidan)')
    faktor_risiko_otomatis = fields.Text('Skrining Risiko Otomatis', compute='_compute_faktor_risiko', store=True)
    risiko_tinggi = fields.Boolean('Risiko Tinggi', compute='_compute_faktor_risiko', store=True)
    punya_buku_kia = fields.Boolean('Memiliki Buku KIA')
    state = fields.Selection([
        ('hamil', 'Hamil'),
        ('bersalin', 'Sudah Bersalin'),
        ('abortus', 'Abortus'),
        ('dirujuk', 'Dirujuk'),
    ], default='hamil', required=True, tracking=True, string='Status')
    kunjungan_ids = fields.One2many('klinik.kunjungan', 'kehamilan_id', 'Kunjungan ANC')
    jumlah_anc = fields.Integer('Jumlah Kunjungan ANC', compute='_compute_jumlah_anc', store=True)

    @api.depends('hpht')
    def _compute_hpl(self):
        for rec in self:
            rec.hpl = rec.hpht + timedelta(days=280) if rec.hpht else False

    @api.depends('hpht', 'state')
    def _compute_usia_kehamilan(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.usia_kehamilan = False
            rec.trimester = False
            if rec.hpht and rec.state == 'hamil':
                umur_hamil = (today - rec.hpht).days
                minggu, hari = divmod(umur_hamil, 7)
                rec.usia_kehamilan = f'{minggu} minggu {hari} hari'
                # Permenkes 21/2021: 0-12 weeks, over 12 to 24 weeks, over 24 weeks.
                rec.trimester = '1' if umur_hamil <= 12 * 7 else ('2' if umur_hamil <= 24 * 7 else '3')

    @api.depends('pasien_id.tanggal_lahir', 'hpht', 'tinggi_badan', 'lila', 'para', 'abortus',
                 'tanggal_persalinan_terakhir', *FIELD_FAKTOR_RISIKO,
                 'kunjungan_ids.tanggal_kunjungan', 'kunjungan_ids.kategori', 'kunjungan_ids.state')
    def _compute_faktor_risiko(self):
        # Faktor risiko ibu hamil menurut lampiran Permenkes 21/2021; TB dan LILA skrining tambahan.
        for rec in self:
            catatan = []
            lahir = rec.pasien_id.tanggal_lahir
            if lahir and rec.hpht:
                umur = relativedelta(rec.hpht, lahir).years
                if umur <= 16:
                    catatan.append(f'Usia ibu terlalu muda ({umur} tahun, 16 tahun atau kurang)')
                elif umur >= 35:
                    catatan.append(f'Usia ibu terlalu tua ({umur} tahun, 35 tahun atau lebih)')
            terakhir = rec.tanggal_persalinan_terakhir
            if terakhir and rec.hpht:
                if rec.hpht <= terakhir + relativedelta(years=2):
                    catatan.append('Anak terkecil berusia 2 tahun atau kurang (jarak terlalu dekat)')
                elif rec.hpht > terakhir + relativedelta(years=10):
                    catatan.append('Jarak dari persalinan terakhir lebih dari 10 tahun')
            if rec.para >= 4:
                catatan.append(f'Sudah bersalin {rec.para} kali (4 kali atau lebih)')
            if rec.abortus >= 1:
                catatan.append(f'Riwayat keguguran/gagal kehamilan {rec.abortus} kali')
            catatan += [rec._fields[name].string for name in FIELD_FAKTOR_RISIKO if rec[name]]
            if rec.hpht and any(
                    k.kategori == 'anc' and k.state != 'batal' and (k.tanggal_kunjungan - rec.hpht).days > 280
                    for k in rec.kunjungan_ids):
                catatan.append('Kehamilan lebih dari 40 minggu')
            if rec.tinggi_badan and rec.tinggi_badan < 145:
                catatan.append(f'Tinggi badan < 145 cm ({rec.tinggi_badan:g} cm)')
            if rec.lila and rec.lila < 23.5:
                catatan.append(f'LILA < 23,5 cm, risiko Kurang Energi Kronis ({rec.lila:g} cm)')
            rec.faktor_risiko_otomatis = '\n'.join(catatan) or 'Tidak ditemukan faktor risiko dari data skrining.'
            rec.risiko_tinggi = bool(catatan)

    @api.depends('kunjungan_ids.state')
    def _compute_jumlah_anc(self):
        for rec in self:
            rec.jumlah_anc = len(rec.kunjungan_ids.filtered(lambda k: k.state == 'selesai'))

    @api.constrains('hpht')
    def _check_hpht(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.hpht > today:
                raise ValidationError('HPHT tidak boleh melebihi tanggal hari ini.')
            if (today - rec.hpht).days > 310 and rec.state == 'hamil':
                raise ValidationError('HPHT lebih dari 44 minggu yang lalu; periksa kembali tanggalnya.')

    @api.constrains('hpht', 'tanggal_persalinan_terakhir')
    def _check_persalinan_terakhir(self):
        for rec in self:
            if rec.tanggal_persalinan_terakhir and rec.tanggal_persalinan_terakhir >= rec.hpht:
                raise ValidationError('Tanggal persalinan terakhir harus sebelum HPHT kehamilan ini.')

    @api.constrains('pasien_id', 'state')
    def _check_satu_kehamilan_aktif(self):
        for rec in self.filtered(lambda r: r.state == 'hamil'):
            aktif = self.search_count([
                ('pasien_id', '=', rec.pasien_id.id), ('state', '=', 'hamil'), ('id', '!=', rec.id)])
            if aktif:
                raise ValidationError(f'{rec.pasien_id.name} masih memiliki kehamilan yang aktif.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Baru') == 'Baru':
                vals['name'] = self.env['ir.sequence'].next_by_code('klinik.kehamilan') or 'Baru'
        return super().create(vals_list)

    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f'{rec.name} - {rec.pasien_id.name or ""}'
