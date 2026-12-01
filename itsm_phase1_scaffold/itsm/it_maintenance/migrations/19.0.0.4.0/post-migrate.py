"""Upgrade from 19.0.0.3.0.

Machinery cost used to live only in Odoo's plain ``cost`` number, with no
currency. Carry it over as a purchase amount in company currency so the
company-currency cost, lists and approval limits keep the same values.
"""


def migrate(cr, version):
    cr.execute(
        """
        UPDATE maintenance_equipment e
           SET mms_purchase_amount = e.cost,
               mms_cost_company = e.cost,
               mms_purchase_rate = 1.0,
               mms_purchase_currency_id = c.currency_id
          FROM res_company c
         WHERE c.id = e.company_id
           AND e.is_mms_asset
           AND COALESCE(e.cost, 0) <> 0
           AND COALESCE(e.mms_purchase_amount, 0) = 0
        """
    )
    _backfill_timeline(cr)


def _backfill_timeline(cr):
    """Seed the new activity timeline from the existing stage history.

    Roles are today's roles of the people who made each change; automatic
    changes are labelled System.
    """
    from odoo import SUPERUSER_ID, api

    from odoo.addons.it_maintenance.models.mms_roles import mms_role_label

    env = api.Environment(cr, SUPERUSER_ID, {})
    Event = env["mms.lifecycle.event"]
    if Event.search_count([], limit=1):
        return
    labels = dict(env["mms.machinery.lifecycle.log"]._fields["new_stage"]._description_selection(env))
    root = env.ref("base.user_root")
    values = []
    for log in env["mms.machinery.lifecycle.log"].search([], order="changed_at, id"):
        registration = log.trigger == "registration"
        values.append(
            {
                "equipment_id": log.equipment_id.id,
                "event_at": log.changed_at,
                "event_type": "registration" if registration else "stage",
                "stage": log.new_stage,
                "user_id": log.changed_by_id.id,
                "role": mms_role_label(env, root if log.trigger == "automatic" else log.changed_by_id),
                "summary": (
                    f"Registered in {labels.get(log.new_stage)}"
                    if registration
                    else f"{labels.get(log.previous_stage, 'Not Applicable')} → {labels.get(log.new_stage)}"
                ),
                "details": log.reason,
                "request_id": log.request_id.id,
            }
        )
    if values:
        Event.create(values)
