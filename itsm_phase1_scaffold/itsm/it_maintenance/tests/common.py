from datetime import date

from odoo.tests import TransactionCase, new_test_user


class MMSCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        # These tests cover the data rules of the lifecycle. The process
        # evidence (approvals, inspections, checklists, restart confirmation)
        # is tested in test_process.py with enforcement switched on.
        cls.company.mms_enforce_process = False
        cls.today = date.today()
        cls.technician = new_test_user(
            cls.env,
            login="mms_test_technician",
            groups="it_maintenance.group_it_maintenance_technician",
        )
        cls.manager = new_test_user(
            cls.env,
            login="mms_test_manager",
            groups="it_maintenance.group_it_maintenance_manager",
        )
        cls.team = cls.env["maintenance.team"].create(
            {
                "name": "MMS Maintenance Test Team",
                "company_id": cls.company.id,
                "member_ids": [(6, 0, cls.technician.ids)],
                "mms_reminder_days": 2,
            }
        )
        cls.group = cls.env["mms.machine.group"].create(
            {
                "name": "Test Press Line",
                "code": "TPL",
                "maintenance_team_id": cls.team.id,
            }
        )
        cls.vendor = cls.env["res.partner"].create({"name": "Test Machine Vendor"})
        cls.location = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        ).lot_stock_id
        cls.done_stage = cls.env["maintenance.stage"].search(
            [("done", "=", True)], limit=1
        )
        cls.Plan = cls.env["it.maintenance.plan"]
        cls.Request = cls.env["maintenance.request"]
        cls.equipment = cls.create_machine("Test Machinery", stage="operational")

    @classmethod
    def machine_values(cls, name, **overrides):
        values = {
            "name": name,
            "company_id": cls.company.id,
            "maintenance_team_id": cls.team.id,
            "is_mms_asset": True,
            "mms_machine_type": "production",
            "mms_criticality": "medium",
            "partner_id": cls.vendor.id,
            "mms_manufacturer": "Demo Industrial",
            "mms_model_number": "M-1",
            "serial_no": f"SN-{name}",
            "mms_po_number": f"PO-{name}",
            "location_id": cls.location.id,
            "mms_machine_group_id": cls.group.id,
        }
        values.update(overrides)
        return values

    @classmethod
    def create_machine(cls, name, stage=None, **overrides):
        values = cls.machine_values(name, **overrides)
        if stage:
            values["mms_lifecycle_stage"] = stage
        return cls.env["maintenance.equipment"].create(values)

    def open_request(self, machine, stopped=True, **values):
        return self.Request.create(
            {
                "name": f"Breakdown on {machine.name}",
                "equipment_id": machine.id,
                "maintenance_team_id": self.team.id,
                "mms_machine_stopped": stopped,
                **values,
            }
        )
