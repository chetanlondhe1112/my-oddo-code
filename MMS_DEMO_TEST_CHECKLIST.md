# MMS demo test checklist

> **Version 19.0.1.0.0.** This checklist tests the lifecycle's data rules
> (phases A-J). Version 1.0 adds process steps: approvals, receipt
> inspection, checklists and restart confirmation. On a database where they
> are enforced, some steps below are refused until the evidence exists.
> To run this checklist unchanged, switch off **MMS > Configuration > Process
> Settings > Enforce MMS Process Steps** first. To test and demonstrate the
> multi-role process, use [MMS_PROCESS_DEMO_SCRIPT.md](MMS_PROCESS_DEMO_SCRIPT.md).

Database: `mms_demo`. Open <http://127.0.0.1:8069>.
Do the tests in order; later tests use records changed by earlier ones.

| Login | Password | Role |
|---|---|---|
| `mms_manager` | `mms_manager` | Machinery Maintenance Manager (Meera) |
| `mms_technician` | `mms_technician` | Mechanical technician (Ravi) |
| `admin` | `admin` | Settings admin (needed for Phase G4 only) |

**Tip:** keep the manager in a normal window and the technician in a
private/incognito window, so you can switch roles quickly.

**If a step does not match the expected result**, note the test ID (for
example `D2`) and what you saw.

---

## Phase A — Register a machine (prerequisite data) — as `mms_manager`

- [ ] **A1 Lifecycle Board.** Open **MMS → Operations → Lifecycle Board**.
  - Expected: one column per stage. The 11 demo machines sit in Planned,
    Procurement, Commissioning, Operational (5), Under Maintenance,
    Overhaul, Standby and Disposed.
  - Expected: dragging a card to another column is not possible.
- [ ] **A2 Missing data is refused.** Open **Machinery Assets → New**, type
  only the name `Test Press TP-1`, and click Save.
  - Expected: Odoo refuses to save. Machine Type, Operational Criticality
    and Maintenance Team are highlighted as required.
- [ ] **A3 Registration.** Set Machine Type = Production Machine,
  Criticality = Medium, Maintenance Team = Mechanical Maintenance, and save.
  - Expected: the stage bar shows **Planned**.
  - Expected: a yellow panel reads *"Before moving to Procurement, complete:
    Vendor"*.
  - Expected: the **Machinery Lifecycle** tab has 1 history row,
    *Initial machinery registration*, with trigger Registration.
- [ ] **A4 Skipping a stage is blocked.** Click **Change Stage…** and pick
  New Stage = Operational.
  - Expected: a red alert *"This move is not allowed…"*.
  - Expected: Allowed From Here = Procurement, and there is no Confirm
    button.
  - Cancel the wizard.

## Phase B — Move through the lifecycle with stage rules — as `mms_manager`

- [ ] **B1 Vendor rule.** Open **Labeling Machine LM-5** (Planned) and
  click **Start Procurement**.
  - Expected: the wizard lists **Vendor** as missing, and there is no
    Confirm button.
  - Cancel. On the **Product Information** tab set Vendor = PackRight
    Systems and save.
  - Click **Start Procurement** again, enter a reason, and Confirm.
  - Expected: the stage is **Procurement**, with a new history row
    (trigger Manual, by Meera, with your reason) and a chatter note
    *"Lifecycle: Planned → Procurement. Reason: …"*.
- [ ] **B2 Serial number rule and date stamping.** Open **Shrink Wrapper
  SW-12** (Procurement).
  - Expected: the yellow panel shows *Serial Number*.
  - On Product Information, enter Serial Number `SW12-26-0099` and save.
  - Click **Mark Received**, set Effective Date to yesterday, enter a
    reason, and Confirm.
  - Expected: the stage is **Received**, and **Acquisition Date** =
    yesterday (filled automatically).
- [ ] **B3 Location rule.** On SW-12, click **Start Installation**.
  - Expected: the wizard lists **Location** as missing.
  - Cancel. On the Machinery Lifecycle tab set Location = *WH/Stock/Packaging
    Hall* and save.
  - Click **Start Installation**, then **Start Commissioning**.
  - Expected: the stage is **Commissioning**, and **Installation Date** =
    today.
- [ ] **B4 Plan rule for critical machines.** On SW-12, set Operational
  Criticality = **High** and save. Click **Release to Production**.
  - Expected: the wizard lists *"An active preventive maintenance plan
    (required for high and critical machines)"*.
  - Cancel. Go to **Configuration → Preventive Maintenance Plans → New**:
    name `SW-12 monthly check`, Applies To = Single Machine,
    Machine = SW-12. Save.
  - Back on SW-12, click **Release to Production** and Confirm.
  - Expected: the stage is **Operational**, and Commissioning Date = today.
- [ ] **B5 Normal release.** Open **Case Packer CP-30** (Commissioning,
  Medium) and click **Release to Production**.
  - Expected: it goes straight to **Operational**; no plan is needed for
    medium criticality.

