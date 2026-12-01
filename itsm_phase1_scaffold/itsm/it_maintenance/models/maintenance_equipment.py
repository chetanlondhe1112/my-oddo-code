import logging

from odoo import SUPERUSER_ID, api, fields, models, _
from odoo.exceptions import AccessError, ValidationError

_logger = logging.getLogger(__name__)

from .mms_roles import (
    MMS_MANAGER_GROUP,
    mms_group_users,
    mms_stage_owner_labels,
    mms_stage_owner_users,
    mms_user_can_enter_stage,
)

# Defined here (not imported from mms_checklist) to avoid an import cycle;
# mms_checklist imports this module's stage list.
MMS_CHECKLIST_STAGES = [
    ("installation", "Installation"),
    ("commissioning", "Commissioning"),
    ("standby", "Standby (Preservation)"),
    ("decommissioned", "Decommissioning (Isolation)"),
]
MMS_CHECKLIST_GATES = {
    ("installation", "commissioning"),
    ("commissioning", "operational"),
    ("decommissioned", "disposed"),
}

# Header button label for each target stage (used in hand-off activities).
MMS_STAGE_ACTION_LABELS = {
    "procurement": "Start Procurement",
    "received": "Mark Received",
    "installation": "Start Installation",
    "commissioning": "Start Commissioning",
    "operational": "Release to Production",
    "standby": "Put on Standby",
    "overhaul": "Start Overhaul",
    "decommissioned": "Decommission",
    "disposed": "Dispose",
}
# No hand-off is created after entering these stages: the next move is a
# business decision (standby), automatic (under maintenance) or there is none.
MMS_NO_HANDOFF_STAGES = ("operational", "under_maintenance", "standby", "disposed")

MMS_LIFECYCLE_STAGES = [
    ("planned", "Planned"),
    ("procurement", "Procurement"),
    ("received", "Received"),
    ("installation", "Installation"),
    ("commissioning", "Commissioning"),
    ("operational", "Operational"),
    ("under_maintenance", "Under Maintenance"),
    ("overhaul", "Overhaul / Rebuild"),
    ("standby", "Standby"),
    ("decommissioned", "Decommissioned"),
    ("disposed", "Disposed"),
]

# Transition matrix: the only moves the system accepts (manual or automatic).
MMS_ALLOWED_TRANSITIONS = {
    "planned": ("procurement",),
    "procurement": ("received", "planned"),
    "received": ("installation",),
    "installation": ("commissioning",),
    "commissioning": ("operational", "installation"),
    "operational": ("under_maintenance", "overhaul", "standby", "decommissioned"),
    "under_maintenance": ("operational", "standby", "overhaul", "decommissioned"),
    "overhaul": ("commissioning", "decommissioned"),
    "standby": ("operational", "under_maintenance", "decommissioned"),
    "decommissioned": ("standby", "disposed"),
    "disposed": (),
}

# Normal forward step, used to show "what is missing for the next stage".
MMS_NEXT_STAGE = {
    "planned": "procurement",
    "procurement": "received",
    "received": "installation",
    "installation": "commissioning",
    "commissioning": "operational",
    "under_maintenance": "operational",
    "overhaul": "commissioning",
    "standby": "operational",
    "decommissioned": "disposed",
}

# A machine may be registered directly in these stages (pre-owned or
# migrated machinery). Maintenance stages need an open work order first.
MMS_INITIAL_STAGES = tuple(
    stage for stage, _label in MMS_LIFECYCLE_STAGES
    if stage not in ("under_maintenance", "overhaul")
)

# Preventive plans only generate work for machines in these stages.
MMS_PM_ELIGIBLE_STAGES = ("operational", "standby", "under_maintenance")

# Mandatory for every registered machine, in every stage.
MMS_REGISTRATION_FIELDS = (
    "name",
    "company_id",
    "mms_machine_type",
    "mms_criticality",
    "maintenance_team_id",
)

# Additional data that must exist before a machine can enter a stage.
MMS_STAGE_REQUIRED_FIELDS = {
    "procurement": ("partner_id",),
    "received": ("mms_manufacturer", "mms_model_number", "serial_no", "mms_po_number"),
    "installation": ("location_id", "mms_machine_group_id"),
    "disposed": ("mms_disposal_method",),
}

# Date field stamped with the effective date when a stage is entered (if empty).
MMS_STAGE_DATE_FIELDS = {
    "received": "acquisition_date",
    "commissioning": "installation_date",
    "operational": "commissioning_date",
    "decommissioned": "mms_decommissioning_date",
    "disposed": "mms_disposal_date",
}

# ----------------------------------------------------------------------
# Field locking by lifecycle stage
# ----------------------------------------------------------------------
# E = editable by anyone with write access, M = Machinery Maintenance
# Manager only (the override is posted in the chatter), L = locked for
# everyone. Superuser/internal writes (lifecycle engine, data loading,
# migrations) are not subject to locks.
LOCK_EDITABLE = "E"
LOCK_MANAGER = "M"
LOCK_LOCKED = "L"

_ALL_STAGES = tuple(stage for stage, _label in MMS_LIFECYCLE_STAGES)
_IN_SERVICE = ("operational", "under_maintenance", "overhaul", "standby")
_UP_TO_RECEIVED = ("planned", "procurement", "received")
_UP_TO_INSTALLATION = (*_UP_TO_RECEIVED, "installation")
_UP_TO_COMMISSIONING = (*_UP_TO_INSTALLATION, "commissioning")


def _lock_rule(editable=(), manager=()):
    """Map every stage to E / M / L. Stages not named are locked."""
    return {
        stage: (
            LOCK_EDITABLE if stage in editable
            else LOCK_MANAGER if stage in manager
            else LOCK_LOCKED
        )
        for stage in _ALL_STAGES
    }


# group key -> (fields, stage -> mode). The group key also names the
# computed read-only flag used by the form view: mms_ro_<key>.
MMS_FIELD_LOCKS = {
    "identity": (
        ("name", "mms_machine_type"),
        _lock_rule(
            editable=("planned", "procurement"),
            manager=("received", "installation", "commissioning", *_IN_SERVICE),
        ),
    ),
    "criticality": (
        ("mms_criticality",),
        _lock_rule(editable=_UP_TO_COMMISSIONING, manager=_IN_SERVICE),
    ),
    "commercial": (
        (
            "partner_id",
            "partner_ref",
            "mms_po_number",
            "mms_po_date",
            "mms_purchase_amount",
            "mms_purchase_currency_id",
            "cost",
        ),
        _lock_rule(editable=("planned", "procurement")),
    ),
    "technical": (
        ("mms_manufacturer", "model", "mms_model_number", "serial_no"),
        _lock_rule(editable=_UP_TO_RECEIVED),
    ),
    "warranty": (
        ("warranty_start_date", "warranty_date"),
        _lock_rule(
            editable=_UP_TO_RECEIVED,
            manager=("installation", "commissioning", *_IN_SERVICE),
        ),
    ),
    "placement": (
        ("location_id", "mms_machine_group_id", "mms_production_line"),
        _lock_rule(editable=_UP_TO_INSTALLATION, manager=("commissioning", *_IN_SERVICE)),
    ),
    "team": (
        ("maintenance_team_id", "technician_user_id"),
        _lock_rule(editable=tuple(s for s in _ALL_STAGES if s != "disposed")),
    ),
    "amc": (
        ("amc_start_date", "amc_end_date", "amc_vendor_id", "amc_reference"),
        _lock_rule(editable=(*_UP_TO_COMMISSIONING, *_IN_SERVICE)),
    ),
    "dates": (
        (
            "acquisition_date",
            "installation_date",
            "commissioning_date",
            "mms_decommissioning_date",
            "mms_disposal_date",
        ),
        _lock_rule(manager=tuple(s for s in _ALL_STAGES if s != "disposed")),
    ),
    "disposal": (
        ("mms_disposal_method",),
        _lock_rule(editable=("decommissioned",)),
    ),
}

