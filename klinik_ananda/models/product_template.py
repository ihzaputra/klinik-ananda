from odoo import api, fields, models

BENTUK_SEDIAAN = [
    ('tablet', 'Tablet'),
    ('kaplet', 'Kaplet'),
    ('kapsul', 'Kapsul'),
    ('sirup', 'Sirup'),
    ('suspensi', 'Suspensi'),
    ('drops', 'Drops/Tetes'),
    ('serbuk', 'Serbuk/Puyer'),
    ('salep', 'Salep'),
    ('krim', 'Krim'),
    ('injeksi', 'Injeksi'),
    ('sachet', 'Sachet'),
]
GOLONGAN_OBAT = [
    ('bebas', 'Obat Bebas'),
    ('bebas_terbatas', 'Obat Bebas Terbatas'),
    ('keras', 'Obat Keras'),
]
SATUAN_DOSIS = [
    ('tablet', 'tablet'),
    ('kaplet', 'kaplet'),
    ('kapsul', 'kapsul'),
    ('ml', 'mL'),
    ('tetes', 'tetes'),
    ('sachet', 'sachet'),
    ('oles', 'oles'),
    ('ampul', 'ampul'),
]


class ProductTemplate(models.Model):
    """Master obat.

    Satu product.template = satu zat aktif dalam satu bentuk sediaan
    (mis. "Paracetamol Tablet"). Kekuatan (500 mg, 650 mg, ...) disimpan
    sebagai varian produk (atribut "Kekuatan") sehingga setiap kekuatan
    memiliki stok dan harga sendiri.
    """
    _inherit = 'product.template'

    is_obat = fields.Boolean('Obat', index=True)
    zat_aktif = fields.Char('Zat Aktif')
    bentuk_sediaan = fields.Selection(BENTUK_SEDIAAN, string='Bentuk Sediaan')
    golongan_obat = fields.Selection(GOLONGAN_OBAT, string='Golongan Obat')
    satuan_dosis = fields.Selection(
        SATUAN_DOSIS, string='Satuan Dosis',
        help='Satuan yang dipakai pada aturan pakai, mis. "3 x 1 tablet" atau "3 x 5 mL".')
    kewenangan_bidan = fields.Boolean(
        'Dalam Kewenangan Bidan',
        help='Obat keras yang boleh diberikan bidan menurut kebijakan kewenangan yang ditetapkan '
             'pimpinan klinik, mis. uterotonika, vitamin A dosis tinggi, tablet tambah darah, pil dan '
             'suntik KB. Obat keras lain hanya dapat diresepkan dokter.')
    isi_per_kemasan = fields.Float(
        'Isi per Kemasan',
        help='Untuk sediaan cair: volume per botol (mL). Jumlah botol pada resep '
             'dihitung dari total dosis dibagi isi kemasan. Kosongkan untuk tablet/kapsul.')

    @api.onchange('bentuk_sediaan')
    def _onchange_bentuk_sediaan(self):
        mapping = {
            'tablet': 'tablet', 'kaplet': 'kaplet', 'kapsul': 'kapsul',
            'sirup': 'ml', 'suspensi': 'ml', 'drops': 'tetes', 'serbuk': 'sachet',
            'sachet': 'sachet', 'salep': 'oles', 'krim': 'oles', 'injeksi': 'ampul',
        }
        if self.bentuk_sediaan:
            self.satuan_dosis = mapping.get(self.bentuk_sediaan)


class ProductProduct(models.Model):
    _inherit = 'product.product'

    kekuatan = fields.Char('Kekuatan', compute='_compute_kekuatan')
    nama_lengkap_obat = fields.Char('Nama Obat Lengkap', compute='_compute_kekuatan',
                                    help='Nama obat, bentuk sediaan dan kekuatan (Permenkes 34/2021 Pasal 7).')

    def _compute_kekuatan(self):
        for product in self:
            values = product.product_template_attribute_value_ids.product_attribute_value_id
            product.kekuatan = ', '.join(values.mapped('name'))
            product.nama_lengkap_obat = ' '.join(filter(None, [product.name, product.kekuatan]))