## Phase C — Role security — as `mms_technician` (private window)

- [ ] **C1 Menus.** Expected: MMS shows only **Operations**, with no
  Configuration and no Reporting.
- [ ] **C2 No lifecycle control.** Open **Hydraulic Press HP-200 #1**.
  - Expected: the stage bar is visible, but there are **no** lifecycle
    buttons.
  - Change *Production Line* to `Press Line A - Bay 2` and save.
  - Expected: the save succeeds, because technicians can update machine
    details.
- [ ] **C3 No registration.** Open **Machinery Assets**.
  - Expected: there is no **New** button.

## Phase D — Breakdown with automatic lifecycle — as `mms_technician`

- [ ] **D1 Report a breakdown.** Go to **Maintenance Work → New**:
  - Request = `AC-75 compressor tripped`;
  - Equipment = Screw Air Compressor AC-75;
  - tick **Machine Stopped**;
  - on the MMS Maintenance Execution tab, Failure Date and Time = one hour
    ago.

  Save.
  - Expected: Machine Stage shows **Under Maintenance**.
- [ ] **D2 Closing rule.** Click the **Repaired** stage.
  - Expected: an error *"Record Actual Start, Actual End, Root Cause on … before
    marking it done."*
- [ ] **D3 Execute and close.** Fill in:
  - Actual Start = 45 minutes ago;
  - Actual End = now;
  - Technicians = 2;
  - Root Cause = `Overload relay tripped`.

  Click **Repaired**.
  - Expected: Work Duration ≈ 0:45, Labor Hours ≈ 1:30, Downtime ≈ 1:00.
  - Expected: Machine Stage is **Operational**.
- [ ] **D4 Audit check** (manager window). Open AC-75 → Machinery
  Lifecycle tab.
  - Expected: two blue rows with trigger **Automatic**, made by Ravi, each
    with *Triggering Request* = your breakdown.
- [ ] **D5 Close the open demo breakdown** (technician). Open **HP-200 #2
  main cylinder pressure drop** (In Progress). Set Actual End = now and Root
  Cause = `Main seal worn`, then click **Repaired**.
  - Expected: **HP-200 #2** returns to **Operational**, and this request
    disappears from Overdue Maintenance.

## Phase E — Scheduled maintenance and machine groups — as `mms_manager`

- [ ] **E1 Group overview.** Open **Configuration → Machine Groups → Press
  Line A**.
  - Expected: smart buttons show 3 Machines, 1 Group Plan and the open work
    count.
- [ ] **E2 Group plan generated per machine.** Open the plan **Press Line A
  - Weekly Lubrication & Safety Check**.
  - Expected: the chatter says *"Generated 3 preventive request(s) due
    2026-11-14: …"*.
  - Expected: the Generated Requests tab has 3 rows, one per press.
  - Expected: Next Due Date = 2026-11-21.
- [ ] **E3 Out-of-service machines are skipped.** Open the plan **CNC Cell -
  Monthly Coolant & Chip Conveyor Service**.
  - Expected: the chatter says *"Skipped machines that are not in service:
    CNC Turning Lathe TL-25 (Overhaul / Rebuild)"*.
  - Expected: only the VMC-850 request exists.
- [ ] **E4 After-completion plan.** Open the plan **VMC-850 - Spindle &
  Way-Lube Service**.
  - Expected: Schedule Basis = After Completion, Next Due Date = 2026-11-18
    (held while its request is open).
  - Open its generated request (Requests smart button). Set Actual Start
    and Actual End, then click **Repaired**.
  - Back on the plan: Next Due Date = today + 1 month, and the chatter says
    *"… completed on …; next due date is …"*.
- [ ] **E5 Generate on demand.** Open the plan **SP-80 - Annual Safety
  Certification**, set Next Due Date = today and save. Click **Generate Due
  Request Now**.
  - Expected: a new preventive request for SP-80 opens, scheduled today at
    08:00.
  - Expected: back on the plan, Next Due Date = today + 1 year.
  - Click **Generate Due Request Now** again.
  - Expected: a warning *"Not due yet: the next occurrence is due …"*, and no
    new request.
- [ ] **E6 Standby machines are included.** Open the plan **Plant Utilities -
  Monthly Inspection** → Generated Requests.
  - Expected: requests for **both** AC-75 (Operational) and CTP-2
    (Standby).

## Phase F — Rescheduling — as `mms_technician` or `mms_manager`

- [ ] **F1 Demo reschedule.** Open **AC-75 air dryer dew-point high**.
  - Expected: Times Rescheduled = 1, and Originally Scheduled is set.
  - Expected: the chatter says *"Rescheduled from … to … Reason: Desiccant
    cartridge on order…"*.
- [ ] **F2 Reschedule with reason and shift.** Open **Plant Utilities -
  Monthly Inspection - Screw Air Compressor AC-75** and click
  **Reschedule**.
  - New date = 2 days later, Reason = `Shutdown window moved`, tick **Shift
    Following Occurrences**, and confirm.
  - Expected: Times Rescheduled = 1 and the reason appears in the chatter.
  - Expected: the plan's Next Due Date = new date + 1 month, with a note in
    the plan's chatter.
