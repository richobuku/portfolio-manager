"""
Rules-based submission completeness checker (Phase 3e).

Every checker returns ``(overall_status, items)`` where:
- ``overall_status`` is one of ``COMPLETE``, ``COMPLETE_WITH_WARNINGS``, ``INCOMPLETE``.
- ``items`` is a list of ``{"item": str, "status": "ok"|"missing"|"warning", "message": str, "fix": str}``.

No AI calls; deterministic and fast.
"""
from django.db.models import Q
from django.utils import timezone

from .completeness_config import (
    GROUP_WO_TYPES,
    MIN_GROUP_SUMMARY_LENGTH,
    MIN_NARRATIVE_LENGTHS,
    NARRATIVE_LABELS,
    TRAINING_WO_TYPES,
)
from .models import (
    BGEParticipantTrainingReport,
    GroupReport,
    MSMEReport,
    MentorTrainingReport,
    SubmissionCheck,
    TrainingReport,
    WorkOrder,
    WorkOrderSubmission,
)


def _rollup_status(items):
    statuses = {it['status'] for it in items}
    if 'missing' in statuses:
        return SubmissionCheck.STATUS_INCOMPLETE
    if 'warning' in statuses:
        return SubmissionCheck.STATUS_COMPLETE_WITH_WARNINGS
    return SubmissionCheck.STATUS_COMPLETE


def check_msme_report(report: MSMEReport):
    """Evaluate completeness rules for an individual MSME visit report."""
    items = []
    today = timezone.localdate()

    # 1. Required narratives present and >= configurable minimum length
    for field, min_len in MIN_NARRATIVE_LENGTHS.items():
        label, fix_tpl = NARRATIVE_LABELS[field]
        text = (getattr(report, field, None) or '').strip()
        if len(text) >= min_len:
            items.append({
                'item': field,
                'status': 'ok',
                'message': f'{label} provided.',
                'fix': '',
            })
        else:
            msg = (
                f'{label} is missing.'
                if not text
                else f'{label} is too short ({len(text)} chars; minimum {min_len}).'
            )
            items.append({
                'item': field,
                'status': 'missing',
                'message': msg,
                'fix': fix_tpl.format(min_len=min_len),
            })

    # 2. visit_date present and not in the future
    if not report.visit_date:
        items.append({
            'item': 'visit_date',
            'status': 'missing',
            'message': 'Visit date is missing.',
            'fix': 'Enter the actual date the visit took place.',
        })
    elif report.visit_date > today:
        items.append({
            'item': 'visit_date',
            'status': 'missing',
            'message': f'Visit date ({report.visit_date}) is in the future.',
            'fix': 'Correct the visit date to today or an earlier date.',
        })
    else:
        items.append({
            'item': 'visit_date',
            'status': 'ok',
            'message': 'Visit date is valid.',
            'fix': '',
        })

    # 3. GPS present -> otherwise WARNING "GPS missing"
    if report.visit_latitude is not None and report.visit_longitude is not None:
        items.append({
            'item': 'gps',
            'status': 'ok',
            'message': 'GPS coordinates captured.',
            'fix': '',
        })
    else:
        items.append({
            'item': 'gps',
            'status': 'warning',
            'message': 'GPS missing',
            'fix': 'Capture your GPS location while at the MSME premises before submitting.',
        })

    # 4. If any financial figure is filled, records_sighted must be answered -> otherwise WARNING
    has_financials = any(
        getattr(report, f, None) is not None
        for f in ('revenue_ugx', 'monthly_profit_ugx', 'total_assets_ugx')
    )
    if has_financials:
        if report.records_sighted is None:
            items.append({
                'item': 'records_sighted',
                'status': 'warning',
                'message': 'Financial figures entered without indicating whether business records were sighted.',
                'fix': 'Answer Yes or No for "Business records sighted" in the report form.',
            })
        else:
            items.append({
                'item': 'records_sighted',
                'status': 'ok',
                'message': 'Records sighted question answered.',
                'fix': '',
            })
    else:
        items.append({
            'item': 'records_sighted',
            'status': 'ok',
            'message': 'No financial figures entered (records sighted not required).',
            'fix': '',
        })

    # 5. Employee counts present (ft/pt male/female)
    emp_fields = (
        'employees_ft_male',
        'employees_ft_female',
        'employees_pt_male',
        'employees_pt_female',
    )
    missing_emp = [f for f in emp_fields if getattr(report, f, None) is None]
    if not missing_emp:
        items.append({
            'item': 'employee_counts',
            'status': 'ok',
            'message': 'Employee counts (full-time & part-time, male & female) provided.',
            'fix': '',
        })
    else:
        items.append({
            'item': 'employee_counts',
            'status': 'missing',
            'message': 'Employee counts incomplete (full-time / part-time male & female).',
            'fix': 'Fill in all four employee count boxes (enter 0 where none apply).',
        })

    # 6. Linked to a work order whose start_date..end_date covers visit_date -> otherwise WARNING
    covered = False
    if report.bge_id and report.visit_date:
        covered = (
            WorkOrder.objects
            .filter(
                Q(bge_id=report.bge_id)
                | Q(co_bges__id=report.bge_id)
                | Q(participant_bges__id=report.bge_id)
            )
            .filter(
                start_date__isnull=False,
                end_date__isnull=False,
                start_date__lte=report.visit_date,
                end_date__gte=report.visit_date,
            )
            .exists()
        )
    if covered:
        items.append({
            'item': 'work_order_period',
            'status': 'ok',
            'message': 'Visit date falls within an active work order period.',
            'fix': '',
        })
    else:
        items.append({
            'item': 'work_order_period',
            'status': 'warning',
            'message': 'visit outside work order period',
            'fix': 'Verify the visit date matches an issued work order period or contact the BDS Coordinator.',
        })

    return _rollup_status(items), items


