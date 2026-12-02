"""
Management command: clear_migrated_blobs

Nulls legacy `bytea` columns ONLY for rows whose files have been verified in
object/local storage:
1. `<file_field>` is non-empty.
2. `<sha256_field>` is a valid 64-character hex SHA-256 digest.
3. The file exists in `default_storage` (and with `--verify-remote`, its bytes
   are re-downloaded and re-hashed to match `<sha256_field>`).
4. `sha256(<blob_field>) == <sha256_field>`.

Rows failing ANY check are left untouched.

Usage:
    python manage.py clear_migrated_blobs [--batch-size 100] [--model all] [--dry-run] [--verify-remote]
"""
from django.core.management.base import BaseCommand

from portfolio.management.commands.migrate_files_to_storage import MIGRATION_TARGETS
from portfolio.storage_utils import compute_sha256


class Command(BaseCommand):
    help = 'Null legacy bytea columns ONLY for rows verified in object storage.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--batch-size', type=int, default=100,
            help='Number of rows to inspect per batch (default: 100).',
        )
        parser.add_argument(
            '--model', type=str, default='all',
            help='Target key to clear (or "all"). Choices: ' + ', '.join(t[0] for t in MIGRATION_TARGETS),
        )
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Report rows eligible to be cleared without modifying the database.',
        )
        parser.add_argument(
            '--verify-remote', action='store_true',
            help='Re-download each object from storage and verify its SHA-256 before nulling bytea.',
        )

    def handle(self, *args, **options):
        batch_size = max(1, options['batch_size'])
        target_filter = (options['model'] or 'all').strip().lower()
        dry_run = options['dry_run']
        verify_remote = options['verify_remote']

        targets = [
            t for t in MIGRATION_TARGETS
            if target_filter == 'all' or t[0] == target_filter
        ]
        if not targets:
            valid = ', '.join(t[0] for t in MIGRATION_TARGETS)
            self.stderr.write(self.style.ERROR(f'Unknown --model "{target_filter}". Valid: all, {valid}'))
            return

        grand_cleared = 0
        grand_skipped = 0
        grand_bytes = 0

        for key, model_cls, blob_field, file_field, sha_field in targets:
            self.stdout.write(f'\n==> [{key}] Checking verified rows in {model_cls.__name__}.{blob_field} ...')
            cleared = 0
            skipped = 0
            bytes_freed = 0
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
                    obj = model_cls.objects.filter(pk=pk).first()
                    if obj is None:
                        continue

                    raw_blob = getattr(obj, blob_field)
                    stored_field = getattr(obj, file_field)
                    stored_sha = (getattr(obj, sha_field) or '').strip().lower()

                    if not raw_blob:
                        skipped += 1
                        continue

                    # Gate 1: FileField + 64-char SHA-256 must be recorded
                    if not stored_field or not stored_field.name or len(stored_sha) != 64:
                        skipped += 1
                        continue

                    # Gate 2: Local bytea must match recorded SHA-256
                    raw_bytes = bytes(raw_blob)
                    if compute_sha256(raw_bytes) != stored_sha:
                        self.stderr.write(
                            self.style.WARNING(
                                f'  [SKIP] {key} pk={pk}: bytea checksum does not match stored {sha_field}'
                            )
                        )
                        skipped += 1
                        continue

                    # Gate 3: Object must exist in storage (and optionally re-verify remote SHA)
                    try:
                        if not stored_field.storage.exists(stored_field.name):
                            self.stderr.write(
                                self.style.WARNING(
                                    f'  [SKIP] {key} pk={pk}: object missing in storage ({stored_field.name})'
                                )
                            )
                            skipped += 1
                            continue
                        if verify_remote:
                            with stored_field.open('rb') as fh:
                                remote_sha = compute_sha256(fh.read())
                            if remote_sha != stored_sha:
                                self.stderr.write(
                                    self.style.WARNING(
                                        f'  [SKIP] {key} pk={pk}: remote object checksum mismatch'
                                    )
                                )
                                skipped += 1
                                continue
                    except Exception as exc:
                        self.stderr.write(
                            self.style.WARNING(f'  [SKIP] {key} pk={pk}: storage check error: {exc}')
                        )
                        skipped += 1
                        continue

                    if not dry_run:
                        model_cls.objects.filter(pk=pk).update(**{blob_field: None})

                    cleared += 1
                    bytes_freed += len(raw_bytes)

            self.stdout.write(
                f'  [{key}] cleared={cleared}, skipped={skipped}, '
                f'reclaimable={bytes_freed / (1024 * 1024):.2f} MB'
            )
            grand_cleared += cleared
            grand_skipped += skipped
            grand_bytes += bytes_freed

        mode_label = 'DRY-RUN ' if dry_run else ''
        self.stdout.write(
            self.style.SUCCESS(
                f'\n{mode_label}COMPLETE: cleared={grand_cleared}, skipped={grand_skipped}, '
                f'reclaimable={grand_bytes / (1024 * 1024):.2f} MB'
            )
        )
        if not dry_run and grand_cleared > 0:
            self.stdout.write(
                'Next step on PostgreSQL (maintenance window): run VACUUM FULL on the cleared tables '
                'to reclaim disk space back to the OS.'
            )
