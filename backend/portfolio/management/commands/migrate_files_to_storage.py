"""
Management command: migrate_files_to_storage

Copies bytea blobs from PostgreSQL (or SQLite in local dev) into Django's
configured default storage (Cloudflare R2 / AWS S3 in production, local
MEDIA_ROOT in development) in small PK-ordered batches.

Properties:
- Idempotent & resumable: skips rows whose FileField already exists in storage
  with a matching SHA-256 digest.
- Checksum-verified: reads back every uploaded object from storage and verifies
  SHA-256 matches the source bytea before recording the FileField + checksum.
- Memory-safe: fetches only PKs in batches and loads one blob at a time.

Usage:
    python manage.py migrate_files_to_storage [--batch-size 50] [--model all] [--dry-run] [--limit 0]
"""
import os
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from portfolio.models import (
    AnnualReviewReport,
    BGEFieldPhoto,
    BusinessGrowthExpert,
    MSMEReport,
    WorkOrder,
    WorkOrderAttachment,
    WorkOrderSubmission,
)
from portfolio.storage_utils import compute_sha256


def _default_filename(key, obj):
    if key == 'workorderattachment':
        return obj.filename or f'attachment_{obj.pk}.bin'
    if key == 'workorder':
        num = (obj.work_order_number or f'WO_{obj.pk}').replace(' ', '_').replace('/', '-')
        return f'{num}_signed.pdf'
    if key == 'workordersubmission_timesheet':
        return obj.timesheet_filename or f'timesheet_{obj.pk}.xlsx'
    if key == 'workordersubmission_invoice':
        return obj.invoice_filename or f'invoice_{obj.pk}.xlsx'
    if key == 'msmereport':
        return f'msme_report_{obj.pk}.pdf'
    if key == 'annualreviewreport':
        return f'annual_review_{obj.pk}.pdf'
    if key == 'bgefieldphoto':
        return obj.filename or f'field_photo_{obj.pk}.jpg'
    if key == 'bge_signature':
        return f'bge_{obj.pk}_signature.png'
    return f'{key}_{obj.pk}.bin'


# Ordered largest-first based on production Postgres table sizes
MIGRATION_TARGETS = [
    ('workorderattachment', WorkOrderAttachment, 'file_data', 'file', 'file_sha256'),
    ('workorder', WorkOrder, 'signed_pdf_data', 'signed_pdf', 'signed_pdf_sha256'),
    ('workordersubmission_timesheet', WorkOrderSubmission, 'timesheet_data', 'timesheet_file', 'timesheet_sha256'),
    ('workordersubmission_invoice', WorkOrderSubmission, 'invoice_data', 'invoice_file', 'invoice_sha256'),
    ('msmereport', MSMEReport, 'submitted_pdf_data', 'submitted_pdf', 'submitted_pdf_sha256'),
    ('annualreviewreport', AnnualReviewReport, 'submitted_pdf_data', 'submitted_pdf', 'submitted_pdf_sha256'),
    ('bgefieldphoto', BGEFieldPhoto, 'photo_data', 'photo', 'photo_sha256'),
    ('bge_signature', BusinessGrowthExpert, 'signature_data', 'signature', 'signature_sha256'),
]


class Command(BaseCommand):
    help = 'Copy bytea file blobs to configured object storage in checksum-verified batches.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--batch-size', type=int, default=50,
            help='Number of primary keys to scan per batch (default: 50).',
        )
        parser.add_argument(
            '--model', type=str, default='all',
            help='Target key to migrate (or "all"). Choices: ' + ', '.join(t[0] for t in MIGRATION_TARGETS),
        )
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Inspect and report how many rows would be migrated without writing to storage or DB.',
        )
        parser.add_argument(
            '--limit', type=int, default=0,
            help='Optional max number of rows to migrate per target (0 = unlimited).',
        )

    def handle(self, *args, **options):
        batch_size = max(1, options['batch_size'])
        target_filter = (options['model'] or 'all').strip().lower()
        dry_run = options['dry_run']
        limit = max(0, options['limit'])

        targets = [
            t for t in MIGRATION_TARGETS
            if target_filter == 'all' or t[0] == target_filter
        ]
        if not targets:
            valid = ', '.join(t[0] for t in MIGRATION_TARGETS)
            self.stderr.write(self.style.ERROR(f'Unknown --model "{target_filter}". Valid: all, {valid}'))
            return

        grand_migrated = 0
        grand_skipped = 0
        grand_failed = 0
        grand_bytes = 0

        for key, model_cls, blob_field, file_field, sha_field in targets:
            self.stdout.write(f'\n==> [{key}] Scanning {model_cls.__name__}.{blob_field} ...')
            migrated = 0
            skipped = 0
            failed = 0
            bytes_copied = 0
            last_pk = 0

            while True:
                pks = list(
                    model_cls.objects
                    .filter(**{f'{blob_field}__isnull': False, 'pk__gt': last_pk})
                    .order_by('pk')
                    .values_list('pk', flat=True)[:batch_size]
                )
                if not pks:
                    break

                for pk in pks:
                    last_pk = pk
                    if limit and migrated >= limit:
                        break

                    # Fetch only the minimal columns for this single row
                    obj = (
                        model_cls.objects
                        .filter(pk=pk)
                        .defer()
                        .first()
                    )
                    if obj is None:
                        continue

                    raw_blob = getattr(obj, blob_field)
                    if not raw_blob:
                        skipped += 1
                        continue

                    raw_bytes = bytes(raw_blob)
                    expected_sha = compute_sha256(raw_bytes)
                    stored_field = getattr(obj, file_field)
                    stored_sha = getattr(obj, sha_field) or ''

                    # Idempotent skip: file already stored, exists, and SHA matches
                    if stored_field and stored_field.name and stored_sha == expected_sha:
                        try:
                            if stored_field.storage.exists(stored_field.name):
                                skipped += 1
                                continue
                        except Exception:
                            pass

                    if dry_run:
                        migrated += 1
                        bytes_copied += len(raw_bytes)
                        continue

                    try:
                        fname = os.path.basename(_default_filename(key, obj))
                        stored_field.save(fname, ContentFile(raw_bytes), save=False)

                        # Read back from storage and verify SHA-256 before updating DB
                        with stored_field.open('rb') as verify_fh:
                            verify_bytes = verify_fh.read()
                        actual_sha = compute_sha256(verify_bytes)
                        if actual_sha != expected_sha:
                            raise ValueError(
                                f'Checksum mismatch after upload: expected {expected_sha}, got {actual_sha}'
                            )

                        setattr(obj, sha_field, actual_sha)
                        obj.save(update_fields=[file_field, sha_field])
                        migrated += 1
                        bytes_copied += len(raw_bytes)
                    except Exception as exc:
                        failed += 1
                        self.stderr.write(
                            self.style.ERROR(f'  [FAIL] {key} pk={pk}: {exc}')
                        )

                self.stdout.write(
                    f'  [{key}] progress: migrated={migrated}, skipped={skipped}, '
                    f'failed={failed}, copied={bytes_copied / (1024 * 1024):.2f} MB'
                )
                if limit and migrated >= limit:
                    break

            grand_migrated += migrated
            grand_skipped += skipped
            grand_failed += failed
            grand_bytes += bytes_copied

        mode_label = 'DRY-RUN ' if dry_run else ''
        self.stdout.write(
            self.style.SUCCESS(
                f'\n{mode_label}COMPLETE: migrated={grand_migrated}, skipped={grand_skipped}, '
                f'failed={grand_failed}, total={grand_bytes / (1024 * 1024):.2f} MB'
            )
        )
