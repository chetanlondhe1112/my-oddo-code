from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ITPriorityMatrix(models.Model):
    _name = "it.priority.matrix"
    _description = "IT Impact and Urgency Priority Rule"
    _order = "company_id, impact, urgency"
    _check_company_auto = True

    impact = fields.Integer(required=True, index=True)
    urgency = fields.Integer(required=True, index=True)
    priority = fields.Selection(
        [
            ("0", "0 Stars"),
            ("1", "1 Star"),
            ("2", "2 Stars"),
            ("3", "3 Stars"),
        ],
        required=True,
    )
    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    active = fields.Boolean(default=True)

    _unique_company_impact_urgency = models.Constraint(
        "UNIQUE (company_id, impact, urgency)",
        "Each impact and urgency pair can have only one priority per company.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        company_default = self.default_get(["company_id"]).get("company_id")
        pairs = [
            (
                vals.get("company_id", company_default),
                vals.get("impact"),
                vals.get("urgency"),
            )
            for vals in vals_list
            if vals.get("impact") is not None and vals.get("urgency") is not None
        ]
        self._check_unique_pairs(pairs)
        return super().create(vals_list)

    def write(self, vals):
        if {"company_id", "impact", "urgency"} & vals.keys():
            pairs = [
                (
                    vals.get("company_id", rule.company_id.id),
                    vals.get("impact", rule.impact),
                    vals.get("urgency", rule.urgency),
                )
                for rule in self
            ]
            self._check_unique_pairs(pairs, excluded_ids=self.ids)
        return super().write(vals)

    def _check_unique_pairs(self, pairs, excluded_ids=None):
        excluded_ids = excluded_ids or []
        seen = set()
        for company_id, impact, urgency in pairs:
            if company_id is None:
                continue
            key = (company_id, impact, urgency)
            if key in seen:
                raise ValidationError(
                    _("An impact and urgency pair can have only one priority per company.")
                )
            seen.add(key)
            domain = [
                ("company_id", "=", company_id),
                ("impact", "=", impact),
                ("urgency", "=", urgency),
            ]
            if excluded_ids:
                domain.append(("id", "not in", excluded_ids))
            if self.sudo().search_count(domain):
                raise ValidationError(
                    _("An impact and urgency pair can have only one priority per company.")
                )
