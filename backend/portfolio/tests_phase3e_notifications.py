"""
Phase 3e tests: submission completeness rules, auto-acknowledgements,
idempotency, kill switch, privacy, digest batching, and API endpoints.

Uses purely synthetic data.
"""
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from portfolio.completeness_rules import check_msme_report, check_work_order_pack
from portfolio.models import (
    AdminNotification,
    BusinessGrowthExpert,
    EmailSendLog,
    MSME,
    MSMEReport,
    NotificationSettings,
    SubmissionCheck,
    WorkOrder,
    WorkOrderSubmission,
)
from portfolio.submission_notifications import process_submission


class CompletenessRulesTests(TestCase):
    def setUp(self):
        self.bge = BusinessGrowthExpert.objects.create(
            name='Synthetic Expert One',
            bge_code='BGE-3E-01',
            email='bge3e@example.test',
            phone='+256700000901',
            status='active',
        )
        self.msme = MSME.objects.create(
            business_name='Synthetic Grain Millers',
            msme_code='MSME-3E-01',
            owner_name='Synthetic Owner',
            phone='+256700999888',
            assigned_bge=self.bge,
        )
        self.wo = WorkOrder.objects.create(
            work_order_number='WO-3E-001',
            bge=self.bge,
            issue_date=date(2026, 11, 1),
            start_date=date(2026, 11, 1),
            end_date=date(2026, 11, 30),
            status='signed',
            bge_signed_date=date(2026, 11, 2),
            rate_per_day=Decimal('250000.00'),
            max_days=5,
        )

    def _complete_report(self, **overrides):
        defaults = dict(
            msme=self.msme,
            bge=self.bge,
            visit_date=date(2026, 11, 10),
            visit_type='one_on_one',
            status='submitted',
            support_provided='Delivered full cashbook coaching and inventory tracking guidance.',
            recommendations='Adopt weekly cash reconciliation and separate household expenses.',
            action_plan='Owner will record daily sales in ledger book starting Monday.',
            next_steps='Review two weeks of sales entries on next visit.',
            visit_latitude=Decimal('2.772400'),
            visit_longitude=Decimal('32.288100'),
            revenue_ugx=Decimal('45000000.00'),
            records_sighted=True,
            employees_ft_male=3,
            employees_ft_female=2,
            employees_pt_male=1,
            employees_pt_female=1,
        )
        defaults.update(overrides)
        return MSMEReport.objects.create(**defaults)

    def test_complete_report_all_ok(self):
        report = self._complete_report()
        overall, items = check_msme_report(report)
        self.assertEqual(overall, SubmissionCheck.STATUS_COMPLETE)
        self.assertTrue(all(it['status'] == 'ok' for it in items))

    def test_incomplete_report_missing_narratives_future_date_and_employees(self):
        future_date = timezone.localdate() + timedelta(days=5)
        report = self._complete_report(
            support_provided='Too short',
            recommendations='',
            visit_date=future_date,
            employees_ft_male=None,
        )
        overall, items = check_msme_report(report)
        self.assertEqual(overall, SubmissionCheck.STATUS_INCOMPLETE)
        by_item = {it['item']: it['status'] for it in items}
        self.assertEqual(by_item['support_provided'], 'missing')
        self.assertEqual(by_item['recommendations'], 'missing')
        self.assertEqual(by_item['visit_date'], 'missing')
        self.assertEqual(by_item['employee_counts'], 'missing')

    def test_warnings_gps_records_sighted_and_wo_period(self):
        report = self._complete_report(
            visit_latitude=None,
            visit_longitude=None,
            revenue_ugx=Decimal('12000000.00'),
            records_sighted=None,
            visit_date=date(2026, 10, 5),  # outside Nov 1-30 WO
        )
        overall, items = check_msme_report(report)
        self.assertEqual(overall, SubmissionCheck.STATUS_COMPLETE_WITH_WARNINGS)
        by_item = {it['item']: it for it in items}
        self.assertEqual(by_item['gps']['status'], 'warning')
        self.assertEqual(by_item['gps']['message'], 'GPS missing')
        self.assertEqual(by_item['records_sighted']['status'], 'warning')
        self.assertEqual(by_item['work_order_period']['status'], 'warning')
        self.assertEqual(by_item['work_order_period']['message'], 'visit outside work order period')

    def test_work_order_pack_warnings_and_complete(self):
        # Empty WO -> warnings only (never INCOMPLETE in Phase 3e)
        overall, items = check_work_order_pack(self.wo)
        self.assertEqual(overall, SubmissionCheck.STATUS_COMPLETE_WITH_WARNINGS)
        by_item = {it['item']: it['status'] for it in items}
        self.assertEqual(by_item['signed_work_order_pdf'], 'warning')
        self.assertEqual(by_item['timesheet'], 'warning')
        self.assertEqual(by_item['invoice'], 'warning')
        self.assertEqual(by_item['supporting_reports'], 'warning')

        # Populate signed PDF, timesheet, invoice, and a submitted report in period
        self.wo.signed_pdf_data = b'%PDF-1.4 FAKE'
        self.wo.save(update_fields=['signed_pdf_data'])
        WorkOrderSubmission.objects.create(
            work_order=self.wo,
            bge=self.bge,
            timesheet_data=b'PK\x03\x04TS',
            timesheet_filename='ts.xlsx',
            invoice_data=b'PK\x03\x04INV',
            invoice_filename='inv.xlsx',
        )
        self._complete_report(visit_date=date(2026, 11, 15))

        overall2, items2 = check_work_order_pack(self.wo)
        self.assertEqual(overall2, SubmissionCheck.STATUS_COMPLETE)
        self.assertTrue(all(it['status'] == 'ok' for it in items2))


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    NOTIFICATIONS_ENABLED=True,
    MESSAGE_CARRIER_API_KEY='',
)
class NotificationFlowIdempotencyKillSwitchTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_3e', email='coord3e@example.test', password='TestPassword123!'
        )
        self.bge_user = User.objects.create_user(
            username='bge_3e', email='bge3e@example.test', password='TestPassword123!'
        )
        self.bge = BusinessGrowthExpert.objects.create(
            user=self.bge_user,
            name='Synthetic Expert Two',
            bge_code='BGE-3E-02',
            email='bge3e@example.test',
            phone='+256700000902',
            status='active',
        )
        self.msme = MSME.objects.create(
            business_name='Synthetic Dairy Co-op',
            msme_code='MSME-3E-02',
            owner_name='Synthetic Owner',
            phone='+256777123456',
            assigned_bge=self.bge,
        )
        WorkOrder.objects.create(
            work_order_number='WO-3E-002',
            bge=self.bge,
            issue_date=date(2026, 11, 1),
            start_date=date(2026, 11, 1),
            end_date=date(2026, 11, 30),
            status='signed',
            bge_signed_date=date(2026, 11, 2),
        )

    def _make_report(self, complete=False):
        return MSMEReport.objects.create(
            msme=self.msme,
            bge=self.bge,
            visit_date=date(2026, 11, 12),
            visit_type='one_on_one',
            status='submitted',
            support_provided='Detailed coaching on milk chilling and hygiene standards.' if complete else '',
            recommendations='Introduce daily temperature logs for all chilling tanks.' if complete else '',
            action_plan='Manager will procure two calibrated thermometers this week.' if complete else '',
            next_steps='Verify temperature logs during follow-up visit.' if complete else '',
            visit_latitude=Decimal('2.770000'),
            visit_longitude=Decimal('32.290000'),
            revenue_ugx=Decimal('98765432.00'),
            records_sighted=True,
            employees_ft_male=2 if complete else None,
            employees_ft_female=2 if complete else None,
            employees_pt_male=0 if complete else None,
            employees_pt_female=0 if complete else None,
        )

    def test_incomplete_sends_email_logs_and_protects_privacy(self):
        report = self._make_report(complete=False)
        chk = process_submission(report, 'msme_report_submitted', bge=self.bge, actor=self.bge_user)
        self.assertEqual(chk.status, SubmissionCheck.STATUS_INCOMPLETE)
        self.assertIsNotNone(chk.notified_bge_at)
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertIn('ACTION NEEDED', sent.subject)
        self.assertIn('PRUDEV II BDS Component', sent.body)
        self.assertIn('+256774963756', sent.body)
        self.assertIn('cannot be processed for payment', sent.body)
        # Privacy: no MSME financial figures and no MSME owner phone number
        self.assertNotIn('98765432', sent.body)
        self.assertNotIn('777123456', sent.body)
        self.assertEqual(EmailSendLog.objects.filter(recipient_email='bge3e@example.test').count(), 1)
        self.assertEqual(AdminNotification.objects.filter(recipient=self.admin).count(), 1)

    def test_idempotency_suppresses_dup_but_sends_when_fixed_to_complete(self):
        report = self._make_report(complete=False)
        process_submission(report, 'msme_report_submitted', bge=self.bge, actor=self.bge_user)
        self.assertEqual(len(mail.outbox), 1)

        # Same object + trigger + status within 10 min -> suppressed
        process_submission(report, 'msme_report_submitted', bge=self.bge, actor=self.bge_user)
        self.assertEqual(len(mail.outbox), 1)

        # BGE fixes missing fields and resubmits -> status changes to COMPLETE -> sends new email
        report.support_provided = 'Detailed coaching on milk chilling and hygiene standards.'
        report.recommendations = 'Introduce daily temperature logs for all chilling tanks.'
        report.action_plan = 'Manager will procure two calibrated thermometers this week.'
        report.next_steps = 'Verify temperature logs during follow-up visit.'
        report.employees_ft_male = 2
        report.employees_ft_female = 2
        report.employees_pt_male = 0
        report.employees_pt_female = 0
        report.save()

        chk2 = process_submission(report, 'msme_report_submitted', bge=self.bge, actor=self.bge_user)
        self.assertEqual(chk2.status, SubmissionCheck.STATUS_COMPLETE)
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn('COMPLETE', mail.outbox[1].subject)

    @override_settings(NOTIFICATIONS_ENABLED=False)
    def test_global_kill_switch_blocks_outbound_email(self):
        report = self._make_report(complete=True)
        chk = process_submission(report, 'msme_report_submitted', bge=self.bge, actor=self.bge_user)
        self.assertEqual(chk.status, SubmissionCheck.STATUS_COMPLETE)
        self.assertIsNone(chk.notified_bge_at)
        self.assertEqual(len(mail.outbox), 0)

    def test_admin_template_override_and_channel_toggle(self):
        cfg = NotificationSettings.get_solo()
        cfg.bge_ack_subject_template = 'CUSTOM ACK: {ref} [{status_label}]'
        cfg.save()
        report = self._make_report(complete=True)
        process_submission(report, 'msme_report_submitted', bge=self.bge, actor=self.bge_user)
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(mail.outbox[0].subject.startswith('CUSTOM ACK:'))

        # Disable email channel -> no second email even on new report
        cfg.email_enabled = False
        cfg.save()
        report2 = self._make_report(complete=True)
        process_submission(report2, 'msme_report_submitted', bge=self.bge, actor=self.bge_user)
        self.assertEqual(len(mail.outbox), 1)

    def test_hourly_and_daily_digests(self):
        report = self._make_report(complete=False)
        chk = process_submission(report, 'msme_report_submitted', bge=self.bge, actor=self.bge_user)
        mail.outbox.clear()

        # Hourly digest sends once and marks digested_hourly_at
        out = StringIO()
        call_command('send_submission_digests', mode='hourly', stdout=out)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('New BGE submissions', mail.outbox[0].subject)
        self.assertIn('Synthetic Expert Two', mail.outbox[0].body)

        # Running hourly again within 1 hour -> rate-limited
        call_command('send_submission_digests', mode='hourly', stdout=out)
        self.assertEqual(len(mail.outbox), 1)

        # Age the incomplete check > 3 days and run daily summary
        SubmissionCheck.objects.filter(pk=chk.pk).update(
            created_at=timezone.now() - timedelta(days=5)
        )
        mail.outbox.clear()
        call_command('send_submission_digests', mode='daily', stdout=out)
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn('Still INCOMPLETE for > 3 days: 1', body)
        self.assertIn('Signed work orders with no timesheet/invoice yet: 1', body)

    def test_submission_checks_and_notifications_api(self):
        report = self._make_report(complete=False)
        process_submission(report, 'msme_report_submitted', bge=self.bge, actor=self.bge_user)

        # Non-admin gets 403 on /api/submission-checks/
        bge_client = APIClient()
        bge_client.force_authenticate(user=self.bge_user)
        self.assertEqual(bge_client.get('/api/submission-checks/').status_code, 403)

        # Admin gets 200 with ?since=
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)
        since = (timezone.now() - timedelta(hours=1)).isoformat()
        resp = admin_client.get('/api/submission-checks/', {'since': since})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data['count'], 1)
        self.assertEqual(resp.data['results'][0]['status'], 'INCOMPLETE')

        # Admin notifications bell + mark-read
        n_resp = admin_client.get('/api/notifications/')
        self.assertEqual(n_resp.status_code, 200)
        self.assertEqual(n_resp.data['unread_count'], 1)

        m_resp = admin_client.post('/api/notifications/mark-read/', {}, format='json')
        self.assertEqual(m_resp.status_code, 200)
        self.assertEqual(m_resp.data['unread_count'], 0)

        # Reports list includes batch-prefetched latest_check
        r_resp = admin_client.get('/api/reports/?page=1&page_size=50')
        self.assertEqual(r_resp.status_code, 200)
        self.assertEqual(r_resp.data['results'][0]['latest_check']['status'], 'INCOMPLETE')
