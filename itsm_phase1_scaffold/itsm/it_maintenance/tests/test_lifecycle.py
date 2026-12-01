from datetime import datetime

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from .common import MMSCommon


@tagged("post_install", "-at_install")
class TestMMSLifecycle(MMSCommon):

    # -- registration prerequisites ------------------------------------

    def test_registration_defaults_planned_and_logs_history(self):
        machine = self.create_machine("CNC Milling Machine")
        self.assertEqual(machine.mms_lifecycle_stage, "planned")
        history = machine.mms_lifecycle_log_ids
        self.assertEqual(len(history), 1)
        self.assertEqual(history.previous_stage, "not_applicable")
        self.assertEqual(history.new_stage, "planned")
        self.assertEqual(history.trigger, "registration")
        self.assertEqual(history.reason, "Initial machinery registration")

    def test_registration_requires_core_machine_data(self):
        with self.assertRaisesRegex(ValidationError, "Machine Type"):
            self.env["maintenance.equipment"].create(
                {
                    "name": "Incomplete machine",
                    "is_mms_asset": True,
                    "maintenance_team_id": self.team.id,
                    "mms_criticality": "low",
                }
            )

    def test_registration_in_later_stage_checks_that_stage_data(self):
        with self.assertRaisesRegex(ValidationError, "Serial Number"):
            self.create_machine("Pre-owned press", stage="received", serial_no=False)
        machine = self.create_machine("Pre-owned press 2", stage="operational")
        self.assertEqual(machine.mms_lifecycle_stage, "operational")

    def test_cannot_register_directly_under_maintenance(self):
        with self.assertRaises(ValidationError):
            self.create_machine("Broken on arrival", stage="under_maintenance")

    def test_registration_fields_cannot_be_cleared(self):
        with self.assertRaises(ValidationError):
            self.equipment.write({"mms_criticality": False})

    # -- transitions ---------------------------------------------------

    def test_full_forward_path_stamps_dates_and_logs(self):
        machine = self.create_machine("New Line Press")
        machine._mms_apply_lifecycle_script(
            [
                ("procurement", "PO approved", 60),
                ("received", "Delivered", 30),
                ("installation", "Foundation ready", 25),
                ("commissioning", "Installed", 10),
                ("operational", "Acceptance signed", 5),
            ]
        )
        self.assertEqual(machine.mms_lifecycle_stage, "operational")
        self.assertEqual((self.today - machine.acquisition_date).days, 30)
        self.assertEqual((self.today - machine.installation_date).days, 10)
        self.assertEqual((self.today - machine.commissioning_date).days, 5)
        self.assertEqual(len(machine.mms_lifecycle_log_ids), 6)
        self.assertEqual(machine.mms_lifecycle_log_ids.sorted("id")[-1].reason, "Acceptance signed")

    def test_skipping_stages_is_rejected(self):
        machine = self.create_machine("Skipper")
        with self.assertRaisesRegex(ValidationError, "Allowed next stages"):
            machine.mms_change_lifecycle_stage("operational", "Skip everything")

    def test_reason_is_required(self):
        machine = self.create_machine("No reason")
        with self.assertRaises(ValidationError):
            machine.mms_change_lifecycle_stage("procurement", "   ")

    def test_write_api_uses_context_reason(self):
        machine = self.create_machine("Imported")
        with self.assertRaises(ValidationError):
            machine.write({"mms_lifecycle_stage": "procurement"})
        machine.with_context(mms_lifecycle_reason="Imported PO").write(
            {"mms_lifecycle_stage": "procurement"}
        )
        self.assertEqual(machine.mms_lifecycle_log_ids.sorted("id")[-1].reason, "Imported PO")

    def test_stage_gate_reports_missing_data(self):
        machine = self.create_machine("Missing serial", stage="procurement", serial_no=False)
        self.assertIn("Serial Number", machine.mms_missing_requirements)
        with self.assertRaisesRegex(ValidationError, "Serial Number"):
            machine.mms_change_lifecycle_stage("received", "Delivered")

    def test_critical_machine_needs_plan_before_operational(self):
        machine = self.create_machine(
            "Critical press", stage="commissioning", mms_criticality="critical",
            mms_machine_group_id=False,
        )
        with self.assertRaisesRegex(ValidationError, "preventive maintenance plan"):
            machine.mms_change_lifecycle_stage("operational", "Released")
        self.Plan.create({"name": "Critical PM", "equipment_id": machine.id})
        machine.mms_change_lifecycle_stage("operational", "Released")
        self.assertEqual(machine.mms_lifecycle_stage, "operational")

    def test_direct_plan_counts_for_grouped_machine(self):
        """Regression: a single-machine plan was ignored when the machine
        belonged to a group (OR/AND precedence in the plan lookup domain)."""
        machine = self.create_machine(
            "Grouped critical press", stage="commissioning", mms_criticality="critical",
            mms_machine_group_id=self.group.id,
        )
        other_group = self.env["mms.machine.group"].create({"name": "Other line"})
        other_plan = self.Plan.create(
            {"name": "Other line PM", "target_type": "group", "machine_group_id": other_group.id}
        )
        self.assertNotIn(other_plan, machine.mms_effective_plan_ids)
        with self.assertRaisesRegex(ValidationError, "preventive maintenance plan"):
            machine.mms_change_lifecycle_stage("operational", "Released")
        plan = self.Plan.create({"name": "Grouped press PM", "equipment_id": machine.id})
        machine.invalidate_recordset(["mms_effective_plan_ids"])
        self.assertIn(plan, machine.mms_effective_plan_ids)
        machine.mms_change_lifecycle_stage("operational", "Released")
        self.assertEqual(machine.mms_lifecycle_stage, "operational")

    def test_plan_gate_is_not_fooled_by_cached_group_plans(self):
        """Regression: leaving a group kept its plan in the cached plan list."""
        self.Plan.create(
            {
                "name": "Group PM",
                "target_type": "group",
                "machine_group_id": self.group.id,
            }
        )
        machine = self.create_machine(
            "Moved press", stage="commissioning", mms_criticality="critical"
        )
        self.assertTrue(machine.mms_effective_plan_ids)
        machine.write({"mms_machine_group_id": False})
        with self.assertRaisesRegex(ValidationError, "preventive maintenance plan"):
            machine.mms_change_lifecycle_stage("operational", "Released")

    def test_disposed_machinery_cannot_be_reactivated(self):
        machine = self.create_machine(
            "Retired Press", stage="disposed", mms_disposal_method="scrapped"
        )
        with self.assertRaisesRegex(ValidationError, "Disposed"):
            machine.mms_change_lifecycle_stage("standby", "Invalid reactivation")

    def test_disposal_requires_method_and_closed_work(self):
        machine = self.create_machine("To dispose", stage="decommissioned")
        with self.assertRaisesRegex(ValidationError, "Disposal Method"):
            machine.mms_change_lifecycle_stage("disposed", "Scrapped")
        machine.mms_disposal_method = "sold"
        self.open_request(machine, stopped=False)
        with self.assertRaisesRegex(ValidationError, "maintenance requests closed"):
            machine.mms_change_lifecycle_stage("disposed", "Sold")

    def test_decommission_archives_direct_plans(self):
        machine = self.create_machine("Old conveyor", stage="operational")
        plan = self.Plan.create({"name": "Conveyor PM", "equipment_id": machine.id})
        machine.mms_change_lifecycle_stage("decommissioned", "Line closed")
        self.assertFalse(plan.active)

    def test_wizard_confirms_stage_change(self):
        machine = self.create_machine("Wizard machine")
        wizard = self.env["mms.lifecycle.change.wizard"].create(
            {
                "equipment_id": machine.id,
                "new_stage": "procurement",
                "reason": "Budget approved",
            }
        )
        self.assertTrue(wizard.is_allowed)
        self.assertFalse(wizard.missing_requirements)
        wizard.action_confirm()
        self.assertEqual(machine.mms_lifecycle_stage, "procurement")

    # -- security ------------------------------------------------------

    def test_technician_cannot_change_lifecycle_or_register(self):
        machine = self.create_machine("Guarded")
        with self.assertRaises(AccessError):
            machine.with_user(self.technician).mms_change_lifecycle_stage(
                "procurement", "Not allowed"
            )
        with self.assertRaises(AccessError):
            self.env["maintenance.equipment"].with_user(self.technician).create(
                self.machine_values("Tech created")
            )

    def test_technician_sees_and_updates_machinery(self):
        machine = self.create_machine("Visible")
        as_tech = self.env["maintenance.equipment"].with_user(self.technician)
        self.assertIn(machine, as_tech.search([("is_mms_asset", "=", True)]))
        machine.with_user(self.technician).write({"mms_production_line": "Line B"})

    def test_manager_registers_and_changes_lifecycle(self):
        machine = self.env["maintenance.equipment"].with_user(self.manager).create(
            self.machine_values("Manager machine")
        )
        machine.mms_change_lifecycle_stage("procurement", "PO approved")
        self.assertEqual(machine.mms_lifecycle_stage, "procurement")
        self.assertEqual(machine.mms_lifecycle_log_ids.sorted("id")[-1].changed_by_id, self.manager)

    def test_manager_sees_all_machinery_requests(self):
        self.open_request(self.equipment, stopped=False)
        total = self.Request.search_count([("mms_is_machinery", "=", True)])
        visible = self.Request.with_user(self.manager).search_count(
            [("mms_is_machinery", "=", True)]
        )
        self.assertEqual(total, visible)

    # -- work-order driven automation ----------------------------------

    def test_stopped_request_moves_machine_and_back(self):
        machine = self.create_machine("Auto press", stage="operational")
        request = self.open_request(machine).with_user(self.technician)
        self.assertEqual(machine.mms_lifecycle_stage, "under_maintenance")
        self.assertTrue(machine.mms_auto_maintenance)
        auto_log = machine.mms_lifecycle_log_ids.sorted("id")[-1]
        self.assertEqual(auto_log.trigger, "automatic")
        self.assertEqual(auto_log.request_id, request)

        request.write(
            {
                "actual_start": datetime(2026, 1, 2, 9, 0),
                "actual_end": datetime(2026, 1, 2, 11, 0),
                "root_cause": "Worn seal",
                "stage_id": self.done_stage.id,
            }
        )
        self.assertEqual(machine.mms_lifecycle_stage, "operational")
        self.assertFalse(machine.mms_auto_maintenance)
        self.assertEqual(machine.mms_lifecycle_log_ids.sorted("id")[-1].changed_by_id, self.technician)

    def test_manual_maintenance_is_not_auto_released(self):
        machine = self.create_machine("Manual hold", stage="operational")
        request = self.open_request(machine, stopped=False)
        machine.mms_change_lifecycle_stage("under_maintenance", "Planned shutdown")
        request.write(
            {
                "actual_start": datetime(2026, 1, 2, 9, 0),
                "actual_end": datetime(2026, 1, 2, 10, 0),
                "root_cause": "Inspection",
                "stage_id": self.done_stage.id,
            }
        )
        self.assertEqual(machine.mms_lifecycle_stage, "under_maintenance")

    def test_disposed_machine_rejects_new_requests(self):
        machine = self.create_machine("Gone", stage="disposed", mms_disposal_method="scrapped")
        with self.assertRaises(ValidationError):
            self.open_request(machine)
