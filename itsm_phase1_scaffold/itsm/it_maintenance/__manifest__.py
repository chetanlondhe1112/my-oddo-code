# -*- coding: utf-8 -*-
{
    "name": "Manufacturing Machinery Maintenance (MMS)",
    "version": "19.0.1.0.0",
    "category": "Supply Chain/Maintenance",
    "summary": "Machinery lifecycle from request to disposal with plant roles, "
    "approvals, receipt inspection, stage checklists, breakdown SLA, "
    "preventive planning and KPIs.",
    "author": "YOUR_COMPANY",
    "license": "OPL-1",
    "depends": [
        "hr_maintenance",
        "stock_maintenance",
    ],
    "data": [
        "security/it_maintenance_security.xml",
        "security/ir.model.access.csv",
        "security/it_maintenance_rules.xml",
        "data/maintenance_cron.xml",
        "data/mms_process_data.xml",
        "wizard/request_reschedule_wizard_views.xml",
        "views/maintenance_plan_views.xml",
        "views/maintenance_request_views.xml",
        "views/maintenance_equipment_views.xml",
        "views/machine_group_views.xml",
        "views/mms_lifecycle_event_views.xml",
        "views/mms_process_views.xml",
        "views/maintenance_menus.xml",
    ],
    "demo": [
        "demo/mms_demo.xml",
    ],
    "installable": True,
    "application": True,
    "auto_install": False,
}