def check_work_order_pack(work_order: WorkOrder):
    """Evaluate completeness rules for a Work Order payment pack (warnings only for Phase 3e)."""
    items = []

    # 1. Signed work order PDF present
    has_signed_pdf = bool(
        (work_order.signed_pdf and work_order.signed_pdf.name)
        or WorkOrder.objects.filter(pk=work_order.pk, signed_pdf_data__isnull=False).exists()
    )
    if has_signed_pdf:
        items.append({
            'item': 'signed_work_order_pdf',
            'status': 'ok',
            'message': 'Signed work order PDF is on file.',
            'fix': '',
        })
    else:
        items.append({
            'item': 'signed_work_order_pdf',
            'status': 'warning',
            'message': 'Signed work order PDF is not yet uploaded.',
            'fix': 'Open the work order and sign/upload the signed PDF.',
        })

    # 2. Timesheet present
    subs = WorkOrderSubmission.objects.filter(work_order=work_order)
    has_timesheet = subs.filter(
        Q(timesheet_data__isnull=False)
        | (Q(timesheet_file__isnull=False) & ~Q(timesheet_file=''))
    ).exists()
    if has_timesheet:
        items.append({
            'item': 'timesheet',
            'status': 'ok',
            'message': 'Timesheet uploaded.',
            'fix': '',
        })
    else:
        items.append({
            'item': 'timesheet',
            'status': 'warning',
            'message': 'Timesheet not yet uploaded.',
            'fix': 'Upload your completed Excel timesheet under this work order.',
        })

    # 3. Invoice present
    has_invoice = subs.filter(
        Q(invoice_data__isnull=False)
        | (Q(invoice_file__isnull=False) & ~Q(invoice_file=''))
    ).exists()
    if has_invoice:
        items.append({
            'item': 'invoice',
            'status': 'ok',
            'message': 'Invoice uploaded.',
            'fix': '',
        })
    else:
        items.append({
            'item': 'invoice',
            'status': 'warning',
            'message': 'Invoice not yet uploaded.',
            'fix': 'Upload your Excel invoice under this work order.',
        })

    # 4. At least one submitted report dated inside work order period (by work_order_type)
    wo_type = (work_order.work_order_type or '').strip()
    has_report = False
    if work_order.bge_id:
        date_filter = {}
        if work_order.start_date:
            date_filter['visit_date__gte'] = work_order.start_date
        if work_order.end_date:
            date_filter['visit_date__lte'] = work_order.end_date

        if wo_type in GROUP_WO_TYPES:
            has_report = GroupReport.objects.filter(
                Q(team_lead_id=work_order.bge_id) | Q(attendees__id=work_order.bge_id),
                status__in=['submitted', 'approved'],
                **date_filter,
            ).exists()
        elif wo_type in TRAINING_WO_TYPES:
            tr_date = {}
            if work_order.start_date:
                tr_date['session__date__gte'] = work_order.start_date
            if work_order.end_date:
                tr_date['session__date__lte'] = work_order.end_date
            has_report = (
                TrainingReport.objects.filter(
                    bge_id=work_order.bge_id,
                    status__in=['submitted', 'approved'],
                    **tr_date,
                ).exists()
                or MentorTrainingReport.objects.filter(
                    bge_id=work_order.bge_id,
                    status__in=['submitted', 'approved'],
                    **tr_date,
                ).exists()
                or BGEParticipantTrainingReport.objects.filter(
                    bge_id=work_order.bge_id,
                    status__in=['submitted', 'approved'],
                ).exists()
            )
        else:
            has_report = MSMEReport.objects.filter(
                bge_id=work_order.bge_id,
                status__in=['submitted', 'reviewed'],
                **date_filter,
            ).exists()

    if has_report:
        items.append({
            'item': 'supporting_reports',
            'status': 'ok',
            'message': 'At least one submitted report covers this work order period.',
            'fix': '',
        })
    else:
        items.append({
            'item': 'supporting_reports',
            'status': 'warning',
            'message': 'No submitted visit/group/training report found within this work order period.',
            'fix': 'Submit your visit or activity report(s) covering the work order dates.',
        })

    return _rollup_status(items), items


