from odoo import fields, models


LIFECYCLE_LOG_STATES = [
    ("not_applicable", "Not an IT Asset"),
    ("requested", "Requested"),
    ("purchased", "Purchased"),
    ("received", "Received"),
    ("stock", "In Stock"),
    ("assigned", "Assigned"),
    ("in_use", "In Use"),
    ("repair", "Under Repair"),
    ("retired", "Retired"),
    ("disposed", "Disposed"),
]


class ITAssetLifecycleLog(models.Model):
    _name = "it.asset.lifecycle.log"
    _description = "IT Asset Lifecycle History"
    _order = "changed_at desc, id desc"
    _check_company_auto = True

    equipment_id = fields.Many2one(
        "maintenance.equipment",
        string="IT Asset",
        required=True,
        index=True,
        ondelete="restrict",
        check_company=True,
    )
    previous_state = fields.Selection(
        LIFECYCLE_LOG_STATES,
        required=True,
    )
    new_state = fields.Selection(
        LIFECYCLE_LOG_STATES,
        required=True,
    )
    changed_at = fields.Datetime(required=True, default=fields.Datetime.now, index=True)
    changed_by_id = fields.Many2one(
        "res.users",
        string="Changed By",
        required=True,
        default=lambda self: self.env.user,
        ondelete="restrict",
    )
    reason = fields.Char(required=True)
    company_id = fields.Many2one(
        "res.company",
        related="equipment_id.company_id",
        store=True,
        index=True,
    )
