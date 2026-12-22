from odoo import api, fields, models

JENIS_TENAGA = [
    ('dokter', 'Dokter'),
    ('bidan', 'Bidan'),
    ('perawat', 'Perawat'),
    ('fisioterapis', 'Fisioterapis'),
    ('tenaga_farmasi', 'Tenaga Teknis Kefarmasian'),
    ('administrasi', 'Petugas Administrasi'),
]
TENAGA_MEDIS = ('dokter', 'bidan', 'perawat', 'fisioterapis')


class HrEmployee(models.Model):
    """Pegawai klinik memakai model standar hr.employee."""
    _inherit = 'hr.employee'

    jenis_tenaga = fields.Selection(JENIS_TENAGA, string='Jenis Tenaga', tracking=True)
    # STR/SIP dicetak pada resep, sehingga tidak dibatasi grup HR.
    no_str = fields.Char('No. STR')
    no_sip = fields.Char('No. SIP')
    is_tenaga_medis = fields.Boolean(
        'Tenaga Medis', compute='_compute_is_tenaga_medis', store=True)

    @api.depends('jenis_tenaga')
    def _compute_is_tenaga_medis(self):
        for employee in self:
            employee.is_tenaga_medis = employee.jenis_tenaga in TENAGA_MEDIS


class HrEmployeePublic(models.Model):
    """Pengguna tanpa hak HR (bidan, admin) membaca pegawai lewat profil publik."""
    _inherit = 'hr.employee.public'

    jenis_tenaga = fields.Selection(JENIS_TENAGA, string='Jenis Tenaga', readonly=True)
    no_str = fields.Char('No. STR', readonly=True)
    no_sip = fields.Char('No. SIP', readonly=True)
    is_tenaga_medis = fields.Boolean('Tenaga Medis', readonly=True)
