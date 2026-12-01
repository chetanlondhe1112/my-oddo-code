# -*- coding: utf-8 -*-
{
    "name": "IT Services Core",
    "version": "19.0.0.1.0",
    "category": "Services/IT Services",
    "summary": "IT services, service categories, priority rules, and access groups.",
    "author": "YOUR_COMPANY",
    "license": "OEEL-1",
    "depends": [
        "mail",
        "hr",
        "resource",
        "portal",
    ],
    "data": [
        "security/it_service_security.xml",
        "security/ir.model.access.csv",
        "security/it_service_rules.xml",
        "views/it_service_views.xml",
        "views/it_category_views.xml",
        "views/it_priority_matrix_views.xml",
        "views/it_service_menus.xml",
    ],
    "installable": True,
    "application": True,
    "auto_install": False,
}
