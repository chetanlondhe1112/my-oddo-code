"""Upgrade from 19.0.0.2.0.

- Backfill the immutable plan occurrence date on requests generated before
  it existed, so the per-machine idempotency index covers them.
- Record existing machinery as in stage since their last lifecycle change.
"""


def migrate(cr, version):
    cr.execute(
        """
        UPDATE maintenance_request
           SET mms_plan_due_date = schedule_date::date
         WHERE it_maintenance_plan_id IS NOT NULL
           AND mms_plan_due_date IS NULL
           AND schedule_date IS NOT NULL
        """
    )
    cr.execute(
        """
        UPDATE maintenance_equipment e
           SET mms_stage_date = sub.last_change
          FROM (
                SELECT equipment_id, MAX(changed_at)::date AS last_change
                  FROM mms_machinery_lifecycle_log
                 GROUP BY equipment_id
               ) sub
         WHERE sub.equipment_id = e.id
           AND e.mms_stage_date IS NULL
        """
    )
    cr.execute(
        """
        UPDATE mms_machinery_lifecycle_log
           SET effective_date = changed_at::date,
               "trigger" = CASE WHEN previous_stage = 'not_applicable'
                              THEN 'registration' ELSE 'manual' END
         WHERE effective_date IS NULL
        """
    )
