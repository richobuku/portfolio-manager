"""
Submission completeness check & notification orchestration service (Phase 3e).

Called explicitly from submit/sign endpoints (never from model post_save signals)
so bulk imports and admin edits do not trigger spam.

Privacy guarantee:
  Notification bodies NEVER include MSME financial figures (revenue, profit, assets)
  or MSME owner phone numbers — only references, business names, timestamps,
  and missing/warning items.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

from .completeness_config import IDEMPOTENCY_WINDOW_MINUTES
from .completeness_rules import evaluate_submission
from .models import (
    AdminNotification,
    EmailSendLog,
    GroupReport,
    MSMEReport,
    NotificationSettings,
    PushSubscription,
    SmsSendLog,
    SubmissionCheck,
    UserNotificationPreference,
    WorkOrder,
    WorkOrderSubmission,
)
from .sms_service import normalise_uganda_phone

logger = logging.getLogger(__name__)


def describe_submission(obj):
    """Return privacy-safe metadata dict: ref, business_name, link_url, bge."""
    frontend = getattr(settings, 'FRONTEND_URL', 'https://bds.glowi.africa').rstrip('/')
    if isinstance(obj, MSMEReport):
        biz = obj.msme.business_name if obj.msme_id else ''
        ref = f"Visit Report #{obj.pk}"
        return {
            'ref': ref,
            'business_name': biz,
            'link_url': f"{frontend}/?tab=reports&report={obj.pk}",
            'bge': obj.bge,
        }
    if isinstance(obj, WorkOrder):
        wo_num = obj.work_order_number or f"WO-{obj.pk}"
        return {
            'ref': f"Work Order {wo_num}",
            'business_name': '',
            'link_url': f"{frontend}/?tab=work-orders&wo={obj.pk}",
            'bge': obj.bge,
        }
    if isinstance(obj, WorkOrderSubmission):
        wo = obj.work_order
        wo_num = (wo.work_order_number if wo else None) or f"WO-{obj.work_order_id}"
        return {
            'ref': f"Work Order {wo_num} (Payment Pack)",
            'business_name': '',
            'link_url': f"{frontend}/?tab=work-orders&wo={obj.work_order_id}",
            'bge': obj.bge or (wo.bge if wo else None),
        }
    if isinstance(obj, GroupReport):
        grp_name = obj.group.name if obj.group_id else 'Group'
        return {
            'ref': f"Group Report #{obj.pk}",
            'business_name': grp_name,
            'link_url': f"{frontend}/?tab=reports&group_report={obj.pk}",
            'bge': obj.team_lead,
        }
    # Training / Mentor / Participant training reports
    cls_label = obj.__class__.__name__.replace('Report', ' Report')
    return {
        'ref': f"{cls_label} #{obj.pk}",
        'business_name': '',
        'link_url': f"{frontend}/?tab=training",
        'bge': getattr(obj, 'bge', None),
    }


def _status_label(status_code):
    if status_code == SubmissionCheck.STATUS_COMPLETE:
        return 'COMPLETE'
    if status_code == SubmissionCheck.STATUS_COMPLETE_WITH_WARNINGS:
        return 'COMPLETE (WITH WARNINGS)'
    return 'ACTION NEEDED'


def render_bge_acknowledgement(check: SubmissionCheck, meta: dict, cfg: NotificationSettings):
    """Render privacy-safe subject, plain-text email body, and short SMS text."""
    bge_name = (check.bge.name if check.bge else 'Expert').strip()
    ref = meta['ref']
    business_name = meta.get('business_name') or ''
    business_clause = f" for {business_name}" if business_name else ''
    status_label = _status_label(check.status)
    received_at = timezone.localtime(check.created_at).strftime('%d %b %Y, %H:%M')

    issues = [it for it in (check.items or []) if it.get('status') in ('missing', 'warning')]
    if issues:
        lines = []
        for it in issues:
            tag = 'MISSING' if it['status'] == 'missing' else 'WARNING'
            fix = f" -> Fix: {it['fix']}" if it.get('fix') else ''
            lines.append(f"- [{tag}] {it['message']}{fix}")
        items_section = "Items to check:\n" + "\n".join(lines) + "\n\n"
    else:
        items_section = "All required items are complete. No action needed.\n\n"

    if check.status == SubmissionCheck.STATUS_INCOMPLETE:
        incomplete_notice = (
            "IMPORTANT: This submission cannot be processed for payment until the missing items above are added.\n\n"
        )
    else:
        incomplete_notice = ""

    missing_cnt = sum(1 for it in issues if it['status'] == 'missing')
    warn_cnt = sum(1 for it in issues if it['status'] == 'warning')
    if missing_cnt:
        sms_summary = f"{missing_cnt} missing item(s) must be fixed before payment processing. Check your email for details."
    elif warn_cnt:
        sms_summary = f"Received with {warn_cnt} warning(s). Check your email for details."
    else:
        sms_summary = "All checks passed. Thank you."

    ctx = {
        'bge_name': bge_name,
        'ref': ref,
        'business_name': business_name,
        'business_clause': business_clause,
        'received_at': received_at,
        'status_label': status_label,
        'items_section': items_section,
        'incomplete_notice': incomplete_notice,
        'support_contact': cfg.support_contact or NotificationSettings.DEFAULT_SUPPORT_CONTACT,
        'sms_summary': sms_summary,
    }

    subject_tpl = cfg.bge_ack_subject_template or NotificationSettings.DEFAULT_SUBJECT_TEMPLATE
    body_tpl = cfg.bge_ack_body_template or NotificationSettings.DEFAULT_BODY_TEMPLATE
    sms_tpl = cfg.bge_ack_sms_template or NotificationSettings.DEFAULT_SMS_TEMPLATE

    try:
        subject = subject_tpl.format(**ctx)
    except Exception:
        subject = NotificationSettings.DEFAULT_SUBJECT_TEMPLATE.format(**ctx)
    try:
        body = body_tpl.format(**ctx)
    except Exception:
        body = NotificationSettings.DEFAULT_BODY_TEMPLATE.format(**ctx)
    try:
        sms_text = sms_tpl.format(**ctx)
    except Exception:
        sms_text = NotificationSettings.DEFAULT_SMS_TEMPLATE.format(**ctx)

    return subject, body, sms_text


def _send_bge_email(bge, subject, body, actor=None):
    if not bge or not (bge.email or '').strip():
        return False
    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=body,
            from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@prudev.org'),
            to=[bge.email.strip()],
            reply_to=[getattr(settings, 'EMAIL_REPLY_TO', 'richard.obuku@gopa.eu')],
        )
        msg.send(fail_silently=False)
        EmailSendLog.objects.create(
            recipient_type='bge',
            recipient_id=bge.pk,
            recipient_email=bge.email.strip(),
            subject=subject[:500],
            sent_by=actor if getattr(actor, 'is_authenticated', False) else None,
        )
        return True
    except Exception as exc:
        logger.warning("BGE acknowledgement email failed (bge=%s): %s", bge.pk, exc)
        return False


def _send_bge_sms(bge, sms_text, actor=None):
    if not bge or not (bge.phone or '').strip():
        return False
    api_key = getattr(settings, 'MESSAGE_CARRIER_API_KEY', '')
    if not api_key:
        return False
    phone = normalise_uganda_phone(bge.phone)
    if not phone:
        return False

    base_url = getattr(settings, 'MESSAGE_CARRIER_BASE_URL', 'https://api.bravo.mystyler.xyz')
    endpoint = f'{base_url}/v1/api-keys/send-sms'
    sent_ok = False
    err_text = ''
    try:
        import requests as _req
        resp = _req.post(
            endpoint,
            json={'phone': phone, 'message': sms_text},
            headers={'x-api-key': api_key},
            timeout=15,
        )
        resp_data = resp.json() if resp.content else {}
        if resp.status_code < 300 and resp_data.get('sent'):
            sent_ok = True
        else:
            err_text = f"HTTP {resp.status_code}: {resp.text[:200]}"
    except Exception as exc:
        err_text = str(exc)[:250]
        logger.warning("BGE acknowledgement SMS failed (bge=%s): %s", bge.pk, exc)

    try:
        SmsSendLog.objects.create(
            recipient_type='bge',
            recipient_id=bge.pk,
            recipient_phone=phone[:30],
            message_preview=sms_text[:160],
            sent_by=actor if getattr(actor, 'is_authenticated', False) else None,
            status='sent' if sent_ok else 'failed',
            error=err_text,
        )
    except Exception as exc:
        logger.warning("Failed to record SmsSendLog for BGE %s: %s", bge.pk, exc)
    return sent_ok


def _notify_admins_instant(check: SubmissionCheck, meta: dict, cfg: NotificationSettings):
    """Create in-app bell notifications and send Web Push alerts to opted-in admin users."""
    admins = list(User.objects.filter(is_active=True, is_staff=True))
    if not admins:
        return False

    prefs_map = {
        p.user_id: p
        for p in UserNotificationPreference.objects.filter(user__in=admins)
    }

    bge_name = check.bge.name if check.bge else 'BGE'
    biz_suffix = f" ({meta['business_name']})" if meta.get('business_name') else ''
    status_label = _status_label(check.status)
    title = f"{bge_name}: {meta['ref']}{biz_suffix} — {status_label}"
    issues = [it['message'] for it in (check.items or []) if it.get('status') in ('missing', 'warning')]
    message = "; ".join(issues[:3]) if issues else "All completeness checks passed."

    notified_any = False
    for admin_user in admins:
        pref = prefs_map.get(admin_user.pk)
        want_in_app = pref.instant_in_app if pref else True
        want_push = pref.instant_push if pref else True

        if cfg.in_app_enabled and want_in_app:
            AdminNotification.objects.create(
                recipient=admin_user,
                submission_check=check,
                title=title[:255],
                message=message,
                status=check.status,
                link_url=meta.get('link_url', '')[:500],
            )
            notified_any = True

        if cfg.push_enabled and want_push and getattr(settings, 'NOTIFICATIONS_ENABLED', False):
            subs = PushSubscription.objects.filter(user=admin_user)
            if subs.exists():
                from .views.bge import _send_push
                for sub in subs:
                    try:
                        _send_push(sub, title[:120], message[:200], url=meta.get('link_url', '/'))
                        notified_any = True
                    except Exception as exc:
                        logger.warning("Admin push failed (user=%s): %s", admin_user.pk, exc)

    return notified_any


def process_submission(obj, trigger: str, bge=None, actor=None):
    """
    Main entry point called explicitly from submit/sign endpoints.

    1. Runs completeness rules and stores SubmissionCheck.
    2. Enforces 10-minute idempotency per (object, trigger, status).
    3. Sends BGE acknowledgement (email + optional SMS) when NOTIFICATIONS_ENABLED=True.
    4. Creates instant admin in-app bell notification (+ Web Push when enabled).
    """
    target_obj = obj.work_order if isinstance(obj, WorkOrderSubmission) else obj
    ct = ContentType.objects.get_for_model(target_obj.__class__)
    meta = describe_submission(obj)
    resolved_bge = bge or meta.get('bge')

    overall_status, items = evaluate_submission(obj)
    check = SubmissionCheck.objects.create(
        content_type=ct,
        object_id=target_obj.pk,
        bge=resolved_bge,
        trigger=trigger,
        status=overall_status,
        items=items,
    )

    cfg = NotificationSettings.get_solo()
    now = timezone.now()
    window_start = now - timedelta(minutes=IDEMPOTENCY_WINDOW_MINUTES)

    # Idempotency: suppress duplicate BGE send for same (object, trigger, status) within 10 min
    recent_dup = SubmissionCheck.objects.filter(
        content_type=ct,
        object_id=target_obj.pk,
        trigger=trigger,
        status=overall_status,
        notified_bge_at__gte=window_start,
    ).exclude(pk=check.pk).exists()

    if getattr(settings, 'NOTIFICATIONS_ENABLED', False) and not recent_dup and resolved_bge:
        subject, body, sms_text = render_bge_acknowledgement(check, meta, cfg)
        bge_notified = False
        if cfg.email_enabled:
            if _send_bge_email(resolved_bge, subject, body, actor=actor):
                bge_notified = True
        if cfg.sms_enabled:
            if _send_bge_sms(resolved_bge, sms_text, actor=actor):
                bge_notified = True
        if bge_notified:
            check.notified_bge_at = timezone.now()
            check.save(update_fields=['notified_bge_at'])

    # Instant admin notification (in-app bell works whenever in_app_enabled=True; push respects NOTIFICATIONS_ENABLED)
    recent_admin_dup = SubmissionCheck.objects.filter(
        content_type=ct,
        object_id=target_obj.pk,
        trigger=trigger,
        status=overall_status,
        notified_admin_at__gte=window_start,
    ).exclude(pk=check.pk).exists()

    if not recent_admin_dup:
        if _notify_admins_instant(check, meta, cfg):
            check.notified_admin_at = timezone.now()
            check.save(update_fields=['notified_admin_at'])

    return check
