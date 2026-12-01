# Odoo 19 IT Services Platform and Manufacturing MMS

19 add-ons with validated manifests and dependency graph. The first
implementation increment adds services, categories, an impact/urgency
priority matrix, groups, security, menus, and views to `it_service_core`.
`it_asset` remains the separate IT hardware lifecycle module. The app displayed
as Manufacturing Machinery Maintenance (MMS) extends native equipment and
maintenance requests with machinery lifecycle, preventive plans, overdue
activities, and maintenance execution details. Its legacy technical add-on
name is `it_maintenance`; it no longer depends on `it_asset`. The other domain
modules are still skeletons. Do not install on a production database.

The MMS equipment lifecycle covers planned, procurement, received, installation,
commissioning, operational, under maintenance, overhaul/rebuild, standby,
decommissioned, and disposed. Each stage change is reasoned and audited.

## Layout
    it_service_core, it_cmdb, it_contract, it_asset, it_software_asset,
    it_service_desk, it_sla, it_knowledge, it_service_catalog,
    it_major_incident, it_problem, it_change, it_event_management,
    it_service_ai, it_service_integration, it_service_reporting,
    it_maintenance, it_service_fsm (optional),
    it_service_suite (installs everything)
    tools/validate_dependencies.py

## Validate
    python3 tools/validate_dependencies.py .
    # full check against your Odoo 19 source (community + enterprise):
    python3 tools/validate_dependencies.py . \
        --odoo-addons /opt/odoo/odoo/addons --enterprise /opt/odoo/enterprise

## Install (disposable test database)
1. Copy the folders into a directory on `addons_path` (after enterprise).
2. Restart Odoo so it can discover the add-ons.
3. Install and test the implemented core module:
   `odoo-bin -d <db> -i it_service_core --test-enable --stop-after-init`.
4. Install `it_asset` only if you separately need IT hardware management and
   its authorized Enterprise dependencies are available.
5. Install the MMS app when `hr_maintenance` and `stock_maintenance` are
   available; it no longer requires `it_asset`. Test on a disposable database
   as described in `it_maintenance/README.md`.
6. Install additional modules only after their implementation is delivered
   and validated. Do not install "IT Services Suite" yet.

## Upgrade
    odoo-bin -d <db> -u <module> --stop-after-init

Set "author" in each manifest before release. The architecture specifies
OEEL-1 because the platform depends on Odoo Enterprise apps; a valid
Enterprise source checkout and licence are required for those add-ons.
