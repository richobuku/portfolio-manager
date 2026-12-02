"""
Phase 1 Stability Tests (feature/phase1-stability).

Verifies:
1. DRF PageNumberPagination (default 50, max 200) on all major list endpoints.
2. Server-side filtering and search on reports and work orders.
3. No bytea / binary file fields are ever returned in list or detail JSON.
4. Streaming download endpoints still serve exact file bytes.
5. No N+1 query blowup on reports and work orders list endpoints.
6. /health/ returns 200 OK unauthenticated.

Uses purely synthetic data (no real MSME names, phones, IDs, or figures).
"""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from .models import (
    BGEParticipantTrainingReport,
    BusinessGrowthExpert,
    Cohort,
    GroupReport,
    BGEGroup,
    MSME,
    MSMEGrowthSnapshot,
    MSMEReport,
    MentorTrainingReport,
    TrainingReport,
    TrainingSession,
    WorkOrder,
    WorkOrderAttachment,
    WorkOrderPayment,
    WorkOrderSubmission,
)

FORBIDDEN_BINARY_FIELDS = {
    'submitted_pdf_data',
    'signed_pdf_data',
    'timesheet_data',
    'invoice_data',
    'file_data',
    'signature_data',
    'photo_data',
}


class Phase1StabilityTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='phase1_admin',
            email='phase1_admin@example.test',
            password='TestPassword123!',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

        self.cohort = Cohort.objects.create(name='Synthetic Cohort A')
        self.bge1 = BusinessGrowthExpert.objects.create(
            name='Synthetic BGE Alpha',
            bge_code='SYN-BGE-001',
            email='syn_bge1@example.test',
            phone='+256700000101',
            status='active',
        )
        self.bge2 = BusinessGrowthExpert.objects.create(
            name='Synthetic BGE Beta',
            bge_code='SYN-BGE-002',
            email='syn_bge2@example.test',
            phone='+256700000102',
            status='active',
        )
        self.msme1 = MSME.objects.create(
            business_name='Synthetic Enterprise One',
            msme_code='SYN-MSME-001',
            owner_name='Synthetic Owner One',
            district='Gulu',
            cohort=self.cohort,
            assigned_bge=self.bge1,
        )
        self.msme2 = MSME.objects.create(
            business_name='Synthetic Enterprise Two',
            msme_code='SYN-MSME-002',
            owner_name='Synthetic Owner Two',
            district='Lira',
            cohort=self.cohort,
            assigned_bge=self.bge2,
        )

    def test_health_endpoints_unauthenticated(self):
        anon = APIClient()
        for url in ('/health/', '/api/health/', '/healthz/'):
            resp = anon.get(url)
            self.assertEqual(resp.status_code, 200, f'Expected 200 on {url}')
            self.assertEqual(resp.json().get('status'), 'ok')

    def test_reports_pagination_filters_and_no_bytea(self):
        fake_pdf = b'%PDF-1.4\n%Synthetic-PDF-Payload-' + (b'A' * 4096)
        base_date = date(2026, 1, 1)
        reports = []
        for i in range(60):
            reports.append(
                MSMEReport(
                    msme=self.msme1 if i % 2 == 0 else self.msme2,
                    bge=self.bge1 if i % 2 == 0 else self.bge2,
                    visit_date=base_date + timedelta(days=i),
                    visit_type='onsite' if i % 3 == 0 else 'follow_up',
                    status='submitted' if i % 2 == 0 else 'draft',
                    payment_status='submitted' if i % 4 == 0 else 'unsubmitted',
                    support_provided=f'Synthetic coaching session {i}',
                    submitted_pdf_data=fake_pdf if i < 5 else None,
                )
            )
        MSMEReport.objects.bulk_create(reports)

        # Default pagination = 50
        resp = self.client.get('/api/reports/')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['count'], 60)
        self.assertEqual(len(data['results']), 50)
        self.assertIsNotNone(data['next'])

        # Max page_size capped at 200
        resp_big = self.client.get('/api/reports/?page_size=500')
        self.assertEqual(resp_big.status_code, 200)
        self.assertEqual(len(resp_big.json()['results']), 60)

        # Zero binary fields in list JSON
        for row in data['results']:
            self.assertTrue(FORBIDDEN_BINARY_FIELDS.isdisjoint(row.keys()))

        # Zero binary fields in detail JSON + streaming PDF download works
        pdf_report = MSMEReport.objects.filter(submitted_pdf_data__isnull=False).first()
        detail = self.client.get(f'/api/reports/{pdf_report.id}/')
        self.assertEqual(detail.status_code, 200)
        detail_json = detail.json()
        self.assertTrue(FORBIDDEN_BINARY_FIELDS.isdisjoint(detail_json.keys()))
        self.assertTrue(detail_json['has_submitted_pdf'])

        dl = self.client.get(f'/api/reports/{pdf_report.id}/pdf/?dl=1')
        self.assertEqual(dl.status_code, 200)
        streamed = b''.join(dl.streaming_content)
        self.assertEqual(streamed, fake_pdf)

        # Server-side filters: bge, status, payment_status, date_from, date_to, search
        r_bge = self.client.get(f'/api/reports/?bge={self.bge1.id}&status=submitted&payment_status=submitted')
        self.assertEqual(r_bge.status_code, 200)
        self.assertTrue(r_bge.json()['count'] > 0)
        for row in r_bge.json()['results']:
            self.assertEqual(row['bge'], self.bge1.id)
            self.assertEqual(row['status'], 'submitted')
            self.assertEqual(row['payment_status'], 'submitted')

        r_search = self.client.get('/api/reports/?search=Synthetic+Enterprise+One')
        self.assertEqual(r_search.status_code, 200)
        self.assertEqual(r_search.json()['count'], 30)

        r_dates = self.client.get('/api/reports/?date_from=2026-01-10&date_to=2026-01-19')
        self.assertEqual(r_dates.status_code, 200)
        self.assertEqual(r_dates.json()['count'], 10)

    def test_work_orders_submissions_attachments_payments_no_bytea_and_streaming(self):
        fake_pdf = b'%PDF-1.4\n%Synthetic-Signed-WO-' + (b'B' * 4096)
        fake_xlsx = b'PK\x03\x04' + (b'X' * 4096)

        wo = WorkOrder.objects.create(
            bge=self.bge1,
            work_order_type='msme_support',
            status='signed',
            payment_status='submitted_for_payment',
            rate_per_day=Decimal('500000'),
            max_days=5,
            issue_date=date(2026, 2, 1),
            start_date=date(2026, 2, 1),
            end_date=date(2026, 2, 28),
            msme_ids_snapshot=[self.msme1.id, self.msme2.id],
            signed_pdf_data=fake_pdf,
        )
        sub = WorkOrderSubmission.objects.create(
            work_order=wo,
            bge=self.bge1,
            timesheet_filename='synthetic_ts.xlsx',
            timesheet_data=fake_xlsx,
            invoice_filename='synthetic_inv.xlsx',
            invoice_data=fake_xlsx,
            uploaded_by=self.admin,
        )
        att = WorkOrderAttachment.objects.create(
            work_order=wo,
            filename='synthetic_doc.pdf',
            file_data=fake_pdf,
            uploaded_by=self.admin,
        )
        WorkOrderPayment.objects.create(
            work_order=wo,
            amount=Decimal('2350000'),
            payment_date=date(2026, 3, 5),
            reference='SYN-PAY-001',
            recorded_by=self.admin,
        )

        # Work orders list, search & detail
        wo_list = self.client.get('/api/work-orders/?payment_status=submitted_for_payment&search=Synthetic')
        self.assertEqual(wo_list.status_code, 200)
        wo_data = wo_list.json()
        self.assertEqual(wo_data['count'], 1)
        row = wo_data['results'][0]
        self.assertTrue(FORBIDDEN_BINARY_FIELDS.isdisjoint(row.keys()))
        self.assertTrue(row['has_signed_pdf'])
        self.assertEqual(len(row['target_msmes_detail']), 2)

        wo_dl = self.client.get(f'/api/work-orders/{wo.id}/pdf/?dl=1')
        self.assertEqual(wo_dl.status_code, 200)
        self.assertEqual(b''.join(wo_dl.streaming_content), fake_pdf)

        # Submissions list & streaming downloads
        sub_list = self.client.get('/api/work-order-submissions/')
        self.assertEqual(sub_list.status_code, 200)
        sub_row = sub_list.json()['results'][0]
        self.assertTrue(FORBIDDEN_BINARY_FIELDS.isdisjoint(sub_row.keys()))
        self.assertTrue(sub_row['has_timesheet'])
        self.assertTrue(sub_row['has_invoice'])

        ts_dl = self.client.get(f'/api/work-order-submissions/{sub.id}/download-timesheet/')
        self.assertEqual(ts_dl.status_code, 200)
        self.assertEqual(b''.join(ts_dl.streaming_content), fake_xlsx)

        inv_dl = self.client.get(f'/api/work-order-submissions/{sub.id}/download-invoice/')
        self.assertEqual(inv_dl.status_code, 200)
        self.assertEqual(b''.join(inv_dl.streaming_content), fake_xlsx)

        # Attachment list & streaming download
        att_list = self.client.get('/api/work-order-attachments/')
        self.assertEqual(att_list.status_code, 200)
        self.assertTrue(FORBIDDEN_BINARY_FIELDS.isdisjoint(att_list.json()['results'][0].keys()))
        att_dl = self.client.get(f'/api/work-order-attachments/{att.id}/download/')
        self.assertEqual(att_dl.status_code, 200)
        self.assertEqual(b''.join(att_dl.streaming_content), fake_pdf)

        # Payments paginated list
        pay_list = self.client.get(f'/api/work-order-payments/?bge={self.bge1.id}&search=SYN-PAY')
        self.assertEqual(pay_list.status_code, 200)
        self.assertEqual(pay_list.json()['count'], 1)

    def test_other_report_endpoints_are_paginated(self):
        session = TrainingSession.objects.create(
            title='Synthetic Training Session',
            date=date(2026, 2, 10),
            location='Gulu',
        )
        TrainingReport.objects.create(session=session, bge=self.bge1, status='submitted')
        MentorTrainingReport.objects.create(session=session, bge=self.bge2, status='submitted')
        BGEParticipantTrainingReport.objects.create(
            bge=self.bge1,
            training_title='Synthetic Workshop',
            training_dates='12 February 2026',
            status='submitted',
        )
        MSMEGrowthSnapshot.objects.create(
            msme=self.msme1,
            snapshot_date=date(2026, 2, 15),
            collected_by=self.bge1,
        )
        grp = BGEGroup.objects.create(name='Synthetic Group 1', team_lead=self.bge1)
        GroupReport.objects.create(group=grp, team_lead=self.bge1, visit_date=date(2026, 2, 15), status='submitted')

        for ep in (
            '/api/training-reports/',
            '/api/mentor-reports/',
            '/api/participant-training-reports/',
            f'/api/growth-snapshots/?msme={self.msme1.id}',
            '/api/group-reports/',
        ):
            r = self.client.get(ep)
            self.assertEqual(r.status_code, 200, f'Failed on {ep}')
            body = r.json()
            self.assertIn('count', body, f'Missing pagination count on {ep}')
            self.assertIn('results', body, f'Missing pagination results on {ep}')
            self.assertEqual(body['count'], 1, f'Unexpected count on {ep}')

    def test_no_n_plus_one_on_reports_and_work_orders(self):
        # Seed 25 reports and 15 work orders with msme snapshots
        MSMEReport.objects.bulk_create([
            MSMEReport(
                msme=self.msme1 if i % 2 == 0 else self.msme2,
                bge=self.bge1 if i % 2 == 0 else self.bge2,
                visit_date=date(2026, 1, 1) + timedelta(days=i),
                status='submitted',
            )
            for i in range(25)
        ])
        for i in range(15):
            WorkOrder.objects.create(
                bge=self.bge1 if i % 2 == 0 else self.bge2,
                work_order_type='msme_support',
                status='issued',
                issue_date=date(2026, 2, 1),
                msme_ids_snapshot=[self.msme1.id, self.msme2.id],
            )

        with CaptureQueriesContext(connection) as rep_ctx:
            r = self.client.get('/api/reports/?page_size=25')
            self.assertEqual(r.status_code, 200)
        # Should be <= 4 queries total (count + select_related page), NOT 25+
        self.assertLessEqual(len(rep_ctx), 5, f'Too many queries on /api/reports/: {len(rep_ctx)}')

        with CaptureQueriesContext(connection) as wo_ctx:
            w = self.client.get('/api/work-orders/?page_size=15')
            self.assertEqual(w.status_code, 200)
        # Should be <= 5 queries total (count + page + 1 batch msme_lookup), NOT 15+
        self.assertLessEqual(len(wo_ctx), 6, f'Too many queries on /api/work-orders/: {len(wo_ctx)}')
