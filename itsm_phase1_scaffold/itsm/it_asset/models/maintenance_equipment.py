from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


LIFECYCLE_STATES = [
    ("requested", "Requested"),
    ("purchased", "Purchased"),
    ("received", "Received"),
    ("stock", "In Stock"),
    ("assigned", "Assigned"),
    ("in_use", "In Use"),
    ("repair", "Under Repair"),
    ("retired", "Retired"),
    ("disposed", "Disposed"),
]

ALLOWED_TRANSITIONS = {
    "requested": {"purchased", "retired"},
    "purchased": {"received", "requested", "retired"},
    "received": {"stock", "assigned", "retired"},
    "stock": {"assigned", "retired"},
    "assigned": {"in_use", "stock", "repair", "retired"},
    "in_use": {"repair", "retired"},
    "repair": {"in_use", "assigned", "retired"},
    "retired": {"disposed"},
    "disposed": set(),
}


class MaintenanceEquipment(models.Model):
    _inherit = "maintenance.equipment"

    is_it_asset = fields.Boolean(
        string="IT Asset",
        tracking=True,
        copy=False,
        groups="it_asset.group_it_asset_manager",
    )
    it_lifecycle_state = fields.Selection(
        LIFECYCLE_STATES,
        string="IT Lifecycle Status",
        tracking=True,
        copy=False,
        index=True,
        groups="it_asset.group_it_asset_manager",
    )
    it_lifecycle_reason = fields.Char(
        string="Lifecycle Change Reason",
        copy=False,
        groups="it_asset.group_it_asset_manager",
    )
    it_service_id = fields.Many2one(
        "it.service",
        string="Supported IT Service",
        check_company=True,
        ondelete="restrict",
        index=True,
        groups="it_asset.group_it_asset_manager",
    )
    lot_id = fields.Many2one(
        "stock.lot",
        string="Inventory Serial Number",
        check_company=True,
        ondelete="restrict",
        index=True,
        domain="[('product_id.tracking', '=', 'serial')]",
        groups="it_asset.group_it_asset_manager",
    )
    purchase_order_id = fields.Many2one(
        "purchase.order",
        string="Purchase Order",
        check_company=True,
        ondelete="restrict",
        groups="it_asset.group_it_asset_manager",
    )
    account_asset_id = fields.Many2one(
        "account.asset",
        string="Accounting Asset",
        check_company=True,
        ondelete="restrict",
        groups="it_asset.group_it_asset_manager",
    )
    it_lifecycle_log_ids = fields.One2many(
        "it.asset.lifecycle.log",
        "equipment_id",
        string="IT Asset Lifecycle History",
        groups="it_asset.group_it_asset_manager",
        copy=False,
    )

    _unique_it_asset_lot = models.UniqueIndex(
        "(lot_id) WHERE lot_id IS NOT NULL",
        "An inventory serial number can be assigned to only one equipment record.",
    )
    _it_asset_requires_lifecycle = models.Constraint(
        "CHECK (is_it_asset OR it_lifecycle_state IS NULL)",
        "Only an IT asset can have an IT lifecycle status.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        prepared_vals = []
        for values in vals_list:
            values = values.copy()
            if values.get("lot_id"):
                lot = self.env["stock.lot"].browse(values["lot_id"])
                if values.get("serial_no") and values["serial_no"] != lot.name:
                    raise ValidationError(
                        _("The equipment serial number must match the selected inventory serial.")
                    )
                values["serial_no"] = lot.name
            if values.get("is_it_asset"):
                values.setdefault("it_lifecycle_state", "requested")
                values.setdefault("it_lifecycle_reason", _("Initial IT asset registration"))
            elif values.get("it_lifecycle_state"):
                raise ValidationError(
                    _("Select IT Asset before setting an IT lifecycle status.")
                )
            prepared_vals.append(values)

        equipment = super().create(prepared_vals)
        lifecycle_logs = [
            {
                "equipment_id": record.id,
                "previous_state": "not_applicable",
                "new_state": record.it_lifecycle_state,
                "changed_by_id": self.env.user.id,
                "reason": record.it_lifecycle_reason
                or _("Initial IT asset registration"),
            }
            for record in equipment
            if record.is_it_asset and record.it_lifecycle_state
        ]
        if lifecycle_logs:
            self.env["it.asset.lifecycle.log"].sudo().create(lifecycle_logs)
        return equipment

    def write(self, values):
        values = values.copy()
        if "lot_id" in values and values["lot_id"]:
            lot = self.env["stock.lot"].browse(values["lot_id"])
            if (
                values.get("serial_no")
                and values["serial_no"] != lot.name
            ):
                raise ValidationError(
                    _("The equipment serial number must match the selected inventory serial.")
                )
            values["serial_no"] = lot.name

        if values.get("is_it_asset") is True and "it_lifecycle_state" not in values:
            values["it_lifecycle_state"] = "requested"
            values.setdefault("it_lifecycle_reason", _("Initial IT asset registration"))
        elif values.get("is_it_asset") is False:
            values["it_lifecycle_state"] = False
            values.setdefault(
                "it_lifecycle_reason", _("Removed from the IT asset inventory")
            )

        changes = []
        state_is_changing = "it_lifecycle_state" in values
        new_state = values.get("it_lifecycle_state") if state_is_changing else False

        if state_is_changing:
            for equipment in self:
                is_it_asset = values.get("is_it_asset", equipment.is_it_asset)
                previous_state = equipment.it_lifecycle_state
                if new_state and not is_it_asset:
                    raise ValidationError(
                        _("Select IT Asset before setting an IT lifecycle status.")
                    )
                if previous_state == new_state:
                    continue
                if not is_it_asset and not previous_state:
                    continue
                if is_it_asset and previous_state and new_state:
                    if new_state not in ALLOWED_TRANSITIONS.get(previous_state, set()):
                        raise ValidationError(
                            _(
                                "The IT asset lifecycle cannot move from %(previous)s to %(new)s.",
                                previous=dict(LIFECYCLE_STATES).get(previous_state),
                                new=dict(LIFECYCLE_STATES).get(new_state),
                            )
                        )
                reason = values.get("it_lifecycle_reason")
                if previous_state and not reason:
                    raise ValidationError(
                        _("Enter a reason before changing the IT asset lifecycle status.")
                    )
                if new_state in {"assigned", "in_use"}:
                    owner_id = self._get_lifecycle_owner_id(equipment, values)
                    if not owner_id:
                        raise ValidationError(
                            _("Assign the IT asset to an owner before marking it assigned or in use.")
                        )
                if new_state == "repair" and not equipment._has_open_repair_request():
                    raise ValidationError(
                        _(
                            "Create an open maintenance request for the IT asset before marking it under repair."
                        )
                    )
                if previous_state == "repair" and new_state in {"in_use", "assigned"}:
                    if equipment._has_open_repair_request():
                        raise ValidationError(
                            _(
                                "Complete or cancel the open maintenance request before closing the repair lifecycle."
                            )
                        )
                if new_state == "disposed" and equipment._has_open_repair_request():
                    raise ValidationError(
                        _("Complete or cancel open maintenance requests before disposing of the IT asset.")
                    )
                if previous_state:
                    old_log_state = previous_state
                else:
                    old_log_state = "not_applicable"
                if new_state:
                    new_log_state = new_state
                else:
                    new_log_state = "not_applicable"
                changes.append(
                    {
                        "equipment_id": equipment.id,
                        "previous_state": old_log_state,
                        "new_state": new_log_state,
                        "changed_by_id": self.env.user.id,
                        "reason": reason
                        or _("Removed from the IT asset inventory"),
                    }
                )

        result = super().write(values)
        if changes:
            self.env["it.asset.lifecycle.log"].sudo().create(changes)
        return result

    def _get_lifecycle_owner_id(self, equipment, values):
        if values.get("owner_user_id"):
            return values["owner_user_id"]
        if values.get("employee_id"):
            employee = self.env["hr.employee"].browse(values["employee_id"])
            if employee.user_id:
                return employee.user_id.id
        if values.get("department_id"):
            department = self.env["hr.department"].browse(values["department_id"])
            if department.manager_id.user_id:
                return department.manager_id.user_id.id
        return (
            equipment.owner_user_id.id
            or equipment.employee_id.user_id.id
            or equipment.department_id.manager_id.user_id.id
        )

    def _has_open_repair_request(self):
        self.ensure_one()
        return bool(
            self.maintenance_ids.filtered(
                lambda request: not request.archive
                and request.maintenance_type == "corrective"
                and not request.stage_id.done
            )
        )

    @api.onchange("lot_id")
    def _onchange_lot_id(self):
        if self.lot_id:
            self.serial_no = self.lot_id.name

    @api.constrains("lot_id", "company_id")
    def _check_it_asset_serial_lot(self):
        for equipment in self:
            if not equipment.lot_id:
                continue
            if equipment.lot_id.product_id.tracking != "serial":
                raise ValidationError(
                    _("Link only an Inventory product tracked by unique serial number.")
                )
            if equipment.serial_no != equipment.lot_id.name:
                raise ValidationError(
                    _("The equipment serial number must match the linked inventory serial.")
                )
