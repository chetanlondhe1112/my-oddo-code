"""Spare parts requested on a work order and issued by Stores."""

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from .mms_roles import MMS_MANAGER_GROUP, mms_group_users


class MMSSpareRequestLine(models.Model):
    _name = "mms.spare.request.line"
    _description = "Spare Part Request"
    _order = "id"

    request_id = fields.Many2one(
        "maintenance.request", string="Work Order", required=True, ondelete="cascade", index=True
    )
    equipment_id = fields.Many2one(related="request_id.equipment_id", store=True)
    company_id = fields.Many2one(related="request_id.company_id", store=True)
    product_id = fields.Many2one("product.product", string="Spare Part", check_company=True)
    description = fields.Char(help="Part name or number when it is not in the product list.")
    quantity = fields.Float(default=1.0, required=True)
    state = fields.Selection(
        [("requested", "Requested"), ("issued", "Issued"), ("unavailable", "Not Available")],
        default="requested",
        required=True,
        readonly=True,
    )
    requested_by_id = fields.Many2one("res.users", default=lambda self: self.env.user, readonly=True)
    issued_by_id = fields.Many2one("res.users", string="Handled By (Stores)", readonly=True)
    issued_at = fields.Datetime(string="Handled On", readonly=True)
    stores_note = fields.Char(string="Stores Note")

    @api.constrains("quantity")
    def _check_quantity(self):
        if any(line.quantity <= 0 for line in self):
            raise ValidationError(_("Requested quantity must be positive."))

    @api.constrains("product_id", "description")
    def _check_part(self):
        for line in self:
            if not line.product_id and not (line.description or "").strip():
                raise ValidationError(_("Choose the spare part or describe it."))

    def _label(self):
        self.ensure_one()
        return f"{self.quantity:g} x {self.product_id.display_name or self.description}"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        stores = mms_group_users(self.env, self.env.ref("it_maintenance.group_mms_stores"))
        for request in lines.request_id:
            mine = lines.filtered(lambda l: l.request_id == request)
            parts = ", ".join(line._label() for line in mine)
            for user in stores:
                request.sudo().activity_schedule(
                    act_type_xmlid="mail.mail_activity_data_todo",
                    summary=_("Issue spares for %s", request.name),
                    note=parts,
                    user_id=user.id,
                )
            self.env["mms.lifecycle.event"].mms_record(
                request.equipment_id, "spares", _("Spares requested: %s", parts),
                request=request, assigned_users=stores,
            )
        return lines

    def _stores_check(self):
        if not self.env.su and not (
            self.env.user.has_group("it_maintenance.group_mms_stores")
            or self.env.user.has_group(MMS_MANAGER_GROUP)
        ):
            raise AccessError(_("Spares are issued by Stores."))

    def _handle(self, state):
        self._stores_check()
        for line in self:
            if line.state != "requested":
                raise UserError(_("%s has already been handled.", line._label()))
        self.sudo().write({"state": state, "issued_by_id": self.env.user.id, "issued_at": fields.Datetime.now()})
        for line in self:
            summary = (
                _("Spares issued: %s", line._label())
                if state == "issued"
                else _("Spares not available: %s", line._label())
            )
            self.env["mms.lifecycle.event"].mms_record(
                line.equipment_id, "spares", summary, details=line.stores_note or False, request=line.request_id
            )
            if state == "unavailable":
                procurement = mms_group_users(self.env, self.env.ref("it_maintenance.group_mms_procurement"))
                for user in procurement:
                    line.request_id.sudo().activity_schedule(
                        act_type_xmlid="mail.mail_activity_data_todo",
                        summary=_("Buy spare: %s", line._label()),
                        note=_("Needed for %s", line.request_id.name),
                        user_id=user.id,
                    )
        for request in self.request_id:
            if not request.mms_spare_line_ids.filtered(lambda l: l.state == "requested"):
                todo = self.env.ref("mail.mail_activity_data_todo")
                prefix = _("Issue spares")
                request.sudo().activity_ids.filtered(
                    lambda a: a.activity_type_id == todo and (a.summary or "").startswith(prefix)
                ).action_feedback(feedback=_("Spares handled"))
        return True

    def action_issue(self):
        return self._handle("issued")

    def action_unavailable(self):
        return self._handle("unavailable")

    def write(self, values):
        if not self.env.su and any(line.state != "requested" for line in self) and set(values) - {"stores_note"}:
            raise UserError(_("A handled spare request cannot be changed."))
        return super().write(values)
