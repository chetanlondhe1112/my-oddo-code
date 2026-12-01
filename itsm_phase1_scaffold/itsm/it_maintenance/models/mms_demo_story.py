"""Demo story: one machine from request to breakdown, done by real roles.

Called once from the demo data. Every step runs as the demo user who would
do it in the plant, through the same buttons the UI calls, so the activity
timeline of the Robotic Welding Cell RW-40 shows who did what in which role.
A few other records are left half-way so the presenter can continue live.
"""

import base64
from datetime import timedelta

from odoo import api, fields, models


class MMSMachineryRequestDemo(models.Model):
    _inherit = "mms.machinery.request"

    @api.model
    def _mms_demo_story(self):
        ref = self.env.ref

        def user(key):
            return ref(f"it_maintenance.mms_demo_user_{key}")

        def as_(key, record):
            return record.with_user(user(key))

        def evidence(name, text, line):
            return self.env["ir.attachment"].create(
                {
                    "name": name,
                    "datas": base64.b64encode(text.encode()),
                    "mimetype": "text/plain",
                    "res_model": line._name,
                    "res_id": line.id,
                }
            )

        def complete_checklist(machine, stage, notes):
            role_user = {
                ref("it_maintenance.group_it_maintenance_manager"): "manager",
                ref("it_maintenance.group_it_maintenance_technician"): "technician",
                ref("it_maintenance.group_mms_ehs"): "ehs",
                ref("it_maintenance.group_mms_quality"): "quality",
                ref("it_maintenance.group_mms_prod_supervisor"): "supervisor",
                ref("it_maintenance.group_mms_prod_head"): "prod_head",
            }
            lines = machine.mms_checklist_line_ids.filtered(lambda l: l.is_current and l.stage == stage)
            for line in lines.sorted("sequence"):
                actor = role_user.get(line.group_id, "manager")
                if line.group_id == ref("it_maintenance.group_it_maintenance_technician") and "lectric" in line.name:
                    actor = "electrician"
                values = {"note": notes.get(line.sequence, "Done as per SOP.")}
                if line.requires_attachment:
                    values["attachment_ids"] = [(6, 0, evidence(f"{line.name}.txt", values["note"], line).ids)]
                as_(actor, line).write(values)
                as_(actor, line).action_done()

        today = fields.Date.context_today(self)
        now = fields.Datetime.now()
        group = ref("it_maintenance.mms_demo_group_welding")

        # 1. Production Head raises the need --------------------------------
        request = as_("prod_head", self).create(
            {
                "request_type": "new_machine",
                "machine_name": "Robotic Welding Cell RW-40",
                "machine_type": "production",
                "criticality": "high",
                "machine_group_id": group.id,
                "production_line": "Chassis Line 2",
                "capacity": "1,200 chassis brackets per shift",
                "required_by": today + timedelta(days=60),
                "budget_amount": 2450000,
                "capex_reference": "CX-2026-11",
                "justification": "Chassis Line 2 needs a second welding cell for the new bracket "
                "family; manual welding is the bottleneck at 700 brackets per shift.",
            }
        )
        request.action_submit()
        # 2. Approval: Maintenance Manager -> Plant Head -> Finance ----------
        as_("manager", request).action_approve("Spec fits chassis bracket volumes; criticality High agreed.")
        as_("plant_head", request).action_approve("Approved for Q1 ramp-up of Chassis Line 2.")
        as_("finance", request).action_approve("Capex CX-2026-11 has budget available.")
        machine = request.equipment_id

        # 3. Procurement: vendor, PO in EUR; the cost is over budget --------
        eur = ref("base.EUR")
        as_("procurement", machine).write(
            {
                "partner_id": ref("it_maintenance.mms_demo_vendor_acme").id,
                "partner_ref": "AHP-QT-2026-118",
                "mms_po_number": "PO-2026-0412",
                "mms_po_date": today,
                "mms_purchase_currency_id": eur.id,
                "mms_purchase_amount": 30500,
                "mms_manufacturer": "Kawasaki Robotics",
                "model": "RW-40 Twin-Arm",
                "mms_model_number": "RW-40-TA",
                "serial_no": "RW40-26-0042",
                "warranty_start_date": today,
                "warranty_date": today + timedelta(days=730),
                "amc_vendor_id": ref("it_maintenance.mms_demo_vendor_acme").id,
                "amc_reference": "AMC/AHP/2026/0457",
                "amc_start_date": today,
                "amc_end_date": today + timedelta(days=365),
            }
        )
        as_("finance", machine).action_mms_approve_budget_variance()
        as_("procurement", machine).mms_change_lifecycle_stage(
            "procurement", "PO PO-2026-0412 (EUR 30,500) released to Acme Hydraulic Presses."
        )

        # 4. Delivery: first one rejected, second accepted with remarks -----
        Inspection = self.env["mms.receipt.inspection"]
        first = as_("stores", Inspection).create(
            {"equipment_id": machine.id, "grn_number": "GRN-0097", "vehicle_number": "MH-12-AB-4471"}
        )
        first.action_send_to_quality()
        as_("quality", first).write(
            {
                "check_nameplate": True, "check_accessories": True, "check_documents": True,
                "serial_observed": "RW40-26-0042",
                "decision": "rejected",
                "remarks": "Arm 2 cover cracked in transit; positioner bracket bent.",
            }
        )
        as_("quality", first).action_record_decision()
        second = as_("stores", Inspection).create(
            {"equipment_id": machine.id, "grn_number": "GRN-0098", "vehicle_number": "MH-12-CD-1180"}
        )
        second.action_send_to_quality()
        as_("quality", second).write(
            {
                "check_packaging": True, "check_nameplate": True, "check_accessories": True,
                "check_visual": True, "serial_observed": "RW40-26-0042",
                "decision": "accepted_remarks",
                "remarks": "CE certificate copy to follow from vendor within a week.",
            }
        )
        as_("quality", second).action_record_decision()
        as_("stores", machine).mms_change_lifecycle_stage(
            "received", "GRN-0098 accepted with remarks by Quality; crates moved to bay 4."
        )

        # 5. Installation and its checklist ---------------------------------
        as_("manager", machine).write({"location_id": ref("it_maintenance.mms_demo_location_press_shop").id})
        as_("manager", machine).mms_change_lifecycle_stage(
            "installation", "Foundation cured; vendor engineer on site."
        )
        complete_checklist(machine, "installation", {
            10: "Foundation cured 28 days; anchor bolts grouted.",
            20: "415 V feeder and 6 bar air line available at the cell.",
            30: "Levelled within 0.1 mm/m; anchored.",
            40: "Panel RW40-MCC connected; earthing 0.6 ohm.",
            50: "Interlocked fencing fitted; LOTO point labelled at RW40-MCC.",
            60: "Vendor installation report IR-AHP-0457 attached.",
            70: "Robot controller on plant network VLAN 30.",
        })
        as_("manager", machine).mms_change_lifecycle_stage(
            "commissioning", "Mechanical and electrical installation complete."
        )

        # 6. Commissioning, preventive plan, handover ------------------------
        complete_checklist(machine, "commissioning", {
            10: "Dry cycle and 50 welds under load: OK.",
            20: "Wire-feed speed and current calibrated; certificate CAL-2026-311.",
            30: "Door interlocks and both e-stops trip the cell.",
            40: "200 brackets welded; first article approved by QA.",
            50: "Six operators trained on start-up, torch change and alarms.",
            60: "Production accepts the cell for series welding.",
        })
        as_("manager", self.env["it.maintenance.plan"]).create(
            {
                "name": "RW-40 - Monthly Torch & Wire-Feed Service",
                "equipment_id": machine.id,
                "maintenance_team_id": machine.maintenance_team_id.id,
                "frequency_unit": "month",
                "frequency_interval": 1,
                "duration_hours": 2.5,
                "next_maintenance_date": today + timedelta(days=28),
            }
        )
        as_("prod_head", machine).mms_change_lifecycle_stage(
            "operational", "Handover accepted after the 200-bracket trial run."
        )

        # 7. Operation: shift check, breakdown, repair, restart ------------
        as_("operator", self.env["mms.shift.check"]).create({"equipment_id": machine.id, "shift": "a"})
        breakdown = as_("operator", self.env["maintenance.request"]).create(
            {
                "name": "RW-40 arm 2 wire-feed jam - line stopped",
                "equipment_id": machine.id,
                "maintenance_team_id": machine.maintenance_team_id.id,
                "maintenance_type": "corrective",
                "mms_machine_stopped": True,
                "failure_datetime": now - timedelta(hours=2),
                "failure_severity": "high",
                "priority": "3",
            }
        )
        as_("technician", breakdown).action_mms_acknowledge()
        roller = ref("it_maintenance.mms_demo_part_roller")
        liner = ref("it_maintenance.mms_demo_part_liner")
        as_("technician", self.env["mms.spare.request.line"]).create(
            [
                {"request_id": breakdown.id, "product_id": roller.id, "quantity": 2},
                {"request_id": breakdown.id, "product_id": liner.id, "quantity": 1},
            ]
        )
        as_("stores", breakdown.mms_spare_line_ids).action_issue()
        as_("technician", breakdown).write(
            {
                "actual_start": now - timedelta(hours=1, minutes=40),
                "actual_end": now - timedelta(minutes=10),
                "mms_technician_count": 2,
                "root_cause": "Worn drive roller groove and kinked liner on arm 2.",
                "resolution_notes": "<p>Replaced both drive rollers and 3 m liner, re-tensioned the "
                "feeder, 20 test welds OK.</p>",
                "maintenance_cost": 8500,
            }
        )
        as_("supervisor", breakdown).write({"mms_handback_note": "Trial of 20 brackets OK."})
        as_("supervisor", breakdown).action_mms_confirm_restart()

        # ---- Left half-way for the live demo ------------------------------
        # A request waiting for the Plant Head.
        laser = as_("prod_head", self).create(
            {
                "request_type": "new_machine",
                "machine_name": "Laser Marking Station LMS-20",
                "machine_type": "quality",
                "criticality": "medium",
                "machine_group_id": group.id,
                "budget_amount": 680000,
                "justification": "Traceability: customer requires a laser-marked batch code on every bracket.",
            }
        )
        laser.action_submit()
        as_("manager", laser).action_approve("Standard station; no special utilities.")
        # A delivery waiting for Quality.
        wrapper = ref("it_maintenance.mms_demo_machine_wrapper")
        if wrapper.mms_lifecycle_stage == "procurement":
            delivery = as_("stores", Inspection).create(
                {"equipment_id": wrapper.id, "grn_number": "GRN-0105", "vehicle_number": "MH-14-EF-2207"}
            )
            delivery.action_send_to_quality()
        # A decommission request waiting for the Production Head.
        pump = ref("it_maintenance.mms_demo_machine_pump")
        if pump.mms_lifecycle_stage == "standby":
            retire = as_("manager", self).create(
                {
                    "request_type": "decommission",
                    "equipment_id": pump.id,
                    "justification": "Spare pump unused for 14 months; new duty pump has its own standby.",
                }
            )
            retire.action_submit()
        return True
