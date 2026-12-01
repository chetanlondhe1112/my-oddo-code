"""Machinery requests and their multi-level approval.

One request model carries every decision that needs approval:

* new machine   -> on final approval MMS registers the machine in Planned;
* overhaul      -> opens the Overhaul gate for that machine;
* decommission  -> opens the Decommission gate;
* disposal      -> opens the Dispose gate and sets the disposal method.

The approval route is built from ``mms.approval.rule`` at submission: every
active rule for the request type whose minimum amount the request reaches
becomes one level, in sequence order. Levels are decided one at a time.
"""

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from .maintenance_equipment import MMS_LIFECYCLE_STAGES
from .mms_roles import mms_group_users, mms_user_in

MMS_REQUEST_TYPES = [
    ("new_machine", "New Machine"),
    ("overhaul", "Overhaul / Rebuild"),
    ("decommission", "Decommission"),
    ("disposal", "Disposal"),
]

# Lifecycle stage a request type unlocks, and the stage the machine must be in
# when the request is raised (new machines have no machine yet).
MMS_REQUEST_TARGET_STAGE = {
    "overhaul": "overhaul",
    "decommission": "decommissioned",
    "disposal": "disposed",
}
MMS_REQUEST_ALLOWED_FROM = {
    "overhaul": ("operational", "under_maintenance"),
    "decommission": ("operational", "under_maintenance", "overhaul", "standby"),
    "disposal": ("decommissioned",),
}

DISPOSAL_METHODS = [
    ("scrapped", "Scrapped"),
    ("sold", "Sold"),
    ("transferred", "Transferred to Another Site"),
    ("returned", "Returned to Vendor / Lessor"),
]


