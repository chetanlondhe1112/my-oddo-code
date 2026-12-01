"""Delivery and incoming inspection of a machine (feedback items 1 and 3).

Stores records the delivery (GRN, vehicle, date) and sends it to Quality.
The Quality Inspector works through the checklist and records a decision:

* Accepted                -> Stores can Mark Received;
* Accepted with remarks   -> same, the remarks stay on record as a punch list;
* Rejected                -> the machine stays in Procurement and Procurement
                             is asked to arrange return or replacement.

Remarks are mandatory unless the decision is a clean acceptance. Each
re-delivery gets its own inspection; the latest decided one counts.
"""

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from .mms_roles import MMS_MANAGER_GROUP, mms_group_users

CHECK_FIELDS = (
    "check_packaging",
    "check_nameplate",
    "check_accessories",
    "check_documents",
    "check_visual",
)


class MMSReceiptInspection(models.Model):
    _name = "mms.receipt.inspection"
    _description = "Machinery Receipt Inspection"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Reference", readonly=True, copy=False, default=lambda self: self.env._("New"))
    equipment_id = fields.Many2one(
        "maintenance.equipment",
        string="Machinery",
        required=True,
        index=True,
        domain="[('is_mms_asset', '=', True), ('mms_lifecycle_stage', '=', 'procurement')]",
        tracking=True,
    )
    company_id = fields.Many2one(related="equipment_id.company_id", store=True)
    state = fields.Selection(
        [
            ("draft", "Delivery Recorded"),
            ("inspection", "Waiting for Quality"),
            ("decided", "Decided"),
        ],
        default="draft",
        required=True,
        tracking=True,
    )
    # Stores
    grn_number = fields.Char(string="GRN Number", required=True, tracking=True)
    delivery_date = fields.Date(default=fields.Date.context_today, required=True)
    vehicle_number = fields.Char(string="Vehicle")
    delivery_note = fields.Char(string="Delivery Note / Invoice")
    received_by_id = fields.Many2one(
        "res.users", string="Received By (Stores)", default=lambda self: self.env.user, readonly=True
    )
    # Quality
    inspector_id = fields.Many2one("res.users", string="Inspected By", readonly=True, tracking=True)
    inspected_at = fields.Datetime(readonly=True)
    check_packaging = fields.Boolean(string="No transit damage to crates or machine")
    check_nameplate = fields.Boolean(string="Nameplate and serial match the PO")
    check_accessories = fields.Boolean(string="Accessories complete against packing list")
    check_documents = fields.Boolean(string="Manuals and certificates received")
    check_visual = fields.Boolean(string="Visual condition acceptable (paint, guards, cables)")
    serial_observed = fields.Char(
        string="Serial on Nameplate",
        help="Serial number read from the machine's nameplate.",
    )
    serial_expected = fields.Char(related="equipment_id.serial_no", string="Serial in MMS")
    serial_mismatch = fields.Boolean(compute="_compute_serial_mismatch")
    decision = fields.Selection(
        [
            ("accepted", "Accepted"),
            ("accepted_remarks", "Accepted with Remarks"),
            ("rejected", "Rejected"),
        ],
        tracking=True,
    )
    remarks = fields.Text(
        tracking=True,
        help="What is wrong or still open. Required unless the delivery is accepted clean.",
    )
    all_checks_passed = fields.Boolean(compute="_compute_all_checks_passed")

    @api.depends("serial_observed", "equipment_id.serial_no")
    def _compute_serial_mismatch(self):
        for inspection in self:
            observed = (inspection.serial_observed or "").strip().upper()
            expected = (inspection.equipment_id.serial_no or "").strip().upper()
            inspection.serial_mismatch = bool(observed and expected and observed != expected)

    @api.depends(*CHECK_FIELDS)
    def _compute_all_checks_passed(self):
        for inspection in self:
            inspection.all_checks_passed = all(inspection[f] for f in CHECK_FIELDS)

    @api.constrains("delivery_date")
    def _check_delivery_date(self):
        today = fields.Date.context_today(self)
        for inspection in self:
            if inspection.delivery_date and inspection.delivery_date > today:
                raise ValidationError(_("The delivery date cannot be in the future."))

    @api.model_create_multi
    def create(self, vals_list):
        for values in vals_list:
            if values.get("name", _("New")) == _("New"):
                values["name"] = self.env["ir.sequence"].next_by_code("mms.receipt.inspection") or _("New")
        inspections = super().create(vals_list)
        for inspection in inspections:
            if inspection.equipment_id.mms_lifecycle_stage != "procurement":
                raise UserError(_("A delivery can only be recorded while the machine is in Procurement."))
            if not self.env.su and not self._user_is("it_maintenance.group_mms_stores"):
                raise AccessError(_("Deliveries are recorded by Stores or the Maintenance Manager."))
            inspection._timeline(
                _("Delivery recorded: %s", inspection.grn_number),
                details=", ".join(
                    filter(None, [inspection.vehicle_number and _("vehicle %s", inspection.vehicle_number),
                                  inspection.delivery_note])
                ) or False,
            )
        return inspections

    def write(self, values):
        decided = self.filtered(lambda i: i.state == "decided")
        if decided and not self.env.su and set(values) - {"message_main_attachment_id"}:
            raise UserError(_("A decided inspection cannot be changed. Record a new delivery instead."))
        return super().write(values)

    # ------------------------------------------------------------------

    def _user_is(self, xmlid):
        return self.env.user.has_group(xmlid) or self.env.user.has_group(MMS_MANAGER_GROUP)

    def _timeline(self, summary, details=False, system=False, assigned_users=None):
        self.ensure_one()
        self.env["mms.lifecycle.event"].mms_record(
            self.equipment_id, "inspection", summary, details=details,
            system=system, assigned_users=assigned_users,
        )

    def action_send_to_quality(self):
        for inspection in self:
            if inspection.state != "draft":
                continue
            if not self.env.su and not self._user_is("it_maintenance.group_mms_stores"):
                raise AccessError(_("Stores sends the delivery to Quality."))
            inspection.sudo().state = "inspection"
            quality = mms_group_users(self.env, self.env.ref("it_maintenance.group_mms_quality"))
            for user in quality:
                inspection.sudo().activity_schedule(
                    act_type_xmlid="mail.mail_activity_data_todo",
                    summary=_("Inspect delivery %(grn)s: %(machine)s",
                              grn=inspection.grn_number, machine=inspection.equipment_id.name),
                    user_id=user.id,
                )
            inspection._timeline(
                _("Sent to Quality for incoming inspection"), system=True, assigned_users=quality
            )
        return True

    def action_record_decision(self):
        for inspection in self:
            if inspection.state != "inspection":
                raise UserError(_("Send the delivery to Quality first."))
            if not self.env.su and not self._user_is("it_maintenance.group_mms_quality"):
                raise AccessError(_("Only a Quality Inspector records the inspection decision."))
            if not inspection.decision:
                raise UserError(_("Choose Accepted, Accepted with Remarks or Rejected."))
            remarks = (inspection.remarks or "").strip()
            if inspection.decision != "accepted" and not remarks:
                raise UserError(_("Write the remarks: what is wrong or still open."))
            if inspection.decision == "accepted" and not inspection.all_checks_passed:
                raise UserError(_("Not every check passed. Use Accepted with Remarks or Rejected, "
                                  "and describe the open points."))
            if inspection.serial_mismatch and inspection.decision != "rejected" and not remarks:
                raise UserError(_("The nameplate serial does not match MMS. Explain it in the remarks."))
            inspection.sudo().write(
                {"state": "decided", "inspector_id": self.env.user.id, "inspected_at": fields.Datetime.now()}
            )
            inspection.sudo().activity_ids.action_feedback(
                feedback=dict(inspection._fields["decision"]._description_selection(self.env))[inspection.decision]
            )
            inspection._after_decision()
        return True

    def _after_decision(self):
        self.ensure_one()
        machine = self.equipment_id
        label = dict(self._fields["decision"]._description_selection(self.env))[self.decision]
        if self.decision == "rejected":
            procurement = mms_group_users(self.env, self.env.ref("it_maintenance.group_mms_procurement"))
            for user in procurement:
                machine.sudo().activity_schedule(
                    act_type_xmlid="mail.mail_activity_data_todo",
                    summary=_("Delivery rejected: arrange return or replacement for %s", machine.name),
                    note=_("%(grn)s rejected by Quality: %(remarks)s", grn=self.grn_number, remarks=self.remarks),
                    user_id=user.id,
                )
            machine.message_post(body=_("Delivery %(grn)s rejected by Quality: %(remarks)s",
                                        grn=self.grn_number, remarks=self.remarks))
            self._timeline(_("Delivery rejected (%s)", self.grn_number), details=self.remarks)
            self._timeline(
                _("Vendor action: arrange return or replacement"),
                system=True, assigned_users=procurement,
            )
            return
        self._timeline(_("%(decision)s (%(grn)s)", decision=label, grn=self.grn_number),
                       details=self.remarks or False)
        machine.message_post(body=_("Receipt inspection %(ref)s: %(decision)s.", ref=self.name, decision=label))
        # Stores already holds the "Mark Received" next step; refresh its note.
        machine._mms_assign_next_step()
