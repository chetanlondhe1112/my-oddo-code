import logging
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from .maintenance_equipment import MMS_PM_ELIGIBLE_STAGES

_logger = logging.getLogger(__name__)

FREQUENCY_INTERVALS = [
    ("day", "Daily"),
    ("week", "Weekly"),
    ("month", "Monthly"),
    ("quarter", "Quarterly"),
    ("year", "Yearly"),
]

# Generated work orders start at this local hour of the technician's timezone.
MMS_DEFAULT_START_HOUR = 8


class MMSPreventiveMaintenancePlan(models.Model):
    _name = "it.maintenance.plan"
    _description = "Machinery Preventive Maintenance Plan"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "next_maintenance_date, name, id"
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    target_type = fields.Selection(
        [("equipment", "Single Machine"), ("group", "Machine Group")],
        string="Applies To",
        default="equipment",
        required=True,
        tracking=True,
    )
    equipment_id = fields.Many2one(
        "maintenance.equipment",
        string="Machine",
        domain="[('is_mms_asset', '=', True)]",
        check_company=True,
        ondelete="restrict",
        index=True,
        tracking=True,
    )
    machine_group_id = fields.Many2one(
        "mms.machine.group",
        string="Machine Group",
        check_company=True,
        ondelete="restrict",
        index=True,
        tracking=True,
    )
    maintenance_team_id = fields.Many2one(
        "maintenance.team",
        string="Maintenance Team",
        check_company=True,
        tracking=True,
    )
    technician_id = fields.Many2one(
        "res.users",
        string="Technician",
        domain="[('share', '=', False)]",
        tracking=True,
    )
    priority = fields.Selection(
        [("0", "Very Low"), ("1", "Low"), ("2", "Normal"), ("3", "High")],
        default="1",
        required=True,
    )
    frequency_interval = fields.Integer(default=1, required=True, tracking=True)
    frequency_unit = fields.Selection(
        FREQUENCY_INTERVALS,
        default="month",
        required=True,
        tracking=True,
    )
    schedule_basis = fields.Selection(
        [
            ("fixed", "Fixed Calendar"),
            ("completion", "After Completion"),
        ],
        default="fixed",
        required=True,
        tracking=True,
        help="Fixed Calendar: due dates follow the calendar (every 1st of the "
        "month) whatever happens to earlier work orders.\n"
        "After Completion: the next due date is counted from the date the "
        "previous work order was completed, and no new work order is created "
        "while one is still open.",
    )
    lead_days = fields.Integer(
        string="Create Days Before Due",
        default=0,
        help="Create the work order this many days before the due date so the "
        "team can prepare parts and production can plan the stoppage.",
    )
    duration_hours = fields.Float(
        string="Planned Duration (Hours)",
        default=1.0,
    )
    next_maintenance_date = fields.Date(
        string="Next Due Date",
        default=fields.Date.context_today,
        tracking=True,
        index=True,
        copy=False,
    )
    end_date = fields.Date(string="End Date", tracking=True)
    last_generated_date = fields.Date(readonly=True, copy=False)
    instructions = fields.Html()
    request_ids = fields.One2many(
        "maintenance.request",
        "it_maintenance_plan_id",
        string="Generated Requests",
        readonly=True,
    )
    request_count = fields.Integer(
        compute="_compute_request_count",
        string="Request Count",
    )
    open_request_count = fields.Integer(
        compute="_compute_request_count",
        string="Open Requests",
    )
    target_equipment_count = fields.Integer(
        compute="_compute_target_equipment_count",
        string="Machines Covered",
    )

    # ------------------------------------------------------------------
    # Computes and constraints
    # ------------------------------------------------------------------

    @api.depends("request_ids", "request_ids.stage_id", "request_ids.archive")
    def _compute_request_count(self):
        for plan in self:
            plan.request_count = len(plan.request_ids)
            plan.open_request_count = len(
                plan.request_ids.filtered(
                    lambda request: not request.stage_id.done and not request.archive
                )
            )

    @api.depends("target_type", "equipment_id", "machine_group_id.equipment_ids")
    def _compute_target_equipment_count(self):
        for plan in self:
            plan.target_equipment_count = len(
                plan._get_target_equipment(eligible_only=False)
            )

    @api.onchange("target_type")
    def _onchange_target_type(self):
        if self.target_type == "equipment":
            self.machine_group_id = False
        else:
            self.equipment_id = False
            self.schedule_basis = "fixed"

    @api.onchange("machine_group_id", "equipment_id")
    def _onchange_target_defaults(self):
        source = self.machine_group_id or self.equipment_id.mms_machine_group_id
        if not self.maintenance_team_id:
            self.maintenance_team_id = (
                source.maintenance_team_id or self.equipment_id.maintenance_team_id
            )
        if not self.technician_id:
            self.technician_id = (
                source.technician_user_id or self.equipment_id.technician_user_id
            )

    @api.constrains("frequency_interval", "frequency_unit")
    def _check_frequency(self):
        for plan in self:
            if plan.frequency_interval < 1:
                raise ValidationError(
                    _("The maintenance frequency must be at least one interval.")
                )

    @api.constrains("target_type", "equipment_id", "machine_group_id", "schedule_basis")
    def _check_target(self):
        for plan in self:
            if plan.target_type == "equipment":
                if not plan.equipment_id:
                    raise ValidationError(_("Select the machine this plan applies to."))
                if not plan.equipment_id.is_mms_asset:
                    raise ValidationError(
                        _("Preventive maintenance plans can only target registered machinery.")
                    )
            else:
                if not plan.machine_group_id:
                    raise ValidationError(
                        _("Select the machine group this plan applies to.")
                    )
                if plan.schedule_basis == "completion":
                    raise ValidationError(
                        _("Machine-group plans must use a fixed calendar schedule.")
                    )

    @api.constrains("lead_days", "duration_hours")
    def _check_lead_and_duration(self):
        for plan in self:
            if plan.lead_days < 0:
                raise ValidationError(_("Lead days cannot be negative."))
            if plan.duration_hours <= 0:
                raise ValidationError(_("The planned duration must be positive."))

    @api.constrains("next_maintenance_date", "end_date", "active")
    def _check_end_date(self):
        for plan in self:
            if not plan.active:
                continue
            if not plan.next_maintenance_date:
                raise ValidationError(
                    _("An active plan needs a next due date.")
                )
            if plan.end_date and plan.next_maintenance_date > plan.end_date:
                raise ValidationError(
                    _("The next maintenance date cannot be after the plan end date.")
                )

    # ------------------------------------------------------------------
    # Scheduling helpers
    # ------------------------------------------------------------------

    def _next_date_after(self, maintenance_date):
        self.ensure_one()
        interval_key = {
            "day": "days",
            "week": "weeks",
            "month": "months",
            "quarter": "months",
            "year": "years",
        }[self.frequency_unit]
        interval = self.frequency_interval
        if self.frequency_unit == "quarter":
            interval *= 3
        return maintenance_date + relativedelta(**{interval_key: interval})

    def _get_target_equipment(self, eligible_only=True):
        self.ensure_one()
        if self.target_type == "group":
            machines = self.machine_group_id.equipment_ids
        else:
            machines = self.equipment_id
        machines = machines.filtered(
            lambda machine: machine.is_mms_asset and machine.active
        )
        if eligible_only:
            machines = machines.filtered(
                lambda machine: machine.mms_lifecycle_stage in MMS_PM_ELIGIBLE_STAGES
            )
        return machines

    def _get_open_requests(self):
        self.ensure_one()
        return self.request_ids.filtered(
            lambda request: not request.stage_id.done and not request.archive
        )

    def _schedule_datetime(self, due_date, technician=None):
        """Due date at 08:00 in the technician's timezone, stored as UTC."""
        tz_name = (technician or self.technician_id or self.env.user).tz or "UTC"
        local = pytz.timezone(tz_name).localize(
            datetime.combine(due_date, time(hour=MMS_DEFAULT_START_HOUR))
        )
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    def _prepare_request_values(self, machine, due_date):
        self.ensure_one()
        group = machine.mms_machine_group_id
        team = (
            self.maintenance_team_id
            or group.maintenance_team_id
            or machine.maintenance_team_id
        )
        technician = (
            self.technician_id or group.technician_user_id or machine.technician_user_id
        )
        start = self._schedule_datetime(due_date, technician)
        values = {
            "name": _(
                "%(plan)s - %(machine)s",
                plan=self.name,
                machine=machine.name,
            ),
            "company_id": machine.company_id.id or self.company_id.id,
            "equipment_id": machine.id,
            "user_id": technician.id,
            "maintenance_type": "preventive",
            "priority": self.priority,
            "schedule_date": start,
            "schedule_end": start + timedelta(hours=self.duration_hours or 1.0),
            "description": self.instructions,
            "it_maintenance_plan_id": self.id,
            "mms_plan_due_date": due_date,
        }
        if team:
            values["maintenance_team_id"] = team.id
        return values

    def _apply_schedule_values(self, values):
        """Write scheduling values; finish the plan once it passes its end date."""
        self.ensure_one()
        next_date = values.get("next_maintenance_date")
        if self.end_date and next_date and next_date > self.end_date:
            values.update({"active": False, "next_maintenance_date": False})
            self.message_post(body=_("Plan completed: its end date has been reached."))
        self.write(values)

    def _generate_due_occurrence(self, today):
        """Create the work orders for the plan's current due date.

        Returns the created maintenance.request records.
        """
        self.ensure_one()
        Request = self.env["maintenance.request"]
        due_date = self.next_maintenance_date
        if not due_date:
            return Request

        if self.schedule_basis == "completion" and self._get_open_requests():
            # Wait: the next due date is counted from this request's completion.
            return Request

        all_targets = self._get_target_equipment(eligible_only=False)
        targets = all_targets.filtered(
            lambda machine: machine.mms_lifecycle_stage in MMS_PM_ELIGIBLE_STAGES
        )
        already_created = Request.search(
            [
                ("it_maintenance_plan_id", "=", self.id),
                ("mms_plan_due_date", "=", due_date),
            ]
        ).equipment_id
        to_create = targets - already_created
        requests = (
            Request.create(
                [self._prepare_request_values(machine, due_date) for machine in to_create]
            )
            if to_create
            else Request
        )

        notes = []
        if requests:
            notes.append(
                _(
                    "Generated %(count)s preventive request(s) due %(date)s: %(machines)s",
                    count=len(requests),
                    date=due_date,
                    machines=", ".join(requests.equipment_id.mapped("name")),
                )
            )
        skipped = all_targets - targets
        if skipped:
            notes.append(
                _(
                    "Skipped machines that are not in service: %s",
                    ", ".join(
                        f"{machine.name} ({machine._mms_stage_label(machine.mms_lifecycle_stage)})"
                        for machine in skipped
                    ),
                )
            )

        values = {"last_generated_date": due_date if requests else self.last_generated_date}
        if self.schedule_basis == "completion" and requests:
            # The due date stays until the request is completed; see
            # maintenance.request._mms_on_plan_request_done().
            pass
        else:
            next_date = self._next_date_after(due_date)
            merged = 0
            while next_date < today:
                next_date = self._next_date_after(next_date)
                merged += 1
            if merged:
                notes.append(
                    _(
                        "%s further missed occurrence(s) were covered by this "
                        "catch-up request instead of creating a backlog.",
                        merged,
                    )
                )
            values["next_maintenance_date"] = next_date
        self._apply_schedule_values(values)

        if notes:
            self.message_post(body=Markup("<br/>").join(notes))
        _logger.info(
            "MMS scheduler: plan %s [id=%s] due %s -> %s request(s), next due %s",
            self.name,
            self.id,
            due_date,
            len(requests),
            self.next_maintenance_date,
        )
        return requests

    def _mms_on_request_done(self, request):
        """After-completion plans: count the next due date from completion."""
        for plan in self.filtered(
            lambda plan: plan.active and plan.schedule_basis == "completion"
        ):
            completed_on = request.close_date or fields.Date.context_today(plan)
            next_date = plan._next_date_after(completed_on)
            plan._apply_schedule_values({"next_maintenance_date": next_date})
            plan.message_post(
                body=_(
                    "%(request)s completed on %(done)s; next due date is %(next)s.",
                    request=request.display_name,
                    done=completed_on,
                    next=plan.next_maintenance_date or _("none (plan ended)"),
                )
            )

    def _mms_shift_series(self, new_date):
        """Move a fixed plan's future occurrences to follow a rescheduled one."""
        for plan in self.filtered(
            lambda plan: plan.active and plan.schedule_basis == "fixed"
        ):
            plan._apply_schedule_values(
                {"next_maintenance_date": plan._next_date_after(new_date)}
            )
            plan.message_post(
                body=_(
                    "Schedule shifted after a reschedule to %(date)s; next due "
                    "date is %(next)s.",
                    date=new_date,
                    next=plan.next_maintenance_date or _("none (plan ended)"),
                )
            )

    # ------------------------------------------------------------------
    # Scheduled action and buttons
    # ------------------------------------------------------------------

    @api.model
    def _cron_generate_due_requests(self, today=None):
        today = fields.Date.to_date(today) if today else fields.Date.context_today(self)
        plans = self.search(
            [("active", "=", True), ("next_maintenance_date", "!=", False)],
            order="next_maintenance_date, id",
        )
        created = self.env["maintenance.request"]
        for plan in plans:
            if plan.next_maintenance_date - timedelta(days=plan.lead_days) > today:
                continue
            try:
                with self.env.cr.savepoint():
                    created |= plan._generate_due_occurrence(today)
            except Exception as error:  # one bad plan must not block the others
                self.env.invalidate_all()
                _logger.exception(
                    "MMS scheduler: generation failed for plan %s [id=%s]",
                    plan.name,
                    plan.id,
                )
                plan.message_post(
                    body=_("Automatic request generation failed: %s", error)
                )
        return len(created)

    def action_generate_now(self):
        """Generate the next due occurrence immediately (demo / manual run)."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        if (
            not self.next_maintenance_date
            or self.next_maintenance_date - timedelta(days=self.lead_days) > today
        ):
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "type": "warning",
                    "message": _(
                        "Not due yet: the next occurrence is due %(due)s and is "
                        "generated %(lead)s day(s) before.",
                        due=self.next_maintenance_date or _("never (no date)"),
                        lead=self.lead_days,
                    ),
                },
            }
        requests = self._generate_due_occurrence(today)
        if not requests:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "type": "warning",
                    "message": _(
                        "No request was created: the machines are not in "
                        "service, the occurrence already exists, or an "
                        "after-completion request is still open."
                    ),
                },
            }
        return self.action_view_requests()

    def action_view_requests(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "it_maintenance.maintenance_request_action_it_maintenance"
        )
        action["domain"] = [("it_maintenance_plan_id", "=", self.id)]
        action["context"] = {}
        return action
