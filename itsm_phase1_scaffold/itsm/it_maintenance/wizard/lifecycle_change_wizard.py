from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..models.maintenance_equipment import MMS_ALLOWED_TRANSITIONS, MMS_LIFECYCLE_STAGES
from ..models.mms_roles import mms_stage_owner_labels, mms_user_can_enter_stage

# A reason must say what happened ("PO P00127 approved by plant head"), not
# just name the stage ("Recived"). Kept to the wizard: code and data loading
# can still use short reasons.
MMS_MIN_REASON_LENGTH = 10


class MMSLifecycleChangeWizard(models.TransientModel):
    _name = "mms.lifecycle.change.wizard"
    _description = "Change Machinery Lifecycle Stage"

    equipment_id = fields.Many2one(
        "maintenance.equipment",
        required=True,
        readonly=True,
        domain="[('is_mms_asset', '=', True)]",
    )
    current_stage = fields.Selection(
        related="equipment_id.mms_lifecycle_stage",
        string="Current Stage",
    )
    new_stage = fields.Selection(MMS_LIFECYCLE_STAGES, required=True)
    effective_date = fields.Date(
        required=True,
        default=fields.Date.context_today,
        help="Business date of the change. It also fills the stage's date "
        "field (for example the commissioning date) when that is empty. "
        "It cannot be in the future.",
    )
    reason = fields.Text(required=True)
    allowed_stages = fields.Char(compute="_compute_checks")
    is_allowed = fields.Boolean(compute="_compute_checks")
    missing_requirements = fields.Text(compute="_compute_checks")
    date_in_future = fields.Boolean(compute="_compute_checks")
    role_blocked = fields.Boolean(compute="_compute_checks")
    stage_owners = fields.Char(string="Who Can Do This", compute="_compute_checks")

    @api.depends("equipment_id", "new_stage", "effective_date")
    def _compute_checks(self):
        labels = dict(MMS_LIFECYCLE_STAGES)
        today = fields.Date.context_today(self)
        for wizard in self:
            allowed = MMS_ALLOWED_TRANSITIONS.get(wizard.current_stage, ())
            wizard.allowed_stages = ", ".join(labels[stage] for stage in allowed) or "-"
            wizard.role_blocked = bool(
                wizard.new_stage and not mms_user_can_enter_stage(self.env, wizard.new_stage)
            )
            wizard.stage_owners = (
                ", ".join(mms_stage_owner_labels(self.env, wizard.new_stage))
                if wizard.new_stage
                else False
            )
            wizard.is_allowed = wizard.new_stage in allowed and not wizard.role_blocked
            wizard.missing_requirements = (
                "\n".join(wizard.equipment_id._mms_get_missing_requirements(wizard.new_stage))
                if wizard.equipment_id and wizard.new_stage
                else False
            )
            wizard.date_in_future = bool(
                wizard.effective_date and wizard.effective_date > today
            )

    def action_confirm(self):
        self.ensure_one()
        if len((self.reason or "").strip()) < MMS_MIN_REASON_LENGTH:
            raise ValidationError(
                _(
                    "Describe what happened in at least %(count)s characters, "
                    "for example a PO, GRN or test reference.",
                    count=MMS_MIN_REASON_LENGTH,
                )
            )
        self.equipment_id.mms_change_lifecycle_stage(
            self.new_stage,
            self.reason,
            effective_date=self.effective_date,
        )
        return {"type": "ir.actions.act_window_close"}
