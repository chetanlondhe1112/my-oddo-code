"""Machinery KPIs for the POC dashboard (one row per registered machine).

These are the measures the client's ServiceNow workbook asks a POC to prove:
breakdowns, downtime, MTTR, preventive-maintenance compliance, maintenance
cost, time to acknowledge and SLA misses. Archived work orders are left out.
"""

from odoo import fields, models, tools

from .maintenance_equipment import MMS_LIFECYCLE_STAGES


class MMSMachineKPI(models.Model):
    _name = "mms.machine.kpi"
    _description = "Machinery KPIs"
    _auto = False
    _order = "downtime_hours desc"
    _rec_name = "equipment_id"

    equipment_id = fields.Many2one("maintenance.equipment", string="Machinery", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)
    currency_id = fields.Many2one("res.currency", readonly=True)
    machine_group_id = fields.Many2one("mms.machine.group", string="Machine Group", readonly=True)
    criticality = fields.Selection(
        [("low", "Low"), ("medium", "Medium"), ("high", "High"), ("critical", "Critical")],
        readonly=True,
    )
    stage = fields.Selection(MMS_LIFECYCLE_STAGES, string="Lifecycle Stage", readonly=True)
    breakdown_count = fields.Integer(string="Breakdowns", readonly=True, aggregator="sum")
    downtime_hours = fields.Float(string="Downtime (h)", readonly=True, aggregator="sum")
    repair_hours = fields.Float(string="Repair Time (h)", readonly=True, aggregator="sum")
    mttr_hours = fields.Float(string="MTTR (h)", readonly=True, aggregator="avg",
                              help="Mean time to repair: repair hours per completed breakdown.")
    pm_due_count = fields.Integer(string="PM Due", readonly=True, aggregator="sum")
    pm_on_time_count = fields.Integer(string="PM On Time", readonly=True, aggregator="sum")
    pm_compliance = fields.Float(string="PM Compliance (%)", readonly=True, aggregator="avg",
                                 help="Preventive orders closed by their due date, out of those due.")
    maintenance_cost = fields.Monetary(string="Maintenance Cost", readonly=True, aggregator="sum")
    avg_ack_hours = fields.Float(string="Avg Time to Acknowledge (h)", readonly=True, aggregator="avg")
    sla_missed_count = fields.Integer(string="SLA Missed", readonly=True, aggregator="sum")

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(
            f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT
                    e.id AS id,
                    e.id AS equipment_id,
                    e.company_id AS company_id,
                    c.currency_id AS currency_id,
                    e.mms_machine_group_id AS machine_group_id,
                    e.mms_criticality AS criticality,
                    e.mms_lifecycle_stage AS stage,
                    COUNT(r.id) FILTER (WHERE r.maintenance_type = 'corrective') AS breakdown_count,
                    COALESCE(SUM(r.downtime_hours) FILTER (WHERE r.maintenance_type = 'corrective'), 0)
                        AS downtime_hours,
                    COALESCE(SUM(r.work_duration_hours)
                        FILTER (WHERE r.maintenance_type = 'corrective' AND s.done), 0) AS repair_hours,
                    COALESCE(
                        SUM(r.work_duration_hours) FILTER (WHERE r.maintenance_type = 'corrective' AND s.done)
                        / NULLIF(COUNT(r.id) FILTER (WHERE r.maintenance_type = 'corrective' AND s.done), 0),
                        0) AS mttr_hours,
                    COUNT(r.id) FILTER (
                        WHERE r.maintenance_type = 'preventive'
                          AND COALESCE(r.mms_plan_due_date, r.schedule_date::date) <= CURRENT_DATE
                    ) AS pm_due_count,
                    COUNT(r.id) FILTER (
                        WHERE r.maintenance_type = 'preventive' AND s.done
                          AND r.close_date <= COALESCE(r.mms_plan_due_date, r.schedule_date::date)
                    ) AS pm_on_time_count,
                    COALESCE(
                        100.0 * COUNT(r.id) FILTER (
                            WHERE r.maintenance_type = 'preventive' AND s.done
                              AND r.close_date <= COALESCE(r.mms_plan_due_date, r.schedule_date::date))
                        / NULLIF(COUNT(r.id) FILTER (
                            WHERE r.maintenance_type = 'preventive'
                              AND COALESCE(r.mms_plan_due_date, r.schedule_date::date) <= CURRENT_DATE), 0),
                        0) AS pm_compliance,
                    COALESCE(SUM(r.maintenance_cost), 0) AS maintenance_cost,
                    COALESCE(AVG(r.mms_ack_hours) FILTER (WHERE r.mms_acknowledged_at IS NOT NULL), 0)
                        AS avg_ack_hours,
                    COUNT(r.id) FILTER (
                        WHERE r.maintenance_type = 'corrective' AND s.done AND (
                            r.actual_end > r.mms_restore_deadline
                            OR r.mms_acknowledged_at > r.mms_response_deadline
                            OR (r.mms_acknowledged_at IS NULL AND r.mms_response_deadline IS NOT NULL)
                        )
                    ) AS sla_missed_count
                FROM maintenance_equipment e
                LEFT JOIN res_company c ON c.id = e.company_id
                LEFT JOIN maintenance_request r ON r.equipment_id = e.id AND NOT COALESCE(r.archive, FALSE)
                LEFT JOIN maintenance_stage s ON s.id = r.stage_id
                WHERE e.is_mms_asset
                GROUP BY e.id, c.currency_id
            )
            """
        )
