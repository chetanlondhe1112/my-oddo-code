"""Upgrade to 19.0.1.0.0.

Machines already in a stage that now has a checklist (installation,
commissioning, standby, decommissioned) get the current round of that
checklist, so the new gates can be satisfied instead of blocking them.
"""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    machines = env["maintenance.equipment"].search(
        [
            ("is_mms_asset", "=", True),
            ("mms_lifecycle_stage", "in", ("installation", "commissioning", "standby", "decommissioned")),
        ]
    )
    for machine in machines:
        stage = machine.mms_lifecycle_stage
        if not machine.mms_checklist_line_ids.filtered(lambda l: l.is_current and l.stage == stage):
            machine._mms_start_checklist_round(stage)
