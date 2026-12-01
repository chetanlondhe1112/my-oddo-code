# -*- coding: utf-8 -*-
{
    "name": "IT Services Suite",
    "version": "19.0.0.1.0",
    "category": "Services/IT Services",
    "summary": "Installs the complete IT Services platform.",
    "author": "YOUR_COMPANY",
    "license": "OEEL-1",
    "depends": [
        # Leaf modules; everything else is pulled in transitively.
        "it_service_ai",
        "it_service_integration",
        "it_service_reporting",
    ],
    "data": [],
    "installable": True,
    "application": True,
    "auto_install": False,
}
