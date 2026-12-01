from odoo import fields, models

from .maintenance_equipment import MMS_LIFECYCLE_STAGES


class MMSMachineryLifecycleLog(models.Model):
    _name = "mms.machinery.lifecycle.log"
    _description = "Manufacturing Machinery Lifecycle History"
    _order = "changed_at desc, id desc"
    _rec_name = "equipment_id"

    equipment_id = fields.Many2one(
        "maintenance.equipment",
        string="Machinery",
        required=True,
        ondelete="restrict",
        index=True,
        readonly=True,
    )
    company_id = fields.Many2one(
        related="equipment_id.company_id",
        store=True,
        index=True,
    )
    machine_group_id = fields.Many2one(
        related="equipment_id.mms_machine_group_id",
        string="Machine Group",
        store=True,
    )
    previous_stage = fields.Selection(
        [("not_applicable", "Not Applicable"), *MMS_LIFECYCLE_STAGES],
        required=True,
        readonly=True,
    )
    new_stage = fields.Selection(MMS_LIFECYCLE_STAGES, required=True, readonly=True)
    effective_date = fields.Date(
        string="Effective Date",
        readonly=True,
        help="Business date of the change, entered by the user. The audit "
        "timestamp (Recorded At) is always the system time.",
    )
    changed_at = fields.Datetime(
        string="Recorded At",
        required=True,
        default=fields.Datetime.now,
        readonly=True,
    )
    changed_by_id = fields.Many2one(
        "res.users",
        string="Changed By",
        required=True,
        default=lambda self: self.env.user,
        readonly=True,
    )
    trigger = fields.Selection(
        [
            ("registration", "Registration"),
            ("manual", "Manual"),
            ("automatic", "Automatic"),
        ],
        default="manual",
        required=True,
        readonly=True,
    )
    request_id = fields.Many2one(
        "maintenance.request",
        string="Triggering Request",
        readonly=True,
        ondelete="set null",
    )
    reason = fields.Text(required=True, readonly=True)
