"""
Management command: send_submission_digests

Sends batched admin notification emails:
- ``--mode=hourly``: "New BGE submissions" (at most 1 email per hour; grouped by BGE;
  COMPLETE vs ACTION NEEDED counts; deep links to each submission).
- ``--mode=daily``: 07:30 Africa/Kampala daily summary:
  1. Submissions in the last 24 h
  2. Items still INCOMPLETE > 3 days
  3. Signed work orders with no timesheet/invoice yet
  4. Active BGEs with nothing submitted in 14 days

Respects the global ``settings.NOTIFICATIONS_ENABLED`` kill switch,
``NotificationSettings.email_enabled``, and per-admin ``UserNotificationPreference``.

Usage:
    python manage.py send_submission_digests --mode=hourly
    python manage.py send_submission_digests --mode=daily
"""
from collections import defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import EmailMultiAlternatives
from django.core.management.base import BaseCommand
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from portfolio.completeness_config import (
    DIGEST_TIMEZONE,
    HOURLY_DIGEST_MIN_GAP_MINUTES,
    INACTIVE_BGE_DAYS,
    STALE_INCOMPLETE_DAYS,
)
from portfolio.models import (
    BusinessGrowthExpert,
    EmailSendLog,
    NotificationSettings,
    SubmissionCheck,
    UserNotificationPreference,
    WorkOrder,
    WorkOrderSubmission,
)
from portfolio.submission_notifications import describe_submission


HOURLY_SUBJECT_PREFIX = 'New BGE submissions'
DAILY_SUBJECT_PREFIX = 'PRUDEV II Daily BDS Summary'


def _eligible_admin_recipients(mode: str):
    admins = list(
        User.objects.filter(is_active=True, is_staff=True)
        .exclude(email='')
        .exclude(email__isnull=True)
    )
    prefs_map = {
        p.user_id: p
        for p in UserNotificationPreference.objects.filter(user__in=admins)
    }
    recipients = []
    for u in admins:
        pref = prefs_map.get(u.pk)
        if mode == 'hourly':
            want = pref.hourly_email if pref else True
        else:
            want = pref.daily_summary_email if pref else True
        if want:
            recipients.append(u)
    return recipients


def _send_admin_email(recipients, subject, body):
    sent = 0
    for user in recipients:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=body,
            from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@prudev.org'),
            to=[user.email.strip()],
            reply_to=[getattr(settings, 'EMAIL_REPLY_TO', 'richard.obuku@gopa.eu')],
        )
        msg.send(fail_silently=False)
        EmailSendLog.objects.create(
            recipient_type='bge',
            recipient_id=user.pk,
            recipient_email=user.email.strip(),
            subject=subject[:500],
        )
        sent += 1
    return sent


