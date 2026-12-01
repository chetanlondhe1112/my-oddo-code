# Odoo 19 ITSM development workspace

This workspace contains the client's Odoo 19 Enterprise ITSM architecture
document and its Phase 1 add-on scaffold. It also has a local Odoo 19 Community
source checkout in `odoo/` for development.

## What the client supplied

The architecture reuses standard Odoo apps wherever possible and adds ITSM
features on top. Helpdesk is the intended incident/request engine; custom
development is planned for the CMDB, priority matrix, SLA warnings and
escalations, problems, changes, major incidents, software licences, events,
contracts, integrations, and AI provider abstraction.

The scaffold contains 18 manifests: the domain add-ons, an optional Field
Service bridge, and an install-all suite. Implemented increments currently
include IT services, categories, an impact/urgency priority matrix, security
groups, backend views, and an IT hardware asset lifecycle. Most other add-ons
remain skeletons; this is not yet the complete ITSM application. Install and
test implemented modules only on a disposable development database; do not use
this scaffold in production.

These add-ons depend on Odoo Enterprise apps (including Helpdesk, Approvals,
Knowledge, Documents, and Accounting Assets). A Community-only server can be
used to learn and verify that Odoo starts, but it cannot load the complete ITSM
solution.

## Local environment

The workspace was prepared on Windows with:

- Odoo Community source, branch `19.0`, in `odoo/`
- Python 3.13 virtual environment in `.venv/`
- PostgreSQL 17 running locally on port 5432

Odoo 19 supports Python 3.10 or later and PostgreSQL 13 or later. These local
versions meet those minimums.

### 1. Obtain Enterprise source when authorized

The Enterprise repository is private and requires access through the client's
licensed Odoo account. Do not use a production database or credentials for
local development. From this workspace, clone the matching 19.0 branch:

```powershell
git clone --depth 1 --branch 19.0 --single-branch https://github.com/odoo/enterprise.git .\enterprise
```

If access is not available yet, continue with Community to learn the base
application; skip installing any `it_*` add-on.

### 2. Prepare Python dependencies

Activate the local environment when working in a new PowerShell window:

```powershell
.\.venv\Scripts\Activate.ps1
```

The current Odoo 19 Windows requirements pin `rl-renderPM==4.0.3`. Its
published source distribution currently fails to build on this Windows/Python
3.13 setup (it expects a missing `libart_lgpl` header). To install the remaining
Odoo requirements for local server development, omit only that optional
ReportLab bitmap-rendering accelerator:

```powershell
$requirementsFile = Join-Path $env:TEMP 'odoo19-requirements-windows.txt'
Get-Content .\odoo\requirements.txt |
    Where-Object { $_ -notmatch '^\s*rl-renderPM==' } |
    Set-Content -Path $requirementsFile -Encoding ascii
.\.venv\Scripts\python.exe -m pip install -r $requirementsFile
```

This workaround does not provide ReportLab bitmap/PNG rendering. Odoo's web
server can be started without it; use a Linux development environment or
resolve the native build dependency if your work needs that renderer.

### 3. Create a PostgreSQL development role

PostgreSQL is already running locally. In pgAdmin, create a login role such as
`odoo_dev`, set a password, and grant it **Create databases**. Do not use the
PostgreSQL `postgres` superuser as Odoo's database user.

Copy the example config and fill in local-only passwords:

```powershell
Copy-Item .\odoo.conf.example .\odoo.conf
notepad .\odoo.conf
```

`odoo.conf` is ignored by Git. Keep both its database password and its
database-manager master password private; the master password is not the Odoo
web user's password.

### 4. Create a test database and start Odoo

Create a fresh local database owned by the development role (enter its
PostgreSQL password when prompted):

```powershell
createdb -h localhost -p 5432 -U odoo_dev -O odoo_dev itsm_dev
```

Initialize Odoo's base module once:

```powershell
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d itsm_dev -i base --without-demo=all --stop-after-init
```

Start the server:

```powershell
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d itsm_dev
```

