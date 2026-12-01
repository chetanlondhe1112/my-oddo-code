"""Stage checklists (feedback items 4 and 6).

A template lists the work of one lifecycle stage, each task owned by a role.
Entering the stage starts a new round of tasks on the machine; the owners
get one activity per role. Mandatory tasks must be done (or marked not
applicable by the Manager) before the machine can leave the stage along its
normal path:

* Installation   -> Start Commissioning
* Commissioning  -> Release to Production
* Decommissioned -> Dispose

Standby preservation is recorded the same way but does not block anything.
"""

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

from .maintenance_equipment import MMS_CHECKLIST_GATES, MMS_CHECKLIST_STAGES  # noqa: F401
from .mms_roles import MMS_MANAGER_GROUP, mms_group_users, mms_role_label, mms_user_in



class MMSChecklistTemplate(models.Model):
    _name = "mms.checklist.template"
    _description = "Machinery Stage Checklist"
    _order = "stage, id"

    name = fields.Char(required=True, translate=True)
    stage = fields.Selection(MMS_CHECKLIST_STAGES, required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    line_ids = fields.One2many("mms.checklist.template.line", "template_id", string="Tasks", copy=True)


class MMSChecklistTemplateLine(models.Model):
    _name = "mms.checklist.template.line"
    _description = "Machinery Stage Checklist Task"
    _order = "sequence, id"

    template_id = fields.Many2one("mms.checklist.template", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Task", required=True, translate=True)
    instructions = fields.Text(translate=True)
    group_id = fields.Many2one("res.groups", string="Owner Role", required=True)
    mandatory = fields.Boolean(default=True)
    requires_attachment = fields.Boolean(
        string="Evidence Required",
        help="A file (report, certificate, photo) must be attached to complete it.",
    )


class MMSChecklistLine(models.Model):
    _name = "mms.checklist.line"
    _description = "Machinery Checklist Task"
    _order = "round desc, sequence, id"

    equipment_id = fields.Many2one(
        "maintenance.equipment", required=True, ondelete="cascade", index=True, readonly=True
    )
    company_id = fields.Many2one(related="equipment_id.company_id", store=True)
    stage = fields.Selection(MMS_CHECKLIST_STAGES, required=True, readonly=True)
    round = fields.Integer(
        readonly=True,
        help="Each entry into the stage starts a new round; earlier rounds stay as history.",
    )
    is_current = fields.Boolean(
        string="Current Round", default=True, readonly=True, index=True
    )
    sequence = fields.Integer(readonly=True)
    name = fields.Char(string="Task", required=True, readonly=True)
    instructions = fields.Text(readonly=True)
    group_id = fields.Many2one("res.groups", string="Owner Role", required=True, readonly=True)
    mandatory = fields.Boolean(readonly=True)
    requires_attachment = fields.Boolean(string="Evidence Required", readonly=True)
    state = fields.Selection(
        [("todo", "To Do"), ("done", "Done"), ("na", "Not Applicable")],
        default="todo",
        required=True,
        readonly=True,
    )
    note = fields.Text(help="What was done, readings, references.")
    attachment_ids = fields.Many2many(
        "ir.attachment",
        "mms_checklist_line_attachment_rel",
        "line_id",
        "attachment_id",
        string="Evidence",
    )
    done_by_id = fields.Many2one("res.users", string="Done By", readonly=True)
    done_role = fields.Char(string="Role", readonly=True)
    done_at = fields.Datetime(string="Done On", readonly=True)
    can_complete = fields.Boolean(compute="_compute_can_complete")
    is_mine = fields.Boolean(
        string="Waiting for Me",
        compute="_compute_can_complete",
        search="_search_is_mine",
        help="Open task of the current round owned by one of my roles.",
    )

    def _search_is_mine(self, operator, value):
        domain = [
            ("is_current", "=", True),
            ("state", "=", "todo"),
            ("group_id", "in", self.env.user.all_group_ids.ids),
        ]
        positive = (operator == "=") == bool(value)
        return domain if positive else ["!", "&", "&", *domain]

    @api.depends("group_id", "state")
    @api.depends_context("uid")
    def _compute_can_complete(self):
        is_manager = self.env.su or self.env.user.has_group(MMS_MANAGER_GROUP)
        for line in self:
            line.is_mine = line.state == "todo" and line.is_current and mms_user_in(self.env, line.group_id)
            line.can_complete = line.state == "todo" and line.is_current and (
                is_manager or mms_user_in(self.env, line.group_id)
            )

    def write(self, values):
        if not self.env.su and set(values) - {"note", "attachment_ids"}:
            raise AccessError(_("Checklist tasks change only through Done or Not Applicable."))
        if not self.env.su and any(line.state != "todo" or not line.is_current for line in self):
            raise UserError(_("A completed task cannot be changed."))
        if not self.env.su:
            for line in self:
                if not line.can_complete:
                    raise AccessError(_("%(task)s belongs to %(role)s.", task=line.name, role=line.group_id.name))
        return super().write(values)

    def action_done(self):
        for line in self:
            if not line.can_complete:
                raise AccessError(_("%(task)s belongs to %(role)s.", task=line.name, role=line.group_id.name))
            if line.requires_attachment and not line.attachment_ids:
                raise UserError(_("Attach the evidence for %s first (report, certificate or photo).", line.name))
            line._complete("done")
        return True

    def action_not_applicable(self):
        if not self.env.su and not self.env.user.has_group(MMS_MANAGER_GROUP):
            raise AccessError(_("Only the Maintenance Manager can mark a task not applicable."))
        for line in self:
            if not (line.note or "").strip():
                raise UserError(_("Write in the note why %s does not apply.", line.name))
            line._complete("na")
        return True

    def _complete(self, state):
        self.ensure_one()
        self.sudo().write(
            {
                "state": state,
                "done_by_id": self.env.user.id,
                "done_role": mms_role_label(self.env, self.env.user),
                "done_at": fields.Datetime.now(),
            }
        )
        stage_label = dict(MMS_CHECKLIST_STAGES)[self.stage]
        self.env["mms.lifecycle.event"].mms_record(
            self.equipment_id,
            "checklist",
            _("%(stage)s: %(task)s %(state)s", stage=stage_label, task=self.name,
              state=_("done") if state == "done" else _("not applicable")),
            details=self.note or False,
        )
        # Close the role's checklist activity once it has nothing left.
        remaining = self.equipment_id.mms_checklist_line_ids.filtered(
            lambda l: l.is_current and l.state == "todo" and l.group_id == self.group_id
        )
        if not remaining:
            activity_type = self.env.ref("it_maintenance.mail_activity_type_mms_checklist")
            users = mms_group_users(self.env, self.group_id)
            self.equipment_id.sudo().activity_ids.filtered(
                lambda a: a.activity_type_id == activity_type and a.user_id in users
            ).action_feedback(feedback=_("Checklist tasks completed"))
        self.equipment_id._mms_refresh_next_step_note()