- [ ] **F3 Calendar drag.** Open **Maintenance Schedule** (week calendar,
  coloured by machine group) and drag any open job to another day.
  - Expected: on that job, Times Rescheduled increases by 1, and the chatter
    says *"Rescheduled from … to …"* with no reason.

## Phase G — Reminders and escalation — as `mms_manager`

- [ ] **G1 Upcoming reminder.** Open the **CNC Cell - Monthly … - Vertical
  Machining Centre VMC-850** request.
  - Expected: the MMS tab shows *Team Reminder Sent* ticked.
  - Expected: the chatter has *"Upcoming maintenance: …"* sent to Meera and
    Ravi.
- [ ] **G2 Overdue list.** Open **Overdue Maintenance**.
  - Expected: grouped by machine group, showing the 3 press-line weekly
    checks (HP-200 #2's breakdown was closed in D5).
- [ ] **G3 Manager escalation.** Click the activity (clock) icon in the top
  bar.
  - Expected: to-do activities *"Overdue maintenance: …"* assigned to Meera.
- [ ] **G4 Change a team's reminder lead time** (as `admin`, add `?debug=1`
  to the URL).
  1. **MMS → Configuration → Maintenance Teams → Electrical & Utilities**:
     set the reminder lead time to **7** days and save.
  2. Go to **Settings → Technical → Scheduled Actions**, open **MMS: Remind
     Teams of Upcoming Maintenance**, and click **Run Manually**.
  3. Open the Plant Utilities request for CTP-2.
  - Expected: *Team Reminder Sent* is ticked, and Anita and Meera received
    the message.
- [ ] **G5 A reschedule re-arms the reminder.** Reschedule that CTP-2 request
  by +1 day.
  - Expected: *Team Reminder Sent* is cleared again.

## Phase H — Decommission and disposal — as `mms_manager`

- [ ] **H1 Disposed machine.** Open **Belt Conveyor BC-01**.
  - Expected: the stage is Disposed and there are no lifecycle buttons.
  - Expected: the history has 8 rows, starting about 10 years ago.
- [ ] **H2 No work on disposed machines.** **Maintenance Work → New**,
  then open the Equipment dropdown.
  - Expected: BC-01 is not offered.
- [ ] **H3 Disposal rules.** Open **Cooling Tower Pump CTP-2** (Standby).
  - Click **Decommission** with a reason. Expected: the stage is
    Decommissioned and Decommissioning Date = today.
  - Click **Dispose**. Expected: the wizard lists *Disposal Method* and *All
    maintenance requests closed*.
  - Cancel. Set Disposal Method = Sold and save.
  - Open its open utilities request, click **Cancel**, then come back.
  - Click **Dispose** and Confirm. Expected: the stage is Disposed and
    Disposal Date = today.

## Phase I — Reporting and audit — as `mms_manager`

- [ ] **I1 Analysis.** **Reporting → Maintenance Analysis** (pivot).
  - Expected: rows by machine group and columns by maintenance type, with
    cost, labour hours and downtime totals.
  - Switch to the graph view to see cost and downtime by machine.
- [ ] **I2 Lifecycle History.** **Reporting → Lifecycle History**, filter
  **Automatic**.
  - Expected: the automatic moves (VMC-850, HP-200 #2, AC-75), each with its
    request.
- [ ] **I3 History is read-only.** Click a history row.
  - Expected: it cannot be edited or deleted, and there is no New button.

## Phase J — Code-level demonstration (optional)

- [ ] **J1 Live log.** While you click lifecycle buttons, run this in a
  PowerShell window:

  ```powershell
  Get-Content "C:\Users\chetan\AppData\Local\Temp\claude\5f5672d72e2fcdd6\06dc0478-32af-4db3-9174-488617eba332\scratchpad\server.log" -Wait | Select-String "MMS "
  ```

  - Expected: one line per transition, e.g. *"MMS lifecycle: … procurement
    -> received (manual) by mms_manager: …"*.
- [ ] **J2 Walkthrough script.** Run it from `D:\projects\project-41-oddo`
  (it rolls back, so the data is unchanged):

  ```powershell
  cmd /c ".venv\Scripts\python.exe odoo\odoo-bin shell -c odoo.conf -d mms_demo --log-level=warn --no-http < itsm_phase1_scaffold\itsm\it_maintenance\scripts\mms_lifecycle_walkthrough.py"
  ```

  - Expected: 10 steps with refusals that name each broken rule, ending in
    an audit table.

---

## Reset to fresh demo data

Stop the server first, then:

```powershell
$env:PGPASSWORD = "odoo_pass"
dropdb -h localhost -U odoo mms_demo
createdb -h localhost -U odoo -O odoo mms_demo
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d mms_demo -i it_maintenance --with-demo --stop-after-init
```

Demo dates are relative to the install day, so reset on the day of a client
demo.
