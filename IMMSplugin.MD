# IMMS / MMS Odoo Plugin Guide (v19.0.1.0.0)

## 1. Purpose

**Manufacturing Machinery Maintenance (MMS)** is an Odoo 19 add-on for plant
and production machinery. It extends Odoo's native Maintenance app instead of
replacing it:

- machines stay `maintenance.equipment`;
- work orders stay `maintenance.request`.

MMS adds:

- a governed machine lifecycle;
- machine groups;
- preventive plans with rescheduling and team reminders;
- execution data on work orders;
- since 1.0, the full request-to-disposal process with plant roles:
  approvals, receipt inspection, stage checklists, shift checks, breakdown
  SLA and restart confirmation, spares, an activity timeline and KPIs
  (section 14).

The technical module name is still `it_maintenance` for historical reasons;
see section 12.

| Area | Model | What MMS adds |
|---|---|---|
| Machinery register | `maintenance.equipment` (extended) | Classification, prerequisite data, lifecycle stage, stage dates, warranty/AMC, disposal |
| Lifecycle audit | `mms.machinery.lifecycle.log` | Read-only history: from/to stage, effective date, trigger (manual/automatic/registration), user, triggering work order, reason |
| Machine groups | `mms.machine.group` | Lines/cells/utility sets with a default team and technician; plans can target a whole group |
| Preventive plans | `it.maintenance.plan` | Single machine or group, fixed or after-completion schedule, lead time, duration, end date |
| Work orders | `maintenance.request` (extended) | Machine-stopped flag, breakdown data, execution times, labour/downtime, rescheduling history, reminder/escalation flags |
| Team settings | `maintenance.team` (extended) | Reminder lead time in days |
| Wizards | `mms.lifecycle.change.wizard`, `mms.request.reschedule.wizard`, `mms.approval.decision.wizard` | Reasoned stage change; reasoned rescheduling; approve or reject with a comment |
| Requests and approvals | `mms.machinery.request`, `mms.approval.rule`, `mms.approval.line` | New machine, overhaul, decommission and disposal requests with approval levels by role and amount |
| Receipt | `mms.receipt.inspection` | Delivery (GRN) by Stores, inspection decision by Quality |
| Stage checklists | `mms.checklist.template(.line)`, `mms.checklist.line` | Tasks per stage owned by roles, with evidence |
| Operations | `mms.shift.check`, `mms.spare.request.line` | Operator shift checks; spares requested on work orders and issued by Stores |
| Timeline and KPIs | `mms.lifecycle.event`, `mms.machine.kpi` (SQL view) | Every action with person and role; downtime, MTTR, PM compliance, SLA |
| Company settings | `res.company` (extended) | Enforce process steps; budget tolerance |

## 2. Prerequisite data for a new machine (requirement 1)

### 2.1 Mandatory at registration, in every stage

| Field | Why it is required |
|---|---|
| Machine name | Identification on work orders and reports |
| Company | Multi-company security and reporting |
| Machine type | Classification for reporting and plan design |
| Operational criticality | Drives the plan requirement before release (see below) and priority decisions |
| Maintenance team | Every generated work order and reminder needs a responsible team |

The system enforces these rules:

- these fields are required on the form and validated on the server;
- they cannot be cleared later;
- the classification "Manufacturing Machinery" cannot be removed once a
  machine is registered.

### 2.2 Additional data required before entering a stage

| Target stage | Required before the move | Stamped automatically (if empty) |
|---|---|---|
| Procurement | Vendor | — |
| Received | Manufacturer, Model number, Serial number | Acquisition date |
| Installation | Plant location (stock location), Machine group | — |
| Commissioning | — | Installation date |
| Operational | An active preventive plan if criticality is High or Critical | Commissioning date |
| Under Maintenance / Overhaul | An open maintenance request for the machine | — |
| Leaving Under Maintenance | All machine-stopped requests closed | — |
| Decommissioned | — | Decommissioning date; the machine's own plans are archived |
| Disposed | Disposal method, all requests closed | Disposal date |

The machine form shows a yellow **"Before moving to …, complete:"** panel. It
lists exactly what is missing for the next stage. The stage-change wizard
shows the same check for any stage you pick.

