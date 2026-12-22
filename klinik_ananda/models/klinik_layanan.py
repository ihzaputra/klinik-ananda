from odoo import api, fields, models

KATEGORI_LAYANAN = [
    ('umum', 'Pemeriksaan Umum'),
    ('anc', 'Pemeriksaan Kehamilan (ANC)'),
    ('kb', 'Keluarga Berencana (KB)'),
    ('imunisasi', 'Imunisasi'),
    ('persalinan', 'Persalinan'),
    ('nifas', 'Nifas'),
    ('balita', 'Pemeriksaan Balita Sakit'),
    ('pijat_bayi', 'Pijat Bayi'),
    ('lab', 'Laboratorium'),
    ('usg', 'USG'),
    ('konseling', 'Konseling'),
]


class KlinikLayanan(models.Model):
    _name = 'klinik.layanan'
    _description = 'Layanan Klinik'
    _order = 'sequence, name'

    name = fields.Char('Nama Layanan', required=True, translate=True)
    kode = fields.Char('Kode', required=True)
    sequence = fields.Integer(default=10)
    kategori = fields.Selection(KATEGORI_LAYANAN, string='Kategori', required=True, default='umum')
    product_id = fields.Many2one(
        'product.product', 'Produk Tagihan', ondelete='restrict',
        domain=[('type', '=', 'service')],
        help='Produk jasa yang dipakai pada baris faktur. Dibuat otomatis bila kosong.')
    currency_id = fields.Many2one(related='product_id.currency_id')
    tarif = fields.Float('Tarif', related='product_id.list_price', readonly=False)
    durasi_menit = fields.Integer('Perkiraan Durasi (menit)', default=15)
    deskripsi = fields.Text('Deskripsi')
    active = fields.Boolean(default=True)

    _kode_uniq = models.Constraint('unique (kode)', 'Kode layanan harus unik.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('product_id'):
                product = self.env['product.product'].create({
                    'name': vals.get('name'),
                    'type': 'service',
                    'list_price': vals.get('tarif', 0.0),
                    'sale_ok': True,
                    'purchase_ok': False,
                    # Jasa pelayanan kesehatan medis tidak dikenai PPN.
                    'taxes_id': [fields.Command.clear()],
                })
                vals['product_id'] = product.id
        return super().create(vals_list)

    def _compute_display_name(self):
        for layanan in self:
            layanan.display_name = f'[{layanan.kode}] {layanan.name}' if layanan.kode else layanan.name