Open [http://localhost:8069](http://localhost:8069). For a database initialized
with the command above, sign in as `admin` / `admin`, then change the password.
Stop the server with `Ctrl+C`.

### 5. Enable Enterprise and check the add-on dependencies

After cloning the authorized Enterprise source, edit `addons_path` in
`odoo.conf`. Enterprise must come before Community and the custom add-ons:

```ini
addons_path = D:\projects\project-41-oddo\enterprise,D:\projects\project-41-oddo\odoo\addons,D:\projects\project-41-oddo\itsm_phase1_scaffold\itsm
```

Validate that the standard and Enterprise dependencies exist:

```powershell
.\.venv\Scripts\python.exe .\itsm_phase1_scaffold\itsm\tools\validate_dependencies.py .\itsm_phase1_scaffold\itsm --odoo-addons .\odoo\addons --enterprise .\enterprise
```

The validator should report `RESULT: PASS`. An Enterprise licence and valid
Enterprise source are required before installing modules that depend on those
apps.

## Working with the supplied scaffold

Run the scaffold-only validation at any time:

```powershell
.\.venv\Scripts\python.exe .\itsm_phase1_scaffold\itsm\tools\validate_dependencies.py .\itsm_phase1_scaffold\itsm
```

It should report 18 custom modules and `RESULT: PASS`. This checks manifests
and dependency ordering, not runtime functionality.

### First implementation increment: IT Services Core

Create a separate disposable database for this test; do not install test
modules into an existing client or development database:

```powershell
createdb -h localhost -p 5432 -U odoo_dev -O odoo_dev itsm_core_dev
```

Install and run the module tests on `itsm_core_dev`:

```powershell
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d itsm_core_dev -i it_service_core --test-enable --stop-after-init --without-demo=all
```

Start Odoo again with the regular server command above. Sign in as an internal
administrator and open the **IT Services** app. Under **Service Configuration**:

1. Create a service with a name, type, criticality, and optional owner.
2. Create a second service with the first as its parent. Confirm it appears
   under **Subservices**.
3. Change the service's criticality or owner; confirm the change is recorded
   in its chatter.
4. Create a category and a child. Confirm the child displays as
   `Parent / Child`; rename the parent and confirm the child's full name updates.
5. Add an impact/urgency priority rule using the client's agreed numeric
   scale. Confirm a second rule for that same pair and company is rejected.
6. Verify **IT User** can read but not modify service configuration, **IT
   Manager** can configure it, and multi-company users only see allowed
   companies' records.

The install command runs automated tests for service hierarchy, self-parent
rejection, category full-name recomputation, and priority-rule uniqueness and
validation. Agree the numeric impact/urgency scale and matrix with the client
before configuring production.
Wait for installation and tests to complete successfully before browser testing.

Do not install `it_cmdb` or the install-all suite yet; those increments are
still to come. The remaining add-ons require authorized Odoo Enterprise source
and a licence where specified by the architecture.

### IT Hardware Assets implementation increment

The `it_asset` add-on extends Odoo Maintenance equipment instead of creating a
second asset inventory. It adds opt-in IT asset classification, a guarded
requested → purchased → received → stock → assigned → in-use → repair →
retired → disposed lifecycle, and a read-only history of every lifecycle
change and its reason. It also links equipment to serial-tracked inventory,
purchase orders, accounting assets, and IT services; repairs continue to use
standard Maintenance requests.

The equipment record must be assigned to an owner before it can enter
**Assigned** or **In Use**. It needs an open corrective Maintenance request
before entering **Under Repair**, and that request must be completed or
cancelled before the equipment leaves **Under Repair**. Enter a reason on
every lifecycle change. Only IT Asset Managers can see or change IT-specific
fields; the audit records cannot be edited or deleted by regular users.

The asset module's eight automated tests passed in an isolated Community
smoke-test database using temporary dependency shims. This validates the
lifecycle behavior only; it does not validate Odoo Enterprise integration.
The temporary shims are not included as add-ons and must not be used in a real
environment.

This add-on still depends on `it_contract` and `account_asset`, which require
the client's Enterprise add-ons. The CMDB and IT Contract business objects
are not implemented yet, so the CI and contract links from the architecture
remain deferred. The full Enterprise dependency chain cannot be installed on
the current Community checkout.

When authorized Enterprise source is available, install and test on a fresh
disposable database with:

```powershell
.\.venv\Scripts\python.exe .\odoo\odoo-bin -c .\odoo.conf -d itsm_asset_dev -i it_asset --test-enable --test-tags /it_asset --stop-after-init --without-demo=all
```

Do not install this module on the current Community server by removing its
Enterprise dependencies. Any Community-only test must use isolated,
temporary dependency shims and is not an Enterprise integration test.

After installation, sign in as an IT Asset Manager and test:

1. Open **Maintenance → IT Assets** and create a laptop. Verify that ordinary
   Maintenance equipment is not automatically classified as an IT asset.
2. Record an employee owner; verify **Assigned** and **In Use** cannot be saved
   without an owner and that skipping lifecycle states is rejected.
3. Change a lifecycle state with a reason; verify the actor, time, old/new
   state, and reason appear in the read-only history.
4. Create an open corrective Maintenance request for the laptop. Verify
   **Under Repair** is blocked until the request exists and the asset cannot
   return to use until the request is complete or cancelled.
5. Link a serial-tracked inventory lot and confirm the equipment serial number
   matches. Verify purchase-order and accounting-asset links in their
   licensed apps.
6. Log in as a regular user and confirm IT lifecycle fields and the IT Asset
   menu are not visible; verify lifecycle history cannot be edited or deleted.

For more detail, see
[the Phase 1 architecture document](./Odoo%2019%20Enterprise%20ITSM%20Platform%20%E2%80%94%20Phase%201%20Architecture.docx)
and [the scaffold README](./itsm_phase1_scaffold/itsm/README.md).

### IT Maintenance Management increment

The `it_maintenance` add-on (displayed as **Manufacturing Machinery
Maintenance (MMS)**, version 19.0.0.3.0) extends `maintenance.equipment` and
`maintenance.request` with:

- a governed machine lifecycle, with the data each stage requires;
- machine groups;
- preventive plans for one machine or a group, on a fixed or
  after-completion schedule;
- reasoned rescheduling;
- team reminders and overdue escalation;
- execution metrics and analysis views.

It ships a demo dataset (`--with-demo`) and a code-level walkthrough script.
See [IMMSplugin.MD](./IMMSplugin.MD) for the full guide and demo script, and
[the module README](./itsm_phase1_scaffold/itsm/it_maintenance/README.md) for
quick commands.

It is a development increment, not a production-ready delivery. Parts
consumption from stock, meter-based plans, and integration with the other
ITSM scaffold modules are not implemented.
