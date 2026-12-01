"""Round 2 phases 2-6: approvals, receipt inspection, stage checklists,
operations (shift checks, SLA, restart, spares, PM deferral), later-stage
approvals and KPIs. Process enforcement is ON in these tests."""

import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged

from .common import MMSCommon


class MMSProcessCommon(MMSCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.mms_enforce_process = True

        def role(login, group):
            return new_test_user(cls.env, login=login, groups=f"it_maintenance.{group}")

        cls.procurement = role("mms_p_procurement", "group_mms_procurement")
        cls.stores = role("mms_p_stores", "group_mms_stores")
        cls.quality = role("mms_p_quality", "group_mms_quality")
        cls.finance = role("mms_p_finance", "group_mms_finance")
        cls.plant_head = role("mms_p_plant_head", "group_mms_plant_head")
        cls.director = role("mms_p_director", "group_mms_director")
        cls.prod_head = role("mms_p_prod_head", "group_mms_prod_head")
        cls.supervisor = role("mms_p_supervisor", "group_mms_prod_supervisor")
        cls.operator = role("mms_p_operator", "group_mms_operator")
        cls.ehs = role("mms_p_ehs", "group_mms_ehs")
        ref = cls.env.ref
        cls.group_user = {
            ref("it_maintenance.group_it_maintenance_manager"): cls.manager,
            ref("it_maintenance.group_it_maintenance_technician"): cls.technician,
            ref("it_maintenance.group_mms_plant_head"): cls.plant_head,
            ref("it_maintenance.group_mms_finance"): cls.finance,
            ref("it_maintenance.group_mms_director"): cls.director,
            ref("it_maintenance.group_mms_prod_head"): cls.prod_head,
            ref("it_maintenance.group_mms_prod_supervisor"): cls.supervisor,
            ref("it_maintenance.group_mms_quality"): cls.quality,
            ref("it_maintenance.group_mms_ehs"): cls.ehs,
        }
        cls.MR = cls.env["mms.machinery.request"]
        cls.Inspection = cls.env["mms.receipt.inspection"]

    # -- helpers ---------------------------------------------------------

    def new_machine_request(self, budget, name="RW-40 welding cell", submit=True):
        request = self.MR.with_user(self.prod_head).create(
            {
                "request_type": "new_machine",
                "machine_name": name,
                "machine_type": "production",
                "criticality": "medium",
                "machine_group_id": self.group.id,
                "maintenance_team_id": self.team.id,
                "budget_amount": budget,
                "justification": "Second welding cell for Chassis Line 2.",
            }
        )
        if submit:
            request.action_submit()
        return request

    def approve_all(self, request):
        while request.state == "submitted":
            line = request.pending_line_id
            request.with_user(self.group_user[line.group_id]).action_approve("OK")
        return request

    def deliver(self, machine, decision="accepted", remarks=False, **checks):
        inspection = self.Inspection.with_user(self.stores).create(
            {"equipment_id": machine.id, "grn_number": f"GRN-{machine.id}-{len(machine.mms_inspection_ids)}"}
        )
        inspection.action_send_to_quality()
        values = {f: True for f in ("check_packaging", "check_nameplate", "check_accessories",
                                     "check_documents", "check_visual")}
        values.update(checks)
        values.update({"decision": decision, "remarks": remarks})
        inspection.with_user(self.quality).write(values)
        inspection.with_user(self.quality).action_record_decision()
        return inspection

    def current_tasks(self, machine, stage=None):
        stage = stage or machine.mms_lifecycle_stage
        return machine.mms_checklist_line_ids.filtered(lambda l: l.is_current and l.stage == stage)

    def complete_tasks(self, machine, mandatory_only=True):
        for line in self.current_tasks(machine):
            if mandatory_only and not line.mandatory:
                continue
            user = self.group_user[line.group_id]
            values = {"note": "Done"}
            if line.requires_attachment:
                attachment = self.env["ir.attachment"].create(
                    {"name": "report.txt", "datas": base64.b64encode(b"ok"),
                     "res_model": line._name, "res_id": line.id}
                )
                values["attachment_ids"] = [(6, 0, attachment.ids)]
            line.with_user(user).write(values)
            line.with_user(user).action_done()

    def activities(self, record, user, summary_part=""):
        return record.activity_ids.filtered(
            lambda a: a.user_id == user and summary_part in (a.summary or "")
        )


@tagged("post_install", "-at_install")
class TestMMSApprovals(MMSProcessCommon):

    def test_route_follows_amount(self):
        self.assertEqual(len(self.new_machine_request(600000).approval_line_ids), 2)
        self.assertEqual(len(self.new_machine_request(2450000).approval_line_ids), 3)
        big = self.new_machine_request(6000000)
        self.assertEqual(big.approval_line_ids.mapped("group_id.name")[-1], "Managing Director")

    def test_full_approval_registers_machine(self):
        request = self.new_machine_request(2450000)
        self.assertEqual(request.pending_line_id.group_id, self.env.ref("it_maintenance.group_it_maintenance_manager"))
        self.assertTrue(self.activities(request, self.manager, "Approve"))
        with self.assertRaises(AccessError):
            request.with_user(self.plant_head).action_approve("Out of turn")
        request.with_user(self.manager).action_approve("Spec OK")
        request.with_user(self.plant_head).action_approve("Needed")
        self.assertFalse(request.equipment_id)
        request.with_user(self.finance).action_approve("Budget available")
        self.assertEqual(request.state, "done")
        machine = request.equipment_id
        self.assertEqual(machine.mms_lifecycle_stage, "planned")
        self.assertEqual(machine.mms_request_id, request)
        self.assertEqual(machine.mms_criticality, "medium")
        roles = set(machine.mms_event_ids.mapped("role"))
        self.assertTrue({"Production Head", "Maintenance Manager", "Plant Head", "Finance Controller"} <= roles)
        self.assertTrue(self.activities(machine, self.procurement, "Start Procurement"))
        self.assertGreater(request.approval_hours, -1)

    def test_requester_cannot_approve_own_request(self):
        request = self.MR.with_user(self.manager).create(
            {
                "request_type": "new_machine", "machine_name": "Own", "machine_type": "production",
                "criticality": "low", "budget_amount": 100000, "justification": "Test",
            }
        )
        request.action_submit()
        self.assertFalse(request.can_decide)
        with self.assertRaisesRegex(AccessError, "own request"):
            request.action_approve("Mine")

    def test_rejection_needs_comment_and_can_resubmit(self):
        request = self.new_machine_request(600000)
        request.with_user(self.manager).action_approve()
        with self.assertRaises(UserError):
            request.with_user(self.plant_head).action_reject("")
        request.with_user(self.plant_head).action_reject("Use the spare cell on Line 1 first.")
        self.assertEqual(request.state, "rejected")
        self.assertTrue(self.activities(request, self.prod_head, "rejected"))
        request.with_user(self.prod_head).write({"budget_amount": 550000})
        request.with_user(self.prod_head).action_submit()
        self.assertEqual(request.state, "submitted")
        self.assertEqual(request.approval_line_ids.mapped("state"), ["pending", "waiting"])

    def test_waiting_for_me_and_locked_after_submit(self):
        request = self.new_machine_request(600000)
        mine = self.MR.with_user(self.manager).search([("can_decide", "=", True)])
        self.assertIn(request, mine)
        self.assertNotIn(request, self.MR.with_user(self.plant_head).search([("can_decide", "=", True)]))
        with self.assertRaises(UserError):
            request.with_user(self.prod_head).write({"budget_amount": 1})

    def test_budget_variance_needs_finance(self):
        machine = self.approve_all(self.new_machine_request(1000000)).equipment_id
        machine.with_user(self.procurement).write({"partner_id": self.vendor.id, "mms_purchase_amount": 1200000})
        self.assertIn("budget variance", machine.mms_missing_requirements)
        self.assertTrue(machine.mms_budget_variance_pending)
        with self.assertRaises(ValidationError):
            machine.with_user(self.procurement).mms_change_lifecycle_stage("procurement", "PO released")
        with self.assertRaises(AccessError):
            machine.with_user(self.procurement).action_mms_approve_budget_variance()
        machine.with_user(self.finance).action_mms_approve_budget_variance()
        machine.with_user(self.procurement).mms_change_lifecycle_stage("procurement", "PO released")
        self.assertEqual(machine.mms_lifecycle_stage, "procurement")


@tagged("post_install", "-at_install")
class TestMMSReceiptInspection(MMSProcessCommon):

    def setUp(self):
        super().setUp()
        self.machine = self.create_machine("Arriving cell", stage="procurement")

    def test_received_needs_an_inspection(self):
        with self.assertRaisesRegex(ValidationError, "receipt inspection"):
            self.machine.with_user(self.stores).mms_change_lifecycle_stage("received", "Truck arrived")

    def test_stores_records_and_quality_decides(self):
        with self.assertRaises(AccessError):
            self.Inspection.with_user(self.technician).create(
                {"equipment_id": self.machine.id, "grn_number": "GRN-1"}
            )
        inspection = self.Inspection.with_user(self.stores).create(
            {"equipment_id": self.machine.id, "grn_number": "GRN-1", "vehicle_number": "MH-12"}
        )
        with self.assertRaises(UserError):
            inspection.with_user(self.quality).action_record_decision()
        inspection.action_send_to_quality()
        self.assertTrue(self.activities(inspection, self.quality, "Inspect delivery"))
        inspection.with_user(self.quality).write({"decision": "accepted", "check_packaging": True})
        with self.assertRaisesRegex(UserError, "Not every check passed"):
            inspection.with_user(self.quality).action_record_decision()
        with self.assertRaises(AccessError):
            inspection.with_user(self.stores).action_record_decision()
        inspection.with_user(self.quality).write(
            {"check_nameplate": True, "check_accessories": True, "check_documents": True, "check_visual": True}
        )
        inspection.with_user(self.quality).action_record_decision()
        self.assertEqual(inspection.inspector_id, self.quality)
        with self.assertRaises(UserError):
            inspection.with_user(self.quality).write({"remarks": "Changed my mind"})
        self.machine.with_user(self.stores).mms_change_lifecycle_stage("received", "GRN-1 accepted")
        self.assertEqual(self.machine.mms_lifecycle_stage, "received")

    def test_rejected_delivery_keeps_machine_in_procurement(self):
        with self.assertRaisesRegex(UserError, "remarks"):
            self.deliver(self.machine, decision="rejected")
        self.deliver(self.machine, decision="rejected", remarks="Arm cover cracked in transit.")
        with self.assertRaisesRegex(ValidationError, "rejected"):
            self.machine.with_user(self.stores).mms_change_lifecycle_stage("received", "Try anyway")
        self.assertTrue(self.activities(self.machine, self.procurement, "Delivery rejected"))
        summaries = self.machine.mms_event_ids.mapped("summary")
        self.assertTrue(any("Delivery rejected" in s for s in summaries))
        # The replacement is accepted with remarks.
        self.deliver(self.machine, decision="accepted_remarks", remarks="CE copy to follow.",
                     check_documents=False)
        self.machine.with_user(self.stores).mms_change_lifecycle_stage("received", "Replacement accepted")
        self.assertEqual(self.machine.mms_lifecycle_stage, "received")

    def test_serial_mismatch_needs_explanation(self):
        inspection = self.Inspection.with_user(self.stores).create(
            {"equipment_id": self.machine.id, "grn_number": "GRN-9"}
        )
        inspection.action_send_to_quality()
        inspection.with_user(self.quality).write(
            {f: True for f in ("check_packaging", "check_nameplate", "check_accessories",
                               "check_documents", "check_visual")}
            | {"serial_observed": "OTHER-123", "decision": "accepted"}
        )
        self.assertTrue(inspection.serial_mismatch)
        with self.assertRaisesRegex(UserError, "serial"):
            inspection.with_user(self.quality).action_record_decision()


@tagged("post_install", "-at_install")
class TestMMSChecklists(MMSProcessCommon):

    def setUp(self):
        super().setUp()
        self.machine = self.create_machine("Checklist cell", stage="received")
        self.machine.with_user(self.manager).mms_change_lifecycle_stage("installation", "Foundation cured")

    def test_installation_round_is_handed_to_roles(self):
        tasks = self.current_tasks(self.machine)
        self.assertEqual(len(tasks), 7)
        self.assertTrue(self.activities(self.machine, self.ehs, "Installation checklist"))
        self.assertTrue(self.activities(self.machine, self.technician, "Installation checklist"))
        self.assertIn("Installation checklist", self.machine.mms_missing_requirements)

    def test_owner_role_and_evidence_rules(self):
        guards = self.current_tasks(self.machine).filtered(lambda l: "Guards" in l.name)
        with self.assertRaises(AccessError):
            guards.with_user(self.stores).action_done()
        guards.with_user(self.ehs).action_done()
        self.assertEqual(guards.done_role, "Safety Officer (EHS)")
        self.assertFalse(self.activities(self.machine, self.ehs, "Installation checklist"),
                         "EHS has nothing left, so its activity is closed")
        report = self.current_tasks(self.machine).filtered("requires_attachment")
        with self.assertRaisesRegex(UserError, "Attach the evidence"):
            report.with_user(self.manager).action_done()
        with self.assertRaises(UserError):
            guards.with_user(self.ehs).write({"note": "late edit"})

    def test_gate_opens_when_mandatory_tasks_are_done(self):
        with self.assertRaisesRegex(ValidationError, "checklist"):
            self.machine.with_user(self.manager).mms_change_lifecycle_stage("commissioning", "Installed")
        self.complete_tasks(self.machine)  # the optional PLC task stays open
        self.machine.with_user(self.manager).mms_change_lifecycle_stage("commissioning", "Installed")
        self.assertEqual(len(self.current_tasks(self.machine)), 6)
        with self.assertRaisesRegex(ValidationError, "Commissioning checklist"):
            self.machine.with_user(self.prod_head).mms_change_lifecycle_stage("operational", "Accepted")
        self.complete_tasks(self.machine)
        self.machine.with_user(self.prod_head).mms_change_lifecycle_stage("operational", "Accepted")
        self.assertEqual(self.machine.mms_lifecycle_stage, "operational")
        checklist_events = self.machine.mms_event_ids.filtered(lambda e: e.event_type == "checklist")
        self.assertGreaterEqual(len(checklist_events), 12)

    def test_failed_commissioning_starts_new_installation_round(self):
        self.complete_tasks(self.machine)
        self.machine.with_user(self.manager).mms_change_lifecycle_stage("commissioning", "Installed")
        self.machine.with_user(self.manager).mms_change_lifecycle_stage("installation", "Trial failed: vibration")
        current = self.current_tasks(self.machine)
        self.assertEqual(set(current.mapped("round")), {2})
        self.assertTrue(all(t.state == "todo" for t in current))
        old = self.machine.mms_checklist_line_ids.filtered(lambda l: l.stage == "installation" and not l.is_current)
        self.assertEqual(len(old), 7)

    def test_manager_marks_not_applicable_with_reason(self):
        plc = self.current_tasks(self.machine).filtered(lambda l: "PLC" in l.name)
        with self.assertRaises(AccessError):
            plc.with_user(self.technician).action_not_applicable()
        with self.assertRaisesRegex(UserError, "why"):
            plc.with_user(self.manager).action_not_applicable()
        plc.with_user(self.manager).write({"note": "Standalone machine, no network."})
        plc.with_user(self.manager).action_not_applicable()
        self.assertEqual(plc.state, "na")


@tagged("post_install", "-at_install")
class TestMMSOperations(MMSProcessCommon):

    def setUp(self):
        super().setUp()
        self.machine = self.create_machine("Running cell", stage="operational", mms_criticality="high")
        self.done_stage = self.env["maintenance.stage"].search([("done", "=", True)], limit=1)

    def test_shift_check_issue_raises_work_order(self):
        Check = self.env["mms.shift.check"].with_user(self.operator)
        with self.assertRaisesRegex(UserError, "remarks"):
            Check.create({"equipment_id": self.machine.id, "item_leaks": False})
        check = Check.create(
            {"equipment_id": self.machine.id, "item_leaks": False, "remarks": "Oil drip under gearbox."}
        )
        self.assertEqual(check.result, "issue")
        self.assertTrue(check.request_id)
        self.assertEqual(check.request_id.mms_shift_check_id, check)
        ok = Check.create({"equipment_id": self.machine.id})
        self.assertEqual(ok.result, "ok")
        self.assertFalse(ok.request_id)
        planned = self.create_machine("Not yet running")
        with self.assertRaises(UserError):
            Check.create({"equipment_id": planned.id})

    def test_breakdown_acknowledge_restart_and_sla(self):
        # High criticality: returning to Operational needs an active plan.
        self.Plan.create({"name": "Monthly", "equipment_id": self.machine.id, "maintenance_team_id": self.team.id,
                          "frequency_unit": "month", "next_maintenance_date": self.today + timedelta(days=20)})
        now = fields.Datetime.now()
        failure = now - timedelta(minutes=30)
        request = self.Request.with_user(self.operator).create(
            {
                "name": "Wire-feed jam, line stopped",
                "equipment_id": self.machine.id,
                "maintenance_team_id": self.team.id,
                "maintenance_type": "corrective",
                "mms_machine_stopped": True,
                "failure_datetime": failure,
            }
        )
        self.assertEqual(self.machine.mms_lifecycle_stage, "under_maintenance")
        self.assertEqual(request.mms_response_deadline, failure + timedelta(hours=1))
        self.assertEqual(request.mms_restore_deadline, failure + timedelta(hours=8))
        self.assertEqual(request.mms_sla_state, "on_track")
        with self.assertRaises(AccessError):
            request.with_user(self.operator).action_mms_acknowledge()
        request.with_user(self.technician).action_mms_acknowledge()
        self.assertEqual(request.mms_acknowledged_by_id, self.technician)
        self.assertGreater(request.mms_ack_hours, 0.4)
        request.with_user(self.technician).write(
            {"actual_start": now - timedelta(minutes=20), "actual_end": now - timedelta(minutes=1),
             "root_cause": "Worn drive roller."}
        )
        self.assertTrue(self.activities(request, self.supervisor, "Confirm restart"))
        with self.assertRaisesRegex(ValidationError, "restart confirmation"), self.env.cr.savepoint():
            request.with_user(self.technician).write({"stage_id": self.done_stage.id})
        # Drop the refused (rolled back) value without flushing it.
        self.env.invalidate_all(flush=False)
        with self.assertRaises(AccessError):
            request.with_user(self.operator).action_mms_confirm_restart()
        request.with_user(self.supervisor).action_mms_confirm_restart()
        self.assertTrue(request.stage_id.done)
        self.assertEqual(request.mms_handback_by_id, self.supervisor)
        self.assertEqual(self.machine.mms_lifecycle_stage, "operational")
        self.assertEqual(request.mms_sla_state, "met")

    def test_spares_block_closing_until_stores_issues(self):
        request = self.open_request(self.machine, stopped=False, maintenance_type="corrective")
        line = self.env["mms.spare.request.line"].with_user(self.technician).create(
            {"request_id": request.id, "description": "Drive roller 1.2 mm", "quantity": 2}
        )
        self.assertTrue(self.activities(request, self.stores, "Issue spares"))
        now = fields.Datetime.now()
        request.write({"actual_start": now - timedelta(hours=1), "actual_end": now, "root_cause": "Wear"})
        with self.assertRaisesRegex(ValidationError, "spares"):
            request.write({"stage_id": self.done_stage.id})
        with self.assertRaises(AccessError):
            line.with_user(self.technician).action_issue()
        line.with_user(self.stores).action_issue()
        self.assertEqual(line.issued_by_id, self.stores)
        self.assertFalse(self.activities(request, self.stores, "Issue spares"))
        request.write({"stage_id": self.done_stage.id})
        self.assertTrue(request.stage_id.done)

    def test_unavailable_spare_goes_to_procurement(self):
        request = self.open_request(self.machine, stopped=False)
        line = self.env["mms.spare.request.line"].with_user(self.technician).create(
            {"request_id": request.id, "description": "Servo motor", "quantity": 1}
        )
        line.with_user(self.stores).action_unavailable()
        self.assertTrue(self.activities(request, self.procurement, "Buy spare"))

    def test_sla_escalation_levels(self):
        critical = self.create_machine("Critical cell", stage="operational", mms_criticality="critical")
        request = self.open_request(
            critical, stopped=True, maintenance_type="corrective",
            failure_datetime=fields.Datetime.now() - timedelta(hours=1),
        )
        self.assertEqual(request.mms_sla_state, "response_breached")
        self.Request._cron_mms_sla_escalation()
        self.assertEqual(request.mms_escalation_level, 1)
        self.assertTrue(self.activities(request, self.manager, "Escalation"))
        self.Request._cron_mms_sla_escalation()
        self.assertEqual(len(self.activities(request, self.manager, "Escalation")), 1, "no repeat")
        request.write({"failure_datetime": fields.Datetime.now() - timedelta(hours=5)})
        self.Request._cron_mms_sla_escalation()
        self.assertEqual(request.mms_escalation_level, 2)
        self.assertTrue(self.activities(request, self.plant_head, "Escalation"))
        self.assertTrue(critical.mms_event_ids.filtered(lambda e: e.event_type == "sla"))

    def test_pm_deferral_on_critical_machine_needs_manager(self):
        plan = self.Plan.create(
            {
                "name": "Monthly service",
                "equipment_id": self.machine.id,
                "maintenance_team_id": self.team.id,
                "frequency_unit": "month",
                "next_maintenance_date": self.today,
            }
        )
        request = self.Request.create(
            {
                "name": "PM due",
                "equipment_id": self.machine.id,
                "maintenance_team_id": self.team.id,
                "maintenance_type": "preventive",
                "it_maintenance_plan_id": plan.id,
                "mms_plan_due_date": self.today,
                "schedule_date": fields.Datetime.now(),
            }
        )
        as_tech = request.with_user(self.technician)
        as_tech.write({"schedule_date": fields.Datetime.now() + timedelta(days=5)})
        with self.assertRaisesRegex(AccessError, "Maintenance Manager"):
            as_tech.write({"schedule_date": fields.Datetime.now() + timedelta(days=12)})
        request.with_user(self.manager).write({"schedule_date": fields.Datetime.now() + timedelta(days=20)})

    def test_overhaul_needs_an_approved_request(self):
        self.open_request(self.machine, stopped=False)
        with self.assertRaisesRegex(ValidationError, "approved Overhaul"):
            self.machine.with_user(self.manager).mms_change_lifecycle_stage("overhaul", "Rebuild")
        request = self.MR.with_user(self.manager).create(
            {"request_type": "overhaul", "equipment_id": self.machine.id,
             "estimated_cost": 300000, "justification": "Accuracy out of tolerance."}
        )
        request.action_submit()
        self.assertEqual(len(request.approval_line_ids), 1, "below 5 lakh: Plant Head only")
        request.with_user(self.plant_head).action_approve("Go ahead")
        self.assertEqual(request.state, "approved")
        self.assertTrue(self.activities(self.machine, self.manager, "Start Overhaul"))
        self.machine.with_user(self.manager).mms_change_lifecycle_stage("overhaul", "Vendor rebuild starts")
        self.assertEqual(request.state, "done")

    def test_decommission_then_disposal(self):
        pump = self.create_machine("Spare pump", stage="standby")
        with self.assertRaisesRegex(UserError, "stage"):
            self.MR.with_user(self.manager).create(
                {"request_type": "disposal", "equipment_id": pump.id,
                 "disposal_method": "sold", "justification": "x"}
            ).action_submit()
        retire = self.MR.with_user(self.manager).create(
            {"request_type": "decommission", "equipment_id": pump.id, "justification": "Unused 14 months."}
        )
        retire.action_submit()
        self.approve_all(retire)
        self.assertEqual(retire.approval_line_ids.mapped("approver_id"), self.prod_head | self.plant_head)
        pump.with_user(self.manager).mms_change_lifecycle_stage("decommissioned", "Removed from service")
        self.assertEqual(retire.state, "done")
        self.assertEqual(len(self.current_tasks(pump)), 5)
        sell = self.MR.with_user(self.manager).create(
            {"request_type": "disposal", "equipment_id": pump.id, "disposal_method": "sold",
             "disposal_value": 45000, "justification": "Sell to a local dealer."}
        )
        sell.action_submit()
        sell.with_user(self.finance).action_approve("Value accepted")
        self.assertEqual(pump.mms_disposal_method, "sold")
        with self.assertRaisesRegex(ValidationError, "Decommissioned checklist"):
            pump.with_user(self.finance).mms_change_lifecycle_stage("disposed", "Sold")
        self.complete_tasks(pump)
        pump.with_user(self.finance).mms_change_lifecycle_stage("disposed", "Sold, certificate SC-1")
        self.assertEqual(pump.mms_lifecycle_stage, "disposed")
        self.assertEqual(sell.state, "done")

    def test_expiry_alert_once_per_end_date(self):
        self.machine.write({"warranty_start_date": self.today - timedelta(days=700),
                            "warranty_date": self.today + timedelta(days=10)})
        self.assertGreaterEqual(self.env["maintenance.equipment"]._cron_mms_expiry_alerts(), 1)
        self.assertTrue(self.activities(self.machine, self.procurement, "Renew cover"))
        self.env["maintenance.equipment"]._cron_mms_expiry_alerts()
        self.assertEqual(len(self.activities(self.machine, self.procurement, "Renew cover")), 1)


@tagged("post_install", "-at_install")
class TestMMSKPI(MMSProcessCommon):

    def test_kpi_measures(self):
        machine = self.create_machine("KPI cell", stage="operational")
        done = self.env["maintenance.stage"].search([("done", "=", True)], limit=1)
        now = fields.Datetime.now()
        self.open_request(
            machine, stopped=False, maintenance_type="corrective",
            failure_datetime=now - timedelta(hours=4),
            actual_start=now - timedelta(hours=3), actual_end=now - timedelta(hours=1),
            root_cause="Seal", maintenance_cost=5000,
        ).write({"stage_id": done.id})
        plan = self.Plan.create({"name": "PM", "equipment_id": machine.id, "maintenance_team_id": self.team.id,
                                 "frequency_unit": "week", "next_maintenance_date": self.today})
        for due in (self.today, self.today - timedelta(days=3)):
            self.Request.create(
                {
                    "name": f"PM {due}", "equipment_id": machine.id, "maintenance_team_id": self.team.id,
                    "maintenance_type": "preventive", "it_maintenance_plan_id": plan.id,
                    "mms_plan_due_date": due, "schedule_date": now,
                    "actual_start": now - timedelta(hours=1), "actual_end": now,
                }
            ).write({"stage_id": done.id})
        self.env.flush_all()
        kpi = self.env["mms.machine.kpi"].search([("equipment_id", "=", machine.id)])
        self.assertEqual(kpi.breakdown_count, 1)
        self.assertAlmostEqual(kpi.downtime_hours, 3.0, places=1)
        self.assertAlmostEqual(kpi.mttr_hours, 2.0, places=1)
        self.assertEqual(kpi.pm_due_count, 2)
        self.assertEqual(kpi.pm_on_time_count, 1)
        self.assertAlmostEqual(kpi.pm_compliance, 50.0)
        self.assertEqual(kpi.maintenance_cost, 5000)
        self.assertEqual(kpi.sla_missed_count, 1, "never acknowledged")