**Pre-owned or migrated machines** can be registered directly in a later stage
(for example Operational). In that case only that stage's data rules apply.
They cannot be registered directly into Under Maintenance or Overhaul: those
need a work order first.

### 2.3 Recommended (not enforced) data

Warranty start/expiry, AMC vendor/reference/dates, purchase cost, owner,
equipment category, production line text, and expected MTBF.

## 3. Machinery lifecycle

```text
Planned ─► Procurement ─► Received ─► Installation ─► Commissioning ─► Operational
              │                            ▲                │ (failed acceptance)
              ▼ (cancel)                   └────────────────┘
           Planned
Operational ◄─► Under Maintenance ─► Overhaul ─► Commissioning (re-commission)
Operational ◄─► Standby
Operational / Under Maint. / Overhaul / Standby ─► Decommissioned ─► Disposed (terminal)
Decommissioned ─► Standby (reinstate)
```

- **Who:** only *Machinery Maintenance Managers* change the lifecycle
  manually. They use the header buttons (Start Procurement, Mark Received,
  Release to Production, …) or **Change Stage…**. Each opens the wizard,
  which asks for a reason and an effective date.
- **The rules hold for every route.** The UI, imports, the XML-RPC/JSON API
  and the demo data all go through one method,
  `maintenance.equipment.mms_change_lifecycle_stage()`.
- **Automatic transitions:**
  - When a work order with **Machine Stopped** is opened on an Operational
    or Standby machine, the machine moves to **Under Maintenance**. The
    effective date is the failure date.
  - When the last such work order is closed or cancelled, the machine
    returns to its previous stage. The effective date is the actual end date.
  - A machine a manager put under maintenance manually is never released
    automatically.
- **Disposed is terminal:** a disposed machine cannot receive new work orders.
- **Lifecycle Board:** **MMS → Operations → Lifecycle Board** shows one
  column per stage. Dragging cards is disabled on purpose, so every change
  has a reason.

## 4. Scheduling, rescheduling, groups and reminders (requirement 2)

### 4.1 How scheduled (preventive) maintenance happens

1. A manager creates a plan under **MMS → Configuration → Preventive
   Maintenance Plans**. It sets:
   - which machine or machine group it applies to;
   - the frequency (every N days, weeks, months, quarters or years);
   - the next due date;
   - the lead time ("create days before due");
   - the planned duration;
   - the team, technician and priority;
   - the work instructions.
2. The daily job **MMS: Generate Preventive Maintenance Requests**
   (`it.maintenance.plan._cron_generate_due_requests`) picks every active
   plan where *due date − lead days ≤ today*.
3. For each target machine **in service** (Operational, Standby or Under
   Maintenance) it creates a preventive `maintenance.request`:
   - scheduled at 08:00 in the technician's timezone;
   - with its end set from the planned duration;
   - with the instructions copied in;
   - linked to the plan and stamped with the occurrence date
     (`mms_plan_due_date`).

   Machines in any other stage are skipped, and the plan's chatter lists
   them.
4. The plan moves to its next due date. If several occurrences were missed,
   one catch-up request covers them and the date jumps to the next future
   occurrence, so no backlog piles up.
5. When the next date passes the plan's end date, the plan is completed and
   archived.
6. **Safety:**
   - Each plan runs in its own savepoint, so a failing plan is logged in its
     chatter and the others still run.
   - A unique index on *(plan, machine, occurrence date)* makes generation
     idempotent.
   - Managers can also click **Generate Due Request Now** on a plan.

**Schedule basis:**

| Basis | Behaviour | Use for |
|---|---|---|
| Fixed Calendar | Due dates follow the calendar regardless of earlier work | Statutory inspections, weekly lubrication, group plans |
| After Completion | No new work order while one is open; the next due date is counted from the completion (close) date | Run-to-interval service where late work must not shorten the next interval (e.g. spindle service) |

### 4.2 Maintaining groups of machines

- **Machine groups:** create them under **MMS → Configuration → Machine
  Groups**, e.g. *Press Line A*, *CNC Machining Cell*, *Plant Utilities*.
  Each has a default team and technician that new machines in the group
  inherit.
