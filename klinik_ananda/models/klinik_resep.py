import math
import re

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare

from .product_template import SATUAN_DOSIS

WAKTU_MINUM = [
    ('ac', 'sebelum makan'),
    ('pc', 'sesudah makan'),
    ('dc', 'saat makan'),
    ('hs', 'sebelum tidur'),
    ('prn', 'bila perlu'),
]
# Singkatan Latin yang lazim dipakai pada resep di Indonesia.
SINGKATAN_LATIN = {'ac': 'a.c.', 'pc': 'p.c.', 'dc': 'd.c.', 'hs': 'h.s.', 'prn': 'p.r.n.'}
SATUAN_LATIN = {'tablet': 'tab', 'kaplet': 'cap', 'kapsul': 'caps', 'ml': 'mL', 'tetes': 'gtt',
                'sachet': 'sach', 'oles': 'ue', 'ampul': 'amp'}
RUTE = [
    ('oral', 'Oral (diminum)'),
    ('topikal', 'Topikal (dioles)'),
    ('im', 'Intramuskular'),
    ('sc', 'Subkutan'),
    ('iv', 'Intravena'),
    ('vaginal', 'Vaginal'),
    ('rektal', 'Rektal'),
    ('tetes_mata', 'Tetes mata'),
]


class KlinikResep(models.Model):
    _name = 'klinik.resep'
    _description = 'Resep Obat'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char('No. Resep', readonly=True, copy=False, default='Baru')
    kunjungan_id = fields.Many2one('klinik.kunjungan', 'Kunjungan', required=True, index=True,
                                   ondelete='restrict')
    pasien_id = fields.Many2one(related='kunjungan_id.pasien_id', store=True, string='Pasien')
    no_rm = fields.Char(related='pasien_id.no_rm', string='No. RM')
    umur = fields.Char(related='pasien_id.umur')
    berat_badan = fields.Float(related='kunjungan_id.berat_badan', string='BB (kg)')
    alergi = fields.Text(related='pasien_id.alergi', string='Alergi Obat')
    penulis_id = fields.Many2one(related='kunjungan_id.pemeriksa_id', store=True,
                                 string='Penulis Resep')
    tanggal = fields.Datetime(related='kunjungan_id.tanggal', store=True, string='Tanggal')
    state = fields.Selection([
        ('draft', 'Draf'),
        ('ditulis', 'Siap Disiapkan'),
        ('diserahkan', 'Obat Diserahkan'),
        ('batal', 'Batal'),
    ], default='draft', required=True, tracking=True, string='Status')
    line_ids = fields.One2many('klinik.resep.line', 'resep_id', 'Obat')
    ada_peringatan_alergi = fields.Boolean(compute='_compute_ada_peringatan_alergi')
    picking_id = fields.Many2one('stock.picking', 'Pengeluaran Obat', readonly=True, copy=False)
    diserahkan_oleh_id = fields.Many2one('res.users', 'Diserahkan Oleh', readonly=True, copy=False)
    waktu_diserahkan = fields.Datetime('Waktu Diserahkan', readonly=True, copy=False)
    company_id = fields.Many2one(related='kunjungan_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    total = fields.Monetary('Total Harga Obat', compute='_compute_total', store=True)

    _kunjungan_uniq = models.Constraint('unique (kunjungan_id)', 'Satu kunjungan hanya memiliki satu resep.')

    @api.depends('line_ids.peringatan_alergi')
    def _compute_ada_peringatan_alergi(self):
        for resep in self:
            resep.ada_peringatan_alergi = any(resep.line_ids.mapped('peringatan_alergi'))

    @api.depends('line_ids.subtotal')
    def _compute_total(self):
        for resep in self:
            resep.total = sum(resep.line_ids.mapped('subtotal'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Baru') == 'Baru':
                vals['name'] = self.env['ir.sequence'].next_by_code('klinik.resep') or 'Baru'
        return super().create(vals_list)

    def action_tulis(self):
        for resep in self:
            if resep.state != 'draft':
                continue
            if not resep.line_ids:
                raise UserError(f'Resep {resep.name} belum berisi obat.')
            if resep.penulis_id.jenis_tenaga != 'dokter':
                luar = resep.line_ids.filtered(
                    lambda l: l.product_id.golongan_obat == 'keras' and not l.product_id.kewenangan_bidan)
                if luar:
                    raise UserError(
                        'Obat keras berikut di luar kewenangan bidan yang ditetapkan klinik dan harus '
                        'diresepkan dokter (Permenkes 34/2021): '
                        + ', '.join(luar.mapped('nama_obat')) + '.')
            alergi = resep.line_ids.filtered('peringatan_alergi')
            if alergi:
                raise UserError(
                    'Resep mengandung obat yang tercatat sebagai alergi pasien: '
                    + ', '.join(alergi.mapped('nama_obat'))
                    + '. Ganti obat tersebut sebelum menyelesaikan pemeriksaan.')
            resep.state = 'ditulis'

    def action_serahkan_obat(self):
        """Menyerahkan obat: membuat dan memvalidasi pengeluaran stok (stock.picking)."""
        for resep in self:
            if resep.state != 'ditulis':
                raise UserError(f'Resep {resep.name} belum siap diserahkan.')
            resep._cek_stok()
            picking = resep._buat_pengeluaran_obat()
            resep.write({
                'state': 'diserahkan',
                'picking_id': picking.id,
                'diserahkan_oleh_id': self.env.user.id,
                'waktu_diserahkan': fields.Datetime.now(),
            })

    def _cek_stok(self):
        self.ensure_one()
        kurang = []
        for line in self.line_ids.filtered(lambda l: l.product_id.is_storable):
            tersedia = line.product_id.with_company(self.company_id).qty_available
            if float_compare(tersedia, line.jumlah, precision_rounding=line.product_id.uom_id.rounding) < 0:
                kurang.append(f'{line.product_id.display_name} (tersedia {tersedia:g}, dibutuhkan {line.jumlah:g})')
        if kurang:
            raise UserError('Stok obat tidak mencukupi:\n- ' + '\n- '.join(kurang))

    def _buat_pengeluaran_obat(self):
        self.ensure_one()
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company_id.id)], limit=1)
        if not warehouse:
            raise UserError('Gudang obat belum dikonfigurasi.')
        picking_type = warehouse.out_type_id
        lokasi_asal = picking_type.default_location_src_id or warehouse.lot_stock_id
        lokasi_tujuan = self.env.ref('stock.stock_location_customers')
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'partner_id': self.pasien_id.id,
            'origin': f'{self.name} / {self.kunjungan_id.name}',
            'location_id': lokasi_asal.id,
            'location_dest_id': lokasi_tujuan.id,
            'move_ids': [fields.Command.create({
                'product_id': line.product_id.id,
                'product_uom_qty': line.jumlah,
                'product_uom': line.product_id.uom_id.id,
                'location_id': lokasi_asal.id,
                'location_dest_id': lokasi_tujuan.id,
            }) for line in self.line_ids],
        })
        # Penyerahan obat tidak boleh memicu SMS/email konfirmasi pengiriman ke pasien.
        picking = picking.with_context(skip_sms=True)
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        picking._action_done()
        return picking

    def action_batal(self):
        if any(resep.state == 'diserahkan' for resep in self):
            raise UserError('Resep yang obatnya sudah diserahkan tidak dapat dibatalkan.')
        self.state = 'batal'


