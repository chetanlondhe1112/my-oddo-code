from odoo import api, fields, models

from .maintenance_equipment import MMS_LIFECYCLE_STAGES
from .mms_roles import mms_role_label

MMS_EVENT_TYPES = [
    ("registration", "Registration"),
    ("stage", "Stage Change"),
    ("handoff", "Hand-off"),
    ("override", "Manager Override"),
    ("approval", "Approval"),
    ("inspection", "Receipt Inspection"),
    ("checklist", "Checklist"),
    ("work_order", "Work Order"),
    ("spares", "Spares"),
    ("sla", "SLA / Escalation"),
    ("shift_check", "Shift Check"),
    ("note", "Note"),
]


class MMSLifecycleEvent(models.Model):
    """One row per thing that happened to a machine, by whom and in which role.

    The stage history (mms.machinery.lifecycle.log) records only stage moves.
    The timeline adds everything around them, so a demo or an audit can follow
    a machine from request to disposal. Rows are written by the system only
    and cannot be edited or deleted.
    """

    _name = "mms.lifecycle.event"
    _description = "Machinery Activity Timeline"
    _order = "event_at desc, id desc"
    _rec_name = "summary"

    equipment_id = fields.Many2one(
        "maintenance.equipment",
        string="Machinery",
        ondelete="cascade",
        index=True,
        readonly=True,
        help="Empty only for a new-machine request before the machine exists.",
    )
    machinery_request_id = fields.Many2one(
        "mms.machinery.request",
        string="Machinery Request",
        ondelete="set null",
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
    event_at = fields.Datetime(
        string="When",
        required=True,
        default=fields.Datetime.now,
        readonly=True,
    )
    event_type = fields.Selection(
        MMS_EVENT_TYPES, string="Type", required=True, readonly=True
    )
    stage = fields.Selection(
        MMS_LIFECYCLE_STAGES,
        string="Machine Stage",
        readonly=True,
        help="Lifecycle stage of the machine when this happened.",
    )
    user_id = fields.Many2one(
        "res.users",
        string="Done By",
        required=True,
        default=lambda self: self.env.user,
        readonly=True,
    )
    role = fields.Char(
        string="Role",
        readonly=True,
        help="Plant role of the person at the time, or System for automatic steps.",
    )
    summary = fields.Char(required=True, readonly=True)
    details = fields.Text(readonly=True)
    request_id = fields.Many2one(
        "maintenance.request",
        string="Work Order",
        readonly=True,
        ondelete="set null",
    )
    assigned_user_ids = fields.Many2many(
        "res.users",
        "mms_lifecycle_event_assigned_user_rel",
        "event_id",
        "user_id",
        string="Assigned To",
        readonly=True,
    )

    @api.model
    def mms_record(self, equipment, event_type, summary, details=False,
                   request=None, system=False, assigned_users=None,
                   machinery_request=None):
        """Append timeline rows for ``equipment`` (one per machine).

        Without a machine, a row is still written when it belongs to a
        machinery request (a new machine is only registered on approval).
        """
        machines = equipment.filtered("is_mms_asset") if equipment else equipment
        if not machines:
            if not machinery_request:
                return self.browse()
            machines = [self.env["maintenance.equipment"]]
        user = self.env.user
        role = mms_role_label(self.env, self.env.ref("base.user_root") if system else user)
        return self.sudo().create(
            [
                {
                    "equipment_id": machine.id or False,
                    "event_type": event_type,
                    "stage": machine.mms_lifecycle_stage or False,
                    "user_id": user.id,
                    "role": role,
                    "summary": summary,
                    "details": details or False,
                    "request_id": request.id if request else False,
                    "assigned_user_ids": [(6, 0, assigned_users.ids)] if assigned_users else False,
                    "machinery_request_id": machinery_request.id if machinery_request else False,
                }
                for machine in machines
            ]
        )