class Command(BaseCommand):
    help = 'Send hourly or daily admin submission digest emails (Phase 3e).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--mode',
            type=str,
            choices=['hourly', 'daily'],
            required=True,
            help='Digest mode: hourly or daily.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Build and print the digest without sending emails or marking digested.',
        )

    def handle(self, *args, **options):
        mode = options['mode']
        dry_run = options['dry_run']

        if not getattr(settings, 'NOTIFICATIONS_ENABLED', False):
            self.stdout.write('NOTIFICATIONS_ENABLED is False — skipping digest.')
            return

        cfg = NotificationSettings.get_solo()
        if not cfg.email_enabled:
            self.stdout.write('NotificationSettings.email_enabled is False — skipping digest.')
            return

        recipients = _eligible_admin_recipients(mode)
        if not recipients:
            self.stdout.write(f'No opted-in admin recipients for {mode} digest.')
            return

        if mode == 'hourly':
            self._run_hourly(recipients, dry_run=dry_run)
        else:
            self._run_daily(recipients, dry_run=dry_run)

    def _run_hourly(self, recipients, dry_run=False):
        now = timezone.now()
        # Enforce at most one hourly digest email per hour
        recent_cutoff = now - timedelta(minutes=HOURLY_DIGEST_MIN_GAP_MINUTES)
        if EmailSendLog.objects.filter(
            subject__startswith=HOURLY_SUBJECT_PREFIX,
            sent_at__gte=recent_cutoff,
        ).exists():
            self.stdout.write('Hourly digest already sent within the last hour — skipping.')
            return

        checks = list(
            SubmissionCheck.objects
            .filter(digested_hourly_at__isnull=True, created_at__gte=now - timedelta(hours=24))
            .select_related('bge', 'content_type')
            .order_by('bge__name', '-created_at')
        )
        if not checks:
            self.stdout.write('No new submissions to include in hourly digest.')
            return

        complete_cnt = sum(
            1 for c in checks
            if c.status in (SubmissionCheck.STATUS_COMPLETE, SubmissionCheck.STATUS_COMPLETE_WITH_WARNINGS)
        )
        action_cnt = sum(1 for c in checks if c.status == SubmissionCheck.STATUS_INCOMPLETE)

        grouped = defaultdict(list)
        for chk in checks:
            bge_label = chk.bge.name if chk.bge else 'Unassigned BGE'
            grouped[bge_label].append(chk)

        tz = ZoneInfo(DIGEST_TIMEZONE)
        now_local = now.astimezone(tz).strftime('%d %b %Y, %H:%M EAT')

        lines = [
            f"PRUDEV II BDS — New BGE Submissions ({now_local})",
            f"Total: {len(checks)} | COMPLETE: {complete_cnt} | ACTION NEEDED: {action_cnt}",
            "",
        ]
        for bge_label, bge_checks in grouped.items():
            lines.append(f"=== {bge_label} ({len(bge_checks)}) ===")
            for chk in bge_checks:
                obj = chk.content_object
                if obj is not None:
                    meta = describe_submission(obj)
                    ref = meta['ref']
                    biz = f" — {meta['business_name']}" if meta.get('business_name') else ''
                    link = meta['link_url']
                else:
                    ref = f"{chk.trigger} #{chk.object_id}"
                    biz = ''
                    link = getattr(settings, 'FRONTEND_URL', 'https://bds.glowi.africa')
                badge = 'ACTION NEEDED' if chk.status == SubmissionCheck.STATUS_INCOMPLETE else chk.status
                lines.append(f"  - [{badge}] {ref}{biz} -> {link}")
            lines.append("")
        lines.append("PRUDEV II BDS Component")

        subject = f"{HOURLY_SUBJECT_PREFIX}: {len(checks)} ({complete_cnt} COMPLETE, {action_cnt} ACTION NEEDED)"
        body = "\n".join(lines)

        if dry_run:
            self.stdout.write(f"[DRY-RUN] Subject: {subject}\n{body}")
            return

        sent = _send_admin_email(recipients, subject, body)
        SubmissionCheck.objects.filter(pk__in=[c.pk for c in checks]).update(digested_hourly_at=now)
        self.stdout.write(self.style.SUCCESS(f'Hourly digest sent to {sent} admin(s) covering {len(checks)} check(s).'))

    def _run_daily(self, recipients, dry_run=False):
        now = timezone.now()
        tz = ZoneInfo(DIGEST_TIMEZONE)
        now_local = now.astimezone(tz).strftime('%d %b %Y, %H:%M EAT')

        # 1. Submissions in the last 24 h
        last_24h = list(
            SubmissionCheck.objects
            .filter(created_at__gte=now - timedelta(hours=24))
            .select_related('bge')
        )
        c_24 = sum(1 for c in last_24h if c.status != SubmissionCheck.STATUS_INCOMPLETE)
        i_24 = sum(1 for c in last_24h if c.status == SubmissionCheck.STATUS_INCOMPLETE)

        # 2. Items still INCOMPLETE > 3 days (latest check per object is still INCOMPLETE)
        stale_cutoff = now - timedelta(days=STALE_INCOMPLETE_DAYS)
        recent_checks = (
            SubmissionCheck.objects
            .select_related('bge')
            .order_by('content_type_id', 'object_id', '-created_at')
        )
        latest_per_obj = {}
        for chk in recent_checks:
            key = (chk.content_type_id, chk.object_id)
            if key not in latest_per_obj:
                latest_per_obj[key] = chk
        stale_incomplete = [
            chk for chk in latest_per_obj.values()
            if chk.status == SubmissionCheck.STATUS_INCOMPLETE and chk.created_at <= stale_cutoff
        ]

        # 3. Signed work orders with no timesheet/invoice yet
        has_sub_file = WorkOrderSubmission.objects.filter(
            work_order_id=OuterRef('pk')
        ).filter(
            Q(timesheet_data__isnull=False)
            | (Q(timesheet_file__isnull=False) & ~Q(timesheet_file=''))
            | Q(invoice_data__isnull=False)
            | (Q(invoice_file__isnull=False) & ~Q(invoice_file=''))
        )
        signed_no_sub = list(
            WorkOrder.objects
            .filter(status='signed')
            .annotate(_has_sub=Exists(has_sub_file))
            .filter(_has_sub=False)
            .select_related('bge')
            .defer('signed_pdf_data', 'bge__signature_data')
            .order_by('bge_signed_date', 'id')
        )

        # 4. Active BGEs with nothing submitted in 14 days
        active_cutoff = now - timedelta(days=INACTIVE_BGE_DAYS)
        active_bge_ids = set(
            SubmissionCheck.objects
            .filter(created_at__gte=active_cutoff, bge__isnull=False)
            .values_list('bge_id', flat=True)
        )
        inactive_bges = list(
            BusinessGrowthExpert.objects
            .filter(status__in=['active', 'approved'])
            .exclude(pk__in=active_bge_ids)
            .defer('signature_data')
            .order_by('name')
        )

        frontend = getattr(settings, 'FRONTEND_URL', 'https://bds.glowi.africa').rstrip('/')
        lines = [
            f"PRUDEV II BDS — Daily Coordinator Summary ({now_local})",
            "",
            f"1. Submissions in the last 24 hours: {len(last_24h)} ({c_24} COMPLETE / WARNINGS, {i_24} ACTION NEEDED)",
            "",
            f"2. Still INCOMPLETE for > {STALE_INCOMPLETE_DAYS} days: {len(stale_incomplete)}",
        ]
        for chk in stale_incomplete[:25]:
            bge_name = chk.bge.name if chk.bge else 'BGE'
            lines.append(f"   - {bge_name}: {chk.trigger} #{chk.object_id} (since {chk.created_at:%d %b %Y})")

        lines += [
            "",
            f"3. Signed work orders with no timesheet/invoice yet: {len(signed_no_sub)}",
        ]
        for wo in signed_no_sub[:25]:
            bge_name = wo.bge.name if wo.bge else 'BGE'
            lines.append(f"   - {wo.work_order_number} ({bge_name}, signed {wo.bge_signed_date})")
        if len(signed_no_sub) > 25:
            lines.append(f"   ... and {len(signed_no_sub) - 25} more.")

        lines += [
            "",
            f"4. Active BGEs with no submissions in {INACTIVE_BGE_DAYS} days: {len(inactive_bges)}",
        ]
        for bge in inactive_bges[:35]:
            lines.append(f"   - {bge.name} ({bge.bge_code or 'No code'})")

        lines += [
            "",
            f"Open dashboard: {frontend}",
            "",
            "PRUDEV II BDS Component",
        ]

        subject = f"{DAILY_SUBJECT_PREFIX} ({now.astimezone(tz).strftime('%d %b %Y')}): {len(last_24h)} new, {len(stale_incomplete)} stale"
        body = "\n".join(lines)

        if dry_run:
            self.stdout.write(f"[DRY-RUN] Subject: {subject}\n{body}")
            return

        sent = _send_admin_email(recipients, subject, body)
        self.stdout.write(self.style.SUCCESS(f'Daily summary sent to {sent} admin(s).'))
