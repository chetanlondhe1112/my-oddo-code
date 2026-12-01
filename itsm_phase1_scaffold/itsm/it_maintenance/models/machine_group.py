from odoo import api, fields, models, _


class MMSMachineGroup(models.Model):
    """A set of machines maintained together (a line, cell, or utility set).

    Preventive plans can target a group: one request is generated for each
    in-service machine of the group on every due date.
    """

    _name = "mms.machine.group"
    _description = "Machine Group"
    _inherit = ["mail.thread"]
    _order = "sequence, name, id"
    _check_company_auto = True

    _code_company_unique = models.Constraint(
        "UNIQUE(code, company_id)",
        "The machine group code must be unique per company.",
    )

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    maintenance_team_id = fields.Many2one(
        "maintenance.team",
        string="Default Maintenance Team",
        check_company=True,
        tracking=True,
    )
    technician_user_id = fields.Many2one(
        "res.users",
        string="Default Technician",
        domain="[('share', '=', False)]",
        tracking=True,
    )
    description = fields.Text()
    equipment_ids = fields.One2many(
        "maintenance.equipment",
        "mms_machine_group_id",
        string="Machines",
    )
    equipment_count = fields.Integer(compute="_compute_counts")
    plan_ids = fields.One2many(
        "it.maintenance.plan",
        "machine_group_id",
        string="Group Plans",
    )
    plan_count = fields.Integer(compute="_compute_counts")
    open_request_count = fields.Integer(compute="_compute_counts")

    @api.depends("equipment_ids", "plan_ids")
    def _compute_counts(self):
        Request = self.env["maintenance.request"]
        open_counts = dict(
            Request._read_group(
                [
                    ("mms_machine_group_id", "in", self.ids),
                    ("stage_id.done", "=", False),
                    ("archive", "=", False),
                ],
                ["mms_machine_group_id"],
                ["__count"],
            )
        )
        for group in self:
            group.equipment_count = len(group.equipment_ids)
            group.plan_count = len(group.plan_ids)
            group.open_request_count = open_counts.get(group, 0)

    def action_view_equipment(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "it_maintenance.mms_machinery_equipment_action"
        )
        action["domain"] = [("mms_machine_group_id", "=", self.id)]
        action["context"] = {
            "default_is_mms_asset": True,
            "default_mms_machine_group_id": self.id,
        }
        return action

    def action_view_plans(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "it_maintenance.it_maintenance_plan_action"
        )
        action["domain"] = [("machine_group_id", "=", self.id)]
        action["context"] = {
            "default_target_type": "group",
            "default_machine_group_id": self.id,
        }
        return action

    def action_view_requests(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "it_maintenance.maintenance_request_action_it_maintenance"
        )
        action["domain"] = [("mms_machine_group_id", "=", self.id)]
        action["name"] = _("Maintenance Work: %s", self.name)
        return action
