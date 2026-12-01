from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from .common import MMSCommon


@tagged("post_install", "-at_install")
class TestMMSFutureDates(MMSCommon):
    """Round 2 feedback: the lifecycle log showed a future effective date."""

    def test_future_actual_end_is_refused(self):
        request = self.open_request(self.equipment, stopped=False)
        with self.assertRaisesRegex(ValidationError, "cannot be in the future"):
            request.write({"actual_end": fields.Datetime.now() + timedelta(days=2)})

    def test_future_failure_time_is_refused(self):
        with self.assertRaisesRegex(ValidationError, "cannot be in the future"):
            self.open_request(
                self.equipment,
                failure_datetime=fields.Datetime.now() + timedelta(hours=3),
            )

    def test_small_clock_difference_is_tolerated(self):
        request = self.open_request(
            self.equipment,
            stopped=False,
            failure_datetime=fields.Datetime.now() + timedelta(minutes=1),
        )
        self.assertTrue(request.failure_datetime)

    def test_engine_refuses_future_effective_date(self):
        machine = self.create_machine("Future press")
        with self.assertRaisesRegex(ValidationError, "cannot be in the future"):
            machine.mms_change_lifecycle_stage(
                "procurement",
                "PO approved by plant head",
                effective_date=self.today + timedelta(days=1),
            )
        self.assertEqual(machine.mms_lifecycle_stage, "planned")

    def test_wizard_flags_future_date_and_short_reason(self):
        machine = self.create_machine("Wizard press")
        Wizard = self.env["mms.lifecycle.change.wizard"]
        future = Wizard.create(
            {
                "equipment_id": machine.id,
                "new_stage": "procurement",
                "effective_date": self.today + timedelta(days=2),
                "reason": "PO P00127 approved by plant head",
            }
        )
        self.assertTrue(future.date_in_future)
        short = Wizard.create(
            {"equipment_id": machine.id, "new_stage": "procurement", "reason": "Recived"}
        )
        with self.assertRaisesRegex(ValidationError, "at least 10 characters"):
            short.action_confirm()
        self.assertEqual(machine.mms_lifecycle_stage, "planned")


@tagged("post_install", "-at_install")
class TestMMSCostingCurrency(MMSCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_currency = cls.company.currency_id
        cls.foreign = cls.env["res.currency"].with_context(active_test=False).search(
            [("id", "!=", cls.company_currency.id), ("name", "in", ("EUR", "USD"))],
            limit=1,
        )
        cls.foreign.active = True
        # 1 company unit = 0.5 foreign units  ->  1 foreign unit = 2 company units
        cls.env["res.currency.rate"].create(
            {
                "name": "2020-01-01",
                "currency_id": cls.foreign.id,
                "company_id": cls.company.id,
                "rate": 0.5,
            }
        )

    def test_foreign_purchase_is_converted_and_synced_to_cost(self):
        machine = self.create_machine(
            "Imported welding cell",
            mms_purchase_currency_id=self.foreign.id,
            mms_purchase_amount=27000,
            mms_po_date=self.today,
        )
        self.assertEqual(machine.mms_company_currency_id, self.company_currency)
        self.assertAlmostEqual(machine.mms_purchase_rate, 2.0)
        self.assertAlmostEqual(machine.mms_cost_company, 54000)
        self.assertAlmostEqual(machine.cost, 54000, msg="native Cost follows")

    def test_plain_cost_becomes_company_currency_purchase(self):
        machine = self.create_machine("Local press", cost=4850000)
        self.assertEqual(machine.mms_purchase_currency_id, self.company_currency)
        self.assertAlmostEqual(machine.mms_purchase_amount, 4850000)
        self.assertAlmostEqual(machine.mms_cost_company, 4850000)

    def test_amount_change_in_procurement_updates_cost(self):
        machine = self.create_machine("Quoted lathe", mms_purchase_amount=1000)
        machine.mms_change_lifecycle_stage("procurement", "PO approved by plant head")
        machine.with_user(self.manager).write(
            {"mms_purchase_currency_id": self.foreign.id, "mms_purchase_amount": 1200}
        )
        self.assertAlmostEqual(machine.cost, 2400)


@tagged("post_install", "-at_install")
class TestMMSFieldLocks(MMSCommon):

    def test_planned_machine_is_editable_by_technician(self):
        machine = self.create_machine("Planned press")
        machine.with_user(self.technician).write(
            {"serial_no": "SN-NEW-1", "partner_ref": "QT-9", "mms_criticality": "high"}
        )
        self.assertEqual(machine.serial_no, "SN-NEW-1")
        self.assertFalse(machine.with_user(self.technician).mms_ro_commercial)

    def test_locked_field_refused_for_everyone(self):
        machine = self.equipment  # operational
        for user in (self.technician, self.manager):
            with self.assertRaisesRegex(ValidationError, "Serial Number is locked"):
                machine.with_user(user).write({"serial_no": "SN-CHANGED"})
        with self.assertRaisesRegex(ValidationError, "is locked"):
            machine.with_user(self.manager).write({"mms_purchase_amount": 99})
        self.assertTrue(machine.with_user(self.manager).mms_ro_technical)
        self.assertIn("serial", machine.with_user(self.manager).mms_locked_summary)

    def test_commercial_locks_once_received(self):
        machine = self.create_machine("Arriving press")
        machine.mms_change_lifecycle_stage("procurement", "PO approved by plant head")
        machine.with_user(self.manager).write({"partner_ref": "QT-1"})
        machine.mms_change_lifecycle_stage("received", "GRN 0098, no damage")
        with self.assertRaisesRegex(ValidationError, "locked while"):
            machine.with_user(self.manager).write({"partner_ref": "QT-2"})
        # Technical data can still be corrected while in Received.
        machine.with_user(self.technician).write({"mms_model_number": "M-1B"})

    def test_manager_only_field_and_override_is_posted(self):
        machine = self.equipment  # operational: criticality is manager-only
        with self.assertRaises(AccessError):
            machine.with_user(self.technician).write({"mms_criticality": "high"})
        machine.with_user(self.manager).write({"mms_criticality": "high"})
        self.assertEqual(machine.mms_criticality, "high")
        self.assertTrue(
            machine.message_ids.filtered(lambda m: "Manager override" in (m.body or "")),
            "the override is recorded in the chatter",
        )

    def test_writing_the_same_value_is_not_a_change(self):
        machine = self.equipment
        machine.with_user(self.technician).write(
            {"serial_no": machine.serial_no, "partner_id": machine.partner_id.id}
        )

    def test_team_stays_editable_until_disposed(self):
        other_team = self.team.copy({"name": "Second shift team"})
        self.equipment.with_user(self.technician).write({"maintenance_team_id": other_team.id})
        disposed = self.create_machine(
            "Scrapped press", stage="disposed", mms_disposal_method="scrapped"
        )
        with self.assertRaisesRegex(ValidationError, "locked"):
            disposed.with_user(self.manager).write({"maintenance_team_id": other_team.id})

    def test_lifecycle_engine_is_not_blocked_by_locks(self):
        machine = self.create_machine("Stamped press", stage="operational")
        machine.mms_change_lifecycle_stage("standby", "Low demand this quarter")
        machine.mms_change_lifecycle_stage("decommissioned", "Line closed")
        self.assertEqual(machine.mms_decommissioning_date, self.today)
