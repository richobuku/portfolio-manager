"""
Phase 3e API views:
- GET  /api/submission-checks/?since=<iso>   (admin-only read-only feed for external reviewer / UI)
- GET  /api/notifications/                   (admin in-app bell feed + unread count)
- POST /api/notifications/mark-read/         (mark one or all notifications read)
"""
from django.contrib.contenttypes.models import ContentType
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ..models import AdminNotification, SubmissionCheck
from ..submission_notifications import describe_submission


def serialize_check_summary(check: SubmissionCheck):
    items = check.items or []
    return {
        'id': check.pk,
        'status': check.status,
        'trigger': check.trigger,
        'missing_count': sum(1 for it in items if it.get('status') == 'missing'),
        'warning_count': sum(1 for it in items if it.get('status') == 'warning'),
        'items': items,
        'created_at': check.created_at.isoformat() if check.created_at else None,
    }


def build_latest_checks_map(model_cls, object_ids):
    """Single-query batch loader returning {object_id: summary_dict} for list views (zero N+1)."""
    ids = [int(i) for i in object_ids if i is not None]
    if not ids:
        return {}
    ct = ContentType.objects.get_for_model(model_cls)
    rows = (
        SubmissionCheck.objects
        .filter(content_type=ct, object_id__in=ids)
        .order_by('object_id', '-created_at', '-id')
    )
    latest = {}
    for chk in rows:
        if chk.object_id not in latest:
            latest[chk.object_id] = serialize_check_summary(chk)
    return latest


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def submission_checks_list_view(request):
    """Read-only admin endpoint for pulling recent SubmissionCheck records (e.g. external reviewer)."""
    user = request.user
    if not (user.is_staff or user.is_superuser):
        raise PermissionDenied("Admin token required to view submission checks.")

    qs = (
        SubmissionCheck.objects
        .select_related('bge', 'content_type')
        .defer('bge__signature_data')
        .order_by('-created_at', '-id')
    )

    since_raw = (request.query_params.get('since') or '').strip()
    if since_raw:
        since_dt = parse_datetime(since_raw)
        if since_dt is None:
            return Response(
                {'detail': 'Invalid ISO datetime for `since`.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        qs = qs.filter(created_at__gte=since_dt)

    status_filter = (request.query_params.get('status') or '').strip()
    if status_filter:
        qs = qs.filter(status=status_filter)

    try:
        limit = min(max(int(request.query_params.get('limit', 100)), 1), 500)
    except ValueError:
        limit = 100

    results = []
    for chk in qs[:limit]:
        obj = chk.content_object
        meta = describe_submission(obj) if obj is not None else {}
        results.append({
            'id': chk.pk,
            'object_type': chk.content_type.model if chk.content_type_id else '',
            'object_id': chk.object_id,
            'reference': meta.get('ref', f'{chk.trigger} #{chk.object_id}'),
            'business_name': meta.get('business_name', ''),
            'link_url': meta.get('link_url', ''),
            'bge_id': chk.bge_id,
            'bge_name': chk.bge.name if chk.bge_id else '',
            'bge_code': chk.bge.bge_code if chk.bge_id else '',
            'trigger': chk.trigger,
            'status': chk.status,
            'items': chk.items or [],
            'created_at': chk.created_at.isoformat() if chk.created_at else None,
            'notified_bge_at': chk.notified_bge_at.isoformat() if chk.notified_bge_at else None,
            'notified_admin_at': chk.notified_admin_at.isoformat() if chk.notified_admin_at else None,
        })

    return Response({'count': len(results), 'results': results})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_notifications_view(request):
    """Return unread count + latest 30 in-app notifications for the current admin user."""
    user = request.user
    if not (user.is_staff or user.is_superuser):
        return Response({'unread_count': 0, 'notifications': []})

    base_qs = AdminNotification.objects.filter(recipient=user)
    unread_count = base_qs.filter(is_read=False).count()
    items = [
        {
            'id': n.pk,
            'submission_check_id': n.submission_check_id,
            'title': n.title,
            'message': n.message,
            'status': n.status,
            'link_url': n.link_url,
            'is_read': n.is_read,
            'created_at': n.created_at.isoformat() if n.created_at else None,
        }
        for n in base_qs.order_by('-created_at')[:30]
    ]
    return Response({'unread_count': unread_count, 'notifications': items})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_notifications_mark_read_view(request):
    """Mark a single notification ({id}) or all unread notifications as read."""
    user = request.user
    if not (user.is_staff or user.is_superuser):
        raise PermissionDenied("Admin access required.")

    notif_id = request.data.get('id')
    qs = AdminNotification.objects.filter(recipient=user, is_read=False)
    if notif_id:
        qs = qs.filter(pk=notif_id)
    updated = qs.update(is_read=True)
    unread_count = AdminNotification.objects.filter(recipient=user, is_read=False).count()
    return Response({'marked_read': updated, 'unread_count': unread_count})
