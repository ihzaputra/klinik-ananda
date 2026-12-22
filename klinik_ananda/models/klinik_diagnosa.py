from odoo import fields, models


class KlinikDiagnosa(models.Model):
    _name = 'klinik.diagnosa'
    _description = 'Diagnosis (ICD-10)'
    _order = 'kode'
    _rec_names_search = ['kode', 'name']

    kode = fields.Char('Kode ICD-10', required=True, index=True)
    name = fields.Char('Nama Diagnosis', required=True, translate=True)
    active = fields.Boolean(default=True)

    _kode_uniq = models.Constraint('unique (kode)', 'Kode ICD-10 harus unik.')

    def _compute_display_name(self):
        for diagnosa in self:
            diagnosa.display_name = f'{diagnosa.kode} - {diagnosa.name}'
