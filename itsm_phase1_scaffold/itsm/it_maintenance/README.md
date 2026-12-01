# Manufacturing Machinery Maintenance (MMS) — `it_maintenance` 19.0.1.0.0

MMS extends Odoo 19 Maintenance for plant and production machinery:

- machines remain `maintenance.equipment`;
- work orders remain `maintenance.request`.

It depends only on `hr_maintenance` and `stock_maintenance`, which are both
Community modules.

**Full guide:** [IMMSplugin.MD](../../../IMMSplugin.MD) covers the
prerequisite data per stage, scheduling, rescheduling, groups, reminders,
roles, the code map, the demo script and the code-level walkthrough.

## New in 19.0.1.0.0 (round 2 feedback, phases 2 to 6)

- **Machinery requests with approval levels**: new machine, overhaul,
  decommission, disposal. Levels by role and amount under Configuration >
  Approval Levels. A new machine is registered on final approval; a PO cost
  more than 10 % over budget needs Finance's variance approval.
- **Receipt inspection**: Stores records the delivery, Quality accepts,
  accepts with remarks or rejects (remarks required). Received needs an
  accepted inspection.
- **Stage checklists** (installation, commissioning, standby, decommission)
  with tasks owned by roles and evidence attachments; they gate the next move.
- **Operations**: operator shift checks (a failed item raises a work order),
  breakdown acknowledge, SLA by criticality with escalation, spares issued by
  Stores, production's restart confirmation, PM deferral needs the Manager on
  High/Critical machines, warranty/AMC expiry alerts.
- **KPI Dashboard** and **Approval Cycle** reports; **My Work** menu.
- **Demo story**: Robotic Welding Cell RW-40 from request to breakdown,
  done by the plant roles; see `MMS_PROCESS_DEMO_SCRIPT.md` in the workspace.
- **Process Settings**: enforcement can be switched off while migrating.

## New in 19.0.0.4.0 (round 2 feedback, phases 0 and 1)

- **Plant roles.** Ten roles besides Technician and Manager: Machine
  Operator, Production Supervisor, Production Head, Plant Head, Finance
  Controller, Managing Director, Procurement Officer, Stores Keeper, Quality
  Inspector and Safety Officer (EHS). Each owns its lifecycle steps
  (`models/mms_roles.py`): Procurement starts procurement, Stores marks the
  delivery received, the Production Head releases to production and puts on
  standby, Finance disposes. The Manager can always act.
- **Hand-offs.** After every stage move the next step's owners get an
  *MMS Next Step* activity and see the machine under **MMS > My Tasks**; the
  previous step's activity is closed.
- **Activity timeline.** Every registration, stage move, hand-off, manager
  override and work order (opened, generated, rescheduled, completed) with
  who did it and in which role. Read-only for everyone. Upgrading fills it
  from the existing stage history.
- **Field locks by stage.** `MMS_FIELD_LOCKS` in `models/maintenance_equipment.py`:
  editable, Manager only (posted in the chatter and timeline) or locked.
  Enforced in the form and in `write()`.
- **Costing currency.** Purchase currency, amount, PO number and PO date;
  cost in company currency at the PO date's rate. Odoo's own Cost follows it.
- **No future dates.** Failure time, actual start/end and lifecycle
  effective dates cannot be in the future (5 minutes tolerance).
  The stage wizard needs a reason of at least 10 characters.

## Features

- **Governed lifecycle.** Eleven stages, from Planned to Disposed, with:
  - a transition matrix;
  - required data for each stage;
  - automatic stage dates;
  - manager-only manual changes through a reasoned wizard;
  - a read-only audit trail.
- **Automatic maintenance state.** A work order flagged *Machine Stopped*
  moves an Operational or Standby machine to Under Maintenance, and closing it
  moves the machine back.
- **Machine groups.** Lines, cells and utility sets with a default team and
  technician. A group plan creates one work order per in-service machine.
- **Preventive plans.** Fixed-calendar or after-completion scheduling, lead
  time, planned duration, end date, catch-up without a backlog, and per-plan
  error isolation. Generation is idempotent by plan, machine and occurrence.
- **Rescheduling.** A wizard records a reason, can shift the plan series,
  counts reschedules, keeps the original date, and re-arms reminders and
  escalation.
- **Notifications:**
  - the native technician activity;
  - a team reminder *N* days ahead, configured per team;
  - overdue escalation to managers and the team.
- **Execution data.** Failure time, severity, root cause, actual start and
  end, number of technicians, work duration, labour hours, downtime, cost,
  parts references and resolution. Closing requires the execution data.
- **Views:**
  - Lifecycle Board;
  - Maintenance Schedule, a calendar by machine group;
  - Overdue Maintenance;
  - Analysis, a pivot or graph by machine group;
  - Lifecycle History.

## Quick commands (PowerShell, disposable databases only)

```powershell
# tests
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d <test_db> -i it_maintenance --test-enable --test-tags /it_maintenance --stop-after-init

# demo database (new database, Odoo 19 needs --with-demo)
createdb -h localhost -U odoo -O odoo mms_demo
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d mms_demo -i it_maintenance --with-demo --stop-after-init

# code-level lifecycle walkthrough on the demo database (rolls back)
cmd /c ".venv\Scripts\python.exe odoo\odoo-bin shell -c odoo.conf -d mms_demo --log-level=warn < itsm_phase1_scaffold\itsm\it_maintenance\scripts\mms_lifecycle_walkthrough.py"
```

Demo logins (password = login): `mms_manager`, `mms_technician`,
`mms_electrician`, `mms_prod_head`, `mms_supervisor`, `mms_operator`,
`mms_plant_head`, `mms_finance`, `mms_director`, `mms_procurement`,
`mms_stores`, `mms_quality`, `mms_ehs`. The demo company currency is INR, with EUR and
USD rates; Servo Press SP-80 is an EUR purchase.

Upgrading an existing database does not change its company currency. If
amounts are in rupees but the company currency is USD, set the company
currency to INR in Settings before the demo.

## Before shipping

- Set `author` in the manifest. The license is `OPL-1`, the Odoo
  Proprietary License; change it if the client agreement says otherwise.
- Rename the technical `it_*` identifiers to `mms_*` before the first
  production install (see the guide, section 12).
- Do not trigger scheduled actions or the walkthrough on a production
  database.
