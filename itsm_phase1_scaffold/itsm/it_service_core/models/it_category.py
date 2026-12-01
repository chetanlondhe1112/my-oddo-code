from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ITCategory(models.Model):
    _name = "it.category"
    _description = "IT Service Category"
    _parent_name = "parent_id"
    _parent_store = True
    _order = "sequence, complete_name, id"
    _check_company_auto = True

    name = fields.Char(required=True, index=True)
    complete_name = fields.Char(
        string="Category",
        compute="_compute_complete_name",
        store=True,
        recursive=True,
        index=True,
    )
    record_type = fields.Selection(
        [
            ("incident", "Incident"),
            ("service_request", "Service Request"),
        ],
        required=True,
        default="incident",
        index=True,
    )
    parent_id = fields.Many2one(
        "it.category",
        string="Parent Category",
        index=True,
        ondelete="restrict",
        check_company=True,
    )
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many(
        "it.category", "parent_id", string="Subcategories"
    )
    service_id = fields.Many2one(
        "it.service",
        string="Service",
        ondelete="restrict",
        check_company=True,
        index=True,
    )
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    active = fields.Boolean(default=True)

    @api.depends("name", "parent_id.complete_name")
    def _compute_complete_name(self):
        for category in self:
            if category.parent_id:
                category.complete_name = "%s / %s" % (
                    category.parent_id.complete_name,
                    category.name,
                )
            else:
                category.complete_name = category.name

    @api.constrains("parent_id")
    def _check_parent_id(self):
        for category in self:
            current = category.parent_id
            visited = set()
            while current:
                if current == category or current.id in visited:
                    raise ValidationError(
                        _("A category cannot be its own ancestor.")
                    )
                visited.add(current.id)
                current = current.parent_id