class MMSApprovalRule(models.Model):
    _name = "mms.approval.rule"
    _description = "Machinery Approval Level"
    _order = "request_type, sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    request_type = fields.Selection(MMS_REQUEST_TYPES, required=True)
    group_id = fields.Many2one(
        "res.groups",
        string="Approver Role",
        required=True,
        help="Any user holding this role can decide the level.",
    )
    min_amount = fields.Monetary(
        string="From Amount",
        currency_field="currency_id",
        help="The level applies when the request amount (budget, estimated "
        "cost or disposal value, in company currency) is at least this much. "
        "0 means always.",
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    currency_id = fields.Many2one(related="company_id.currency_id")

    @api.constrains("min_amount")
    def _check_min_amount(self):
        if any(rule.min_amount < 0 for rule in self):
            raise ValidationError(_("The minimum amount of an approval level cannot be negative."))


class MMSApprovalLine(models.Model):
    _name = "mms.approval.line"
    _description = "Machinery Approval Decision"
    _order = "request_id, sequence, id"

    request_id = fields.Many2one(
        "mms.machinery.request", required=True, ondelete="cascade", index=True, readonly=True
    )
    sequence = fields.Integer(readonly=True)
    name = fields.Char(string="Level", required=True, readonly=True)
    group_id = fields.Many2one("res.groups", string="Approver Role", required=True, readonly=True)
    state = fields.Selection(
        [
            ("waiting", "Waiting"),
            ("pending", "To Decide"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        ],
        default="waiting",
        required=True,
        readonly=True,
    )
    approver_id = fields.Many2one("res.users", string="Decided By", readonly=True)
    decided_at = fields.Datetime(string="Decided On", readonly=True)
    comment = fields.Text(readonly=True)


class MMSMachineryRequest(models.Model):
    _name = "mms.machinery.request"
    _description = "Machinery Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Reference", readonly=True, copy=False, default=lambda self: self.env._("New"))
    request_type = fields.Selection(
        MMS_REQUEST_TYPES, required=True, default="new_machine", tracking=True
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("submitted", "Waiting for Approval"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("done", "Completed"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        tracking=True,
        copy=False,
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    requested_by_id = fields.Many2one(
        "res.users", string="Requested By", required=True,
        default=lambda self: self.env.user, tracking=True,
    )
    request_date = fields.Date(default=fields.Date.context_today, required=True)
    justification = fields.Text(
        required=True,
        help="Why this is needed: production need, capacity, safety, cost.",
    )

    # -- new machine ----------------------------------------------------
    machine_name = fields.Char(string="Machine", tracking=True)
    machine_type = fields.Selection(
        lambda self: self.env["maintenance.equipment"]._fields["mms_machine_type"].selection,
        string="Machine Type",
    )
    criticality = fields.Selection(
        lambda self: self.env["maintenance.equipment"]._fields["mms_criticality"].selection,
        string="Proposed Criticality",
    )
    machine_group_id = fields.Many2one("mms.machine.group", string="Machine Group")
    production_line = fields.Char()
    maintenance_team_id = fields.Many2one("maintenance.team", string="Maintenance Team")
    capacity = fields.Char(string="Required Capacity", help="e.g. 1,200 brackets per shift")
    required_by = fields.Date(string="Required By")
    budget_amount = fields.Monetary(string="Budget", currency_field="currency_id", tracking=True)
    capex_reference = fields.Char(string="Capex Reference", tracking=True)

    # -- existing machine (overhaul, decommission, disposal) -------------
    equipment_id = fields.Many2one(
        "maintenance.equipment",
        string="Machinery",
        domain="[('is_mms_asset', '=', True)]",
        tracking=True,
        index=True,
    )
    machine_stage = fields.Selection(
        MMS_LIFECYCLE_STAGES, related="equipment_id.mms_lifecycle_stage", string="Machine Stage"
    )
    estimated_cost = fields.Monetary(string="Estimated Cost", currency_field="currency_id", tracking=True)
    disposal_method = fields.Selection(DISPOSAL_METHODS, tracking=True)
    disposal_value = fields.Monetary(
        string="Expected Recovery Value", currency_field="currency_id", tracking=True
    )

    # -- approval ---------------------------------------------------------
    amount = fields.Monetary(
        string="Amount for Approval",
        currency_field="currency_id",
        compute="_compute_amount",
        store=True,
    )
    approval_line_ids = fields.One2many("mms.approval.line", "request_id", string="Approvals")
    pending_line_id = fields.Many2one(
        "mms.approval.line", compute="_compute_pending", string="Current Level"
    )
    pending_role = fields.Char(string="Waiting For", compute="_compute_pending")
    can_decide = fields.Boolean(compute="_compute_pending", search="_search_can_decide")
    submitted_at = fields.Datetime(readonly=True, copy=False)
    approved_at = fields.Datetime(readonly=True, copy=False)
    approval_hours = fields.Float(
        string="Approval Time (Hours)",
        compute="_compute_approval_hours",
        store=True,
        help="From submission to final approval.",
    )
    event_ids = fields.One2many("mms.lifecycle.event", "machinery_request_id", string="Timeline")

    @api.depends("request_type", "budget_amount", "estimated_cost", "disposal_value")
    def _compute_amount(self):
        for request in self:
            request.amount = {
                "new_machine": request.budget_amount,
                "overhaul": request.estimated_cost,
                "disposal": request.disposal_value,
            }.get(request.request_type, 0.0)

    @api.depends("approval_line_ids.state")
    @api.depends_context("uid")
    def _compute_pending(self):
        for request in self:
            line = request.approval_line_ids.filtered(lambda l: l.state == "pending")[:1]
            request.pending_line_id = line
            request.pending_role = line.group_id.name if line else False
            request.can_decide = bool(
                line
                and request.state == "submitted"
                and mms_user_in(self.env, line.group_id)
                and (self.env.su or self.env.user != request.requested_by_id)
            )

    def _search_can_decide(self, operator, value):
        if operator not in ("=", "!=") or not isinstance(value, bool):
            raise UserError(_("Unsupported search on 'can decide'."))
        domain = [
            ("state", "=", "submitted"),
            ("requested_by_id", "!=", self.env.uid),
            ("approval_line_ids", "any", [
                ("state", "=", "pending"),
                ("group_id", "in", self.env.user.all_group_ids.ids),
            ]),
        ]
        if (operator == "=") == value:
            return domain
        return ["!", *domain] if len(domain) == 1 else ["!", "&", "&", *domain]

    @api.depends("submitted_at", "approved_at")
    def _compute_approval_hours(self):
        for request in self:
            if request.submitted_at and request.approved_at:
                delta = request.approved_at - request.submitted_at
                request.approval_hours = round(delta.total_seconds() / 3600.0, 2)
            else:
                request.approval_hours = 0.0

    @api.constrains("budget_amount", "estimated_cost", "disposal_value")
    def _check_amounts(self):
        for request in self:
            if min(request.budget_amount, request.estimated_cost, request.disposal_value) < 0:
                raise ValidationError(_("Amounts on a machinery request cannot be negative."))

    @api.model_create_multi
    def create(self, vals_list):
        for values in vals_list:
            if values.get("name", _("New")) == _("New"):
                values["name"] = self.env["ir.sequence"].next_by_code("mms.machinery.request") or _("New")
        requests = super().create(vals_list)
        for request in requests:
            request._timeline("note", _("Request %(ref)s raised: %(what)s",
                                        ref=request.name, what=request._what()))
        return requests

    def write(self, values):
        locked = {"request_type", "budget_amount", "estimated_cost", "disposal_value",
                  "equipment_id", "machine_name", "disposal_method"}
        if (
            not self.env.su
            and locked & set(values)
            and any(r.state not in ("draft", "rejected") for r in self)
        ):
            raise UserError(_("A request under approval or approved cannot be changed. "
                              "Reject it and resubmit to change it."))
        return super().write(values)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _what(self):
        self.ensure_one()
        type_label = dict(self._fields["request_type"]._description_selection(self.env))[
            self.request_type
        ]
        subject = self.machine_name if self.request_type == "new_machine" else self.equipment_id.display_name
        return f"{type_label} - {subject or '-'}"

    def _timeline(self, event_type, summary, details=False, system=False, assigned_users=None):
        self.ensure_one()
        self.env["mms.lifecycle.event"].mms_record(
            self.equipment_id,
            event_type,
            summary,
            details=details,
            system=system,
            assigned_users=assigned_users,
            machinery_request=self,
        )

    def _check_ready_to_submit(self):
        self.ensure_one()
        missing = []
        if not (self.justification or "").strip():
            missing.append(_("Justification"))
        if self.request_type == "new_machine":
            for field_name in ("machine_name", "machine_type", "criticality", "budget_amount"):
                if not self[field_name]:
                    missing.append(self._fields[field_name]._description_string(self.env))
        else:
            if not self.equipment_id:
                missing.append(_("Machinery"))
            elif self.equipment_id.mms_lifecycle_stage not in MMS_REQUEST_ALLOWED_FROM[self.request_type]:
                raise UserError(
                    _(
                        "%(machine)s is in stage %(stage)s; a %(type)s request needs it in: %(allowed)s.",
                        machine=self.equipment_id.display_name,
                        stage=self.equipment_id._mms_stage_label(self.equipment_id.mms_lifecycle_stage),
                        type=self._what().split(" - ")[0],
                        allowed=", ".join(
                            self.equipment_id._mms_stage_label(s)
                            for s in MMS_REQUEST_ALLOWED_FROM[self.request_type]
                        ),
                    )
                )
            if self.request_type == "overhaul" and not self.estimated_cost:
                missing.append(_("Estimated Cost"))
            if self.request_type == "disposal" and not self.disposal_method:
                missing.append(_("Disposal Method"))
        if missing:
            raise UserError(_("Complete before submitting: %s", ", ".join(missing)))

    def _build_route(self):
        self.ensure_one()
        rules = self.env["mms.approval.rule"].sudo().search(
            [
                ("request_type", "=", self.request_type),
                ("company_id", "=", self.company_id.id),
            ]
        )
        rules = rules.filtered(lambda r: self.amount >= r.min_amount)
        if not rules:
            raise UserError(
                _("No approval level is configured for %s requests. Ask the "
                  "Maintenance Manager to set them under Configuration.",
                  self._what().split(" - ")[0])
            )
        self.approval_line_ids.sudo().unlink()
        self.env["mms.approval.line"].sudo().create(
            [
                {
                    "request_id": self.id,
                    "sequence": index,
                    "name": rule.name,
                    "group_id": rule.group_id.id,
                    "state": "pending" if index == 0 else "waiting",
                }
                for index, rule in enumerate(rules)
            ]
        )

    def _notify_pending(self):
        """Give the current level to its approvers as an activity."""
        for request in self:
            line = request.approval_line_ids.filtered(lambda l: l.state == "pending")[:1]
            if not line:
                continue
            approvers = mms_group_users(self.env, line.group_id) - request.requested_by_id
            for user in approvers:
                request.sudo().activity_schedule(
                    act_type_xmlid="mail.mail_activity_data_todo",
                    summary=_("Approve %(ref)s (%(level)s)", ref=request.name, level=line.name),
                    note=_("%(what)s. Amount: %(amount)s %(currency)s.",
                           what=request._what(), amount=request.amount,
                           currency=request.currency_id.name),
                    user_id=user.id,
                )
            request._timeline(
                "handoff",
                _("Approval needed: %s", line.name),
                details=request._what(),
                system=True,
                assigned_users=approvers,
            )

    def _close_my_activities(self, feedback):
        todo = self.env.ref("mail.mail_activity_data_todo")
        for request in self:
            request.sudo().activity_ids.filtered(
                lambda a: a.activity_type_id == todo
            ).action_feedback(feedback=feedback)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_submit(self):
        for request in self:
            if request.state not in ("draft", "rejected"):
                raise UserError(_("Only draft or rejected requests can be submitted."))
            if not self.env.su and self.env.user != request.requested_by_id and not self.env.user.has_group(
                "it_maintenance.group_it_maintenance_manager"
            ):
                raise AccessError(_("Only the requester or a Maintenance Manager can submit this request."))
            request._check_ready_to_submit()
            request._build_route()
            request.sudo().write(
                {"state": "submitted", "submitted_at": fields.Datetime.now(), "approved_at": False}
            )
            request._timeline("approval", _("Submitted for approval: %s", request.name),
                              details=request.justification)
            request._notify_pending()
        return True

    def _decide(self, approve, comment):
        self.ensure_one()
        comment = (comment or "").strip()
        if self.state != "submitted":
            raise UserError(_("%s is not waiting for approval.", self.name))
        line = self.approval_line_ids.filtered(lambda l: l.state == "pending")[:1]
        if not self.can_decide:
            if line and not self.env.su and self.env.user == self.requested_by_id:
                raise AccessError(_("You cannot approve or reject your own request."))
            raise AccessError(
                _("%(ref)s is waiting for %(role)s.", ref=self.name, role=line.group_id.name or "-")
            )
        if not approve and not comment:
            raise UserError(_("Give the reason for rejecting, so the requester can correct it."))
        line.sudo().write(
            {
                "state": "approved" if approve else "rejected",
                "approver_id": self.env.user.id,
                "decided_at": fields.Datetime.now(),
                "comment": comment or False,
            }
        )
        self._close_my_activities(
            _("%(decision)s by %(user)s", decision=_("Approved") if approve else _("Rejected"),
              user=self.env.user.name)
        )
        self._timeline(
            "approval",
            (_("Approved: %s", line.name) if approve else _("Rejected: %s", line.name)),
            details=comment or False,
        )
        if not approve:
            self.sudo().write({"state": "rejected"})
            self.sudo().activity_schedule(
                act_type_xmlid="mail.mail_activity_data_todo",
                summary=_("%s was rejected", self.name),
                note=_("%(level)s rejected it: %(comment)s", level=line.name, comment=comment),
                user_id=self.requested_by_id.id,
            )
            self.message_post(body=_("Rejected at %(level)s: %(comment)s", level=line.name, comment=comment))
            return True
        following = self.approval_line_ids.filtered(lambda l: l.state == "waiting")[:1]
        if following:
            following.sudo().state = "pending"
            self._notify_pending()
            return True
        self.sudo().write({"state": "approved", "approved_at": fields.Datetime.now()})
        self.message_post(body=_("Fully approved."))
        self._timeline("approval", _("Fully approved: %s", self.name), system=True)
        self._on_approved()
        return True

    def action_approve(self, comment=None):
        for request in self:
            request._decide(True, comment)
        return True

    def action_reject(self, comment=None):
        for request in self:
            request._decide(False, comment)
        return True

    def action_open_decision(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Decide %s", self.name),
            "res_model": "mms.approval.decision.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_request_id": self.id,
                "default_approve": self.env.context.get("mms_approve", True),
            },
        }

    def action_cancel(self):
        for request in self:
            if request.state in ("done", "cancelled"):
                continue
            if not self.env.su and self.env.user != request.requested_by_id and not self.env.user.has_group(
                "it_maintenance.group_it_maintenance_manager"
            ):
                raise AccessError(_("Only the requester or a Maintenance Manager can cancel this request."))
            request.sudo().write({"state": "cancelled"})
            request._close_my_activities(_("Request cancelled"))
            request._timeline("approval", _("Request cancelled: %s", request.name))
        return True

    def action_view_machine(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "maintenance.equipment",
            "res_id": self.equipment_id.id,
            "view_mode": "form",
        }

    # ------------------------------------------------------------------
    # Effects of approval
    # ------------------------------------------------------------------

    def _on_approved(self):
        self.ensure_one()
        if self.request_type == "new_machine":
            self._register_machine()
            return
        if self.request_type == "disposal" and not self.equipment_id.mms_disposal_method:
            self.equipment_id.sudo().with_context(mms_lifecycle_internal=True).write(
                {"mms_disposal_method": self.disposal_method}
            )
        if self.equipment_id:
            # The approved move becomes the machine's next step.
            self.equipment_id._mms_assign_next_step()

    def _register_machine(self):
        team = self.maintenance_team_id or self.machine_group_id.maintenance_team_id
        if not team:
            team = self.env["maintenance.team"].sudo().search(
                [("company_id", "in", (self.company_id.id, False))], limit=1
            )
        machine = self.env["maintenance.equipment"].sudo().with_context(
            mms_lifecycle_reason=_("Registered from approved request %s", self.name),
            mms_registered_by_request=True,
        ).create(
            {
                "name": self.machine_name,
                "is_mms_asset": True,
                "company_id": self.company_id.id,
                "mms_machine_type": self.machine_type,
                "mms_criticality": self.criticality,
                "mms_machine_group_id": self.machine_group_id.id,
                "mms_production_line": self.production_line or self.machine_group_id.name,
                "maintenance_team_id": team.id,
                "mms_request_id": self.id,
                "note": self.justification,
            }
        )
        # The request's own history now belongs to the machine's timeline.
        self.event_ids.sudo().write({"equipment_id": machine.id})
        self.sudo().write({"equipment_id": machine.id, "state": "done"})
        self.message_post(body=_("Machine %s registered in Planned.", machine.display_name))
        return machine

    def _mark_used(self):
        """The lifecycle move this request allowed has happened."""
        for request in self:
            request.sudo().write({"state": "done"})
            request._timeline("approval", _("%s completed", request.name), system=True)
