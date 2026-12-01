from odoo import fields, models


class MMSApprovalDecisionWizard(models.TransientModel):
    _name = "mms.approval.decision.wizard"
    _description = "Approve or Reject a Machinery Request"

    request_id = fields.Many2one("mms.machinery.request", required=True, readonly=True)
    level = fields.Char(related="request_id.pending_line_id.name", string="Level")
    approve = fields.Boolean(default=True)
    comment = fields.Text(
        help="Optional when approving; required when rejecting so the "
        "requester knows what to correct."
    )

    def action_confirm(self):
        self.ensure_one()
        if self.approve:
            self.request_id.action_approve(self.comment)
        else:
            self.request_id.action_reject(self.comment)
        return {"type": "ir.actions.act_window_close"}
