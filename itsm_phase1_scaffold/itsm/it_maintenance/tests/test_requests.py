from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import MMSCommon


@tagged("post_install", "-at_install")
class TestMMSRequests(MMSCommon):

    def test_request_execution_metrics_and_invalid_order(self):
        request = self.open_request(
            self.equipment,
            stopped=False,
            failure_datetime=datetime(2026, 1, 2, 8, 0, 0),
            actual_start=datetime(2026, 1, 2, 9, 0, 0),
            actual_end=datetime(2026, 1, 2, 11, 30, 0),
            mms_technician_count=2,
        )
        self.assertEqual(request.work_duration_hours, 2.5)
        self.assertEqual(request.labor_hours, 5.0)
        self.assertEqual(request.downtime_hours, 3.5)
        with self.assertRaises(ValidationError):
            request.write({"actual_end": datetime(2026, 1, 2, 7, 0, 0)})

    def test_stopped_preventive_work_counts_downtime(self):
        request = self.open_request(
            self.equipment,
            maintenance_type="preventive",
            actual_start=datetime(2026, 1, 2, 9, 0, 0),
            actual_end=datetime(2026, 1, 2, 10, 0, 0),
        )
        self.assertEqual(request.downtime_hours, 1.0)

    def test_completion_requires_execution_data(self):
        request = self.open_request(self.equipment, stopped=False)
        with self.assertRaisesRegex(ValidationError, "Actual Start"):
            request.stage_id = self.done_stage

    def test_upcoming_reminder_notifies_team_once(self):
        request = self.open_request(
            self.equipment,
            stopped=False,
            schedule_date=fields.Datetime.now() + timedelta(days=1),
        )
        sent = self.Request._cron_send_upcoming_reminders()
        self.assertEqual(sent, 1)
        self.assertTrue(request.mms_reminder_sent)
        message = request.message_ids.filtered(lambda m: "Upcoming maintenance" in (m.subject or ""))
        self.assertIn(self.technician.partner_id, message.partner_ids)
        self.assertEqual(self.Request._cron_send_upcoming_reminders(), 0)

    def test_reminder_respects_team_lead_time(self):
        request = self.open_request(
            self.equipment,
            stopped=False,
            schedule_date=fields.Datetime.now() + timedelta(days=5),
        )
        self.Request._cron_send_upcoming_reminders()
        self.assertFalse(request.mms_reminder_sent)

    def test_overdue_escalation_repeats_after_reschedule(self):
        """Regression: rescheduled work was never escalated again."""
        request = self.open_request(
            self.equipment,
            stopped=False,
            schedule_date=fields.Datetime.now() - timedelta(days=2),
        )
        self.assertGreaterEqual(self.Request._cron_notify_overdue_requests(), 1)
        self.assertTrue(request.it_overdue_notified)
        manager_activities = request.activity_ids.filtered(
            lambda activity: activity.user_id == self.manager
        )
        self.assertTrue(manager_activities)

        request.with_context(mms_reschedule_reason="Parts delayed").write(
            {"schedule_date": fields.Datetime.now() - timedelta(hours=3)}
        )
        self.assertFalse(request.it_overdue_notified)
        self.Request._cron_notify_overdue_requests()
        self.assertTrue(request.it_overdue_notified)

    def test_technician_sees_all_machinery_requests(self):
        request = self.open_request(self.equipment, stopped=False)
        visible = self.Request.with_user(self.technician).search(
            [("mms_is_machinery", "=", True)]
        )
        self.assertIn(request, visible)
