from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    mms_enforce_process = fields.Boolean(
        string="Enforce MMS Process Steps",
        default=True,
        help="When set, lifecycle moves also need the process evidence of "
        "each step: an approved request for new machines, overhaul, "
        "decommission and disposal, an accepted receipt inspection, completed "
        "stage checklists and production's restart confirmation after a "
        "breakdown. Clear it only while migrating existing machinery.",
    )
    mms_budget_tolerance_pct = fields.Float(
        string="Budget Tolerance (%)",
        default=10.0,
        help="A purchase cost above the approved budget by more than this "
        "percentage needs Finance to approve the variance before procurement "
        "starts.",
    )
