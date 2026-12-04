import logging
from django.db.models import Q, Case, When, Value, BooleanField
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied
from django.http import HttpResponse
from django.utils import timezone

from ..models import TrainingReport, AnnualReviewReport, MentorTrainingReport, BGEParticipantTrainingReport
from ..serializers import (
    TrainingReportSerializer, TrainingReportListSerializer,
    AnnualReviewReportSerializer,
    MentorTrainingReportSerializer, MentorTrainingReportListSerializer,
    BGEParticipantTrainingReportSerializer,
)
from .mixins import (
    ProgrammeManagerReadOnlyMixin, ViewerReadOnlyMixin,
    _managed_groups, _is_viewer, _is_programme_manager, _safe_filename,
)

logger = logging.getLogger(__name__)


class TrainingReportViewSet(ProgrammeManagerReadOnlyMixin, ViewerReadOnlyMixin, viewsets.ModelViewSet):
    """
    CRUD for training session reports.
    - BGEs can create/edit reports for sessions linked to their assignments.
    - Admins and programme managers see everything.
    """
    serializer_class   = TrainingReportSerializer
    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        if self.action == 'list':
            return TrainingReportListSerializer
        return TrainingReportSerializer

    def get_queryset(self):
        user = self.request.user
        qs = TrainingReport.objects.select_related('session', 'bge')
        if user.is_staff or user.is_superuser or _is_viewer(user):
            pass
        elif _is_programme_manager(user):
            group_ids = _managed_groups(user) or []
            qs = qs.filter(
                session__businesses__programme_groups__in=group_ids
            ).distinct()
        else:
            try:
                bge = user.bge_profile
                qs = qs.filter(
                    Q(bge=bge) |
                    Q(session__facilitation_assignments__bge=bge, session__facilitation_assignments__role='lead')
                ).distinct()
            except Exception:
                return qs.none()
        bge_id = self.request.query_params.get('bge')
        if bge_id:
            qs = qs.filter(bge_id=bge_id)
        session_id = self.request.query_params.get('session')
        if session_id:
            qs = qs.filter(session_id=session_id)
        st = self.request.query_params.get('status')
        if st:
            qs = qs.filter(status=st)
        date_from = self.request.query_params.get('date_from')
        if date_from:
            qs = qs.filter(session__date__gte=date_from)
        date_to = self.request.query_params.get('date_to')
        if date_to:
            qs = qs.filter(session__date__lte=date_to)
        search = (self.request.query_params.get('search') or '').strip()
        if search:
            qs = qs.filter(
                Q(session__title__icontains=search) |
                Q(session__location__icontains=search) |
                Q(bge__name__icontains=search)
            )
        return qs.order_by('-session__date', '-id')

    def create(self, request, *args, **kwargs):
        session_id = request.data.get('session')
        if session_id:
            existing = TrainingReport.objects.filter(session_id=session_id).first()
            if existing:
                serializer = self.get_serializer(existing, data=request.data, partial=True)
                serializer.is_valid(raise_exception=True)
                self.perform_update(serializer)
                return Response(serializer.data, status=status.HTTP_200_OK)
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        bge = None
        try:
            bge = self.request.user.bge_profile
        except Exception:
            pass
        report = serializer.save(bge=bge)
        if report.status == 'submitted':
            try:
                from ..submission_notifications import process_submission
                process_submission(report, 'training_report_submitted', bge=report.bge, actor=self.request.user)
            except Exception:
                pass

    def perform_update(self, serializer):
        user = self.request.user
        report = self.get_object()
        prev_status = report.status
        new_status = serializer.validated_data.get('status')
        # Prevent non-admins from self-reverting a submitted report back to draft
        if new_status == 'draft' and prev_status == 'submitted':
            if not (user.is_staff or user.is_superuser):
                raise PermissionDenied("Only admins can revert a submitted report.")
        data = {}
        if new_status == 'submitted' and prev_status != 'submitted':
            data['submitted_at'] = timezone.now()
        updated = serializer.save(**data)
        if new_status == 'submitted' and prev_status != 'submitted':
            try:
                from ..submission_notifications import process_submission
                process_submission(updated, 'training_report_submitted', bge=updated.bge, actor=user)
            except Exception:
                pass

    @action(detail=True, methods=['post'], url_path='revert')
    def revert(self, request, pk=None):
        """Admin-only: revert a submitted training report back to draft."""
        if not (request.user.is_staff or request.user.is_superuser):
            raise PermissionDenied("Only admins can revert reports.")
        report = self.get_object()
        if report.status == 'draft':
            return Response({'detail': 'Report is already a draft.'}, status=status.HTTP_400_BAD_REQUEST)
        report.status = 'draft'
        report.submitted_at = None
        report.save(update_fields=['status', 'submitted_at'])
        return Response(TrainingReportSerializer(report, context={'request': request}).data)

    @action(detail=True, methods=['get'], url_path='pdf')
    def pdf(self, request, pk=None):
        """Render this training report as a branded PDF."""
        from ..pdf_reports import render_training_report
        report = self.get_object()
        safe = report.session.title[:40].replace(' ', '_')
        fname = _safe_filename(f"TrainingReport_{safe}_{report.session.date}.pdf")
        dl = request.query_params.get('dl')
        buf = render_training_report(report)
        resp = HttpResponse(buf.read(), content_type='application/pdf')
        disposition = 'attachment' if dl else 'inline'
        resp['Content-Disposition'] = f'{disposition}; filename="{fname}"'
        return resp


