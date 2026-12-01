from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestITAssetLifecycle(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Asset = cls.env["maintenance.equipment"].with_user(
            cls.env.ref("base.user_admin")
        )

    def test_existing_maintenance_equipment_is_not_an_it_asset(self):
        equipment = self.Asset.create({"name": "Workshop machine"})

        self.assertFalse(equipment.is_it_asset)
        self.assertFalse(equipment.it_lifecycle_state)
        self.assertFalse(equipment.it_lifecycle_log_ids)

    def test_register_asset_and_record_initial_history(self):
        equipment = self.Asset.create(
            {
                "name": "Support laptop",
                "is_it_asset": True,
                "it_lifecycle_reason": "Received from the onboarding batch",
            }
        )

        self.assertEqual(equipment.it_lifecycle_state, "requested")
        self.assertEqual(len(equipment.it_lifecycle_log_ids), 1)
        self.assertEqual(
            equipment.it_lifecycle_log_ids.new_state, "requested"
        )
        self.assertEqual(
            equipment.it_lifecycle_log_ids.reason,
            "Received from the onboarding batch",
        )
        self.assertEqual(
            equipment.it_lifecycle_log_ids.changed_by_id,
            self.env.ref("base.user_admin"),
        )

    def test_lifecycle_transition_requires_a_reason_and_is_audited(self):
        equipment = self.Asset.create(
            {"name": "Finance laptop", "is_it_asset": True}
        )

        with self.assertRaises(ValidationError):
            equipment.it_lifecycle_state = "purchased"

        equipment.write(
            {
                "it_lifecycle_state": "purchased",
                "it_lifecycle_reason": "Approved purchase order",
            }
        )

        self.assertEqual(equipment.it_lifecycle_state, "purchased")
        self.assertEqual(len(equipment.it_lifecycle_log_ids), 2)
        change = equipment.it_lifecycle_log_ids.filtered(
            lambda record: record.new_state == "purchased"
        )
        self.assertEqual(change.reason, "Approved purchase order")

    def test_lifecycle_rejects_skipped_states(self):
        equipment = self.Asset.create(
            {"name": "Operations laptop", "is_it_asset": True}
        )

        with self.assertRaises(ValidationError):
            equipment.write(
                {
                    "it_lifecycle_state": "in_use",
                    "it_lifecycle_reason": "Skip procurement workflow",
                }
            )

        self.assertEqual(equipment.it_lifecycle_state, "requested")

    def test_assigned_asset_requires_an_owner(self):
        equipment = self.Asset.create(
            {"name": "Assigned laptop", "is_it_asset": True}
        )
        equipment.write(
            {
                "it_lifecycle_state": "purchased",
                "it_lifecycle_reason": "Purchase order confirmed",
            }
        )
        equipment.write(
            {
                "it_lifecycle_state": "received",
                "it_lifecycle_reason": "Delivery checked",
            }
        )
        equipment.write(
            {
                "it_lifecycle_state": "stock",
                "it_lifecycle_reason": "Added to inventory",
            }
        )

        with self.assertRaises(ValidationError):
            equipment.write(
                {
                    "it_lifecycle_state": "assigned",
                    "it_lifecycle_reason": "Ready for deployment",
                }
            )

    def test_declassification_preserves_history(self):
        equipment = self.Asset.create(
            {"name": "Non-IT equipment", "is_it_asset": True}
        )

        equipment.write({"is_it_asset": False})

        self.assertFalse(equipment.is_it_asset)
        self.assertFalse(equipment.it_lifecycle_state)
        self.assertEqual(len(equipment.it_lifecycle_log_ids), 2)
        declassification = equipment.it_lifecycle_log_ids.filtered(
            lambda record: record.new_state == "not_applicable"
        )
        self.assertEqual(len(declassification), 1)

    def test_asset_manager_cannot_edit_or_delete_lifecycle_history(self):
        equipment = self.Asset.create(
            {"name": "Audit laptop", "is_it_asset": True}
        )
        log = equipment.it_lifecycle_log_ids

        with self.assertRaises(AccessError):
            log.write({"reason": "Overwrite the audit history"})
        with self.assertRaises(AccessError):
            log.unlink()

    def test_repair_status_requires_an_open_request_and_repair_completion(self):
        company = self.env.company
        asset_owner = self.env.ref("base.user_admin")
        employee = asset_owner.employee_id
        if not employee:
            employee = self.env["hr.employee"].create(
                {
                    "name": "IT Asset Owner",
                    "user_id": asset_owner.id,
                    "company_id": company.id,
                }
            )
        equipment = self.Asset.create(
            {
                "name": "Repair laptop",
                "is_it_asset": True,
                "employee_id": employee.id,
            }
        )
        self.assertEqual(
            equipment.owner_user_id, asset_owner
        )
        equipment.write(
            {
                "it_lifecycle_state": "purchased",
                "it_lifecycle_reason": "Purchase order confirmed",
            }
        )
        equipment.write(
            {
                "it_lifecycle_state": "received",
                "it_lifecycle_reason": "Delivery checked",
            }
        )
        equipment.write(
            {
                "it_lifecycle_state": "assigned",
                "it_lifecycle_reason": "Assigned to the support team",
            }
        )
        equipment.write(
            {
                "it_lifecycle_state": "in_use",
                "it_lifecycle_reason": "Deployment completed",
            }
        )

        with self.assertRaises(ValidationError):
            equipment.write(
                {
                    "it_lifecycle_state": "repair",
                    "it_lifecycle_reason": "Screen is damaged",
                }
            )

        team = self.env["maintenance.team"].create(
            {"name": "IT Hardware Repair", "company_id": company.id}
        )
        request = self.env["maintenance.request"].create(
            {
                "name": "Repair damaged screen",
                "equipment_id": equipment.id,
                "maintenance_team_id": team.id,
                "maintenance_type": "corrective",
            }
        )
        equipment.write(
            {
                "it_lifecycle_state": "repair",
                "it_lifecycle_reason": "Repair request created",
            }
        )

        with self.assertRaises(ValidationError):
            equipment.write(
                {
                    "it_lifecycle_state": "in_use",
                    "it_lifecycle_reason": "Return to service",
                }
            )

        completed_stage = self.env["maintenance.stage"].search(
            [("done", "=", True)], limit=1
        )
        self.assertTrue(completed_stage)
        request.write({"stage_id": completed_stage.id})
        equipment.write(
            {
                "it_lifecycle_state": "in_use",
                "it_lifecycle_reason": "Repair completed",
            }
        )

        self.assertEqual(equipment.it_lifecycle_state, "in_use")