- **Group plans:** a plan with **Applies To = Machine Group** creates one work
  order per in-service machine of the group on each due date. A press line's
  weekly check therefore produces one job per press. Machines that join the
  group later are covered automatically.
- **Group views:**
  - **Maintenance Schedule** is a week calendar coloured by machine group,
    with group and technician filters.
  - **Overdue Maintenance** is grouped by machine group.
  - Maintenance Analysis pivots by machine group.
  - The group form has smart buttons for its machines, plans and open work.

### 4.3 How rescheduling happens

| How | What the system does |
|---|---|
| **Reschedule** button on a work order (technician or manager) | Asks for a new date/time and a **reason**; keeps the planned duration; optional *Shift following occurrences* (fixed plans) moves the plan's next due date to follow the new date |
| Drag-and-drop in a calendar, or editing the date | Still recorded, with no reason |

Every reschedule:

- increments **Times Rescheduled**;
- keeps **Originally Scheduled**;
- stores the last reason;
- posts *"Rescheduled from X to Y. Reason: …"* in the chatter;
- re-arms the upcoming reminder and the overdue escalation for the new date.

The occurrence date (`mms_plan_due_date`) never changes, so rescheduling
cannot cause a duplicate or a missed generation.

### 4.4 How reminders are shared with the maintenance team