def check_other_report(obj):
    """Generic completeness check for GroupReport, TrainingReport, MentorTrainingReport, ParticipantTrainingReport."""
    items = []
    today = timezone.localdate()

    # Date check
    report_date = getattr(obj, 'visit_date', None)
    if report_date is None and hasattr(obj, 'session') and obj.session_id:
        report_date = getattr(obj.session, 'date', None)

    if report_date and report_date > today:
        items.append({
            'item': 'report_date',
            'status': 'missing',
            'message': f'Report date ({report_date}) is in the future.',
            'fix': 'Correct the report date to today or an earlier date.',
        })
    elif report_date:
        items.append({
            'item': 'report_date',
            'status': 'ok',
            'message': 'Report date is valid.',
            'fix': '',
        })
    else:
        items.append({
            'item': 'report_date',
            'status': 'warning',
            'message': 'Report date is not set.',
            'fix': 'Ensure a valid activity or session date is recorded.',
        })

    # Check that at least one narrative field has meaningful content
    narrative_candidates = (
        'summary', 'activities_conducted', 'key_outcomes', 'recommendations',
        'observations', 'key_takeaways', 'facilitation_summary', 'challenges',
        'next_steps', 'highlights', 'content_delivered', 'mentee_feedback',
    )
    longest = 0
    for f in narrative_candidates:
        val = getattr(obj, f, None)
        if isinstance(val, str):
            longest = max(longest, len(val.strip()))

    if longest >= MIN_GROUP_SUMMARY_LENGTH:
        items.append({
            'item': 'narrative_summary',
            'status': 'ok',
            'message': 'Report narrative provided.',
            'fix': '',
        })
    else:
        items.append({
            'item': 'narrative_summary',
            'status': 'missing',
            'message': 'Report narrative/summary is missing or too brief.',
            'fix': f'Add a clear summary of activities and outcomes (at least {MIN_GROUP_SUMMARY_LENGTH} characters).',
        })

    return _rollup_status(items), items


def evaluate_submission(obj):
    """Dispatch completeness check based on model type."""
    if isinstance(obj, MSMEReport):
        return check_msme_report(obj)
    if isinstance(obj, WorkOrder):
        return check_work_order_pack(obj)
    if isinstance(obj, WorkOrderSubmission):
        return check_work_order_pack(obj.work_order)
    return check_other_report(obj)
