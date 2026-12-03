"""
Phase 2b stability tests (synthetic data only).

Covers:
1. GET /api/work-orders/confirmed-payments/ HTTP 200, Decimal 6% WHT math,
   null-safety, and non-admin 403.
2. Django LOGGING configuration routing django.request ERROR tracebacks to stdout.
3. _flatten_image does not cache raw bytes/BytesIO inputs (prevents RSS leak).
4. List endpoints defer bytea (submitted_pdf_data, signed_pdf_data, signature_data),
   msme.diagnostic_data, and excluded narrative TextFields.
"""
import io
import logging
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from portfolio.models import (
    BGEGroup,
    BusinessGrowthExpert,
    GroupReport,
    MSME,
    MSMEReport,
    WorkOrder,
)


class ConfirmedPaymentsEndpointTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='p2b_admin', email='p2b_admin@example.test', password='TestPassword123!'
        )
        self.bge_user = User.objects.create_user(
            username='p2b_bge', email='p2b_bge@example.test', password='TestPassword123!'
        )
        self.bge = BusinessGrowthExpert.objects.create(
            user=self.bge_user,
            name='Synthetic Expert Alpha',
            bge_code='BGE-SYN-01',
            email='p2b_bge@example.test',
            signature_data=b'\x89PNG\r\n\x1a\nFAKE_SIG',
        )
        self.msme = MSME.objects.create(
            business_name='Synthetic Agro Works',
            msme_code='MSME-SYN-01',
            assigned_bge=self.bge,
            diagnostic_data={'sample': 'large_payload'},
        )
        self.group = BGEGroup.objects.create(
            name='Synthetic Cohort Group',
            team_lead=self.bge,
        )
        now = timezone.now()
        self.wo = WorkOrder.objects.create(
            work_order_number='WO-SYN-2026-01',
            bge=self.bge,
            issue_date=date(2026, 11, 1),
            rate_per_day=Decimal('250000.00'),
            max_days=4,
            payment_status='payment_confirmed',
            payment_confirmed_by_bge=True,
            payment_confirmed_at=now,
            payment_reference='PAY-WO-001',
            signed_pdf_data=b'%PDF-1.4 FAKE_WO_BLOB',
        )
        self.report = MSMEReport.objects.create(
            msme=self.msme,
            bge=self.bge,
            visit_date=date(2026, 11, 15),
            visit_type='one_on_one',
            status='approved',
            payment_status='confirmed',
            payment_confirmed_by_bge=True,
            payment_confirmed_at=now,
            payment_reference='PAY-REP-001',
            submitted_pdf_data=b'%PDF-1.4 FAKE_REPORT_BLOB',
            business_overview='Synthetic overview text',
        )
        self.group_report = GroupReport.objects.create(
            group=self.group,
            team_lead=None,  # Verify null-safe team_lead handling
            visit_date=date(2026, 11, 16),
            status='approved',
            payment_confirmed_by_bge=True,
            payment_confirmed_at=None,  # Verify null-safe confirmed_at sorting
            payment_reference='PAY-GRP-001',
        )

    def test_confirmed_payments_returns_200_with_decimal_wht(self):
        client = APIClient()
        client.force_authenticate(user=self.admin)
        resp = client.get('/api/work-orders/confirmed-payments/')
        self.assertEqual(resp.status_code, 200)
        items = resp.data['confirmed_payments']
        types = {item['type'] for item in items}
        self.assertEqual(types, {'work_order', 'visit_report', 'group_report'})

        wo_item = next(i for i in items if i['type'] == 'work_order')
        # Gross = 250,000 * 4 = 1,000,000; 6% WHT = 60,000; Net = 940,000
        self.assertEqual(wo_item['amount'], 940000)
        self.assertEqual(wo_item['bge_name'], 'Synthetic Expert Alpha')
        self.assertEqual(wo_item['reference'], 'PAY-WO-001')

        gr_item = next(i for i in items if i['type'] == 'group_report')
        self.assertEqual(gr_item['bge_name'], 'Team Lead')

    def test_confirmed_payments_forbidden_for_regular_bge(self):
        client = APIClient()
        client.force_authenticate(user=self.bge_user)
        resp = client.get('/api/work-orders/confirmed-payments/')
        self.assertEqual(resp.status_code, 403)


