"""MMS lifecycle walkthrough: shows the business logic executing in code.

Run inside an Odoo shell on a DEMO database (never production), from the
workspace root in PowerShell:

    cmd /c ".venv\\Scripts\\python.exe odoo\\odoo-bin shell -c odoo.conf -d mms_demo
        --log-level=warn < itsm_phase1_scaffold\\itsm\\it_maintenance\\scripts\\mms_lifecycle_walkthrough.py"

(one line; plain `Get-Content | ...` piping adds a BOM and fails.)

Every step calls the same public methods the UI buttons call, prints what
happened, and shows the rule that blocked it when something is refused.
By default everything is rolled back at the end; set MMS_WALKTHROUGH_COMMIT=1
to keep the records.
"""
import os
import sys
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, ValidationError

# Windows consoles are often cp1252: print the rupee sign and arrows safely.
sys.stdout.reconfigure(errors="replace")

# `env` is provided by `odoo-bin shell`.
Equipment = env["maintenance.equipment"]  # noqa: F821
Plan = env["it.maintenance.plan"]  # noqa: F821
Request = env["maintenance.request"]  # noqa: F821
ref = env.ref  # noqa: F821

manager = ref("it_maintenance.mms_demo_user_manager")
technician = ref("it_maintenance.mms_demo_user_technician")
team = ref("it_maintenance.mms_demo_team_mechanical")
group = ref("it_maintenance.mms_demo_group_press")
vendor = ref("it_maintenance.mms_demo_vendor_acme")
location = ref("it_maintenance.mms_demo_location_press_shop")
done_stage = ref("maintenance.stage_3")
step_no = [0]


def step(title):
    step_no[0] += 1
    print(f"\n{'=' * 78}\nSTEP {step_no[0]}: {title}\n{'=' * 78}")


def expect_refusal(label, func):
    try:
        with env.cr.savepoint():  # noqa: F821
            func()
    except (ValidationError, AccessError) as error:
        print(f"  REFUSED ({type(error).__name__}) {label}:")
        for line in str(error).splitlines():
            print(f"      {line}")
    else:
        print(f"  !! expected a refusal for {label}, but it was accepted")


def show_machine(machine):
    machine.invalidate_recordset()
    print(f"  Machine : {machine.display_name}")
    print(f"  Stage   : {machine.mms_lifecycle_stage}   (since {machine.mms_stage_date})")
    if machine.mms_missing_requirements:
        print(f"  Missing for next stage '{machine.mms_next_stage}':")
        for line in machine.mms_missing_requirements.splitlines():
            print(f"      - {line}")


def show_history(machine):
    print("  Lifecycle history (oldest first):")
    print(f"  {'effective':<11} {'from':<18} {'to':<18} {'trigger':<12} {'by':<16} reason")
    for log in machine.mms_lifecycle_log_ids.sorted("id"):
        print(
            f"  {str(log.effective_date):<11} {log.previous_stage:<18} {log.new_stage:<18} "
            f"{log.trigger:<12} {log.changed_by_id.login:<16} {log.reason}"
        )


as_manager = Equipment.with_user(manager)

# This walkthrough shows the lifecycle's data rules on a machine registered by
# the manager. The full multi-role process (request approvals, receipt
# inspection, checklists, restart confirmation) is shown at the end from the
# demo story. Process enforcement is switched off for this rolled-back run.
company = env.company  # noqa: F821
company.mms_enforce_process = False

step("Registration needs the prerequisite data (name, type, criticality, team, company)")
expect_refusal(
    "registering without machine type / criticality",
    lambda: as_manager.create({"name": "Walkthrough Press", "is_mms_asset": True,
                               "maintenance_team_id": team.id}),
)
machine = as_manager.create(
    {
        "name": "Walkthrough Press WP-1",
        "is_mms_asset": True,
        "mms_machine_type": "production",
        "mms_criticality": "critical",
        "maintenance_team_id": team.id,
    }
)
print("  Registered. create() set stage=planned and wrote the first history row.")
show_machine(machine)

step("The transition matrix blocks skipping stages")
expect_refusal(
    "Planned -> Operational",
    lambda: machine.with_user(manager).mms_change_lifecycle_stage("operational", "Skip"),
)

step("Only managers govern the lifecycle")
expect_refusal(
    "technician starting procurement",
    lambda: machine.with_user(technician).mms_change_lifecycle_stage("procurement", "Try"),
)

