from odoo import api, fields, models
from odoo.exceptions import ValidationError


class KlinikVaksin(models.Model):
    _name = 'klinik.vaksin'
    _description = 'Jenis Vaksin'
    _order = 'sequence, id'

    name = fields.Char('Nama Vaksin', required=True)
    kode = fields.Char('Kode', required=True)
    sequence = fields.Integer(default=10)
    fungsi = fields.Text('Fungsi')
    efek_samping = fields.Text('Efek Samping')
    jadwal_ids = fields.One2many('klinik.jadwal.imunisasi', 'vaksin_id', 'Jadwal Pemberian')
    active = fields.Boolean(default=True)

    _kode_uniq = models.Constraint('unique (kode)', 'Kode vaksin harus unik.')


class KlinikJadwalImunisasi(models.Model):
    """Jadwal imunisasi rutin anak (usia pemberian dalam bulan)."""
    _name = 'klinik.jadwal.imunisasi'
    _description = 'Jadwal Imunisasi'
    _order = 'usia_bulan, sequence, id'

    vaksin_id = fields.Many2one('klinik.vaksin', 'Vaksin', required=True, ondelete='cascade')
    dosis_ke = fields.Integer('Dosis Ke', required=True, default=1)
    usia_bulan = fields.Integer('Usia Pemberian (bulan)', required=True)
    sequence = fields.Integer(default=10)
    keterangan = fields.Char('Keterangan')

    _vaksin_dosis_uniq = models.Constraint(
        'unique (vaksin_id, dosis_ke)', 'Dosis vaksin pada jadwal tidak boleh ganda.')

    def _compute_display_name(self):
        for jadwal in self:
            jadwal.display_name = f'{jadwal.vaksin_id.name} ({jadwal.dosis_ke}) - usia {jadwal.usia_bulan} bln'


class KlinikImunisasi(models.Model):
    _name = 'klinik.imunisasi'
    _description = 'Pemberian Imunisasi'
    _order = 'tanggal desc, id desc'

    pasien_id = fields.Many2one('res.partner', 'Pasien (Anak)', required=True, index=True,
                                ondelete='restrict', domain=[('is_patient', '=', True)])
    kunjungan_id = fields.Many2one('klinik.kunjungan', 'Kunjungan', index='btree_not_null',
                                   ondelete='cascade')
    vaksin_id = fields.Many2one('klinik.vaksin', 'Vaksin', required=True, ondelete='restrict')
    dosis_ke = fields.Integer('Dosis Ke', required=True, default=1)
    tanggal = fields.Date('Tanggal Pemberian', required=True, default=fields.Date.context_today)
    usia_saat_pemberian = fields.Char('Usia Saat Pemberian', compute='_compute_usia')
    pemberi_id = fields.Many2one('hr.employee', 'Diberikan Oleh',
                                 domain=[('is_tenaga_medis', '=', True)])
    no_batch = fields.Char('No. Batch Vaksin')
    lokasi_suntik = fields.Selection([
        ('paha_kanan', 'Paha kanan'), ('paha_kiri', 'Paha kiri'),
        ('lengan_kanan', 'Lengan kanan'), ('lengan_kiri', 'Lengan kiri'), ('oral', 'Oral (tetes)'),
    ], string='Lokasi Pemberian')
    kipi = fields.Text('KIPI (Kejadian Ikutan Pasca Imunisasi)')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('kunjungan_id') and not vals.get('pasien_id'):
                vals['pasien_id'] = self.env['klinik.kunjungan'].browse(vals['kunjungan_id']).pasien_id.id
        return super().create(vals_list)

    _pasien_vaksin_dosis_uniq = models.Constraint(
        'unique (pasien_id, vaksin_id, dosis_ke)',
        'Dosis vaksin ini sudah pernah dicatat untuk pasien tersebut.')

    @api.depends('pasien_id.tanggal_lahir', 'tanggal')
    def _compute_usia(self):
        for rec in self:
            lahir = rec.pasien_id.tanggal_lahir
            if lahir and rec.tanggal and rec.tanggal >= lahir:
                hari = (rec.tanggal - lahir).days
                rec.usia_saat_pemberian = f'{hari // 30} bulan {hari % 30} hari' if hari >= 30 else f'{hari} hari'
            else:
                rec.usia_saat_pemberian = False

    @api.constrains('tanggal', 'pasien_id')
    def _check_tanggal(self):
        for rec in self:
            lahir = rec.pasien_id.tanggal_lahir
            if lahir and rec.tanggal < lahir:
                raise ValidationError('Tanggal imunisasi tidak boleh sebelum tanggal lahir pasien.')

    @api.constrains('vaksin_id', 'dosis_ke')
    def _check_dosis(self):
        for rec in self:
            maks = max(rec.vaksin_id.jadwal_ids.mapped('dosis_ke') or [0])
            if rec.dosis_ke < 1 or (maks and rec.dosis_ke > maks):
                raise ValidationError(
                    f'Dosis ke-{rec.dosis_ke} tidak ada pada jadwal vaksin {rec.vaksin_id.name}.')
