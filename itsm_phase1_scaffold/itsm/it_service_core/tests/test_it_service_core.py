from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestITServiceCore(TransactionCase):

    def test_service_hierarchy_and_company(self):
        service = self.env["it.service"].create({"name": "Email"})
        child = self.env["it.service"].create(
            {"name": "Inbound Email", "parent_id": service.id}
        )

        self.assertEqual(child.parent_id, service)
        self.assertEqual(service.child_ids, child)
        self.assertEqual(service.service_type, "business")
        self.assertEqual(service.criticality, "medium")

    def test_service_cannot_be_its_own_ancestor(self):
        service = self.env["it.service"].create({"name": "Email"})

        with self.assertRaises(ValidationError):
            service.parent_id = service

    def test_category_complete_name_updates_with_parent(self):
        parent = self.env["it.category"].create({"name": "Access"})
        child = self.env["it.category"].create(
            {"name": "Password reset", "parent_id": parent.id}
        )

        self.assertEqual(child.complete_name, "Access / Password reset")
        parent.name = "Identity"
        self.assertEqual(child.complete_name, "Identity / Password reset")

    def test_priority_matrix_rejects_duplicate_per_company(self):
        matrix = self.env["it.priority.matrix"].create(
            {"impact": "1", "urgency": "1", "priority": "0"}
        )

        with self.assertRaises(ValidationError):
            self.env["it.priority.matrix"].create(
                {
                    "impact": 1,
                    "urgency": 1,
                    "priority": matrix.priority,
                    "company_id": matrix.company_id.id,
                }
            )

    def test_priority_matrix_is_unique_per_company(self):
        company = self.env["res.company"].create({"name": "Second Company"})
        rule = self.env["it.priority.matrix"].create(
            {
                "impact": 1,
                "urgency": 1,
                "priority": "0",
                "company_id": company.id,
            }
        )
        other_rule = self.env["it.priority.matrix"].create(
            {
                "impact": 1,
                "urgency": 1,
                "priority": "0",
                "company_id": self.env.company.id,
            }
        )

        self.assertNotEqual(rule.company_id, other_rule.company_id)