class AnnualReviewReportViewSet(ProgrammeManagerReadOnlyMixin, ViewerReadOnlyMixin, viewsets.ModelViewSet):
    """Annual / quarterly / mid-term review reports authored by a single BGE.

    A BGE selects which of their MSMEs to include (attendance list) and writes
    a narrative summary. No financial data is captured here — that lives in
    GrowthSnapshot records. Admins see all; BGEs see only their own.
    """
    serializer_class  = AnnualReviewReportSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.is_staff or user.is_superuser:
            qs = AnnualReviewReport.objects.all()
        elif _is_viewer(user):
            qs = AnnualReviewReport.objects.all()
        elif _is_programme_manager(user):
            group_ids = _managed_groups(user) or []
            qs = AnnualReviewReport.objects.filter(
                msmes_reviewed__programme_groups__in=group_ids
            ).distinct()
        else:
            try:
                qs = AnnualReviewReport.objects.filter(bge=user.bge_profile)
            except Exception:
                qs = AnnualReviewReport.objects.none()

        period = self.request.query_params.get('period')
        if period:
            qs = qs.filter(review_period=period)
        status_filter = self.request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        bge_id = self.request.query_params.get('bge')
        if bge_id:
            qs = qs.filter(bge_id=bge_id)
        return (
            qs.defer('submitted_pdf_data')
            .annotate(
                annotated_has_submitted_pdf=Case(
                    When(submitted_pdf_data__isnull=False, then=Value(True)),
                    default=Value(False),
                    output_field=BooleanField(),
                )
            )
            .select_related('bge')
            .prefetch_related('msmes_reviewed')
            .order_by('-created_at', '-id')
        )

    def perform_create(self, serializer):
        bge = None
        try:
            bge = self.request.user.bge_profile
        except Exception:
            pass
        report = serializer.save(bge=bge)
        if report.status == 'submitted':
            try:
                from ..submission_notifications import process_submission
                process_submission(report, 'mentor_report_submitted', bge=report.bge, actor=self.request.user)
            except Exception:
                pass

    def perform_update(self, serializer):
        prev_status = serializer.instance.status
        new_status = serializer.validated_data.get('status')
        data = {}
        if new_status == 'submitted':
            data['submitted_at'] = timezone.now()
        updated = serializer.save(**data)
        if new_status == 'submitted' and prev_status != 'submitted':
            try:
                from ..submission_notifications import process_submission
                process_submission(updated, 'mentor_report_submitted', bge=updated.bge, actor=self.request.user)
            except Exception:
                pass


