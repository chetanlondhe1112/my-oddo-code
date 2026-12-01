# -*- coding: utf-8 -*-
{
    "name": "IT Hardware Assets",
    "version": "19.0.0.1.0",
    "category": "Services/IT Services",
    "summary": "IT hardware lifecycle integrated with Odoo Maintenance, Inventory, and Accounting.",
    "author": "YOUR_COMPANY",
    "license": "OEEL-1",
    "depends": [
        "it_contract",
        "maintenance",
        "stock",
        "account_asset",
    ],
    "data": [
        "security/it_asset_security.xml",
        "security/ir.model.access.csv",
        "security/it_asset_rules.xml",
        "views/it_asset_views.xml",
        "views/it_asset_menus.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
