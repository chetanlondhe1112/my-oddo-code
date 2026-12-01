# MMS process demo: one machine from request to disposal

Module `it_maintenance` 19.0.1.0.0. Database: a **new** database loaded with
demo data (see "Prepare" below). Open <http://127.0.0.1:8069>.

The demo shows how a machine moves through the plant and who does what.
Every step is done by the person who owns it in the plant, logged in as
themselves. MMS hands the next step to the next person and records every
action on the machine's **Activity Timeline**.

## Who is who

Password = login for every user.

| Login | Person | Role | Owns in MMS |
|---|---|---|---|
| `mms_prod_head` | Anil Deshmukh | Production Head | Raises new-machine requests, approves decommissioning, accepts the machine into production (Release to Production), Put on Standby |
| `mms_supervisor` | Sunita Rao | Production Supervisor | Operator training in commissioning, confirms restart after a breakdown |
| `mms_operator` | Rahul Jadhav | Machine Operator | Shift checks, reports breakdowns |
| `mms_manager` | Meera Kulkarni | Maintenance Manager | Technical approval, installation and commissioning stage moves, preventive plans, overhaul and decommission requests; can always act |
| `mms_technician` | Ravi Patil | Mechanical Technician | Checklist tasks, acknowledges and repairs breakdowns, requests spares |
| `mms_electrician` | Anita Desai | Electrical Technician | Checklist tasks, repairs |
| `mms_plant_head` | Vikram Joshi | Plant Head | Approves new machines, overhauls, decommissioning; receives restore-time escalations |
| `mms_finance` | Priya Nair | Finance Controller | Approves budgets from ₹10 L, budget variances, overhauls from ₹5 L, disposals; presses Dispose |
| `mms_director` | Rajesh Menon | Managing Director | Approves new machines from ₹50 L |
| `mms_procurement` | Kiran Shah | Procurement Officer | Vendor, PO, purchase currency, warranty and AMC; Start Procurement; acts on rejected deliveries and expiring cover |
| `mms_stores` | Mahesh Pawar | Stores Keeper | Records deliveries (GRN), Mark Received, issues spares |
| `mms_quality` | Neha Iyer | Quality Inspector | Incoming inspection decision, calibration and first-article sign-off |
| `mms_ehs` | Arjun Mehta | Safety Officer (EHS) | Guards and LOTO, interlock tests, decommissioning isolation |

**Tip:** use one browser profile per person (or private windows) so you can
switch quickly. Each person starts from **MMS > My Work**, which lists only
what is waiting for them.

## Prepare

```powershell
# new database with demo data (never on production)
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d mms_poc -i it_maintenance --with-demo --stop-after-init
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d mms_poc
```

The demo data already contains a complete story for **Robotic Welding Cell
RW-40** (part 1 below, to show), and three items left half-way to finish live
(part 2).

---

## Part 1 — Show the finished story (5 minutes)

Log in as `mms_manager`, open **MMS > Operations > Machinery Assets >
Robotic Welding Cell RW-40**, tab **Activity Timeline**. Read it bottom-up:

| # | Who (role) | What happened | Where to show it |
|---|---|---|---|
| 1 | Production Head | Raised request MR/…/0001: need, capacity, budget ₹24.5 L, capex CX-2026-11 | Requests smart button |
| 2 | Maintenance Manager → Plant Head → Finance Controller | Three approval levels, each with a comment. Finance was needed because the budget is over ₹10 L | Request > Approvals tab |
| 3 | System | Machine registered in Planned from the approved request; Procurement got the next step | Timeline: "Registered in Planned", "Next step: Start Procurement" |
| 4 | Procurement Officer | Vendor, PO PO-2026-0412, **EUR 30,500** at 90 INR/EUR = ₹27.45 L, warranty, AMC | Product Information tab: Purchase Currency, Cost (Company Currency) |
| 5 | Finance Controller | ₹27.45 L is more than 10 % over the ₹24.5 L budget, so Finance approved the variance before procurement could start | Timeline: "Budget variance approved" |
| 6 | Procurement Officer | Start Procurement | Lifecycle History |
| 7 | Stores → Quality | Delivery GRN-0097 **rejected**: "Arm 2 cover cracked in transit"; Procurement asked to arrange replacement | Deliveries smart button |
| 8 | Stores → Quality | Delivery GRN-0098 **accepted with remarks**: "CE certificate copy to follow" | Deliveries smart button |
| 9 | Stores Keeper | Mark Received | Timeline |
| 10 | Manager, Technicians, EHS | Installation checklist: foundation, utilities, levelling, hook-up, guards and LOTO, vendor report (with attached report), network | Checklist history under the timeline |
| 11 | Technician, Quality, EHS, Supervisor, Production Head | Commissioning checklist: trials, calibration certificate, interlock tests, first article, operator training, handover | Timeline |
| 12 | Maintenance Manager | Monthly preventive plan (required for a High machine before release) | Maintenance Plans tab |
| 13 | Production Head | Release to Production | Lifecycle History |
| 14 | Machine Operator | Shift check OK | Shift Checks smart button |
| 15 | Machine Operator | Breakdown "arm 2 wire-feed jam — line stopped"; **System** moved the machine to Under Maintenance | Maintenance Work |
| 16 | Mechanical Technician | Acknowledged (time to acknowledge recorded), requested spares | Work order > Spares tab, Response and SLA |
| 17 | Stores Keeper | Issued 2 drive rollers and 1 liner | Spares tab |
| 18 | Mechanical Technician | Repair, root cause, cost ₹8,500 | MMS Maintenance Execution tab |
| 19 | Production Supervisor | Confirmed restart after a 20-bracket trial; the work order closed and **System** returned the machine to Operational | Timeline |