| When | Mechanism | Who receives it |
|---|---|---|
| As soon as the work order exists | Native Odoo activity "Maintenance Request" on the scheduled date | Assigned technician |
| *N* days before the scheduled date (N = team's **Reminder Lead Time**, default 1; 0 disables) — job **MMS: Remind Teams of Upcoming Maintenance**, hourly | Chatter message *"Upcoming maintenance: …"* with machine, group, date and technician, sent to recipients (Odoo inbox or email per user preference); sent once per scheduled date | All members of the work order's maintenance team + the assigned technician |
| When the planned finish has passed and the work order is not done — job **MMS: Notify Managers of Overdue Work**, daily | To-do activity for each manager, plus an *"Overdue maintenance: …"* message to the team; repeated after each reschedule | Machinery Maintenance Managers of that company, team members and technician |

Set the lead time per team under **MMS → Configuration → Maintenance Teams**.

## 5. Executing a work order

The **MMS Maintenance Execution** tab records:

- breakdown time, severity and root cause;
- actual start and actual end;
- number of technicians;
- cost;
- parts references;
- resolution notes.

| Measure | Formula |
|---|---|
| Work duration | actual end − actual start |
| Labour hours | work duration × number of technicians |
| Downtime | actual end − failure time (or − actual start for a machine-stopped request without failure time) |

**Closing rules:** a machinery work order cannot be marked done without
Actual Start and Actual End, and corrective work also needs a Root Cause.
Parts listed are references only; issue stock through Inventory.

## 6. Roles

Two settings on the user decide what a person can do in MMS.

**Access level** (Operations): *Machinery User* < *Technician* < *Manager*.
Every role below implies Machinery User: sees all registered machinery, its
work orders, requests and timeline, can report a breakdown and edit machine
data the current stage leaves open. Technicians execute work orders and
checklist tasks. The Manager registers machinery, configures plans, groups,
approval levels and checklists, and can always move a machine.

**Plant role**: one per person.

| Role | Lifecycle moves it owns | Other steps it owns |
|---|---|---|
| Production Head | Release to Production, Put on Standby | Raises new-machine requests, approves decommissioning, handover task in commissioning |
| Production Supervisor | — | Operator training task, Confirm Restart after a breakdown |
| Machine Operator | — | Shift checks, breakdown reports |
| Plant Head | — | Approves new machines, overhauls, decommissioning; restore-time escalations |
| Finance Controller | Dispose | Approves budgets from ₹10 L, budget variances, overhauls from ₹5 L, disposals |
| Managing Director | — | Approves new machines from ₹50 L |
| Procurement Officer | Start Procurement (and back to Planned) | Vendor, PO, purchase currency; acts on rejected deliveries, unavailable spares, expiring warranty/AMC |
| Stores Keeper | Mark Received | Records deliveries, issues spares |
| Quality Inspector | — | Receipt inspection decision; calibration and first-article tasks |
| Safety Officer (EHS) | — | Guards/LOTO, interlock tests, decommissioning isolation |

Moves not listed (installation, commissioning, overhaul, decommission,
manual Under Maintenance) are Manager-only. The automatic moves into and out
of Under Maintenance run as the system. Approval levels and their amounts are
data (**Configuration > Approval Levels**), not code.

The manager group implies Odoo's own *Maintenance: Administrator*. Settings
administrators are managers automatically.

## 7. Code map: where each behaviour lives

| File | Responsibility |
|---|---|
| `models/maintenance_equipment.py` | Stage list, **transition matrix**, **prerequisite rules**, `mms_change_lifecycle_stage()` engine, readiness compute, registration checks, `create`/`write` guards |
| `models/machinery_lifecycle_log.py` | Immutable audit row |
| `models/machine_group.py` | Machine groups and smart buttons |
| `models/maintenance_plan.py` | Plan rules, `_cron_generate_due_requests()`, `_generate_due_occurrence()`, completion-based and shift logic |
| `models/maintenance_request.py` | Machine-stopped → lifecycle sync, closing rules, metrics, reschedule tracking, reminder and overdue jobs |
| `models/maintenance_team.py` | Reminder lead time |
| `wizard/*.py` | Stage-change and reschedule wizards |
| `data/maintenance_cron.xml` | The three scheduled jobs |
| `security/*` | Groups, access rights, record rules |
| `demo/mms_demo.xml` | Demo dataset (built by running the real engine) |
| `scripts/mms_lifecycle_walkthrough.py` | Code-level demonstration script |
| `migrations/19.0.0.3.0/post-migrate.py` | Upgrade backfill from 0.2 |

**Call flow of a manual stage change:**

```text
[Release to Production] button
 └─ maintenance.equipment.action_mms_open_lifecycle_wizard()     opens the wizard
     └─ mms.lifecycle.change.wizard.action_confirm()
         └─ maintenance.equipment.mms_change_lifecycle_stage(stage, reason, date)
             ├─ manager check                    → AccessError
             ├─ MMS_ALLOWED_TRANSITIONS check     → ValidationError "Allowed next stages…"
             ├─ _mms_get_missing_requirements()   → ValidationError "Missing: …"
             ├─ write(stage, stage date, auto-stamped date field)
             ├─ _mms_after_stage_change()         chatter note, archive plans on decommission
             ├─ mms.machinery.lifecycle.log.create()   (sudo, read-only for users)
             └─ _logger.info("MMS lifecycle: … A -> B (manual) by user: reason")
```

**Breakdown flow:**

```text
maintenance.request.create({... mms_machine_stopped: True})
 └─ _mms_sync_machine_lifecycle()
     └─ equipment.sudo().mms_change_lifecycle_stage("under_maintenance", trigger="automatic")
maintenance.request.write({stage_id: Repaired})
 ├─ _mms_check_completion()      actual start/end + root cause required
 ├─ _mms_sync_machine_lifecycle() → back to previous stage (automatic)
 └─ plan._mms_on_request_done()   after-completion plans recompute next due date
```

## 8. Install, upgrade and test

Use a disposable database. On Windows PowerShell:

```powershell
# install + automated tests (no demo)
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d <test_db> -i it_maintenance `
  --test-enable --test-tags /it_maintenance --stop-after-init

# upgrade an existing database after code changes (runs the 0.2 → 0.3 migration)
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d <db> -u it_maintenance --stop-after-init
```

Use PowerShell, not Git Bash, for `--test-tags /it_maintenance`. Git Bash
rewrites the leading `/` into a Windows path, and then 0 tests run.

## 9. Giving the demo

### 9.1 Create the demo database

```powershell
createdb -h localhost -p 5432 -U odoo -O odoo mms_demo
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d mms_demo -i it_maintenance --with-demo --stop-after-init
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d mms_demo
```

Odoo 19 loads no demo data by default, so `--with-demo` is required, and it
only works on a **new** database. Dates are relative to the install day, so
create the database on the day of the demo or the day before.

**Logins** (demo database only):

| User | Login / password | Role |
|---|---|---|
| Administrator | `admin` / `admin` | Settings admin (= MMS manager) |
| Meera Kulkarni | `mms_manager` / `mms_manager` | Machinery Maintenance Manager |
| Ravi Patil | `mms_technician` / `mms_technician` | Mechanical technician |
| Anita Desai | `mms_electrician` / `mms_electrician` | Electrical technician |

### 9.2 What the demo contains

*Demo Precision Components Plant* has 4 machine groups, 2 teams, 4 vendors,
4 plant locations, 6 plans and 11 machines:

| Machine | Group | Criticality | Stage in demo | Shows |
|---|---|---|---|---|
| Hydraulic Press HP-200 #1 | Press Line A | Critical | Operational | Full Planned→Operational history, AMC/warranty, completed corrective cost |
| Hydraulic Press HP-200 #2 | Press Line A | Critical | **Under Maintenance (automatic)** | Open machine-stopped breakdown |
| Servo Press SP-80 | Press Line A | High | Operational | Yearly certification plan with end date |
| VMC-850 | CNC Cell | Critical | Operational | Past breakdown: automatic in/out, downtime, 2 technicians; after-completion plan waiting |
| CNC Lathe TL-25 | CNC Cell | High | **Overhaul** | Skipped by the CNC group plan (see plan chatter) |
| Case Packer CP-30 | Packaging Line 1 | Medium | Commissioning | New machine being commissioned |
| Shrink Wrapper SW-12 | Packaging Line 1 | Medium | Procurement | Readiness panel: serial number missing |
| Labeling Machine LM-5 | — | Low | Planned | Readiness panel: vendor missing |
| Air Compressor AC-75 | Plant Utilities | High | Operational | Rescheduled job with reason |
| Cooling Tower Pump CTP-2 | Plant Utilities | Medium | Standby | Standby machines still get preventive work |
| Belt Conveyor BC-01 | Packaging Line 1 | Low | Disposed | Full life from 10 years ago to scrapping |

At install, the scheduler, reminder and overdue jobs run once. This produces:

- overdue press-line requests with manager activities;
- upcoming VMC and CNC requests with team reminders;
- upcoming utility requests.

### 9.3 Suggested demo script (about 20 minutes)

1. **Lifecycle Board** (as `mms_manager`): stages as columns. Open *Labeling
   Machine LM-5* to show the readiness panel ("Vendor"). Add a vendor and
   click **Start Procurement**; the wizard asks for a reason. Then try
   **Change Stage… → Operational** to show the "not allowed" message from the
   transition matrix.
2. Open *Shrink Wrapper SW-12* and click **Mark Received**. The wizard lists
   *Serial Number*. Enter it and confirm. The acquisition date is stamped and
   a history row appears.
3. Open *HP-200 #1* → **Machinery Lifecycle** tab: the complete audit trail
   with effective dates, users and reasons.
4. Open *VMC-850*: its history shows the **automatic** transitions in blue
   with the triggering work order. Open that work order for the downtime,
   labour (2 technicians) and root cause.
5. Log in as `mms_technician`. Show that lifecycle buttons are hidden. Open
   *HP-200 #2*'s breakdown, fill Actual End and Root Cause, and set the stage
   to Repaired. The press returns to Operational automatically. Try closing
   another job without Actual End to show the closing rule.
6. **Configuration → Machine Groups → Press Line A**: smart buttons. Open the
   weekly group plan; its chatter shows that one request per press was
   generated. Open the *CNC Cell* plan: its chatter shows that TL-25 was
   skipped (Overhaul).
7. **Maintenance Schedule** (calendar by group). Open the *AC-75 air dryer*
   job: **Times Rescheduled = 1**, with the reason in the chatter. Click
   **Reschedule** to move another job live.
8. **Overdue Maintenance** grouped by machine group. Show the manager's
   activities (bell icon) and the team message in the request chatter.
9. **Reporting → Maintenance Analysis**: cost, labour and downtime by group
   and type. Then **Lifecycle History**, filtered by *Automatic*.

### 9.4 Showing the lifecycle executing at code level

**A. Scripted walkthrough.** This calls the same methods as the buttons,
prints each rule that refuses a move, and prints the resulting audit table.
It rolls back afterwards.

```powershell
cmd /c ".venv\Scripts\python.exe odoo\odoo-bin shell -c odoo.conf -d mms_demo --log-level=warn < itsm_phase1_scaffold\itsm\it_maintenance\scripts\mms_lifecycle_walkthrough.py"
```

Use `cmd /c` with `<` redirection. Piping with `Get-Content | ...` in Windows
PowerShell 5.1 adds a byte-order mark, and Python then rejects the script.

It demonstrates 10 steps:

1. registration prerequisites;
2. the matrix refusing a skipped stage;
3. a technician being refused a lifecycle change;
4. stage data rules and auto-stamped dates;
5. critical machines needing a plan before release;
6. the cron generating work with lead time;
7. rescheduling with a reason;
8. the team reminder;
9. a machine-stopped breakdown moving the machine and back;
10. the final audit trail.

Set `$env:MMS_WALKTHROUGH_COMMIT = "1"` first to keep the records so you can
open them in the UI.

**B. Live log while clicking in the UI.** Every transition and scheduler run
writes one INFO line. Start the server and filter the log:

```powershell
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d mms_demo 2>&1 | Select-String "MMS "
```

Example lines:

```text
MMS lifecycle: Shrink Wrapper SW-12 [id=15] procurement -> received (manual) by mms_manager: Delivered
MMS lifecycle: HP-200 #2 [id=10] under_maintenance -> operational (automatic) by mms_technician: Automatic: all machine-stopped requests are closed
MMS scheduler: plan Press Line A - Weekly ... due 2026-11-14 -> 3 request(s), next due 2026-11-21
MMS reminders: 2 upcoming request(s) notified
```

**C. Code tour.** Open `models/maintenance_equipment.py`. Show the
`MMS_ALLOWED_TRANSITIONS` and `MMS_STAGE_REQUIRED_FIELDS` tables at the top,
then `mms_change_lifecycle_stage()`. A rule change is a one-line edit to
those tables.

## 10. What was tested (2026-11-17)

- **Automated tests:** 44 automated tests, 0 failures, on a fresh Odoo 19
  Community database. They cover:
  - registration prerequisites and stage data rules;
  - the transition matrix, the terminal Disposed stage, disposal rules and
    the decommission side effects;
  - technician, manager and visibility permissions;
  - automatic transitions from machine-stopped work orders;
  - group generation and skipping machines out of service;
  - lead time, the after-completion basis and the end-date completion;
  - per-plan failure isolation;
  - the reschedule wizard and calendar-drag tracking;
  - team reminders, and overdue re-escalation after a reschedule;
  - closing rules and the labour/downtime formulas.

  These include regression tests for the defects found in the v0.2 review:
  - the end-date cron crash;
  - disposed machines still getting preventive work;
  - technicians and managers having no working permissions;
  - the stale lifecycle reason;
  - no re-escalation after a reschedule;
  - a cached plan list bypassing the plan requirement.
- **Demo install:** `--with-demo` on a new database installs with 0 errors.
- **Upgrade:** a copy of `mms_machinery_lifecycle_test` (v0.2 data) upgraded
  to 0.3 cleanly, with history backfilled.
- **Walkthrough script:** executed on the demo database.

These are development-environment checks, not a production acceptance
certification. Enterprise-only integration was not tested.

## 11. Known boundaries

Not implemented yet:

- parts consumption from stock;
- purchase-order automation;
- meter- or run-hour-based plans;
- checklists;
- IoT/condition monitoring;
- OEE;
- contract renewal alerts;
- a configurable (per-company) transition matrix. Today it is a code table.

## 12. Technical naming

The module id `it_maintenance`, the model `it.maintenance.plan` and several
XML ids still carry the old IT prefix. Rename them to `mms_*` before the first
client production install. After that, a rename needs a data migration
(module, models, tables, XML ids). Before then, it is a find-and-replace and
a reinstall.

## 13. References

- [Odoo 19 Maintenance documentation](https://www.odoo.com/documentation/19.0/applications/inventory_and_mrp/maintenance.html)
- [ISO 55001:2024 overview](https://www.iso.org/standard/83054.html). The
  lifecycle follows asset-management principles; MMS is not ISO-certified.


## 14. Request-to-disposal process (19.0.1.0.0)

The round 2 feedback (MMS_Dummy_Test_Data.xlsx, Sheet2) and the client's
request for a multi-role POC are implemented as process steps around the
existing lifecycle engine. The presenter's script is
[MMS_PROCESS_DEMO_SCRIPT.md](MMS_PROCESS_DEMO_SCRIPT.md).

### 14.1 Feedback items

| # | Feedback | Implemented as |
|---|---|---|
| 1 | Quality check after procurement for Received | Receipt inspection: Stores records the delivery (GRN, vehicle), Quality ticks five checks and compares the nameplate serial. Received needs an accepted inspection. |
| 2 | Multi-layer approval for procurement | Machinery request with approval levels by role and amount (default: Maintenance Manager, Plant Head, Finance from ₹10 L, MD from ₹50 L). The machine is registered only on final approval. A PO cost more than 10 % over budget needs Finance to approve the variance. |
| 3 | Free text for received or rejected | Decision Accepted / Accepted with remarks / Rejected; remarks mandatory unless accepted clean. Rejected keeps the machine in Procurement and gives Procurement an activity. |
| 4 | Installation activities | Installation checklist (7 tasks: foundation, utilities, placing, hook-up, guards and LOTO, vendor report with evidence, PLC/network). Mandatory tasks gate Start Commissioning. |
| 5 | Fields locked by stage | `MMS_FIELD_LOCKS`: editable, Manager-only (posted on the timeline) or locked, enforced in the form and in `write()`. |
| 6 | Operational and later stages | Commissioning checklist (gates release), shift checks, breakdown acknowledge and SLA, spares, production restart confirmation, PM deferral rule, overhaul / decommission / disposal requests, standby preservation and decommissioning isolation checklists, warranty/AMC expiry alerts. |
| 7 | Costing currency | Purchase currency and amount, converted at the PO date; company-currency cost used in lists, KPIs and approval limits. |

### 14.2 Gates added to the lifecycle

These apply when **Configuration > Process Settings > Enforce MMS Process
Steps** is on (default). Data gates (section 2) always apply.

| Move | Needs |
|---|---|
| Planned → Procurement | Budget variance approved when the cost is above budget + tolerance |
| Procurement → Received | PO number; latest decided receipt inspection accepted |
| Installation → Commissioning | Installation checklist mandatory tasks done |
| Commissioning → Operational | Commissioning checklist mandatory tasks done (and, as before, a plan for High/Critical) |
| → Overhaul | Approved overhaul request |
| → Decommissioned | Approved decommission request |
| Decommissioned → Disposed | Approved disposal request; isolation checklist done |
| Close a machine-stopped breakdown | Production's restart confirmation; no spares waiting for Stores |

`_mms_apply_lifecycle_script` records past history with the process gates
off (the evidence did not exist then), then starts the checklist of the
stage the machine is left in.

### 14.3 Breakdown SLA

| Criticality | Respond within | Restore within |
|---|---|---|
| Critical | 30 min | 4 h |
| High | 1 h | 8 h |
| Medium | 4 h | 24 h |
| Low | 8 h | 48 h |

Measured from the failure time (or the work order's creation). The job
*MMS: Escalate Late Breakdowns* (every 15 minutes) gives level 1 to the
Maintenance Manager when nobody acknowledged in time, and level 2 to the Plant
Head and Manager when the restore time has passed. Constants are in
`models/maintenance_request.py` (`MMS_SLA_HOURS`).

### 14.4 Hand-offs and My Work

After every step MMS gives the next step to the people who own it, as an
activity, and records the hand-off on the timeline. **MMS > My Work** lists
machines, approvals, checklist tasks and spares waiting for the person
logged in.

### 14.5 KPIs

**Reporting > KPI Dashboard** (`mms.machine.kpi`, a SQL view): breakdowns,
downtime, repair hours, MTTR, PM due / on time / compliance %, average time
to acknowledge, SLA misses and maintenance cost per machine.
**Reporting > Approval Cycle**: requests by type and status with approval
time in hours.

### 14.6 Not included

- Real purchase orders and stock moves: PO and GRN are references; spares
  are issued in MMS without a stock move. Odoo Purchase/Inventory can be
  linked later.
- Vendor portal access: vendor engineers' reports are attached by the
  Manager.
- Critical spare-parts shortage escalation (ServiceNow C09) and full CAPA.
