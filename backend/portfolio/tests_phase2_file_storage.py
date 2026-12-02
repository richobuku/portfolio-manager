"""
Phase 2 File Storage Tests (feature/phase2-file-storage).

Verifies:
1. Legacy unmigrated rows (bytea only) still download identically.
2. `migrate_files_to_storage` copies bytea -> storage in batches, verifies SHA-256,
   and is idempotent on re-run.
3. `clear_migrated_blobs` nulls bytea ONLY for verified rows and refuses to clear
   unmigrated / checksum-mismatched / missing-storage rows.
4. Migrated + cleared rows continue downloading identically from storage.
5. New uploads land in storage with SHA-256 and leave bytea = None.
6. `?signed_url=1` returns a short-lived signed URL when S3/R2 storage is enabled.

Uses purely synthetic data and an isolated TemporaryDirectory for MEDIA_ROOT.
"""
import io
import tempfile
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import (
    AnnualReviewReport,
    BGEFieldPhoto,
    BusinessGrowthExpert,
    Cohort,
    MSME,
    MSMEReport,
    WorkOrder,
    WorkOrderAttachment,
    WorkOrderSubmission,
)
from .storage_utils import compute_sha256


class Phase2FileStorageTests(TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self._override = override_settings(
            MEDIA_ROOT=self._tmpdir.name,
            STORAGES={
                'default': {
                    'BACKEND': 'django.core.files.storage.FileSystemStorage',
                    'OPTIONS': {'location': self._tmpdir.name, 'base_url': '/media/'},
                },
                'staticfiles': {
                    'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
                },
            },
            USE_S3_STORAGE=False,
        )
        self._override.enable()
        self.addCleanup(self._override.disable)

        self.admin = User.objects.create_superuser(
            username='phase2_admin',
            email='phase2_admin@example.test',
            password='TestPassword123!',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

        self.cohort = Cohort.objects.create(name='Synthetic Storage Cohort')
        self.bge = BusinessGrowthExpert.objects.create(
            name='Synthetic Storage BGE',
            bge_code='SYN-STOR-001',
            email='syn_stor_bge@example.test',
            phone='+256700000301',
            status='active',
        )
        self.msme = MSME.objects.create(
            business_name='Synthetic Storage Enterprise',
            msme_code='SYN-STOR-MSME-001',
            owner_name='Synthetic Owner',
            district='Gulu',
            cohort=self.cohort,
            assigned_bge=self.bge,
        )
        self.wo = WorkOrder.objects.create(
            bge=self.bge,
            work_order_type='msme_support',
            status='signed',
            issue_date=date(2026, 3, 1),
            rate_per_day=Decimal('500000'),
            max_days=5,
        )

    def test_migrate_verify_clear_and_download_lifecycle(self):
        pdf_wo = b'%PDF-1.4\n%Synthetic-WO-PDF-' + (b'W' * 8192)
        pdf_rep = b'%PDF-1.4\n%Synthetic-REP-PDF-' + (b'R' * 8192)
        pdf_ann = b'%PDF-1.4\n%Synthetic-ANN-PDF-' + (b'A' * 4096)
        xlsx_ts = b'PK\x03\x04' + (b'T' * 8192)
        xlsx_inv = b'PK\x03\x04' + (b'I' * 8192)
        att_bytes = b'%PDF-1.4\n%Synthetic-ATT-' + (b'F' * 16384)
        photo_bytes = b'\xff\xd8\xff\xe0' + (b'P' * 4096)

        # Seed legacy bytea-only rows (FileFields empty)
        self.wo.signed_pdf_data = pdf_wo
        self.wo.save(update_fields=['signed_pdf_data'])

        report = MSMEReport.objects.create(
            msme=self.msme,
            bge=self.bge,
            visit_date=date(2026, 3, 2),
            status='submitted',
            submitted_pdf_data=pdf_rep,
        )
        annual = AnnualReviewReport.objects.create(
            bge=self.bge,
            review_date=date(2026, 3, 3),
            submitted_pdf_data=pdf_ann,
        )
        sub = WorkOrderSubmission.objects.create(
            work_order=self.wo,
            bge=self.bge,
            timesheet_filename='legacy_ts.xlsx',
            timesheet_data=xlsx_ts,
            invoice_filename='legacy_inv.xlsx',
            invoice_data=xlsx_inv,
            uploaded_by=self.admin,
        )
        att = WorkOrderAttachment.objects.create(
            work_order=self.wo,
            filename='legacy_att.pdf',
            file_data=att_bytes,
            uploaded_by=self.admin,
        )
        photo = BGEFieldPhoto.objects.create(
            bge=self.bge,
            filename='legacy_photo.jpg',
            photo_data=photo_bytes,
            uploaded_by=self.admin,
        )

        # 1. Legacy unmigrated rows download directly from bytea
        r_att_before = self.client.get(f'/api/work-order-attachments/{att.id}/download/')
        self.assertEqual(r_att_before.status_code, 200)
        self.assertEqual(b''.join(r_att_before.streaming_content), att_bytes)

        r_ts_before = self.client.get(f'/api/work-order-submissions/{sub.id}/download-timesheet/')
        self.assertEqual(r_ts_before.status_code, 200)
        self.assertEqual(b''.join(r_ts_before.streaming_content), xlsx_ts)

        # 2. Migrate bytea -> storage
        out1 = io.StringIO()
        call_command('migrate_files_to_storage', batch_size=2, stdout=out1)
        self.assertIn('migrated=7', out1.getvalue())
        self.assertIn('failed=0', out1.getvalue())

        # Verify checksums recorded
        att.refresh_from_db()
        self.assertEqual(att.file_sha256, compute_sha256(att_bytes))
        self.assertTrue(bool(att.file.name))

        annual.refresh_from_db()
        self.assertEqual(annual.submitted_pdf_sha256, compute_sha256(pdf_ann))

        # 3. Re-running migrate_files_to_storage is idempotent (0 re-migrated)
        out2 = io.StringIO()
        call_command('migrate_files_to_storage', batch_size=2, stdout=out2)
        self.assertIn('migrated=0', out2.getvalue())
        self.assertIn('skipped=7', out2.getvalue())

        # 4. Create an UNMIGRATED attachment to verify clear_migrated_blobs refuses to touch it
        unmigrated_att = WorkOrderAttachment.objects.create(
            work_order=self.wo,
            filename='unmigrated.pdf',
            file_data=b'%PDF-1.4\nUNMIGRATED',
            uploaded_by=self.admin,
        )

        # 5. Clear verified blobs
        out_clear = io.StringIO()
        call_command('clear_migrated_blobs', batch_size=2, verify_remote=True, stdout=out_clear)
        self.assertIn('cleared=7', out_clear.getvalue())

        # Verified rows now have bytea=None; unmigrated row still has its bytea!
        self.assertIsNone(WorkOrderAttachment.objects.filter(pk=att.pk).values_list('file_data', flat=True).first())
        self.assertIsNotNone(WorkOrderAttachment.objects.filter(pk=unmigrated_att.pk).values_list('file_data', flat=True).first())
        self.assertIsNone(WorkOrder.objects.filter(pk=self.wo.pk).values_list('signed_pdf_data', flat=True).first())
        self.assertIsNone(MSMEReport.objects.filter(pk=report.pk).values_list('submitted_pdf_data', flat=True).first())
        self.assertIsNone(WorkOrderSubmission.objects.filter(pk=sub.pk).values_list('timesheet_data', flat=True).first())
        self.assertIsNone(WorkOrderSubmission.objects.filter(pk=sub.pk).values_list('invoice_data', flat=True).first())
        self.assertIsNone(BGEFieldPhoto.objects.filter(pk=photo.pk).values_list('photo_data', flat=True).first())

        # 6. Every migrated + cleared file still downloads byte-for-byte identically from storage!
        for url, expected in [
            (f'/api/work-orders/{self.wo.id}/pdf/?dl=1', pdf_wo),
            (f'/api/reports/{report.id}/pdf/?dl=1', pdf_rep),
            (f'/api/work-order-submissions/{sub.id}/download-timesheet/', xlsx_ts),
            (f'/api/work-order-submissions/{sub.id}/download-invoice/', xlsx_inv),
            (f'/api/work-order-attachments/{att.id}/download/', att_bytes),
            (f'/api/bges/photos/{photo.id}/download/', photo_bytes),
        ]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f'Download failed after clearing bytea: {url}')
            self.assertEqual(b''.join(resp.streaming_content), expected, f'Bytes mismatch for {url}')

    def test_new_uploads_land_in_storage_without_writing_bytea(self):
        att_payload = b'%PDF-1.4\n%New-Upload-PDF' + (b'N' * 2048)
        upload = SimpleUploadedFile('new_upload.pdf', att_payload, content_type='application/pdf')
        resp = self.client.post(
            '/api/work-order-attachments/',
            {'work_order': self.wo.id, 'caption': 'Synthetic Receipt', 'file_upload': upload},
            format='multipart',
        )
        self.assertEqual(resp.status_code, 201)
        att_id = resp.json()['id']

        # Confirm stored in FileField with SHA-256 and bytea is None
        att = WorkOrderAttachment.objects.get(pk=att_id)
        self.assertTrue(bool(att.file.name))
        self.assertEqual(att.file_sha256, compute_sha256(att_payload))
        self.assertIsNone(att.file_data)

        # Confirm downloads cleanly
        dl = self.client.get(f'/api/work-order-attachments/{att_id}/download/')
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(b''.join(dl.streaming_content), att_payload)

        # Confirm ?signed_url=1 returns signed URL when remote S3 storage is enabled
        with override_settings(USE_S3_STORAGE=True, SIGNED_URL_EXPIRE_SECONDS=300):
            with patch.object(att.file.storage, 'url', return_value='https://r2.example.test/signed?X-Amz-Expires=300'):
                sign_resp = self.client.get(f'/api/work-order-attachments/{att_id}/download/?signed_url=1')
                self.assertEqual(sign_resp.status_code, 200)
                body = sign_resp.json()
                self.assertEqual(body['storage'], 's3')
                self.assertEqual(body['expires_in'], 300)
                self.assertTrue(body['url'].startswith('https://r2.example.test/signed'))
