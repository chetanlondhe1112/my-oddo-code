from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class MaintenanceTeam(models.Model):
    _inherit = "maintenance.team"

    mms_reminder_days = fields.Integer(
        string="Reminder Lead Time (Days)",
        default=1,
        help="Team members and the assigned technician are notified this "
        "many days before scheduled machinery maintenance. 0 disables the "
        "upcoming reminder (overdue escalation still applies).",
    )

    @api.constrains("mms_reminder_days")
    def _check_mms_reminder_days(self):
        for team in self:
            if team.mms_reminder_days < 0:
                raise ValidationError(_("Reminder lead time cannot be negative."))