Then open **MMS > Reporting > KPI Dashboard**: downtime, MTTR, PM compliance,
time to acknowledge, SLA misses and cost per machine. These are the measures
the client's ServiceNow workbook asks a POC to prove.

---

## Part 2 — Finish three things live (10–15 minutes)

### A. Approve a new machine (Plant Head, then Finance is not needed)

1. Log in as `mms_plant_head`. **My Work > Approvals Waiting for Me** shows
   *Laser Marking Station LMS-20* (₹6.8 L). The Maintenance Manager has
   already approved it.
2. Open it, press **Approve**, add a comment, **Confirm**.
3. Budget is under ₹10 L, so this was the last level: the machine is
   registered in Planned. Open the **Machine** smart button.
4. Log in as `mms_procurement`. **My Work > Machines Waiting for Me** shows
   "Start Procurement: Laser Marking Station LMS-20".

*Try:* log in as `mms_prod_head` (the requester) and open the request: there
is no Approve button. Nobody approves their own request.

### B. Inspect a delivery (Quality, then Stores)

1. Log in as `mms_quality`. **MMS > Operations > Receipt Inspections**
   (filter *Waiting for Quality*) shows GRN-0105 for *Shrink Wrapper SW-12*.
2. Tick the checks, choose **Rejected**, and press **Record Decision**
   without remarks: MMS asks for the remarks. Write them and record.
3. Log in as `mms_procurement`: an activity asks to arrange return or
   replacement.
4. Log in as `mms_stores`, open SW-12, **Record Delivery** (new GRN),
   **Send to Quality**. As `mms_quality`, accept it.
5. As `mms_stores`, **Mark Received**. (Before the acceptance this button
   refuses and says why.)

### C. Retire a machine (Production Head, Plant Head, EHS, Finance)

1. Log in as `mms_prod_head`. **Approvals Waiting for Me** shows the
   decommission request for *Cooling Tower Pump CTP-2 (Spare)*. Approve.
2. As `mms_plant_head`, approve. The Maintenance Manager now has the next
   step "Decommission".
3. As `mms_manager`, open CTP-2 and press **Decommission**. The isolation
   checklist starts: EHS (LOTO), technicians (disconnect, drain, data wipe),
   manager (removed from line).
4. As `mms_manager`, press **Request Disposal**: method *Sold*, value, reason,
   **Submit for Approval**. As `mms_finance`, approve.
5. As `mms_finance`, try **Dispose**: refused until the isolation checklist
   is complete. Complete the tasks as each role (or open the Checklist tab as
   manager), then **Dispose**. The machine is final and read-only.

### Optional extras

- **Breakdown with SLA escalation.** *Hydraulic Press HP-200 #2* has an open
  critical breakdown reported 4 hours ago and never acknowledged. Its work
  order shows *Restore Late* and escalation level 2: the Plant Head has an
  escalation activity.
- **Shift check finds a problem.** As `mms_operator`, open a running
  machine, press **Shift Check**, untick *No oil, air or coolant leaks*,
  describe it, save: a work order is raised for the maintenance team.
- **Field locks.** On RW-40 (Operational) try to change the serial number or
  purchase amount: locked. Criticality can be changed only by the Manager,
  and the change is posted on the timeline.
- **Deferring PM on a critical machine.** As `mms_technician`, reschedule a
  preventive work order on a High/Critical machine more than 7 days past its
  due date: refused, only the Manager can.

---

## Rules worth saying out loud

- Every stage move needs a reason, records who and when, and cannot be dated
  in the future.
- Each step belongs to a role; everyone else sees why they cannot do it and
  who can.
- New machines, overhauls, decommissions and disposals need an approved
  request. Approval levels and amounts are set under **Configuration >
  Approval Levels**.
- A machine cannot be received without an accepted inspection, released
  without a complete commissioning checklist, or disposed of without the
  isolation checklist.
- After a breakdown, production confirms the restart; only then does the
  machine go back to production.
- **Configuration > Process Settings** switches the process evidence off
  while migrating existing machinery (data rules still apply).