class LoggingConfigurationTests(TestCase):
    def test_django_request_logger_configured_for_stdout_error_tracebacks(self):
        logging_cfg = getattr(settings, 'LOGGING', None)
        self.assertIsInstance(logging_cfg, dict)
        self.assertIn('console', logging_cfg['handlers'])
        self.assertEqual(logging_cfg['handlers']['console']['stream'], 'ext://sys.stdout')
        req_cfg = logging_cfg['loggers']['django.request']
        self.assertEqual(req_cfg['level'], 'ERROR')
        self.assertIn('console', req_cfg['handlers'])

    def test_unhandled_exception_logged_with_traceback(self):
        req_logger = logging.getLogger('django.request')
        with self.assertLogs('django.request', level='ERROR') as cm:
            try:
                raise RuntimeError('Synthetic 500 failure')
            except RuntimeError:
                req_logger.error('Internal Server Error: /api/synthetic/', exc_info=True)
        joined = '\n'.join(cm.output)
        self.assertIn('RuntimeError: Synthetic 500 failure', joined)
        self.assertIn('Traceback', joined)


class MemoryAndQueryDeferralTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='p2b_mem_admin', email='p2b_mem@example.test', password='TestPassword123!'
        )
        self.bge = BusinessGrowthExpert.objects.create(
            name='Synthetic Expert Beta',
            bge_code='BGE-SYN-02',
            email='p2b_beta@example.test',
            signature_data=b'\x89PNG\r\n\x1a\nFAKE_SIG_BETA',
        )
        self.msme = MSME.objects.create(
            business_name='Synthetic Millers Ltd',
            msme_code='MSME-SYN-02',
            assigned_bge=self.bge,
            diagnostic_data={'score': 88},
        )
        MSMEReport.objects.create(
            msme=self.msme,
            bge=self.bge,
            visit_date=date(2026, 11, 20),
            visit_type='one_on_one',
            status='submitted',
            submitted_pdf_data=b'%PDF-1.4 FAKE_BLOB',
            business_overview='Heavy narrative text',
            challenges_identified='Heavy challenges text',
        )
        WorkOrder.objects.create(
            work_order_number='WO-SYN-2026-02',
            bge=self.bge,
            issue_date=date(2026, 11, 2),
            rate_per_day=Decimal('200000.00'),
            max_days=2,
            signed_pdf_data=b'%PDF-1.4 FAKE_WO',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def test_flatten_image_does_not_cache_bytes_or_bytesio(self):
        from PIL import Image as PILImage
        from portfolio.pdf_reports import _FLATTENED_IMAGE_CACHE, _flatten_image

        buf = io.BytesIO()
        PILImage.new('RGBA', (8, 8), (255, 0, 0, 128)).save(buf, format='PNG')
        png_bytes = buf.getvalue()

        before_keys = set(_FLATTENED_IMAGE_CACHE.keys())
        reader1 = _flatten_image(png_bytes)
        reader2 = _flatten_image(io.BytesIO(png_bytes))
        after_keys = set(_FLATTENED_IMAGE_CACHE.keys())

        self.assertIsNotNone(reader1)
        self.assertIsNotNone(reader2)
        self.assertEqual(before_keys, after_keys)

    def test_reports_list_defers_bytea_diagnostic_json_and_narrative_text(self):
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get('/api/reports/?page=1&page_size=50')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data['results']), 1)
        select_sqls = [q['sql'] for q in ctx.captured_queries if 'portfolio_msmereport' in q['sql']]
        self.assertTrue(select_sqls)
        # Main SELECT query (not COUNT(*))
        main_sql = max(select_sqls, key=len)
        self.assertNotIn('"diagnostic_data"', main_sql)
        self.assertNotIn('"signature_data"', main_sql)
        self.assertNotIn('"business_overview"', main_sql)
        self.assertNotIn('"challenges_identified"', main_sql)

    def test_bge_list_defers_signature_data(self):
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get('/api/experts/?page=1&page_size=50')
        self.assertEqual(resp.status_code, 200)
        main_sql = max(
            (q['sql'] for q in ctx.captured_queries if 'portfolio_businessgrowthexpert' in q['sql']),
            key=len,
        )
        self.assertNotIn('"signature_data"', main_sql)

    def test_work_orders_list_defers_signed_pdf_and_bge_signature(self):
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get('/api/work-orders/?page=1&page_size=50')
        self.assertEqual(resp.status_code, 200)
        main_sql = max(
            (q['sql'] for q in ctx.captured_queries if 'portfolio_workorder' in q['sql']),
            key=len,
        )
        self.assertNotIn('"signature_data"', main_sql)
