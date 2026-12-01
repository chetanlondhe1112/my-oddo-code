from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import MMSCommon


@tagged("post_install", "-at_install")
class TestMMSRoles(MMSCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        def role_user(login, group):
            return new_test_user(cls.env, login=login, groups=f"it_maintenance.{group}")

        cls.procurement = role_user("mms_t_procurement", "group_mms_procurement")
        cls.stores = role_user("mms_t_stores", "group_mms_stores")
        cls.prod_head = role_user("mms_t_prod_head", "group_mms_prod_head")
        cls.finance = role_user("mms_t_finance", "group_mms_finance")
        cls.operator = role_user("mms_t_operator", "group_mms_operator")
        cls.next_step = cls.env.ref("it_maintenance.mail_activity_type_mms_next_step")

    def steps_for(self, machine, user):
        return machine.activity_ids.filtered(
            lambda a: a.activity_type_id == self.next_step and a.user_id == user
        )

    def test_registration_hands_procurement_to_procurement_officer(self):
        machine = self.env["maintenance.equipment"].with_user(self.manager).create(
            self.machine_values("RW-40 welding cell")
        )
        self.assertTrue(self.steps_for(machine, self.procurement))
        registration = machine.mms_event_ids.filtered(lambda e: e.event_type == "registration")
        self.assertEqual(registration.user_id, self.manager)
        self.assertEqual(registration.role, "Maintenance Manager")
        handoff = machine.mms_event_ids.filtered(lambda e: e.event_type == "handoff")
        self.assertIn(self.procurement, handoff.assigned_user_ids)

    def test_each_role_moves_its_own_step(self):
        machine = self.create_machine("Role press")
        as_proc = machine.with_user(self.procurement)
        self.assertTrue(as_proc.mms_can_procurement)
        as_proc.mms_change_lifecycle_stage("procurement", "PO P00127 approved by plant head")
        self.assertEqual(machine.mms_lifecycle_stage, "procurement")
        self.assertFalse(self.steps_for(machine, self.procurement), "own step is closed")
        self.assertTrue(self.steps_for(machine, self.stores), "Stores receives next")

        machine.with_user(self.stores).mms_change_lifecycle_stage(
            "received", "GRN 0098, no transit damage"
        )
        stage_event = machine.mms_event_ids.filtered(
            lambda e: e.event_type == "stage" and e.stage == "received"
        )
        self.assertEqual(stage_event.role, "Stores Keeper")
        self.assertEqual(stage_event.details, "GRN 0098, no transit damage")

        machine.with_user(self.manager).mms_change_lifecycle_stage("installation", "Foundation cured")
        machine.with_user(self.manager).mms_change_lifecycle_stage("commissioning", "Installed")
        machine.with_user(self.prod_head).mms_change_lifecycle_stage(
            "operational", "Handover accepted after trial run"
        )
        self.assertEqual(machine.mms_lifecycle_stage, "operational")

    def test_role_cannot_take_another_roles_step(self):
        machine = self.create_machine("Guarded press")
        machine.mms_change_lifecycle_stage("procurement", "PO approved")
        machine.mms_change_lifecycle_stage("received", "Delivered")
        as_stores = machine.with_user(self.stores)
        self.assertFalse(as_stores.mms_can_installation)
        self.assertFalse(as_stores.mms_can_change_stage)
        with self.assertRaisesRegex(AccessError, "Maintenance Manager"):
            as_stores.mms_change_lifecycle_stage("installation", "Not my step")
        with self.assertRaisesRegex(AccessError, "Procurement Officer"):
            self.create_machine("Other").with_user(self.finance).mms_change_lifecycle_stage(
                "procurement", "Not my step"
            )

    def test_wizard_explains_role_block(self):
        machine = self.create_machine("Wizard role press")
        wizard = self.env["mms.lifecycle.change.wizard"].with_user(self.stores).create(
            {
                "equipment_id": machine.id,
                "new_stage": "procurement",
                "reason": "Trying the wrong step",
            }
        )
        self.assertTrue(wizard.role_blocked)
        self.assertFalse(wizard.is_allowed)
        self.assertIn("Procurement Officer", wizard.stage_owners)

    def test_finance_disposes(self):
        machine = self.create_machine("Old press", stage="decommissioned", mms_disposal_method="sold")
        self.assertTrue(self.steps_for(machine, self.finance))
        machine.with_user(self.finance).mms_change_lifecycle_stage(
            "disposed", "Sold to Shree Scrap, certificate SC-2026-041"
        )
        self.assertEqual(machine.mms_lifecycle_stage, "disposed")

    def test_operator_reports_breakdown_and_system_moves_machine(self):
        machine = self.create_machine("Line press", stage="operational")
        self.Request.with_user(self.operator).create(
            {
                "name": "Arm 2 wire-feed jam, line stopped",
                "equipment_id": machine.id,
                "maintenance_team_id": self.team.id,
                "mms_machine_stopped": True,
            }
        )
        self.assertEqual(machine.mms_lifecycle_stage, "under_maintenance")
        events = machine.mms_event_ids.sorted("id")
        opened = events.filtered(lambda e: e.event_type == "work_order")
        self.assertEqual(opened.role, "Machine Operator")
        self.assertIn("Breakdown reported", opened.summary)
        auto = events.filtered(lambda e: e.event_type == "stage")[-1]
        self.assertEqual(auto.role, "System")
        self.assertLess(opened.id, auto.id, "report comes before the automatic move")

    def test_my_tasks_lists_machines_waiting_for_me(self):
        machine = self.create_machine("Task press")
        mine = self.env["maintenance.equipment"].with_user(self.procurement).search(
            [("is_mms_asset", "=", True), ("activity_user_id", "=", self.procurement.id)]
        )
        self.assertIn(machine, mine)

    def test_plant_roles_see_machinery_but_not_edit_timeline(self):
        machine = self.create_machine("Visible press")
        as_finance = self.env["maintenance.equipment"].with_user(self.finance)
        self.assertIn(machine, as_finance.search([("is_mms_asset", "=", True)]))
        event = machine.with_user(self.finance).mms_event_ids[:1]
        self.assertTrue(event)
        with self.assertRaises(AccessError):
            event.write({"summary": "Edited"})
        with self.assertRaises(AccessError):
            event.unlink()