class MentorTrainingReportViewSet(ProgrammeManagerReadOnlyMixin, ViewerReadOnlyMixin, viewsets.ModelViewSet):
    """
    Training reports filed by mentor BGEs.
    - A mentor BGE can only create/edit their own report for sessions they are assigned to.
    - Admins and programme managers see all mentor reports.
    """
    serializer_class   = MentorTrainingReportSerializer
    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        if self.action == 'list':
            return MentorTrainingReportListSerializer
        return MentorTrainingReportSerializer

    def get_queryset(self):
        user = self.request.user
        qs = MentorTrainingReport.objects.select_related(
            'session', 'bge'
        ).prefetch_related(
            'session__facilitation_assignments__bge',
        )
        if self.action != 'list':
            qs = qs.prefetch_related('session__businesses', 'session__attendances__msme')
        if user.is_staff or user.is_superuser or _is_viewer(user):
            pass
        elif _is_programme_manager(user):
            group_ids = _managed_groups(user) or []
            qs = qs.filter(
                session__businesses__programme_groups__in=group_ids
            ).distinct()
        else:
            try:
                qs = qs.filter(bge=user.bge_profile)
            except Exception:
                return qs.none()
        bge_id = self.request.query_params.get('bge')
        if bge_id:
            qs = qs.filter(bge_id=bge_id)
        st = self.request.query_params.get('status')
        if st:
            qs = qs.filter(status=st)
        date_from = self.request.query_params.get('date_from')
        if date_from:
            qs = qs.filter(session__date__gte=date_from)
        date_to = self.request.query_params.get('date_to')
        if date_to:
            qs = qs.filter(session__date__lte=date_to)
        search = (self.request.query_params.get('search') or '').strip()
        if search:
            qs = qs.filter(
                Q(session__title__icontains=search) |
                Q(bge__name__icontains=search) |
                Q(mentoring_activities__icontains=search)
            )
        return qs.order_by('-session__date', '-id')

    def perform_create(self, serializer):
        bge = None
        try:
            bge = self.request.user.bge_profile
            # verify BGE is actually a mentor on this session
            session = serializer.validated_data.get('session')
            if session and not session.facilitation_assignments.filter(bge=bge, role='mentor').exists():
                raise PermissionDenied("You are not assigned as a mentor for this session.")
        except PermissionDenied:
            raise
        except Exception:
            pass
        report = serializer.save(bge=bge)
        if report.status == 'submitted':
            try:
                from ..submission_notifications import process_submission
                process_submission(report, 'mentor_report_submitted', bge=report.bge, actor=self.request.user)
            except Exception:
                pass

    def perform_update(self, serializer):
        prev_status = serializer.instance.status
        new_status = serializer.validated_data.get('status')
        data = {}
        if new_status == 'submitted':
            data['submitted_at'] = timezone.now()
        updated = serializer.save(**data)
        if new_status == 'submitted' and prev_status != 'submitted':
            try:
                from ..submission_notifications import process_submission
                process_submission(updated, 'mentor_report_submitted', bge=updated.bge, actor=self.request.user)
            except Exception:
                pass

    @action(detail=True, methods=['post'], url_path='revert')
    def revert(self, request, pk=None):
        """Admin-only: revert a submitted mentor report back to draft."""
        if not (request.user.is_staff or request.user.is_superuser):
            raise PermissionDenied("Only admins can revert reports.")
        report = self.get_object()
        if report.status == 'draft':
            return Response({'detail': 'Report is already a draft.'}, status=status.HTTP_400_BAD_REQUEST)
        report.status = 'draft'
        report.submitted_at = None
        report.save(update_fields=['status', 'submitted_at'])
        return Response(MentorTrainingReportSerializer(report, context={'request': request}).data)

    @action(detail=True, methods=['get'], url_path='pdf')
    def pdf(self, request, pk=None):
        """Render this mentor training report as a branded PDF."""
        from ..pdf_reports import render_mentor_report
        report = self.get_object()
        safe = report.session.title[:40].replace(' ', '_')
        fname = _safe_filename(f"MentorReport_{safe}_{report.session.date}.pdf")
        dl = request.query_params.get('dl')
        buf = render_mentor_report(report)
        resp = HttpResponse(buf.read(), content_type='application/pdf')
        disposition = 'attachment' if dl else 'inline'
        resp['Content-Disposition'] = f'{disposition}; filename="{fname}"'
        return resp