step("Stage gates: each stage requires its own data")
expect_refusal(
    "Planned -> Procurement without a vendor",
    lambda: machine.with_user(manager).mms_change_lifecycle_stage("procurement", "PO raised"),
)
machine.with_user(manager).write({"partner_id": vendor.id})
machine.with_user(manager).mms_change_lifecycle_stage("procurement", "PO WP-77 raised")
show_machine(machine)
expect_refusal(
    "Procurement -> Received without manufacturer / model / serial",
    lambda: machine.with_user(manager).mms_change_lifecycle_stage("received", "Delivered"),
)
machine.with_user(manager).write(
    {"mms_manufacturer": "Acme", "mms_model_number": "WP-1", "serial_no": "WP1-0001",
     "mms_po_number": "PO-WP-77"}
)
machine.with_user(manager).mms_change_lifecycle_stage("received", "Delivered; GRN 9001")
print(f"  acquisition_date stamped automatically: {machine.acquisition_date}")
machine.with_user(manager).write({"location_id": location.id, "mms_machine_group_id": group.id})
machine.with_user(manager).mms_change_lifecycle_stage("installation", "Foundation ready")
machine.with_user(manager).mms_change_lifecycle_stage("commissioning", "Installed")
show_machine(machine)

step("Critical machines need a preventive plan before release")
machine.with_user(manager).write({"mms_machine_group_id": False})
expect_refusal(
    "Commissioning -> Operational without a plan",
    lambda: machine.with_user(manager).mms_change_lifecycle_stage("operational", "Accepted"),
)
plan = Plan.with_user(manager).create(
    {
        "name": "WP-1 weekly check",
        "equipment_id": machine.id,
        "frequency_unit": "week",
        "lead_days": 2,
        "next_maintenance_date": fields.Date.context_today(machine) + timedelta(days=1),
    }
)
machine.with_user(manager).mms_change_lifecycle_stage("operational", "Acceptance signed")
show_machine(machine)

step("Scheduler: the daily cron creates the due work order (lead time 2 days)")
created = Plan._cron_generate_due_requests()
print(f"  _cron_generate_due_requests() created {created} request(s) in total")
for request in plan.request_ids:
    print(f"  -> {request.name} | due {request.mms_plan_due_date} | scheduled "
          f"{request.schedule_date} UTC | technician {request.user_id.name}")
print(f"  Plan next due date advanced to {plan.next_maintenance_date}")

step("Rescheduling with a reason (same wizard as the Reschedule button)")
request = plan.request_ids[:1]
wizard = env["mms.request.reschedule.wizard"].with_user(technician).create(  # noqa: F821
    {
        "request_id": request.id,
        "new_schedule_date": request.schedule_date + timedelta(hours=6),
        "reason": "Production campaign extended; moved to the afternoon shift",
    }
)
wizard.action_confirm()
print(f"  rescheduled {request.mms_reschedule_count}x, original {request.mms_original_schedule_date}, "
      f"now {request.schedule_date}; reminder flag reset -> {request.mms_reminder_sent}")

step(f"Reminder job notifies the team {team.mms_reminder_days} day(s) before the work")
print(f"  _cron_send_upcoming_reminders() -> {Request._cron_send_upcoming_reminders()} notified")
reminder = request.message_ids.filtered(lambda m: (m.subject or "").startswith("Upcoming"))[:1]
print(f"  message '{reminder.subject}' sent to: {', '.join(reminder.partner_ids.mapped('name'))}")

step("Breakdown reported by a technician with 'Machine Stopped'")
breakdown = Request.with_user(technician).create(
    {
        "name": "WP-1 ram not returning",
        "equipment_id": machine.id,
        "maintenance_team_id": team.id,
        "mms_machine_stopped": True,
        "failure_datetime": fields.Datetime.now() - timedelta(hours=2),
    }
)
show_machine(machine)
expect_refusal(
    "closing the breakdown without execution data",
    lambda: breakdown.with_user(technician).write({"stage_id": done_stage.id}),
)
breakdown.with_user(technician).write(
    {
        "actual_start": fields.Datetime.now() - timedelta(hours=1, minutes=30),
        "actual_end": fields.Datetime.now(),
        "root_cause": "Return valve spool stuck",
        "mms_technician_count": 2,
        "stage_id": done_stage.id,
    }
)
print(f"  labour {breakdown.labor_hours:.2f} h, downtime {breakdown.downtime_hours:.2f} h")
show_machine(machine)

step("Final audit trail produced by the engine")
show_history(machine)

step("The multi-role story from the demo data: RW-40 from request to restart")
story = Equipment.search([("name", "=", "Robotic Welding Cell RW-40")], limit=1)
if story:
    print(f"  {'when (UTC)':<20} {'role':<24} {'done or triggered by':<34} what")
    for event in story.mms_event_ids.sorted(lambda e: (e.event_at, e.id)):
        if event.event_type == "handoff":
            continue
        print(f"  {str(event.event_at):<20} {event.role or '':<24} {event.user_id.name:<34} {event.summary}")
else:
    print("  (not found: load the demo data on a new database to see it)")

if os.environ.get("MMS_WALKTHROUGH_COMMIT") == "1":
    env.cr.commit()  # noqa: F821
    print("\nCommitted: open 'Walkthrough Press WP-1' in MMS > Machinery Assets.")
else:
    env.cr.rollback()  # noqa: F821
    print("\nRolled back (set MMS_WALKTHROUGH_COMMIT=1 to keep the records).")