# field name -> group key, for the write() check.
MMS_LOCKED_FIELD_GROUP = {
    field_name: group
    for group, (field_names, _rule) in MMS_FIELD_LOCKS.items()
    for field_name in field_names
}


class MaintenanceEquipment(models.Model):
    _inherit = "maintenance.equipment"

    is_mms_asset = fields.Boolean(
        string="Manufacturing Machinery",
        tracking=True,
        copy=False,
    )
    mms_machine_type = fields.Selection(
        [
            ("production", "Production Machine"),
            ("packaging", "Packaging Machine"),
            ("material_handling", "Material Handling"),
            ("utility", "Plant Utility"),
            ("quality", "Quality / Inspection"),
            ("safety", "Safety Equipment"),
            ("other", "Other Machinery"),
        ],
        string="Machine Type",
        tracking=True,
    )
    mms_manufacturer = fields.Char(string="Manufacturer", tracking=True)
    mms_model_number = fields.Char(string="Model Number", tracking=True)
    mms_production_line = fields.Char(string="Production Line", tracking=True)
    mms_machine_group_id = fields.Many2one(
        "mms.machine.group",
        string="Machine Group",
        check_company=True,
        tracking=True,
        index=True,
    )
    mms_criticality = fields.Selection(
        [
            ("low", "Low"),
            ("medium", "Medium"),
            ("high", "High"),
            ("critical", "Critical"),
        ],
        string="Operational Criticality",
        tracking=True,
    )
    mms_lifecycle_stage = fields.Selection(
        MMS_LIFECYCLE_STAGES,
        string="Machinery Lifecycle Stage",
        tracking=True,
        copy=False,
        index=True,
        group_expand=True,
    )
    mms_stage_date = fields.Date(
        string="In Stage Since",
        copy=False,
        readonly=True,
    )
    mms_previous_stage = fields.Selection(
        MMS_LIFECYCLE_STAGES,
        string="Stage Before Maintenance",
        copy=False,
        readonly=True,
    )
    mms_auto_maintenance = fields.Boolean(
        string="Automatically Placed Under Maintenance",
        copy=False,
        readonly=True,
        help="Set when a machine-stopped work order moved the machine to "
        "Under Maintenance; the machine returns automatically when those "
        "work orders are closed.",
    )
    mms_lifecycle_log_ids = fields.One2many(
        "mms.machinery.lifecycle.log",
        "equipment_id",
        string="Machinery Lifecycle History",
        copy=False,
    )
    mms_next_stage = fields.Selection(
        MMS_LIFECYCLE_STAGES,
        string="Next Stage",
        compute="_compute_mms_readiness",
    )
    mms_missing_requirements = fields.Text(
        string="Missing For Next Stage",
        compute="_compute_mms_readiness",
    )
    acquisition_date = fields.Date(string="Acquisition Date", tracking=True)
    installation_date = fields.Date(string="Installation Date", tracking=True)
    commissioning_date = fields.Date(
        string="Commissioning Date",
        tracking=True,
    )
    warranty_start_date = fields.Date(
        string="Warranty Start Date",
        tracking=True,
    )
    amc_start_date = fields.Date(
        string="AMC Start Date",
        tracking=True,
    )
    amc_end_date = fields.Date(
        string="AMC End Date",
        tracking=True,
    )
    amc_vendor_id = fields.Many2one(
        "res.partner",
        string="AMC Vendor",
        check_company=True,
        tracking=True,
    )
    amc_reference = fields.Char(
        string="AMC Reference",
        tracking=True,
    )
    mms_decommissioning_date = fields.Date(
        string="Decommissioning Date",
        tracking=True,
    )
    mms_disposal_method = fields.Selection(
        [
            ("scrapped", "Scrapped"),
            ("sold", "Sold"),
            ("transferred", "Transferred to Another Site"),
            ("returned", "Returned to Vendor / Lessor"),
        ],
        string="Disposal Method",
        tracking=True,
    )
    mms_disposal_date = fields.Date(string="Disposal Date", tracking=True)

    # -- purchase and costing currency ---------------------------------
    mms_po_number = fields.Char(string="PO Number", tracking=True, copy=False)
    mms_po_date = fields.Date(
        string="PO Date",
        tracking=True,
        copy=False,
        help="Date of the purchase order. Its exchange rate converts the "
        "purchase amount into company currency.",
    )
    mms_purchase_currency_id = fields.Many2one(
        "res.currency",
        string="Purchase Currency",
        default=lambda self: self.env.company.currency_id,
        tracking=True,
        help="Currency of the vendor's quotation and purchase order, for "
        "example EUR for an imported machine.",
    )
    mms_purchase_amount = fields.Monetary(
        string="Purchase Amount",
        currency_field="mms_purchase_currency_id",
        tracking=True,
        copy=False,
    )
    mms_company_currency_id = fields.Many2one(
        "res.currency",
        string="Company Currency",
        compute="_compute_mms_company_currency_id",
    )
    mms_cost_company = fields.Monetary(
        string="Cost (Company Currency)",
        currency_field="mms_company_currency_id",
        compute="_compute_mms_cost_company",
        store=True,
        help="Purchase amount converted at the PO date (today when no PO "
        "date is set). Lists, analysis and approval limits use this amount.",
    )
    mms_purchase_rate = fields.Float(
        string="Exchange Rate Used",
        compute="_compute_mms_cost_company",
        store=True,
        digits=(12, 6),
        help="Company currency units for one unit of the purchase currency.",
    )

    # -- read-only flags for the form (field-lock matrix) --------------
    mms_ro_identity = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_ro_criticality = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_ro_commercial = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_ro_technical = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_ro_warranty = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_ro_placement = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_ro_team = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_ro_amc = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_ro_dates = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_ro_disposal = fields.Boolean(compute="_compute_mms_readonly_flags")
    mms_locked_summary = fields.Char(
        string="Locked In This Stage",
        compute="_compute_mms_readonly_flags",
    )

    # -- roles: may the current user press each stage button? ----------
    mms_can_procurement = fields.Boolean(compute="_compute_mms_can_move")
    mms_can_received = fields.Boolean(compute="_compute_mms_can_move")
    mms_can_installation = fields.Boolean(compute="_compute_mms_can_move")
    mms_can_commissioning = fields.Boolean(compute="_compute_mms_can_move")
    mms_can_operational = fields.Boolean(compute="_compute_mms_can_move")
    mms_can_standby = fields.Boolean(compute="_compute_mms_can_move")
    mms_can_overhaul = fields.Boolean(compute="_compute_mms_can_move")
    mms_can_decommissioned = fields.Boolean(compute="_compute_mms_can_move")
    mms_can_disposed = fields.Boolean(compute="_compute_mms_can_move")
    mms_can_change_stage = fields.Boolean(
        compute="_compute_mms_can_move",
        help="The current user may make at least one allowed move from here.",
    )
    mms_event_ids = fields.One2many(
        "mms.lifecycle.event",
        "equipment_id",
        string="Activity Timeline",
        copy=False,
    )

    # -- requests and approvals ----------------------------------------
    mms_request_id = fields.Many2one(
        "mms.machinery.request",
        string="Originating Request",
        readonly=True,
        copy=False,
        help="The approved new-machine request this machine was registered from.",
    )
    mms_approved_budget = fields.Monetary(
        related="mms_request_id.budget_amount",
        string="Approved Budget",
        currency_field="mms_company_currency_id",
    )
    mms_variance_approved_amount = fields.Monetary(
        string="Variance Approved Up To",
        currency_field="mms_company_currency_id",
        readonly=True,
        copy=False,
    )
    mms_budget_variance_pending = fields.Boolean(compute="_compute_mms_budget_variance_pending")
    mms_machinery_request_ids = fields.One2many(
        "mms.machinery.request", "equipment_id", string="Machinery Requests"
    )
    mms_machinery_request_count = fields.Integer(compute="_compute_mms_counts")

    # -- receipt, checklists, shift checks -----------------------------
    mms_inspection_ids = fields.One2many(
        "mms.receipt.inspection", "equipment_id", string="Receipt Inspections"
    )
    mms_inspection_count = fields.Integer(compute="_compute_mms_counts")
    mms_receipt_status = fields.Char(string="Receipt Inspection", compute="_compute_mms_counts")
    mms_checklist_line_ids = fields.One2many(
        "mms.checklist.line", "equipment_id", string="Checklist Tasks"
    )
    mms_current_checklist_ids = fields.One2many(
        "mms.checklist.line",
        "equipment_id",
        string="Current Checklist",
        domain=[("is_current", "=", True)],
    )
    mms_checklist_progress = fields.Char(string="Checklist", compute="_compute_mms_counts")
    mms_shift_check_ids = fields.One2many("mms.shift.check", "equipment_id", string="Shift Checks")
    mms_shift_check_count = fields.Integer(compute="_compute_mms_counts")
    mms_expiry_alerted_on = fields.Date(
        string="Expiry Alert Sent For",
        readonly=True,
        copy=False,
        help="Warranty or AMC end date the last expiry alert was sent for.",
    )

    it_maintenance_plan_ids = fields.One2many(
        "it.maintenance.plan",
        "equipment_id",
        string="Preventive Maintenance Plans",
    )
    mms_effective_plan_ids = fields.Many2many(
        "it.maintenance.plan",
        string="Applicable Preventive Plans",
        compute="_compute_mms_effective_plan_ids",
        help="Active plans that target this machine directly or through its "
        "machine group.",
    )

    # ------------------------------------------------------------------
    # Computes and constraints
    # ------------------------------------------------------------------

    @api.depends("company_id")
    def _compute_mms_company_currency_id(self):
        for equipment in self:
            equipment.mms_company_currency_id = (
                equipment.company_id or self.env.company
            ).currency_id

    @api.depends(
        "mms_purchase_amount",
        "mms_purchase_currency_id",
        "mms_po_date",
        "company_id",
    )
    def _compute_mms_cost_company(self):
        today = fields.Date.context_today(self)
        for equipment in self:
            company = equipment.company_id or self.env.company
            target = company.currency_id
            source = equipment.mms_purchase_currency_id or target
            rate_date = equipment.mms_po_date or today
            if source == target:
                equipment.mms_purchase_rate = 1.0
                equipment.mms_cost_company = equipment.mms_purchase_amount
                continue
            rate = source._get_conversion_rate(source, target, company, rate_date)
            equipment.mms_purchase_rate = rate
            equipment.mms_cost_company = target.round(
                (equipment.mms_purchase_amount or 0.0) * rate
            )

    @api.depends("is_mms_asset", "mms_lifecycle_stage")
    @api.depends_context("uid")
    def _compute_mms_readonly_flags(self):
        is_manager = self.env.su or self.env.user.has_group(MMS_MANAGER_GROUP)
        group_labels = {
            "identity": _("name and type"),
            "criticality": _("criticality"),
            "commercial": _("vendor, PO and purchase cost"),
            "technical": _("manufacturer, model and serial"),
            "warranty": _("warranty"),
            "placement": _("location and machine group"),
            "team": _("team and technician"),
            "amc": _("AMC"),
            "dates": _("lifecycle dates"),
            "disposal": _("disposal method"),
        }
        for equipment in self:
            stage = equipment.mms_lifecycle_stage
            locked = []
            for group, (_field_names, rule) in MMS_FIELD_LOCKS.items():
                mode = rule.get(stage, LOCK_EDITABLE) if equipment.is_mms_asset and stage else LOCK_EDITABLE
                readonly = mode == LOCK_LOCKED or (mode == LOCK_MANAGER and not is_manager)
                equipment[f"mms_ro_{group}"] = readonly
                if mode == LOCK_LOCKED:
                    locked.append(group_labels[group])
            equipment.mms_locked_summary = ", ".join(locked)

    @api.depends(
        "mms_cost_company",
        "mms_request_id.budget_amount",
        "mms_variance_approved_amount",
        "mms_lifecycle_stage",
    )
    def _compute_mms_budget_variance_pending(self):
        for equipment in self:
            equipment.mms_budget_variance_pending = bool(
                equipment.is_mms_asset
                and equipment.mms_lifecycle_stage == "planned"
                and equipment.mms_request_id
                and equipment._mms_budget_variance_missing()
            )

    def _compute_mms_counts(self):
        for equipment in self:
            equipment.mms_machinery_request_count = len(equipment.mms_machinery_request_ids)
            equipment.mms_inspection_count = len(equipment.mms_inspection_ids)
            equipment.mms_shift_check_count = len(equipment.mms_shift_check_ids)
            latest = equipment.mms_inspection_ids.sorted("id", reverse=True)[:1]
            if latest:
                label = dict(latest._fields["state"]._description_selection(self.env))[latest.state]
                if latest.decision:
                    label = dict(latest._fields["decision"]._description_selection(self.env))[latest.decision]
                equipment.mms_receipt_status = f"{latest.name}: {label}"
            else:
                equipment.mms_receipt_status = False
            current = equipment.mms_checklist_line_ids.filtered("is_current").filtered(
                lambda l: l.stage == equipment.mms_lifecycle_stage
            )
            if current:
                done = len(current.filtered(lambda l: l.state != "todo"))
                equipment.mms_checklist_progress = _("%(done)s of %(total)s done", done=done, total=len(current))
            else:
                equipment.mms_checklist_progress = False

    @api.depends("is_mms_asset", "mms_lifecycle_stage")
    @api.depends_context("uid")
    def _compute_mms_can_move(self):
        button_stages = (
            "procurement", "received", "installation", "commissioning",
            "operational", "standby", "overhaul", "decommissioned", "disposed",
        )
        may_enter = {
            stage: mms_user_can_enter_stage(self.env, stage)
            for stage, _label in MMS_LIFECYCLE_STAGES
        }
        for equipment in self:
            allowed = (
                MMS_ALLOWED_TRANSITIONS.get(equipment.mms_lifecycle_stage, ())
                if equipment.is_mms_asset
                else ()
            )
            for stage in button_stages:
                equipment[f"mms_can_{stage}"] = stage in allowed and may_enter[stage]
            equipment.mms_can_change_stage = any(may_enter[s] for s in allowed)

    def _mms_check_field_locks(self, values):
        """Refuse changes to fields the current lifecycle stage locks.

        Returns the records on which a manager overrode an M-locked field,
        with the field labels, so the override can be posted in the chatter.
        """
        if self.env.su or self.env.context.get("mms_lifecycle_internal"):
            return {}
        touched = [name for name in values if name in MMS_LOCKED_FIELD_GROUP]
        if not touched:
            return {}
        is_manager = self.env.user.has_group(MMS_MANAGER_GROUP)
        overrides = {}
        for equipment in self.filtered("is_mms_asset"):
            stage = equipment.mms_lifecycle_stage
            for field_name in touched:
                if not equipment._mms_value_changes(field_name, values[field_name]):
                    continue
                _fields, rule = MMS_FIELD_LOCKS[MMS_LOCKED_FIELD_GROUP[field_name]]
                mode = rule.get(stage, LOCK_EDITABLE)
                label = equipment._mms_field_label(field_name)
                if mode == LOCK_LOCKED:
                    raise ValidationError(
                        _(
                            "%(field)s is locked while %(machine)s is in stage "
                            "%(stage)s.",
                            field=label,
                            machine=equipment.display_name,
                            stage=equipment._mms_stage_label(stage),
                        )
                    )
                if mode == LOCK_MANAGER:
                    if not is_manager:
                        raise AccessError(
                            _(
                                "Only a Machinery Maintenance Manager can change "
                                "%(field)s while %(machine)s is in stage %(stage)s.",
                                field=label,
                                machine=equipment.display_name,
                                stage=equipment._mms_stage_label(stage),
                            )
                        )
                    overrides.setdefault(equipment, []).append(label)
        return overrides

    def _mms_value_changes(self, field_name, value):
        """True when writing ``value`` would change the stored value."""
        self.ensure_one()
        field = self._fields[field_name]
        new_value = field.convert_to_record(field.convert_to_cache(value, self), self)
        current = self[field_name]
        if field.type in ("many2one", "many2many", "one2many"):
            return set(new_value.ids) != set(current.ids)
        if field.type in ("char", "text", "html"):
            return (new_value or "") != (current or "")
        if field.type in ("float", "monetary"):
            return (new_value or 0.0) != (current or 0.0)
        return new_value != current

    @api.depends("mms_machine_group_id", "it_maintenance_plan_ids.active")
    def _compute_mms_effective_plan_ids(self):
        for equipment in self:
            equipment.mms_effective_plan_ids = equipment._mms_get_applicable_plans()

    def _mms_get_applicable_plans(self):
        """Active plans targeting this machine directly or through its group.

        Always queried from the database: the lifecycle gate must never rely
        on a cached value (e.g. after the machine changed group).
        """
        self.ensure_one()
        Plan = self.env["it.maintenance.plan"].sudo()
        equipment_id = self._origin.id
        group_id = self.mms_machine_group_id._origin.id
        domain = [("equipment_id", "=", equipment_id)] if equipment_id else []
        if group_id:
            group_domain = [
                ("target_type", "=", "group"),
                ("machine_group_id", "=", group_id),
            ]
            domain = ["|", *domain, "&", *group_domain] if domain else group_domain
        return Plan.search(domain).with_env(self.env) if domain else Plan.browse()

    @api.depends(
        "is_mms_asset",
        "mms_lifecycle_stage",
        "name",
        "company_id",
        "mms_machine_type",
        "mms_criticality",
        "maintenance_team_id",
        "partner_id",
        "mms_manufacturer",
        "mms_model_number",
        "serial_no",
        "location_id",
        "mms_machine_group_id",
        "mms_disposal_method",
    )
    def _compute_mms_readiness(self):
        for equipment in self:
            next_stage = (
                MMS_NEXT_STAGE.get(equipment.mms_lifecycle_stage)
                if equipment.is_mms_asset
                else False
            )
            missing = (
                equipment._mms_get_missing_requirements(next_stage)
                if next_stage
                else []
            )
            equipment.mms_next_stage = next_stage
            equipment.mms_missing_requirements = "\n".join(missing)

    @api.constrains("amc_start_date", "amc_end_date")
    def _check_amc_dates(self):
        for equipment in self:
            if (
                equipment.amc_start_date
                and equipment.amc_end_date
                and equipment.amc_end_date < equipment.amc_start_date
            ):
                raise ValidationError(
                    _("AMC end date cannot be earlier than its start date.")
                )

    @api.constrains("warranty_start_date", "warranty_date")
    def _check_warranty_dates(self):
        for equipment in self:
            if (
                equipment.warranty_start_date
                and equipment.warranty_date
                and equipment.warranty_date < equipment.warranty_start_date
            ):
                raise ValidationError(
                    _("Warranty expiration cannot be earlier than its start date.")
                )

    @api.onchange("mms_machine_group_id")
    def _onchange_mms_machine_group_id(self):
        group = self.mms_machine_group_id
        if group and not self.maintenance_team_id and group.maintenance_team_id:
            self.maintenance_team_id = group.maintenance_team_id
        if group and not self.technician_user_id and group.technician_user_id:
            self.technician_user_id = group.technician_user_id
        if group and not self.mms_production_line:
            self.mms_production_line = group.name

    # ------------------------------------------------------------------
    # Requirements (prerequisite data per lifecycle stage)
    # ------------------------------------------------------------------

    def _mms_field_label(self, field_name):
        return self._fields[field_name]._description_string(self.env)

    def _mms_open_requests(self, stopping_only=False):
        self.ensure_one()
        domain = [
            ("equipment_id", "=", self._origin.id or self.id),
            ("stage_id.done", "=", False),
            ("archive", "=", False),
        ]
        if stopping_only:
            domain.append(("mms_machine_stopped", "=", True))
        return self.env["maintenance.request"].sudo().search(domain)

    def _mms_get_missing_requirements(self, stage, registration=False):
        """Return human-readable prerequisites missing before ``stage``.

        ``registration`` limits the check to data, skipping rules that need
        other records (plans, work orders), so a machine can be registered
        directly in a later stage.
        """
        self.ensure_one()
        missing = []
        field_names = MMS_REGISTRATION_FIELDS + MMS_STAGE_REQUIRED_FIELDS.get(stage, ())
        for field_name in field_names:
            if not self[field_name]:
                missing.append(self._mms_field_label(field_name))
        if registration or not self._origin.id:
            # Unsaved form records cannot have plans or work orders yet.
            return missing

        if stage == "operational" and self.mms_criticality in ("high", "critical"):
            if not self._mms_get_applicable_plans():
                missing.append(
                    _("An active preventive maintenance plan (required for "
                      "high and critical machines)")
                )
        if stage in ("under_maintenance", "overhaul") and not self._mms_open_requests():
            missing.append(_("An open maintenance request for this machine"))
        if (
            self.mms_lifecycle_stage == "under_maintenance"
            and stage in ("operational", "standby")
            and self._mms_open_requests(stopping_only=True)
        ):
            missing.append(
                _("All machine-stopped maintenance requests completed or cancelled")
            )
        if stage == "disposed" and self._mms_open_requests():
            missing.append(_("All maintenance requests closed"))
        if self._mms_process_enforced():
            missing += self._mms_process_missing(stage)
        return missing

    # ------------------------------------------------------------------
    # Process gates (approvals, inspection, checklists)
    # ------------------------------------------------------------------

    def _mms_process_enforced(self):
        """Process evidence is required unless the company switched it off
        or past history is being recorded (_mms_apply_lifecycle_script)."""
        if self.env.context.get("mms_replay_history"):
            return False
        return (self.company_id or self.env.company).mms_enforce_process

    def _mms_approved_request(self, request_type):
        self.ensure_one()
        return self.env["mms.machinery.request"].sudo().search(
            [
                ("equipment_id", "=", self.id),
                ("request_type", "=", request_type),
                ("state", "=", "approved"),
            ],
            order="id desc",
            limit=1,
        )

    def _mms_latest_inspection(self):
        self.ensure_one()
        return self.env["mms.receipt.inspection"].sudo().search(
            [("equipment_id", "=", self.id), ("state", "=", "decided")],
            order="inspected_at desc, id desc",
            limit=1,
        )

    def _mms_budget_variance_missing(self):
        """Missing text when the PO cost is too far above the approved budget."""
        self.ensure_one()
        budget = self.mms_request_id.budget_amount
        if not budget or not self.mms_cost_company:
            return False
        tolerance = (self.company_id or self.env.company).mms_budget_tolerance_pct
        limit = budget * (1 + tolerance / 100.0)
        if self.mms_cost_company <= limit:
            return False
        if self.mms_variance_approved_amount >= self.mms_cost_company:
            return False
        currency = self.mms_company_currency_id
        return _(
            "Finance approval of the budget variance: cost %(cost)s is more than "
            "%(pct)s%% above the approved budget %(budget)s",
            cost=currency.format(self.mms_cost_company) if currency else self.mms_cost_company,
            pct=f"{tolerance:g}",
            budget=currency.format(budget) if currency else budget,
        )

    def _mms_process_missing(self, stage):
        self.ensure_one()
        missing = []
        current = self.mms_lifecycle_stage
        if stage == "procurement":
            variance = self._mms_budget_variance_missing()
            if variance:
                missing.append(variance)
        if stage == "received":
            inspection = self._mms_latest_inspection()
            if not inspection:
                missing.append(_("An accepted receipt inspection (Stores records the delivery, Quality inspects it)"))
            elif inspection.decision == "rejected":
                missing.append(
                    _("The last delivery (GRN %s) was rejected; a new delivery must be inspected and accepted",
                      inspection.grn_number)
                )
        request_types = {"overhaul": "overhaul", "decommissioned": "decommission", "disposed": "disposal"}
        if stage in request_types and current != stage:
            if not self._mms_approved_request(request_types[stage]):
                label = dict(self.env["mms.machinery.request"]._fields["request_type"]._description_selection(self.env))
                missing.append(_("An approved %s request", label[request_types[stage]]))
        if (current, stage) in MMS_CHECKLIST_GATES:
            open_tasks = self.mms_checklist_line_ids.filtered(
                lambda l: l.is_current and l.stage == current and l.mandatory and l.state == "todo"
            )
            if not self.mms_checklist_line_ids.filtered(lambda l: l.is_current and l.stage == current):
                if self._mms_checklist_template(current):
                    missing.append(_("The %s checklist (not started)", self._mms_stage_label(current)))
            elif open_tasks:
                names = open_tasks.mapped(lambda l: f"{l.name} ({l.group_id.name})")
                shown = names[:4]
                if len(names) > 4:
                    shown.append(_("and %s more", len(names) - 4))
                missing.append(
                    _("%(stage)s checklist: %(tasks)s",
                      stage=self._mms_stage_label(current), tasks="; ".join(shown))
                )
        return missing

    def _mms_checklist_template(self, stage):
        company = self.company_id or self.env.company
        return self.env["mms.checklist.template"].sudo().search(
            [("stage", "=", stage), ("company_id", "in", (company.id, False))], limit=1
        )

    def _mms_start_checklist_round(self, stage=None):
        """Start a new round of the stage's checklist and hand out the tasks."""
        Line = self.env["mms.checklist.line"].sudo()
        activity_type = self.env.ref("it_maintenance.mail_activity_type_mms_checklist")
        for machine in self.filtered("is_mms_asset"):
            stage_now = stage or machine.mms_lifecycle_stage
            template = machine._mms_checklist_template(stage_now)
            if not template or not template.line_ids:
                continue
            previous = machine.mms_checklist_line_ids.filtered(lambda l: l.stage == stage_now)
            previous.filtered("is_current").sudo().write({"is_current": False})
            new_round = max(previous.mapped("round") or [0]) + 1
            lines = Line.create(
                [
                    {
                        "equipment_id": machine.id,
                        "stage": stage_now,
                        "round": new_round,
                        "sequence": task.sequence,
                        "name": task.name,
                        "instructions": task.instructions,
                        "group_id": task.group_id.id,
                        "mandatory": task.mandatory,
                        "requires_attachment": task.requires_attachment,
                    }
                    for task in template.line_ids
                ]
            )
            assigned = self.env["res.users"]
            for group in lines.group_id:
                tasks = lines.filtered(lambda l: l.group_id == group)
                users = mms_group_users(self.env, group)
                assigned |= users
                for user in users:
                    machine.sudo().activity_schedule(
                        activity_type_id=activity_type.id,
                        summary=_("%(checklist)s: %(count)s task(s) for %(machine)s",
                                  checklist=template.name, count=len(tasks), machine=machine.name),
                        note="\n".join(tasks.mapped("name")),
                        user_id=user.id,
                    )
            self.env["mms.lifecycle.event"].mms_record(
                machine,
                "checklist",
                _("%(checklist)s started (%(count)s tasks)", checklist=template.name, count=len(lines)),
                details="\n".join(lines.mapped(lambda l: f"{l.name} - {l.group_id.name}")),
                system=True,
                assigned_users=assigned,
            )

    def _mms_check_registration(self):
        for equipment in self.filtered("is_mms_asset"):
            missing = equipment._mms_get_missing_requirements(
                equipment.mms_lifecycle_stage, registration=True
            )
            if missing:
                raise ValidationError(
                    _(
                        "%(machine)s cannot be registered in stage %(stage)s. "
                        "Missing: %(missing)s",
                        machine=equipment.display_name,
                        stage=equipment._mms_stage_label(equipment.mms_lifecycle_stage),
                        missing=", ".join(missing),
                    )
                )

    def _mms_stage_label(self, stage):
        return dict(self._fields["mms_lifecycle_stage"]._description_selection(self.env)).get(
            stage, stage or _("None")
        )

    # ------------------------------------------------------------------
    # Lifecycle engine
    # ------------------------------------------------------------------

    def mms_change_lifecycle_stage(
        self, new_stage, reason, effective_date=None, trigger="manual", request=None
    ):
        """Single entry point for every machinery lifecycle change.

        1. checks the user may change the lifecycle (managers, or the system);
        2. validates the move against MMS_ALLOWED_TRANSITIONS;
        3. checks the prerequisite data for the target stage;
        4. writes the stage and stamps the stage's date field;
        5. runs side effects (archive plans on decommission, etc.);
        6. writes an immutable lifecycle-history row.
        """
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError(
                _("Enter a reason before changing the machinery lifecycle stage.")
            )
        if new_stage not in dict(MMS_LIFECYCLE_STAGES):
            raise ValidationError(_("Unknown machinery lifecycle stage: %s", new_stage))
        if not mms_user_can_enter_stage(self.env, new_stage):
            raise AccessError(
                _(
                    "Your role cannot move machinery to %(stage)s. This step "
                    "belongs to: %(owners)s.",
                    stage=self._mms_stage_label(new_stage),
                    owners=", ".join(mms_stage_owner_labels(self.env, new_stage)),
                )
            )
        today = fields.Date.context_today(self)
        effective_date = fields.Date.to_date(effective_date) if effective_date else today
        if effective_date > today:
            raise ValidationError(
                _(
                    "The effective date of a lifecycle change cannot be in the "
                    "future (%(date)s). Record the change on the day it happens.",
                    date=effective_date,
                )
            )

        logs = []
        for equipment in self:
            old_stage = equipment.mms_lifecycle_stage
            if not equipment.is_mms_asset:
                raise ValidationError(
                    _("Select Manufacturing Machinery before setting its lifecycle stage.")
                )
            if old_stage == new_stage:
                continue
            allowed = MMS_ALLOWED_TRANSITIONS.get(old_stage, ())
            if new_stage not in allowed:
                if old_stage == "disposed":
                    raise ValidationError(
                        _("Disposed machinery cannot return to an active lifecycle stage.")
                    )
                raise ValidationError(
                    _(
                        "%(machine)s cannot move from %(old)s to %(new)s. "
                        "Allowed next stages: %(allowed)s.",
                        machine=equipment.display_name,
                        old=equipment._mms_stage_label(old_stage),
                        new=equipment._mms_stage_label(new_stage),
                        allowed=", ".join(equipment._mms_stage_label(s) for s in allowed),
                    )
                )
            missing = equipment._mms_get_missing_requirements(new_stage)
            if missing:
                raise ValidationError(
                    _(
                        "%(machine)s cannot enter %(stage)s yet. Missing:\n- %(missing)s",
                        machine=equipment.display_name,
                        stage=equipment._mms_stage_label(new_stage),
                        missing="\n- ".join(missing),
                    )
                )

            values = {"mms_lifecycle_stage": new_stage, "mms_stage_date": effective_date}
            date_field = MMS_STAGE_DATE_FIELDS.get(new_stage)
            if date_field and not equipment[date_field]:
                values[date_field] = effective_date
            if new_stage == "under_maintenance":
                values["mms_previous_stage"] = old_stage
                values["mms_auto_maintenance"] = trigger == "automatic"
            elif old_stage == "under_maintenance":
                values["mms_previous_stage"] = False
                values["mms_auto_maintenance"] = False
            # The role check above authorises the move; the stage owner (for
            # example Stores) may not otherwise write every field involved.
            equipment.sudo().with_context(mms_lifecycle_internal=True).write(values)
            self.env["mms.lifecycle.event"].mms_record(
                equipment,
                "stage",
                _(
                    "%(old)s → %(new)s",
                    old=equipment._mms_stage_label(old_stage),
                    new=equipment._mms_stage_label(new_stage),
                ),
                details=reason,
                request=request,
                system=trigger == "automatic",
            )
            equipment._mms_after_stage_change(old_stage, new_stage, reason)
            equipment._mms_assign_next_step()

            logs.append(
                {
                    "equipment_id": equipment.id,
                    "previous_stage": old_stage or "not_applicable",
                    "new_stage": new_stage,
                    "changed_by_id": self.env.user.id,
                    "effective_date": effective_date,
                    "trigger": trigger,
                    "request_id": request.id if request else False,
                    "reason": reason,
                }
            )
            _logger.info(
                "MMS lifecycle: %s [id=%s] %s -> %s (%s) by %s: %s",
                equipment.display_name,
                equipment.id,
                old_stage,
                new_stage,
                trigger,
                self.env.user.login,
                reason,
            )
        if logs:
            self.env["mms.machinery.lifecycle.log"].sudo().create(logs)
        return True

    def _mms_after_stage_change(self, old_stage, new_stage, reason):
        self.ensure_one()
        self.message_post(
            body=_(
                "Lifecycle: %(old)s → %(new)s. Reason: %(reason)s",
                old=self._mms_stage_label(old_stage),
                new=self._mms_stage_label(new_stage),
                reason=reason,
            )
        )
        if new_stage in ("decommissioned", "disposed"):
            plans = self.sudo().it_maintenance_plan_ids.filtered("active")
            for plan in plans:
                plan.message_post(
                    body=_(
                        "Plan archived because %(machine)s moved to %(stage)s.",
                        machine=self.display_name,
                        stage=self._mms_stage_label(new_stage),
                    )
                )
            plans.write({"active": False})
        # A request that unlocked this move has now been used.
        used_type = {"overhaul": "overhaul", "decommissioned": "decommission", "disposed": "disposal"}.get(new_stage)
        if used_type:
            self._mms_approved_request(used_type)._mark_used()
        if new_stage in dict(MMS_CHECKLIST_STAGES) and not self.env.context.get("mms_replay_history"):
            self._mms_start_checklist_round(new_stage)
        if old_stage in dict(MMS_CHECKLIST_STAGES):
            checklist_type = self.env.ref("it_maintenance.mail_activity_type_mms_checklist")
            self.sudo().activity_ids.filtered(lambda a: a.activity_type_id == checklist_type).action_feedback(
                feedback=_("Machine left %s", self._mms_stage_label(old_stage))
            )

    def _mms_refresh_next_step_note(self):
        """Re-issue the open next step so its note shows what is still missing."""
        self._mms_assign_next_step(refresh=True)

    def _mms_next_target(self):
        """Stage the machine is expected to move to next, if any."""
        self.ensure_one()
        stage = self.mms_lifecycle_stage
        for request_type, target in (("disposal", "disposed"), ("decommission", "decommissioned"),
                                     ("overhaul", "overhaul")):
            if MMS_ALLOWED_TRANSITIONS.get(stage) and target in MMS_ALLOWED_TRANSITIONS[stage]                     and self._mms_approved_request(request_type):
                return target
        if stage in MMS_NO_HANDOFF_STAGES:
            return False
        return MMS_NEXT_STAGE.get(stage)

    def _mms_assign_next_step(self, refresh=False):
        """Close the open hand-off and give the next step to its owners.

        The owners are the users holding the role that owns the next normal
        stage (for example Stores for Mark Received). Manager-only steps go
        to the machine's owner, or to the person who made this change.
        """
        activity_type = self.env.ref(
            "it_maintenance.mail_activity_type_mms_next_step", raise_if_not_found=False
        )
        if not activity_type:
            return
        for machine in self.filtered("is_mms_asset"):
            machine = machine.sudo()
            stage = machine.mms_lifecycle_stage
            open_steps = machine.activity_ids.filtered(
                lambda a: a.activity_type_id == activity_type
            )
            if open_steps and refresh:
                open_steps.unlink()
            elif open_steps:
                open_steps.action_feedback(
                    feedback=_("Done: machine is now %s.", machine._mms_stage_label(stage))
                )
            next_stage = machine._mms_next_target()
            if not next_stage:
                continue
            owners = mms_stage_owner_users(self.env, next_stage) or machine._mms_manager_owners()
            action = _(MMS_STAGE_ACTION_LABELS.get(next_stage, "Change Stage"))  # noqa: INT001
            missing = machine._mms_get_missing_requirements(next_stage)
            note = _("Next step for %(machine)s: %(action)s.",
                     machine=machine.display_name, action=action)
            if missing:
                note += " " + _("Still missing: %s.", ", ".join(missing))
            for owner in owners:
                machine.activity_schedule(
                    act_type_xmlid="it_maintenance.mail_activity_type_mms_next_step",
                    summary=_("%(action)s: %(machine)s", action=action, machine=machine.name),
                    note=note,
                    user_id=owner.id,
                )
            if not refresh:
                self.env["mms.lifecycle.event"].mms_record(
                    machine,
                    "handoff",
                    _("Next step: %(action)s", action=action),
                    details=note,
                    system=True,
                    assigned_users=owners,
                )

    def _mms_manager_owners(self):
        """Who gets a Manager-only next step.

        The machine's owner when they are a Machinery Manager, otherwise the
        user making the change when they are one, otherwise the users given
        the Manager group directly (not administrators who only inherit it).
        """
        self.ensure_one()

        def usable(user):
            return (
                user
                and user.active
                and not user.share
                and user.id != SUPERUSER_ID
                and user.has_group(MMS_MANAGER_GROUP)
            )

        for candidate in (self.owner_user_id, self.env.user):
            if usable(candidate):
                return candidate
        group = self.env.ref(MMS_MANAGER_GROUP).sudo()
        return group.user_ids.filtered(usable) or group.all_user_ids.filtered(usable)

    def _mms_apply_lifecycle_script(self, steps):
        """Run a sequence of (stage, reason, days_ago) transitions.

        Used by demo data and the code walkthrough so that sample history is
        produced by the real lifecycle engine, not inserted directly.
        """
        today = fields.Date.context_today(self)
        # Recording the past: process evidence (approvals, inspections,
        # checklists) did not exist then, so only data gates apply.
        replay = self.with_context(mms_replay_history=True)
        for stage, reason, days_ago in steps:
            replay.mms_change_lifecycle_stage(
                stage,
                reason,
                effective_date=fields.Date.subtract(today, days=days_ago),
            )
        # From here on the machine works live: give it the checklist of the
        # stage it was left in.
        for machine in self.filtered("is_mms_asset"):
            stage = machine.mms_lifecycle_stage
            if stage in dict(MMS_CHECKLIST_STAGES) and not machine.mms_checklist_line_ids.filtered(
                lambda l: l.is_current and l.stage == stage
            ):
                machine._mms_start_checklist_round(stage)
            machine._mms_refresh_next_step_note()
        return True

    # ------------------------------------------------------------------
    # ORM overrides
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        today = fields.Date.context_today(self)
        prepared_vals = []
        for values in vals_list:
            values = dict(values)
            if values.get("is_mms_asset"):
                stage = values.get("mms_lifecycle_stage") or "planned"
                if stage not in MMS_INITIAL_STAGES:
                    raise ValidationError(
                        _("Register the machine first, then open a maintenance "
                          "request to place it under maintenance or overhaul.")
                    )
                values["mms_lifecycle_stage"] = stage
                values.setdefault("mms_stage_date", today)
                # Older data and imports give only Odoo's plain "cost":
                # treat it as a purchase amount in company currency.
                if values.get("cost") and not values.get("mms_purchase_amount"):
                    values["mms_purchase_amount"] = values["cost"]
                group_id = values.get("mms_machine_group_id")
                if group_id:
                    group = self.env["mms.machine.group"].browse(group_id)
                    if not values.get("maintenance_team_id") and group.maintenance_team_id:
                        values["maintenance_team_id"] = group.maintenance_team_id.id
                    if not values.get("technician_user_id") and group.technician_user_id:
                        values["technician_user_id"] = group.technician_user_id.id
            elif values.get("mms_lifecycle_stage"):
                raise ValidationError(
                    _("Select Manufacturing Machinery before setting its lifecycle stage.")
                )
            prepared_vals.append(values)

        equipment = super().create(prepared_vals)
        machinery = equipment.filtered("is_mms_asset")
        machinery._mms_check_registration()
        machinery._mms_log_registration()
        machinery._mms_sync_native_cost()
        return equipment

    def _mms_sync_native_cost(self):
        """Keep Odoo's own Cost field equal to the company-currency cost."""
        for equipment in self.filtered(
            lambda e: e.is_mms_asset and e.mms_purchase_amount
        ):
            if equipment.cost != equipment.mms_cost_company:
                equipment.with_context(mms_lifecycle_internal=True).write(
                    {"cost": equipment.mms_cost_company}
                )

    def _mms_log_registration(self):
        if not self:
            return
        reason = self.env.context.get("mms_lifecycle_reason") or _(
            "Initial machinery registration"
        )
        self.env["mms.machinery.lifecycle.log"].sudo().create(
            [
                {
                    "equipment_id": record.id,
                    "previous_stage": "not_applicable",
                    "new_stage": record.mms_lifecycle_stage,
                    "changed_by_id": self.env.user.id,
                    "effective_date": record.mms_stage_date,
                    "trigger": "registration",
                    "reason": reason,
                }
                for record in self
            ]
        )
        for record in self:
            _logger.info(
                "MMS lifecycle: %s [id=%s] registered in %s by %s",
                record.display_name,
                record.id,
                record.mms_lifecycle_stage,
                self.env.user.login,
            )
            self.env["mms.lifecycle.event"].mms_record(
                record,
                "registration",
                _("Registered in %s", record._mms_stage_label(record.mms_lifecycle_stage)),
                details=reason,
                system=bool(self.env.context.get("mms_registered_by_request")),
            )
        self._mms_assign_next_step()

    def write(self, values):
        if self.env.context.get("mms_lifecycle_internal"):
            return super().write(values)

        values = dict(values)
        if values.get("is_mms_asset") is False and any(self.mapped("is_mms_asset")):
            raise ValidationError(
                _("Machinery classification cannot be removed after registration.")
            )
        manager_overrides = self._mms_check_field_locks(values)
        if (
            "cost" in values
            and "mms_purchase_amount" not in values
            and self
            and all(self.mapped("is_mms_asset"))
        ):
            # A direct write of Odoo's Cost is a company-currency amount.
            values["mms_purchase_amount"] = values["cost"]
            values["mms_purchase_currency_id"] = (
                self.company_id[:1] or self.env.company
            ).currency_id.id
        newly_classified = (
            self.filtered(lambda equipment: not equipment.is_mms_asset)
            if values.get("is_mms_asset")
            else self.browse()
        )
        stage_in_values = "mms_lifecycle_stage" in values
        new_stage = values.pop("mms_lifecycle_stage", False)

        result = super().write(values)

        if newly_classified:
            initial_stage = new_stage or "planned"
            if initial_stage not in MMS_INITIAL_STAGES:
                raise ValidationError(
                    _("Register the machine first, then open a maintenance "
                      "request to place it under maintenance or overhaul.")
                )
            newly_classified.with_context(mms_lifecycle_internal=True).write(
                {
                    "mms_lifecycle_stage": initial_stage,
                    "mms_stage_date": fields.Date.context_today(self),
                }
            )
            newly_classified._mms_check_registration()
            newly_classified._mms_log_registration()

        existing = self - newly_classified
        if stage_in_values and existing:
            if not new_stage:
                if any(existing.mapped("is_mms_asset")):
                    raise ValidationError(
                        _("Manufacturing machinery must always have a lifecycle stage.")
                    )
            else:
                if existing.filtered(lambda equipment: not equipment.is_mms_asset):
                    raise ValidationError(
                        _("Select Manufacturing Machinery before setting its lifecycle stage.")
                    )
                existing.mms_change_lifecycle_stage(
                    new_stage,
                    self.env.context.get("mms_lifecycle_reason"),
                    effective_date=self.env.context.get("mms_lifecycle_effective_date"),
                )

        if any(field_name in values for field_name in MMS_REGISTRATION_FIELDS):
            existing.filtered("is_mms_asset")._mms_check_registration()
        if {"mms_purchase_amount", "mms_purchase_currency_id", "mms_po_date", "cost"} & set(values):
            self._mms_sync_native_cost()
        for equipment, labels in manager_overrides.items():
            body = _(
                "Manager override in stage %(stage)s: changed %(fields)s.",
                stage=equipment._mms_stage_label(equipment.mms_lifecycle_stage),
                fields=", ".join(labels),
            )
            equipment.message_post(body=body)
            self.env["mms.lifecycle.event"].mms_record(equipment, "override", body)
        return result

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_mms_open_lifecycle_wizard(self):
        self.ensure_one()
        target = self.env.context.get("mms_target_stage") or self.mms_next_stage
        return {
            "type": "ir.actions.act_window",
            "name": _("Change Lifecycle Stage"),
            "res_model": "mms.lifecycle.change.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_equipment_id": self.id,
                "default_new_stage": target,
            },
        }

    # ------------------------------------------------------------------
    # Process actions (requests, delivery, shift check, budget variance)
    # ------------------------------------------------------------------

    def _mms_open(self, model, name, domain=None, context=None, view_mode="list,form", res_id=None):
        action = {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": model,
            "view_mode": view_mode,
            "domain": domain or [],
            "context": context or {},
        }
        if res_id:
            action["res_id"] = res_id
        return action

    def action_mms_new_request(self):
        self.ensure_one()
        request_type = self.env.context.get("mms_request_type", "overhaul")
        return self._mms_open(
            "mms.machinery.request",
            _("New Machinery Request"),
            view_mode="form",
            context={"default_equipment_id": self.id, "default_request_type": request_type},
        ) | {"target": "current"}

    def action_mms_view_requests(self):
        self.ensure_one()
        return self._mms_open(
            "mms.machinery.request",
            _("Machinery Requests"),
            domain=[("equipment_id", "=", self.id)],
            context={"default_equipment_id": self.id},
        )

    def action_mms_record_delivery(self):
        self.ensure_one()
        return self._mms_open(
            "mms.receipt.inspection",
            _("Record Delivery"),
            view_mode="form",
            context={"default_equipment_id": self.id},
        )

    def action_mms_view_inspections(self):
        self.ensure_one()
        return self._mms_open(
            "mms.receipt.inspection",
            _("Receipt Inspections"),
            domain=[("equipment_id", "=", self.id)],
            context={"default_equipment_id": self.id},
        )

    def action_mms_shift_check(self):
        self.ensure_one()
        return self._mms_open(
            "mms.shift.check",
            _("Shift Check"),
            view_mode="form",
            context={"default_equipment_id": self.id},
        ) | {"target": "new"}

    def action_mms_view_shift_checks(self):
        self.ensure_one()
        return self._mms_open(
            "mms.shift.check",
            _("Shift Checks"),
            domain=[("equipment_id", "=", self.id)],
            context={"default_equipment_id": self.id},
        )

    def action_mms_approve_budget_variance(self):
        for machine in self:
            if not self.env.su and not (
                self.env.user.has_group("it_maintenance.group_mms_finance")
                or self.env.user.has_group(MMS_MANAGER_GROUP)
            ):
                raise AccessError(_("Budget variances are approved by Finance."))
            missing = machine._mms_budget_variance_missing()
            if not missing:
                raise ValidationError(_("%s is within the approved budget.", machine.display_name))
            machine.sudo().with_context(mms_lifecycle_internal=True).write(
                {"mms_variance_approved_amount": machine.mms_cost_company}
            )
            body = _(
                "Budget variance approved: cost %(cost)s against budget %(budget)s.",
                cost=machine.mms_company_currency_id.format(machine.mms_cost_company),
                budget=machine.mms_company_currency_id.format(machine.mms_approved_budget),
            )
            machine.message_post(body=body)
            self.env["mms.lifecycle.event"].mms_record(machine, "approval", body)
            machine._mms_refresh_next_step_note()
        return True

    @api.model
    def _cron_mms_expiry_alerts(self, days=30):
        """Tell Procurement when a warranty or AMC ends within ``days``."""
        today = fields.Date.context_today(self)
        horizon = fields.Date.add(today, days=days)
        machines = self.sudo().search(
            [
                ("is_mms_asset", "=", True),
                ("mms_lifecycle_stage", "not in", ("decommissioned", "disposed")),
                "|",
                "&", ("warranty_date", ">=", today), ("warranty_date", "<=", horizon),
                "&", ("amc_end_date", ">=", today), ("amc_end_date", "<=", horizon),
            ]
        )
        procurement = mms_group_users(self.env, self.env.ref("it_maintenance.group_mms_procurement"))
        alerted = self.browse()
        for machine in machines:
            ending = []
            for field_name, label in (("warranty_date", _("Warranty")), ("amc_end_date", _("AMC"))):
                end = machine[field_name]
                if end and today <= end <= horizon:
                    ending.append((end, label))
            end_date, _label = min(ending)
            if machine.mms_expiry_alerted_on == end_date:
                continue
            text = ", ".join(f"{label} ends {end}" for end, label in sorted(ending))
            for user in procurement or machine._mms_manager_owners():
                machine.activity_schedule(
                    act_type_xmlid="mail.mail_activity_data_todo",
                    summary=_("Renew cover for %s", machine.name),
                    note=text,
                    user_id=user.id,
                    date_deadline=end_date,
                )
            machine.with_context(mms_lifecycle_internal=True).write({"mms_expiry_alerted_on": end_date})
            self.env["mms.lifecycle.event"].mms_record(
                machine, "note", _("Expiry alert: %s", text), system=True, assigned_users=procurement
            )
            alerted |= machine
        return len(alerted)