class BGEParticipantTrainingReportViewSet(ProgrammeManagerReadOnlyMixin, ViewerReadOnlyMixin, viewsets.ModelViewSet):
    """
    Reports filed by a BGE who attended a training as a participant.
    BGEs can create/edit only their own reports; admins see all.
    """
    serializer_class   = BGEParticipantTrainingReportSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = BGEParticipantTrainingReport.objects.select_related('bge')
        if user.is_staff or user.is_superuser:
            pass
        elif _is_viewer(user):
            pass
        elif _is_programme_manager(user):
            pass
        else:
            try:
                qs = qs.filter(bge=user.bge_profile)
            except Exception:
                return qs.none()
        bge_id = self.request.query_params.get('bge')
        if bge_id:
            qs = qs.filter(bge_id=bge_id)
        st = self.request.query_params.get('status')
        if st:
            qs = qs.filter(status=st)
        date_from = self.request.query_params.get('date_from')
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)
        date_to = self.request.query_params.get('date_to')
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)
        search = (self.request.query_params.get('search') or '').strip()
        if search:
            qs = qs.filter(
                Q(training_title__icontains=search) |
                Q(bge__name__icontains=search) |
                Q(venue__icontains=search)
            )
        return qs.order_by('-created_at', '-id')

    def perform_create(self, serializer):
        bge = None
        try:
            bge = self.request.user.bge_profile
        except Exception:
            pass
        report = serializer.save(bge=bge)
        if report.status == 'submitted':
            try:
                from ..submission_notifications import process_submission
                process_submission(report, 'mentor_report_submitted', bge=report.bge, actor=self.request.user)
            except Exception:
                pass

    def perform_update(self, serializer):
        prev_status = serializer.instance.status
        new_status = serializer.validated_data.get('status')
        data = {}
        if new_status == 'submitted':
            data['submitted_at'] = timezone.now()
        updated = serializer.save(**data)
        if new_status == 'submitted' and prev_status != 'submitted':
            try:
                from ..submission_notifications import process_submission
                process_submission(updated, 'mentor_report_submitted', bge=updated.bge, actor=self.request.user)
            except Exception:
                pass

    @action(detail=True, methods=['post'], url_path='revert')
    def revert(self, request, pk=None):
        """Admin-only: revert a submitted participant report back to draft."""
        if not (request.user.is_staff or request.user.is_superuser):
            raise PermissionDenied("Only admins can revert reports.")
        report = self.get_object()
        if report.status == 'draft':
            return Response({'detail': 'Report is already a draft.'}, status=status.HTTP_400_BAD_REQUEST)
        report.status = 'draft'
        report.submitted_at = None
        report.save(update_fields=['status', 'submitted_at'])
        return Response(BGEParticipantTrainingReportSerializer(report, context={'request': request}).data)

    @action(detail=True, methods=['get'], url_path='pdf')
    def pdf(self, request, pk=None):
        """Render this participant training report as a branded PDF."""
        from ..pdf_reports import render_participant_training_report
        report = self.get_object()
        title_safe = (report.training_title or 'Report')[:40].replace(' ', '_')
        fname = _safe_filename(f"ParticipantTraining_{title_safe}_{report.pk}.pdf")
        dl = request.query_params.get('dl')
        buf = render_participant_training_report(report)
        resp = HttpResponse(buf.read(), content_type='application/pdf')
        disposition = 'attachment' if dl else 'inline'
        resp['Content-Disposition'] = f'{disposition}; filename="{fname}"'
        return resp
