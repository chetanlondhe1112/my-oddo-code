import logging
from datetime import timedelta

from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools.misc import format_datetime

_logger = logging.getLogger(__name__)

MMS_FUTURE_TOLERANCE_MINUTES = 5

# Breakdown SLA by machine criticality: (respond within, restore within) hours.
# Low is "next shift". Applies to corrective work orders on machinery.
MMS_SLA_HOURS = {
    "critical": (0.5, 4.0),
    "high": (1.0, 8.0),
    "medium": (4.0, 24.0),
    "low": (8.0, 48.0),
}
# A preventive order on a high or critical machine may slip this many days
# past its plan due date before only a Manager can defer it further.
MMS_PM_DEFERRAL_DAYS = 7
MMS_RESTART_GROUPS = (
    "it_maintenance.group_mms_prod_supervisor",
    "it_maintenance.group_mms_prod_head",
    "it_maintenance.group_it_maintenance_manager",
)


class MaintenanceRequest(models.Model):
    _inherit = "maintenance.request"

    # One work order per plan, machine and occurrence. The occurrence date is
    # immutable, so rescheduling a request never breaks idempotency.
    _it_maintenance_plan_schedule_unique = models.UniqueIndex(
        "(it_maintenance_plan_id, equipment_id, mms_plan_due_date) "
        "WHERE it_maintenance_plan_id IS NOT NULL AND mms_plan_due_date IS NOT NULL",
        "A preventive plan can generate only one request per machine and due date.",
    )

    it_maintenance_plan_id = fields.Many2one(
        "it.maintenance.plan",
        string="Preventive Plan",
        ondelete="restrict",
        index=True,
        copy=False,
        check_company=True,
    )
    mms_plan_due_date = fields.Date(
        string="Plan Due Date",
        readonly=True,
        copy=False,
        help="Occurrence of the preventive plan this request was generated for.",
    )
    mms_is_machinery = fields.Boolean(
        related="equipment_id.is_mms_asset",
        string="Machinery Request",
        store=True,
    )
    mms_machine_group_id = fields.Many2one(
        related="equipment_id.mms_machine_group_id",
        string="Machine Group",
        store=True,
        index=True,
    )
    mms_machine_lifecycle_stage = fields.Selection(
        related="equipment_id.mms_lifecycle_stage",
        string="Machine Stage",
    )
    mms_machine_stopped = fields.Boolean(
        string="Machine Stopped",
        tracking=True,
        help="The machine is out of production while this request is open. "
        "An operational or standby machine is moved to Under Maintenance "
        "automatically and returns when all such requests are closed.",
    )
    failure_datetime = fields.Datetime(
        string="Failure Date and Time",
        tracking=True,
    )
    failure_severity = fields.Selection(
        [
            ("low", "Low"),
            ("medium", "Medium"),
            ("high", "High"),
            ("critical", "Critical"),
        ],
        tracking=True,
    )
    root_cause = fields.Text(tracking=True)
    resolution_notes = fields.Html(string="Resolution Details", tracking=True)
    actual_start = fields.Datetime(string="Actual Start")
    actual_end = fields.Datetime(string="Actual End")
    mms_technician_count = fields.Integer(
        string="Technicians",
        default=1,
        help="Number of technicians who worked between actual start and end.",
    )
    work_duration_hours = fields.Float(
        string="Work Duration (Hours)",
        compute="_compute_execution_metrics",
        store=True,
    )
    labor_hours = fields.Float(
        string="Labor Hours",
        compute="_compute_execution_metrics",
        store=True,
        help="Work duration multiplied by the number of technicians.",
    )
    downtime_hours = fields.Float(
        string="Equipment Downtime (Hours)",
        compute="_compute_execution_metrics",
        store=True,
        help="From the failure (or, for a machine-stopped request, from the "
        "actual start) until the actual end.",
    )
    maintenance_cost = fields.Monetary(
        string="Maintenance Cost",
        currency_field="company_currency_id",
    )
    company_currency_id = fields.Many2one(
        related="company_id.currency_id",
        string="Currency",
        readonly=True,
    )
    parts_product_ids = fields.Many2many(
        "product.product",
        "it_maintenance_request_product_rel",
        "request_id",
        "product_id",
        string="Parts Used (Reference)",
        check_company=True,
    )
    mms_original_schedule_date = fields.Datetime(
        string="Originally Scheduled",
        readonly=True,
        copy=False,
    )
    mms_reschedule_count = fields.Integer(
        string="Times Rescheduled",
        readonly=True,
        copy=False,
    )
    mms_last_reschedule_reason = fields.Char(
        string="Last Reschedule Reason",
        readonly=True,
        copy=False,
    )
    mms_reminder_sent = fields.Boolean(
        string="Team Reminder Sent",
        readonly=True,
        copy=False,
    )
    it_overdue_notified = fields.Boolean(
        string="Overdue Escalated",
        copy=False,
        readonly=True,
    )
    mms_shift_check_id = fields.Many2one("mms.shift.check", string="From Shift Check", readonly=True)

    # -- response, SLA and escalation ------------------------------------
    mms_acknowledged_at = fields.Datetime(string="Acknowledged On", readonly=True, copy=False)
    mms_acknowledged_by_id = fields.Many2one("res.users", string="Acknowledged By", readonly=True, copy=False)
    mms_ack_hours = fields.Float(
        string="Time to Acknowledge (Hours)",
        compute="_compute_mms_ack_hours",
        store=True,
    )
    mms_response_deadline = fields.Datetime(
        string="Respond By", compute="_compute_mms_sla_deadlines", store=True
    )
    mms_restore_deadline = fields.Datetime(
        string="Restore By", compute="_compute_mms_sla_deadlines", store=True
    )
    mms_sla_state = fields.Selection(
        [
            ("none", "No SLA"),
            ("on_track", "On Track"),
            ("response_breached", "Response Late"),
            ("restore_breached", "Restore Late"),
            ("met", "Met"),
            ("missed", "Missed"),
        ],
        string="SLA",
        compute="_compute_mms_sla_state",
    )
    mms_escalation_level = fields.Integer(
        string="Escalation Level",
        readonly=True,
        copy=False,
        help="1 = Maintenance Manager told the response is late; "
        "2 = Plant Head told the restore is late.",
    )

    # -- production hand-back after a breakdown --------------------------
    mms_handback_by_id = fields.Many2one("res.users", string="Restart Confirmed By", readonly=True, copy=False)
    mms_handback_at = fields.Datetime(string="Restart Confirmed On", readonly=True, copy=False)
    mms_handback_note = fields.Char(string="Restart Check")
    mms_needs_handback = fields.Boolean(compute="_compute_mms_needs_handback")

    # -- spares -----------------------------------------------------------
    mms_spare_line_ids = fields.One2many("mms.spare.request.line", "request_id", string="Spares Requested")
    mms_spares_pending = fields.Boolean(compute="_compute_mms_spares_pending")

    mms_is_overdue = fields.Boolean(
        string="Overdue",
        compute="_compute_mms_is_overdue",
        search="_search_mms_is_overdue",
        help="Not done, not archived, and its planned finish (or start when "
        "no finish is planned) is in the past.",
    )

    @api.model
    @api.depends("mms_acknowledged_at", "failure_datetime", "create_date")
    def _compute_mms_ack_hours(self):
        for request in self:
            start = request.failure_datetime or request.create_date
            if request.mms_acknowledged_at and start:
                delta = request.mms_acknowledged_at - start
                request.mms_ack_hours = max(delta.total_seconds() / 3600.0, 0.0)
            else:
                request.mms_ack_hours = 0.0

    @api.depends(
        "maintenance_type",
        "mms_is_machinery",
        "failure_datetime",
        "create_date",
        "equipment_id.mms_criticality",
    )
    def _compute_mms_sla_deadlines(self):
        for request in self:
            hours = MMS_SLA_HOURS.get(request.equipment_id.mms_criticality)
            start = request.failure_datetime or request.create_date
            if request.mms_is_machinery and request.maintenance_type == "corrective" and hours and start:
                request.mms_response_deadline = start + timedelta(hours=hours[0])
                request.mms_restore_deadline = start + timedelta(hours=hours[1])
            else:
                request.mms_response_deadline = False
                request.mms_restore_deadline = False

    @api.depends("mms_response_deadline", "mms_restore_deadline", "mms_acknowledged_at", "stage_id", "actual_end")
    def _compute_mms_sla_state(self):
        now = fields.Datetime.now()
        for request in self:
            if not request.mms_restore_deadline:
                request.mms_sla_state = "none"
                continue
            if request.stage_id.done:
                finished = request.actual_end or now
                ack = request.mms_acknowledged_at or finished
                on_time = finished <= request.mms_restore_deadline and ack <= request.mms_response_deadline
                request.mms_sla_state = "met" if on_time else "missed"
            elif now > request.mms_restore_deadline:
                request.mms_sla_state = "restore_breached"
            elif not request.mms_acknowledged_at and now > request.mms_response_deadline:
                request.mms_sla_state = "response_breached"
            else:
                request.mms_sla_state = "on_track"

    @api.depends("mms_machine_stopped", "maintenance_type", "mms_handback_at", "stage_id")
    def _compute_mms_needs_handback(self):
        for request in self:
            request.mms_needs_handback = bool(
                request.mms_is_machinery
                and request.mms_machine_stopped
                and request.maintenance_type == "corrective"
                and not request.mms_handback_at
                and not request.stage_id.done
            )

    @api.depends("mms_spare_line_ids.state")
    def _compute_mms_spares_pending(self):
        for request in self:
            request.mms_spares_pending = any(line.state == "requested" for line in request.mms_spare_line_ids)

    def _mms_overdue_domain(self):
        now = fields.Datetime.now()
        return [
            "|",
            ("schedule_end", "<", now),
            "&",
            ("schedule_end", "=", False),
            ("schedule_date", "<", now),
            ("stage_id.done", "=", False),
            ("archive", "=", False),
        ]

    @api.depends("schedule_date", "schedule_end", "stage_id.done", "archive")
    def _compute_mms_is_overdue(self):
        now = fields.Datetime.now()
        for request in self:
            limit = request.schedule_end or request.schedule_date
            request.mms_is_overdue = bool(
                limit and limit < now and not request.stage_id.done and not request.archive
            )

    def _search_mms_is_overdue(self, operator, value):
        if operator not in ("=", "!=") or not isinstance(value, bool):
            return NotImplemented
        overdue = (operator == "=") == value
        domain = self._mms_overdue_domain()
        return Domain(domain) if overdue else ~Domain(domain)

    # ------------------------------------------------------------------
    # Computes and constraints
    # ------------------------------------------------------------------

    @api.depends(
        "actual_start",
        "actual_end",
        "failure_datetime",
        "mms_machine_stopped",
        "mms_technician_count",
    )
    def _compute_execution_metrics(self):
        for request in self:
            duration = 0.0
            downtime = 0.0
            if request.actual_start and request.actual_end:
                duration = (
                    request.actual_end - request.actual_start
                ).total_seconds() / 3600
            downtime_start = request.failure_datetime or (
                request.mms_machine_stopped and request.actual_start
            )
            if downtime_start and request.actual_end:
                downtime = (request.actual_end - downtime_start).total_seconds() / 3600
            duration = max(duration, 0.0)
            request.work_duration_hours = duration
            request.labor_hours = duration * max(request.mms_technician_count, 1)
            request.downtime_hours = max(downtime, 0.0)

    @api.constrains("actual_start", "actual_end")
    def _check_actual_dates(self):
        for request in self:
            if (
                request.actual_start
                and request.actual_end
                and request.actual_end < request.actual_start
            ):
                raise ValidationError(
                    _("Actual end time cannot be earlier than actual start time.")
                )

    @api.constrains("failure_datetime", "actual_start", "actual_end")
    def _check_execution_dates_not_in_future(self):
        """Failure and execution times record what already happened.

        A future Actual End would also move the machine back to Operational
        with a future effective date. A few minutes of tolerance absorbs
        clock differences between the browser and the server.
        """
        limit = fields.Datetime.now() + timedelta(minutes=MMS_FUTURE_TOLERANCE_MINUTES)
        for request in self:
            for field_name in ("failure_datetime", "actual_start", "actual_end"):
                value = request[field_name]
                if value and value > limit:
                    raise ValidationError(
                        _(
                            "%(field)s on %(request)s cannot be in the future.",
                            field=self._fields[field_name]._description_string(self.env),
                            request=request.display_name,
                        )
                    )

    @api.constrains("failure_datetime", "actual_end")
    def _check_failure_resolution_dates(self):
        for request in self:
            if (
                request.failure_datetime
                and request.actual_end
                and request.actual_end < request.failure_datetime
            ):
                raise ValidationError(
                    _("Actual end time cannot be earlier than the reported failure.")
                )

    @api.constrains("mms_technician_count")
    def _check_technician_count(self):
        for request in self:
            if request.mms_technician_count < 1:
                raise ValidationError(_("At least one technician is required."))

    @api.constrains("equipment_id")
    def _check_machine_accepts_work(self):
        for request in self:
            if (
                request.equipment_id.is_mms_asset
                and request.equipment_id.mms_lifecycle_stage == "disposed"
            ):
                raise ValidationError(
                    _("%s is disposed and cannot receive maintenance requests.",
                      request.equipment_id.display_name)
                )

    def _mms_check_completion(self):
        """Machinery requests need execution data before they can be closed."""
        for request in self.filtered(
            lambda request: request.mms_is_machinery and request.stage_id.done
        ):
            missing = []
            if not request.actual_start:
                missing.append(self._fields["actual_start"]._description_string(self.env))
            if not request.actual_end:
                missing.append(self._fields["actual_end"]._description_string(self.env))
            if request.maintenance_type == "corrective" and not request.root_cause:
                missing.append(self._fields["root_cause"]._description_string(self.env))
            if request.equipment_id._mms_process_enforced():
                if (
                    request.mms_machine_stopped
                    and request.maintenance_type == "corrective"
                    and not request.mms_handback_at
                ):
                    missing.append(_("production's restart confirmation (Production Supervisor)"))
                if request.mms_spares_pending:
                    missing.append(_("the spares still waiting for Stores"))
            if missing:
                raise ValidationError(
                    _(
                        "Record %(fields)s on %(request)s before marking it done.",
                        fields=", ".join(missing),
                        request=request.display_name,
                    )
                )

    # ------------------------------------------------------------------
    # Machine lifecycle synchronisation
    # ------------------------------------------------------------------

    def _mms_sync_machine_lifecycle(self):
        """Move machines in or out of Under Maintenance from their work orders."""
        machines = self.equipment_id.filtered("is_mms_asset")
        for machine in machines.sudo():
            stopping = machine._mms_open_requests(stopping_only=True)
            if stopping and machine.mms_lifecycle_stage in ("operational", "standby"):
                trigger_request = (stopping & self.sudo())[:1] or stopping[:1]
                machine.mms_change_lifecycle_stage(
                    "under_maintenance",
                    _("Automatic: %s reported the machine stopped.",
                      trigger_request.display_name),
                    effective_date=trigger_request._mms_local_date(
                        trigger_request.failure_datetime
                    ),
                    trigger="automatic",
                    request=trigger_request,
                )
            elif (
                not stopping
                and machine.mms_lifecycle_stage == "under_maintenance"
                and machine.mms_auto_maintenance
            ):
                closing_request = self.sudo().filtered(
                    lambda request: request.equipment_id == machine
                )[:1]
                machine.mms_change_lifecycle_stage(
                    machine.mms_previous_stage or "operational",
                    _("Automatic: all machine-stopped requests are closed (last: %s).",
                      closing_request.display_name or _("n/a")),
                    effective_date=closing_request._mms_local_date(
                        closing_request.actual_end
                    ) if closing_request else None,
                    trigger="automatic",
                    request=closing_request,
                )

    def _mms_local_date(self, value):
        """Date of a UTC datetime in the user's timezone (today if empty)."""
        if not value:
            return fields.Date.context_today(self)
        return fields.Datetime.context_timestamp(self, value).date()

    # ------------------------------------------------------------------
    # ORM overrides
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        for values in vals_list:
            if values.get("schedule_date"):
                values.setdefault("mms_original_schedule_date", values["schedule_date"])
        requests = super().create(vals_list)
        requests._mms_check_completion()
        machinery = requests.filtered("mms_is_machinery")
        # Timeline first, so "opened" comes before any automatic stage move.
        for request in machinery:
            request._mms_timeline_opened()
        machinery._mms_sync_machine_lifecycle()
        return requests

    def _mms_timeline(self, summary, details=False, system=False):
        self.ensure_one()
        self.env["mms.lifecycle.event"].mms_record(
            self.equipment_id, "work_order", summary,
            details=details, request=self, system=system,
        )

    def _mms_timeline_opened(self):
        if self.it_maintenance_plan_id:
            self._mms_timeline(
                _("Preventive work order generated: %s", self.name),
                details=self.it_maintenance_plan_id.display_name,
                system=True,
            )
            return
        summary = (
            _("Breakdown reported, machine stopped: %s", self.name)
            if self.mms_machine_stopped
            else _("Work order opened: %s", self.name)
        )
        self._mms_timeline(summary)

    def write(self, values):
        schedule_changing = "schedule_date" in values
        if schedule_changing and values.get("schedule_date"):
            self._mms_check_pm_deferral(fields.Datetime.to_datetime(values["schedule_date"]))
        old_schedules = {request.id: request.schedule_date for request in self}
        was_done = {request.id: request.stage_id.done for request in self}
        had_end = {request.id: bool(request.actual_end) for request in self}

        result = super().write(values)

        if values.get("actual_end"):
            for request in self.filtered(lambda r: r.mms_needs_handback and not had_end.get(r.id)):
                request._mms_ask_restart_confirmation()

        if "stage_id" in values:
            self._mms_check_completion()
        if schedule_changing:
            for request in self:
                old = old_schedules.get(request.id)
                if old and request.schedule_date and old != request.schedule_date:
                    request._mms_register_reschedule(old)
        if any(
            key in values
            for key in ("stage_id", "archive", "mms_machine_stopped", "equipment_id")
        ):
            self.filtered("mms_is_machinery")._mms_sync_machine_lifecycle()
        for request in self:
            if request.stage_id.done and not was_done.get(request.id):
                if request.mms_is_machinery:
                    request._mms_timeline(
                        _("Work order completed: %s", request.name),
                        details=request.root_cause or False,
                    )
                request.sudo().it_maintenance_plan_id._mms_on_request_done(request)
        return result

    def _mms_register_reschedule(self, old_schedule):
        self.ensure_one()
        reason = self.env.context.get("mms_reschedule_reason")
        self.sudo().write(
            {
                "mms_reschedule_count": self.mms_reschedule_count + 1,
                "mms_last_reschedule_reason": reason or False,
                "mms_original_schedule_date": self.mms_original_schedule_date
                or old_schedule,
                "mms_reminder_sent": False,
                "it_overdue_notified": False,
            }
        )
        body = _(
            "Rescheduled from %(old)s to %(new)s.",
            old=format_datetime(self.env, old_schedule),
            new=format_datetime(self.env, self.schedule_date),
        )
        if reason:
            body = Markup("%s<br/>%s %s") % (body, _("Reason:"), reason)
        self.message_post(body=body)
        if self.mms_is_machinery:
            self._mms_timeline(
                _("Work order rescheduled: %s", self.name),
                details=_(
                    "From %(old)s to %(new)s. %(reason)s",
                    old=format_datetime(self.env, old_schedule),
                    new=format_datetime(self.env, self.schedule_date),
                    reason=reason or "",
                ),
            )

    # ------------------------------------------------------------------
    # Notifications
    # ------------------------------------------------------------------

    def _mms_team_partners(self):
        self.ensure_one()
        return (
            self.maintenance_team_id.member_ids.partner_id | self.user_id.partner_id
        )

    def _mms_notify_team(self, subject, intro):
        """Post a message on the request that notifies the team (inbox/email)."""
        for request in self:
            partners = request._mms_team_partners()
            if not partners:
                continue
            body = Markup(
                "<p>%s</p><ul>"
                "<li><b>%s</b> %s</li>"
                "<li><b>%s</b> %s</li>"
                "<li><b>%s</b> %s</li>"
                "<li><b>%s</b> %s</li>"
                "</ul>"
            ) % (
                intro,
                _("Machine:"),
                request.equipment_id.display_name or "-",
                _("Machine group:"),
                request.mms_machine_group_id.display_name or "-",
                _("Scheduled:"),
                format_datetime(request.env, request.schedule_date) if request.schedule_date else "-",
                _("Technician:"),
                request.user_id.display_name or "-",
            )
            request.message_post(
                body=body,
                subject=subject,
                partner_ids=partners.ids,
                message_type="comment",
                subtype_xmlid="mail.mt_comment",
            )

    @api.model
    def _cron_send_upcoming_reminders(self):
        """Remind the maintenance team before scheduled machinery work."""
        now = fields.Datetime.now()
        requests = self.search(
            [
                ("mms_is_machinery", "=", True),
                ("stage_id.done", "=", False),
                ("archive", "=", False),
                ("mms_reminder_sent", "=", False),
                ("schedule_date", ">=", now),
                ("schedule_date", "<=", now + timedelta(days=30)),
            ]
        )
        reminded = self.browse()
        for request in requests:
            days = request.maintenance_team_id.mms_reminder_days
            if days <= 0 or request.schedule_date > now + timedelta(days=days):
                continue
            request._mms_notify_team(
                _("Upcoming maintenance: %s", request.name),
                escape(_("Scheduled machinery maintenance is coming up.")),
            )
            reminded |= request
        reminded.write({"mms_reminder_sent": True})
        _logger.info("MMS reminders: %s upcoming request(s) notified", len(reminded))
        return len(reminded)

    @api.model
    def _cron_notify_overdue_requests(self):
        """Escalate overdue machinery work to managers and the team."""
        managers = self.env.ref(
            "it_maintenance.group_it_maintenance_manager"
        ).all_user_ids.filtered(lambda user: user.active and not user.share)
        requests = self.search(
            self._mms_overdue_domain()
            + [
                ("mms_is_machinery", "=", True),
                ("it_overdue_notified", "=", False),
            ]
        )
        notified = self.browse()
        for request in requests:
            recipients = managers.filtered(
                lambda user: request.company_id in user.company_ids
            )
            for manager in recipients:
                request.activity_schedule(
                    "mail.mail_activity_data_todo",
                    date_deadline=fields.Date.context_today(request),
                    summary=_("Overdue maintenance: %s", request.display_name),
                    user_id=manager.id,
                )
            request._mms_notify_team(
                _("Overdue maintenance: %s", request.name),
                escape(_("This machinery maintenance is overdue. Complete or "
                         "reschedule it with a reason.")),
            )
            notified |= request
        notified.write({"it_overdue_notified": True})
        _logger.info("MMS overdue: %s request(s) escalated", len(notified))
        return len(notified)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_mms_open_reschedule_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Reschedule Maintenance"),
            "res_model": "mms.request.reschedule.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_request_id": self.id},
        }

    # ------------------------------------------------------------------
    # Response, restart confirmation, PM deferral, SLA escalation
    # ------------------------------------------------------------------

    def _mms_role_users(self, xmlids):
        from .mms_roles import mms_group_users

        groups = self.env["res.groups"]
        for xmlid in xmlids:
            groups |= self.env.ref(xmlid)
        users = self.env["res.users"]
        for group in groups:
            users |= mms_group_users(self.env, group)
        return users

    def _mms_check_pm_deferral(self, new_schedule):
        if self.env.su or self.env.user.has_group("it_maintenance.group_it_maintenance_manager"):
            return
        for request in self:
            if (
                request.it_maintenance_plan_id
                and request.mms_plan_due_date
                and request.equipment_id.mms_criticality in ("high", "critical")
                and new_schedule
                and new_schedule.date() > request.mms_plan_due_date + timedelta(days=MMS_PM_DEFERRAL_DAYS)
            ):
                raise AccessError(
                    _(
                        "%(request)s is preventive work on a %(criticality)s machine. Deferring it "
                        "more than %(days)s days past its due date (%(due)s) needs the Maintenance Manager.",
                        request=request.display_name,
                        criticality=request.equipment_id.mms_criticality,
                        days=MMS_PM_DEFERRAL_DAYS,
                        due=request.mms_plan_due_date,
                    )
                )

    def action_mms_acknowledge(self):
        if not self.env.su and not self.env.user.has_group("it_maintenance.group_it_maintenance_technician"):
            raise AccessError(_("A maintenance technician acknowledges the work order."))
        for request in self:
            if request.mms_acknowledged_at:
                continue
            values = {"mms_acknowledged_at": fields.Datetime.now(), "mms_acknowledged_by_id": self.env.user.id}
            if not request.user_id:
                values["user_id"] = self.env.user.id
            request.sudo().write(values)
            request._mms_timeline(
                _("Acknowledged by technician: %s", request.name),
                details=_("%.1f hours after it was reported", request.mms_ack_hours),
            )
        return True

    def _mms_ask_restart_confirmation(self):
        self.ensure_one()
        supervisors = self._mms_role_users(("it_maintenance.group_mms_prod_supervisor",))
        for user in supervisors:
            self.sudo().activity_schedule(
                act_type_xmlid="mail.mail_activity_data_todo",
                summary=_("Confirm restart of %s", self.equipment_id.name),
                note=_("Repair finished on %s. Run a trial and confirm the machine can restart.", self.name),
                user_id=user.id,
            )
        self._mms_timeline(
            _("Repair finished, waiting for production to confirm restart"), system=True
        )
        self.env["mms.lifecycle.event"].mms_record(
            self.equipment_id, "handoff", _("Next step: Confirm Restart"),
            request=self, system=True, assigned_users=supervisors,
        )

    def action_mms_confirm_restart(self):
        allowed = any(self.env.user.has_group(xmlid) for xmlid in MMS_RESTART_GROUPS)
        if not self.env.su and not allowed:
            raise AccessError(_("Production (Supervisor or Head) confirms the machine can restart."))
        done_stage = self.env["maintenance.stage"].search([("done", "=", True)], limit=1)
        for request in self:
            if not request.mms_machine_stopped:
                raise UserError(_("%s did not stop the machine; no restart to confirm.", request.name))
            if not request.actual_end:
                raise UserError(_("Maintenance has not finished the repair yet (no Actual End)."))
            request.sudo().write(
                {"mms_handback_by_id": self.env.user.id, "mms_handback_at": fields.Datetime.now()}
            )
            request._mms_timeline(
                _("Restart confirmed by production: %s", request.name),
                details=request.mms_handback_note or False,
            )
            todo = self.env.ref("mail.mail_activity_data_todo")
            prefix = _("Confirm restart")
            request.sudo().activity_ids.filtered(
                lambda a: a.activity_type_id == todo and (a.summary or "").startswith(prefix)
            ).action_feedback(feedback=_("Restart confirmed"))
            if not request.stage_id.done and done_stage:
                # Closing returns the machine to production automatically.
                request.sudo().write({"stage_id": done_stage.id})
        return True

    @api.model
    def _cron_mms_sla_escalation(self):
        """Escalate breakdowns whose response or restore target has passed."""
        now = fields.Datetime.now()
        open_domain = [
            ("mms_is_machinery", "=", True),
            ("maintenance_type", "=", "corrective"),
            ("stage_id.done", "=", False),
            ("archive", "=", False),
        ]
        late_response = self.sudo().search(
            open_domain
            + [
                ("mms_escalation_level", "<", 1),
                ("mms_acknowledged_at", "=", False),
                ("mms_response_deadline", "<", now),
            ]
        )
        late_restore = self.sudo().search(
            open_domain + [("mms_escalation_level", "<", 2), ("mms_restore_deadline", "<", now)]
        )
        managers = self._mms_role_users(("it_maintenance.group_it_maintenance_manager",))
        plant_heads = self._mms_role_users(("it_maintenance.group_mms_plant_head",))
        late_ack_text = _("not acknowledged in time")
        late_fix_text = _("not restored in time")
        for request, level, users, what in [
            *((r, 1, managers, late_ack_text) for r in late_response - late_restore),
            *((r, 2, plant_heads | managers, late_fix_text) for r in late_restore),
        ]:
            for user in users:
                request.activity_schedule(
                    act_type_xmlid="mail.mail_activity_data_todo",
                    summary=_("Escalation: %(request)s %(what)s", request=request.name, what=what),
                    user_id=user.id,
                )
            request.write({"mms_escalation_level": level})
            request.message_post(body=_("SLA escalation level %(level)s: %(what)s.", level=level, what=what))
            self.env["mms.lifecycle.event"].mms_record(
                request.equipment_id, "sla",
                _("SLA escalation %(level)s: %(request)s %(what)s", level=level, request=request.name, what=what),
                request=request, system=True, assigned_users=users,
            )
        return len(late_response | late_restore)
