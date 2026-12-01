from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class MMSRequestRescheduleWizard(models.TransientModel):
    _name = "mms.request.reschedule.wizard"
    _description = "Reschedule Machinery Maintenance"

    request_id = fields.Many2one("maintenance.request", required=True, readonly=True)
    current_schedule_date = fields.Datetime(
        related="request_id.schedule_date",
        string="Currently Scheduled",
    )
    plan_id = fields.Many2one(related="request_id.it_maintenance_plan_id")
    plan_schedule_basis = fields.Selection(related="plan_id.schedule_basis")
    new_schedule_date = fields.Datetime(string="New Date and Time", required=True)
    reason = fields.Text(required=True)
    shift_plan = fields.Boolean(
        string="Shift Following Occurrences",
        help="Fixed-calendar plans only: count the plan's next due date from "
        "the new date instead of the original calendar.",
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        request = self.env["maintenance.request"].browse(values.get("request_id"))
        if request.schedule_date and "new_schedule_date" in fields_list:
            values["new_schedule_date"] = request.schedule_date
        return values

    def action_confirm(self):
        self.ensure_one()
        request = self.request_id
        if request.stage_id.done:
            raise ValidationError(_("Completed requests cannot be rescheduled."))
        if self.new_schedule_date == request.schedule_date:
            raise ValidationError(_("Choose a different date to reschedule."))
        values = {"schedule_date": self.new_schedule_date}
        if request.schedule_date and request.schedule_end:
            values["schedule_end"] = self.new_schedule_date + (
                request.schedule_end - request.schedule_date
            )
        request.with_context(mms_reschedule_reason=self.reason.strip()).write(values)
        if self.shift_plan and request.it_maintenance_plan_id:
            request.it_maintenance_plan_id.sudo()._mms_shift_series(
                fields.Datetime.context_timestamp(request, self.new_schedule_date).date()
            )
        return {"type": "ir.actions.act_window_close"}
