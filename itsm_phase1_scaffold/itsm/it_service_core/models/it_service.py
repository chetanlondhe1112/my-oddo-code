from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ITService(models.Model):
    _name = "it.service"
    _description = "IT Service"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name, id"
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True, index=True)
    service_type = fields.Selection(
        [
            ("business", "Business"),
            ("technical", "Technical"),
            ("application", "Application"),
        ],
        required=True,
        default="business",
        tracking=True,
    )
    criticality = fields.Selection(
        [
            ("low", "Low"),
            ("medium", "Medium"),
            ("high", "High"),
            ("critical", "Critical"),
        ],
        required=True,
        default="medium",
        tracking=True,
    )
    owner_id = fields.Many2one(
        "res.users", string="Service Owner", tracking=True, check_company=True
    )
    parent_id = fields.Many2one(
        "it.service",
        string="Parent Service",
        ondelete="restrict",
        check_company=True,
        tracking=True,
    )
    child_ids = fields.One2many("it.service", "parent_id", string="Subservices")
    description = fields.Text()
    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    active = fields.Boolean(default=True, tracking=True)

    @api.constrains("parent_id")
    def _check_parent_id(self):
        for service in self:
            current = service.parent_id
            visited = set()
            while current:
                if current == service or current.id in visited:
                    raise ValidationError(
                        _("A service cannot be its own ancestor.")
                    )
                visited.add(current.id)
                current = current.parent_id