class KlinikResepLine(models.Model):
    _name = 'klinik.resep.line'
    _description = 'Baris Resep (R/)'
    _order = 'resep_id, sequence, id'

    resep_id = fields.Many2one('klinik.resep', 'Resep', required=True, index=True, ondelete='cascade')
    kunjungan_id = fields.Many2one('klinik.kunjungan', 'Kunjungan', required=True, index=True,
                                   ondelete='cascade')
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one('product.product', 'Obat', required=True, ondelete='restrict',
                                 domain=[('is_obat', '=', True)])
    zat_aktif = fields.Char(related='product_id.zat_aktif')
    bentuk_sediaan = fields.Selection(related='product_id.bentuk_sediaan')
    kekuatan = fields.Char(related='product_id.kekuatan')
    nama_obat = fields.Char(related='product_id.nama_lengkap_obat', string='Nama Obat')
    satuan_dosis = fields.Selection(related='product_id.satuan_dosis')
    dosis = fields.Float('Dosis per Kali', default=1.0, digits=(6, 2))
    frekuensi = fields.Integer('Frekuensi (x/hari)', default=3)
    durasi_hari = fields.Integer('Lama (hari)', default=3)
    waktu_minum = fields.Selection(WAKTU_MINUM, string='Waktu Minum', default='pc', required=True)
    rute = fields.Selection(RUTE, string='Rute', default='oral', required=True)
    jumlah = fields.Float('Jumlah Diberikan', compute='_compute_jumlah', store=True, readonly=False,
                          digits='Product Unit')
    uom_id = fields.Many2one(related='product_id.uom_id', string='Satuan')
    signa = fields.Char('Aturan Pakai', compute='_compute_signa', store=True)
    signa_latin = fields.Char('Signa', compute='_compute_signa', store=True)
    catatan = fields.Char('Catatan')
    currency_id = fields.Many2one(related='resep_id.currency_id')
    harga_satuan = fields.Float('Harga Satuan', compute='_compute_harga', store=True, readonly=False)
    subtotal = fields.Monetary('Subtotal', compute='_compute_subtotal', store=True)
    peringatan_alergi = fields.Boolean('Alergi', compute='_compute_peringatan_alergi')

    @api.depends('dosis', 'frekuensi', 'durasi_hari', 'product_id')
    def _compute_jumlah(self):
        for line in self:
            total = line.dosis * line.frekuensi * line.durasi_hari
            isi = line.product_id.isi_per_kemasan
            if isi and line.satuan_dosis in ('ml', 'tetes'):
                line.jumlah = math.ceil(total / isi) if total else 0
            else:
                line.jumlah = math.ceil(total) if total else 0

    @api.depends('dosis', 'frekuensi', 'durasi_hari', 'waktu_minum', 'satuan_dosis')
    def _compute_signa(self):
        waktu = dict(WAKTU_MINUM)
        for line in self:
            satuan = dict(SATUAN_DOSIS).get(line.satuan_dosis, '')
            line.signa = (f'{line.frekuensi} x sehari {line.dosis:g} {satuan} '
                          f'{waktu.get(line.waktu_minum, "")}, selama {line.durasi_hari} hari').strip()
            line.signa_latin = (f'S {line.frekuensi} dd {line.dosis:g} '
                                f'{SATUAN_LATIN.get(line.satuan_dosis, "")} '
                                f'{SINGKATAN_LATIN.get(line.waktu_minum, "")}').strip()

    @api.depends('product_id')
    def _compute_harga(self):
        for line in self:
            line.harga_satuan = line.product_id.lst_price

    @api.depends('jumlah', 'harga_satuan')
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.jumlah * line.harga_satuan

    @api.depends('product_id.zat_aktif', 'kunjungan_id.pasien_id.alergi')
    def _compute_peringatan_alergi(self):
        for line in self:
            alergi = (line.kunjungan_id.pasien_id.alergi or '').lower()
            zat = (line.product_id.zat_aktif or '').lower()
            kata = [k.strip() for k in re.split(r'[,;\n/]', alergi) if len(k.strip()) >= 3]
            line.peringatan_alergi = bool(zat) and any(k in zat or zat in k for k in kata)

    @api.constrains('dosis', 'frekuensi', 'durasi_hari', 'jumlah')
    def _check_nilai(self):
        for line in self:
            if line.dosis <= 0 or line.frekuensi <= 0 or line.durasi_hari <= 0:
                raise ValidationError('Dosis, frekuensi dan lama pemberian harus lebih dari 0.')
            if line.frekuensi > 6:
                raise ValidationError('Frekuensi pemberian lebih dari 6 kali sehari; periksa kembali resep.')
            if line.jumlah <= 0:
                raise ValidationError('Jumlah obat yang diberikan harus lebih dari 0.')

    @api.model_create_multi
    def create(self, vals_list):
        Resep = self.env['klinik.resep']
        for vals in vals_list:
            if vals.get('resep_id') and not vals.get('kunjungan_id'):
                vals['kunjungan_id'] = Resep.browse(vals['resep_id']).kunjungan_id.id
            elif vals.get('kunjungan_id') and not vals.get('resep_id'):
                resep = Resep.search([('kunjungan_id', '=', vals['kunjungan_id'])], limit=1)
                if not resep:
                    resep = Resep.create({'kunjungan_id': vals['kunjungan_id']})
                vals['resep_id'] = resep.id
        lines = super().create(vals_list)
        if any(state not in ('draft',) for state in lines.resep_id.mapped('state')):
            raise UserError('Obat tidak dapat ditambahkan pada resep yang sudah ditulis.')
        return lines

    def write(self, vals):
        if any(line.resep_id.state != 'draft' for line in self) and set(vals) - {'harga_satuan'}:
            raise UserError('Resep yang sudah ditulis tidak dapat diubah.')
        return super().write(vals)
