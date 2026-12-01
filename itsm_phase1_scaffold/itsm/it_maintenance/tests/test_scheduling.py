from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from odoo.addons.it_maintenance.models.maintenance_plan import (
    MMSPreventiveMaintenancePlan,
)

from .common import MMSCommon


@tagged("post_install", "-at_install")
class TestMMSScheduling(MMSCommon):

    def make_plan(self, **values):
        return self.Plan.create(
            {
                "name": "Monthly press inspection",
                "equipment_id": self.equipment.id,
                "maintenance_team_id": self.team.id,
                "frequency_unit": "month",
                "frequency_interval": 1,
                **values,
            }
        )

    # -- generation ----------------------------------------------------

    def test_due_plan_creates_preventive_request_once(self):
        due_date = self.today - timedelta(days=80)
        plan = self.make_plan(next_maintenance_date=due_date)

        created = self.Plan._cron_generate_due_requests(today=self.today)

        self.assertEqual(created, 1)
        request = plan.request_ids
        self.assertEqual(len(request), 1)
        self.assertEqual(request.maintenance_type, "preventive")
        self.assertEqual(request.mms_plan_due_date, due_date)
        self.assertEqual(plan.last_generated_date, due_date)
        self.assertGreaterEqual(plan.next_maintenance_date, self.today)
        self.assertEqual(self.Plan._cron_generate_due_requests(today=self.today), 0)
        self.assertEqual(len(plan.request_ids), 1)

    def test_quarterly_schedule_advances_three_months(self):
        plan = self.make_plan(frequency_unit="quarter")
        self.assertEqual(plan._next_date_after(date(2026, 1, 31)), date(2026, 4, 30))

    def test_plan_rejects_zero_frequency(self):
        with self.assertRaises(ValidationError):
            self.make_plan(frequency_interval=0)

    def test_preventive_plan_must_reference_manufacturing_machinery(self):
        non_machinery = self.env["maintenance.equipment"].create(
            {"name": "Office Air Conditioner", "maintenance_team_id": self.team.id}
        )
        with self.assertRaises(ValidationError):
            self.make_plan(equipment_id=non_machinery.id)

    def test_plan_reaching_end_date_is_completed_without_crash(self):
        """Regression: writing an empty next date crashed the whole cron."""
        plan = self.make_plan(
            next_maintenance_date=self.today,
            end_date=self.today + timedelta(days=10),
        )
        other = self.make_plan(name="Other plan", next_maintenance_date=self.today)

        created = self.Plan._cron_generate_due_requests(today=self.today)

        self.assertEqual(created, 2)
        self.assertFalse(plan.active)
        self.assertFalse(plan.next_maintenance_date)
        self.assertTrue(other.request_ids)

    def test_machines_out_of_service_are_skipped(self):
        """Regression: disposed machines kept receiving preventive work."""
        machine = self.create_machine("Overhauled", stage="operational")
        self.open_request(machine, stopped=False)
        machine.mms_change_lifecycle_stage("overhaul", "Rebuild")
        plan = self.make_plan(equipment_id=machine.id, next_maintenance_date=self.today)

        self.Plan._cron_generate_due_requests(today=self.today)

        self.assertFalse(plan.request_ids)
        self.assertGreater(plan.next_maintenance_date, self.today)
        self.assertTrue(plan.message_ids.filtered(lambda m: "not in service" in (m.body or "")))

    def test_group_plan_creates_one_request_per_in_service_machine(self):
        group = self.env["mms.machine.group"].create(
            {"name": "Utilities", "code": "UT", "maintenance_team_id": self.team.id}
        )
        running = self.create_machine("Compressor A", stage="operational", mms_machine_group_id=group.id)
        standby = self.create_machine("Compressor B", stage="standby", mms_machine_group_id=group.id)
        planned = self.create_machine("Compressor C", mms_machine_group_id=group.id)
        plan = self.Plan.create(
            {
                "name": "Utilities weekly check",
                "target_type": "group",
                "machine_group_id": group.id,
                "frequency_unit": "week",
                "next_maintenance_date": self.today,
            }
        )
        self.assertEqual(plan.target_equipment_count, 3)

        self.Plan._cron_generate_due_requests(today=self.today)

        self.assertEqual(plan.request_ids.equipment_id, running | standby)
        self.assertNotIn(planned, plan.request_ids.equipment_id)
        self.assertEqual(plan.next_maintenance_date, self.today + timedelta(weeks=1))
        self.assertEqual(self.Plan._cron_generate_due_requests(today=self.today), 0)

    def test_group_plan_cannot_use_completion_basis(self):
        with self.assertRaises(ValidationError):
            self.Plan.create(
                {
                    "name": "Bad group plan",
                    "target_type": "group",
                    "machine_group_id": self.group.id,
                    "schedule_basis": "completion",
                }
            )

    def test_lead_days_create_request_before_due_date(self):
        due = self.today + timedelta(days=3)
        plan = self.make_plan(next_maintenance_date=due, lead_days=5)
        self.Plan._cron_generate_due_requests(today=self.today)
        self.assertEqual(plan.request_ids.mms_plan_due_date, due)
        self.assertEqual(plan.next_maintenance_date, plan._next_date_after(due))

    def test_completion_basis_waits_then_counts_from_completion(self):
        plan = self.make_plan(schedule_basis="completion", next_maintenance_date=self.today)
        self.Plan._cron_generate_due_requests(today=self.today)
        request = plan.request_ids
        self.assertEqual(len(request), 1)
        self.assertEqual(plan.next_maintenance_date, self.today)

        later = self.today + timedelta(days=5)
        self.Plan._cron_generate_due_requests(today=later)
        self.assertEqual(len(plan.request_ids), 1, "must wait for completion")

        # Execution times must not be in the future, so end "now".
        finished = fields.Datetime.now()
        request.write(
            {
                "actual_start": finished - timedelta(hours=2),
                "actual_end": finished,
                "stage_id": self.done_stage.id,
            }
        )
        self.assertEqual(plan.next_maintenance_date, plan._next_date_after(request.close_date))

    def test_one_failing_plan_does_not_block_others(self):
        bad = self.make_plan(name="Bad plan", next_maintenance_date=self.today)
        good = self.make_plan(name="Good plan", next_maintenance_date=self.today)
        original = MMSPreventiveMaintenancePlan._generate_due_occurrence

        def flaky(plan, today):
            if plan == bad:
                raise ValueError("simulated failure")
            return original(plan, today)

        with patch.object(MMSPreventiveMaintenancePlan, "_generate_due_occurrence", flaky):
            created = self.Plan._cron_generate_due_requests(today=self.today)

        self.assertEqual(created, 1)
        self.assertTrue(good.request_ids)
        self.assertTrue(bad.message_ids.filtered(lambda m: "simulated failure" in (m.body or "")))

    def test_technician_cannot_edit_plans(self):
        plan = self.make_plan()
        with self.assertRaises(AccessError):
            plan.with_user(self.technician).write({"frequency_interval": 2})

    # -- rescheduling --------------------------------------------------

    def test_reschedule_wizard_records_reason_and_resets_notifications(self):
        plan = self.make_plan(next_maintenance_date=self.today)
        self.Plan._cron_generate_due_requests(today=self.today)
        request = plan.request_ids
        request.write({"mms_reminder_sent": True, "it_overdue_notified": True})
        original = request.schedule_date
        new_date = original + timedelta(days=3)

        wizard = self.env["mms.request.reschedule.wizard"].with_user(self.technician).create(
            {
                "request_id": request.id,
                "new_schedule_date": new_date,
                "reason": "Production run extended",
                "shift_plan": True,
            }
        )
        wizard.action_confirm()

        self.assertEqual(request.schedule_date, new_date)
        self.assertEqual(request.mms_reschedule_count, 1)
        self.assertEqual(request.mms_original_schedule_date, original)
        self.assertEqual(request.mms_last_reschedule_reason, "Production run extended")
        self.assertFalse(request.mms_reminder_sent)
        self.assertFalse(request.it_overdue_notified)
        self.assertEqual(request.mms_plan_due_date, self.today, "occurrence is immutable")
        local_new = fields.Datetime.context_timestamp(request, new_date).date()
        self.assertEqual(plan.next_maintenance_date, plan._next_date_after(local_new))

    def test_calendar_drag_reschedule_is_counted(self):
        request = self.open_request(
            self.equipment, stopped=False, schedule_date=datetime(2026, 3, 1, 8, 0)
        )
        request.schedule_date = datetime(2026, 3, 2, 8, 0)
        self.assertEqual(request.mms_reschedule_count, 1)
        self.assertEqual(request.mms_original_schedule_date, datetime(2026, 3, 1, 8, 0))
