"""Operator shift check (autonomous maintenance) on an operational machine.

The operator ticks the routine checks at the start of a shift. Any item not
OK opens a maintenance work order for the machine's team straight away, so a
small abnormality is handled before it becomes a breakdown.
"""

from odoo import api, fields, models, _
from odoo.exceptions import UserError

SHIFT_ITEMS = (
    ("item_cleaning", "Machine and surroundings cleaned"),
    ("item_lubrication", "Lubrication levels OK"),
    ("item_noise", "No abnormal noise, vibration or heat"),
    ("item_guards", "Guards and emergency stops in place"),
    ("item_leaks", "No oil, air or coolant leaks"),
)


class MMSShiftCheck(models.Model):
    _name = "mms.shift.check"
    _description = "Machinery Shift Check"
    _order = "check_at desc, id desc"
    _rec_name = "equipment_id"

    equipment_id = fields.Many2one(
        "maintenance.equipment",
        string="Machinery",
        required=True,
        index=True,
        domain="[('is_mms_asset', '=', True), ('mms_lifecycle_stage', 'in', ('operational', 'standby'))]",
    )
    company_id = fields.Many2one(related="equipment_id.company_id", store=True)
    machine_group_id = fields.Many2one(related="equipment_id.mms_machine_group_id", store=True)
    check_at = fields.Datetime(string="Checked On", default=fields.Datetime.now, required=True, readonly=True)
    operator_id = fields.Many2one(
        "res.users", string="Operator", default=lambda self: self.env.user, required=True, readonly=True
    )
    shift = fields.Selection(
        [("a", "Shift A (06-14)"), ("b", "Shift B (14-22)"), ("c", "Shift C (22-06)")],
        required=True,
        default="a",
    )
    item_cleaning = fields.Boolean(string=SHIFT_ITEMS[0][1], default=True)
    item_lubrication = fields.Boolean(string=SHIFT_ITEMS[1][1], default=True)
    item_noise = fields.Boolean(string=SHIFT_ITEMS[2][1], default=True)
    item_guards = fields.Boolean(string=SHIFT_ITEMS[3][1], default=True)
    item_leaks = fields.Boolean(string=SHIFT_ITEMS[4][1], default=True)
    remarks = fields.Text()
    result = fields.Selection(
        [("ok", "All OK"), ("issue", "Issue Found")], compute="_compute_result", store=True
    )
    request_id = fields.Many2one("maintenance.request", string="Work Order Raised", readonly=True)

    @api.depends(*(name for name, _label in SHIFT_ITEMS))
    def _compute_result(self):
        for check in self:
            check.result = "ok" if all(check[name] for name, _label in SHIFT_ITEMS) else "issue"

    @api.model_create_multi
    def create(self, vals_list):
        checks = super().create(vals_list)
        for check in checks:
            machine = check.equipment_id
            if machine.mms_lifecycle_stage not in ("operational", "standby"):
                raise UserError(_("Shift checks are recorded on operational or standby machines."))
            failed = [label for name, label in SHIFT_ITEMS if not check[name]]
            if failed and not (check.remarks or "").strip():
                raise UserError(_("Describe the problem in the remarks: %s.", ", ".join(failed)))
            summary = (
                _("Shift check OK (%s)", dict(check._fields["shift"]._description_selection(self.env))[check.shift])
                if not failed
                else _("Shift check found an issue: %s", ", ".join(failed))
            )
            self.env["mms.lifecycle.event"].mms_record(machine, "shift_check", summary, details=check.remarks)
            if failed:
                request = self.env["maintenance.request"].sudo().create(
                    {
                        "name": _("Shift check: %(items)s on %(machine)s", items=", ".join(failed), machine=machine.name),
                        "equipment_id": machine.id,
                        "maintenance_team_id": machine.maintenance_team_id.id,
                        "user_id": machine.technician_user_id.id,
                        "maintenance_type": "corrective",
                        "failure_severity": "low",
                        "description": check.remarks,
                        "mms_shift_check_id": check.id,
                    }
                )
                check.sudo().request_id = request
        return checks
