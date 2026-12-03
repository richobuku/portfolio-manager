from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    PortfolioViewSet, InvestmentViewSet, TransactionViewSet,
    MSMEViewSet, BusinessGrowthExpertViewSet, SupportRequestViewSet,
    TrainingSessionViewSet, AttendanceViewSet, TrainingTopicViewSet,
    CohortViewSet, BGEGroupViewSet, MSMEReportViewSet, GroupReportViewSet,
    GroupReportContributionViewSet, BGEUserViewSet, WorkOrderViewSet,
    GroupReportAttendanceViewSet, ProgrammeGroupViewSet, MSMEGrowthSnapshotViewSet,
    VisitReportTemplateViewSet, TrainingFacilitationAssignmentViewSet,
    TrainingReportViewSet, AnnualReviewReportViewSet, MentorTrainingReportViewSet,
    BGEParticipantTrainingReportViewSet,
    TshirtReceiptViewSet, TshirtReceiptEntryViewSet,
    WorkOrderSubmissionViewSet, WorkOrderPaymentViewSet, WorkOrderAttachmentViewSet,
    PlannedVisitViewSet,
    EnterpriseImprovementPlanViewSet,
    EnterpriseImprovementPlanMeetingViewSet,
    FinancialImprovementActionPlanViewSet,
    FinancialImprovementPlanMeetingViewSet,
    push_subscribe, push_unsubscribe, push_vapid_key,
    bulk_email_view, bulk_email_log_view,
    bulk_sms_view, bulk_sms_log_view, bulk_sms_balance_view,
    scheduled_messages_view, scheduled_message_cancel_view, scheduled_messages_process_view,
    google_calendar_connect_view, google_calendar_callback_view,
    google_calendar_status_view, google_calendar_disconnect_view,
    google_calendar_sync_now_view,
    upload_bge_photo_view, list_bge_photos_view, download_bge_photo_view,
    DiagnosticSummaryAnalyticsView, DiagnosticCohortComparisonView, MSMEProgressDetailView,
    DiagnosticExcelExportView,
)
from .auth_views import health_check_view, login_view, logout_view, google_login_view, request_password_reset, confirm_password_reset, change_password_view
from .views.smart_assign import smart_assign, smart_assign_export
from .views.notifications import (
    submission_checks_list_view,
    admin_notifications_view,
    admin_notifications_mark_read_view,
)
from .blockchain.api_views import (
    BlockchainTransactionViewSet, SmartContractViewSet, TokenViewSet,
    MSMEFundingContractViewSet, InvestmentPoolViewSet, DecentralizedIdentityViewSet,
)

router = DefaultRouter()
router.register(r'portfolios', PortfolioViewSet)
router.register(r'investments', InvestmentViewSet)
router.register(r'transactions', TransactionViewSet)
router.register(r'msmes', MSMEViewSet)
router.register(r'experts', BusinessGrowthExpertViewSet)
router.register(r'cohorts', CohortViewSet)
router.register(r'bge-groups', BGEGroupViewSet)
router.register(r'programme-groups', ProgrammeGroupViewSet)
router.register(r'growth-snapshots', MSMEGrowthSnapshotViewSet, basename='growth-snapshot')
router.register(r'support-requests', SupportRequestViewSet)
router.register(r'training-sessions', TrainingSessionViewSet, basename='training-session')
router.register(r'attendance', AttendanceViewSet)
router.register(r'training-topics', TrainingTopicViewSet)
router.register(r'reports', MSMEReportViewSet, basename='report')
router.register(r'group-reports', GroupReportViewSet, basename='group-report')
router.register(r'group-report-contributions', GroupReportContributionViewSet, basename='group-report-contribution')
router.register(r'group-report-attendance', GroupReportAttendanceViewSet, basename='group-report-attendance')
router.register(r'bge-users', BGEUserViewSet, basename='bge-user')
router.register(r'work-orders', WorkOrderViewSet, basename='work-order')
router.register(r'work-order-submissions', WorkOrderSubmissionViewSet, basename='work-order-submission')
router.register(r'work-order-payments', WorkOrderPaymentViewSet, basename='work-order-payment')
router.register(r'work-order-attachments', WorkOrderAttachmentViewSet, basename='work-order-attachment')
router.register(r'visit-templates', VisitReportTemplateViewSet, basename='visit-template')
router.register(r'facilitation-assignments', TrainingFacilitationAssignmentViewSet, basename='facilitation-assignment')
router.register(r'training-reports', TrainingReportViewSet, basename='training-report')
router.register(r'annual-reviews', AnnualReviewReportViewSet, basename='annual-review')
router.register(r'mentor-reports', MentorTrainingReportViewSet, basename='mentor-report')
router.register(r'participant-training-reports', BGEParticipantTrainingReportViewSet, basename='participant-training-report')
router.register(r'tshirt-receipts', TshirtReceiptViewSet, basename='tshirt-receipt')
router.register(r'tshirt-entries', TshirtReceiptEntryViewSet, basename='tshirt-entry')
router.register(r'planned-visits', PlannedVisitViewSet, basename='planned-visit')
router.register(r'enterprise-improvement-plans', EnterpriseImprovementPlanViewSet, basename='enterprise-improvement-plan')
router.register(r'tbip-meetings', EnterpriseImprovementPlanMeetingViewSet, basename='tbip-meeting')
router.register(r'financial-improvement-plans', FinancialImprovementActionPlanViewSet, basename='financial-improvement-plan')
router.register(r'fiap-meetings', FinancialImprovementPlanMeetingViewSet, basename='fiap-meeting')

router.register(r'blockchain/transactions', BlockchainTransactionViewSet)
router.register(r'blockchain/contracts', SmartContractViewSet)
router.register(r'blockchain/tokens', TokenViewSet)
router.register(r'blockchain/funding-contracts', MSMEFundingContractViewSet)
router.register(r'blockchain/investment-pools', InvestmentPoolViewSet)
router.register(r'blockchain/identities', DecentralizedIdentityViewSet)

urlpatterns = [
    # Custom paths that would otherwise be swallowed by the router's <pk> pattern
    # MUST come before path('api/', include(router.urls))
    path('api/msmes/smart-assign/export/', smart_assign_export, name='smart_assign_export'),
    path('api/msmes/smart-assign/',        smart_assign,        name='smart_assign'),
    path('api/', include(router.urls)),
    path('health/', health_check_view, name='health_check'),
    path('api/health/', health_check_view, name='api_health_check'),
    path('healthz/', health_check_view, name='healthz'),
    path('api/auth/login/', login_view, name='api_login'),
    path('api/auth/logout/', logout_view, name='api_logout'),
    path('api/auth/google/', google_login_view, name='api_google_login'),
    path('api/auth/google-calendar/connect/', google_calendar_connect_view, name='google_calendar_connect'),
    path('api/auth/google-calendar/callback/', google_calendar_callback_view, name='google_calendar_callback'),
    path('api/auth/google-calendar/status/', google_calendar_status_view, name='google_calendar_status'),
    path('api/auth/google-calendar/disconnect/', google_calendar_disconnect_view, name='google_calendar_disconnect'),
    path('api/auth/google-calendar/sync-now/', google_calendar_sync_now_view, name='google_calendar_sync_now'),
    path('api/auth/password-reset/', request_password_reset, name='api_password_reset'),
    path('api/auth/password-reset/confirm/', confirm_password_reset, name='api_password_reset_confirm'),
    path('api/auth/change-password/', change_password_view, name='api_change_password'),
    path('api/push/subscribe/', push_subscribe, name='push_subscribe'),
    path('api/push/unsubscribe/', push_unsubscribe, name='push_unsubscribe'),
    path('api/push/vapid-key/', push_vapid_key, name='push_vapid_key'),
    path('api/bulk-email/', bulk_email_view, name='bulk_email'),
    path('api/bulk-email/log/', bulk_email_log_view, name='bulk_email_log'),
    path('api/bulk-sms/', bulk_sms_view, name='bulk_sms'),
    path('api/bulk-sms/balance/', bulk_sms_balance_view, name='bulk_sms_balance'),
    path('api/bulk-sms/log/', bulk_sms_log_view, name='bulk_sms_log'),
    path('api/scheduled-messages/', scheduled_messages_view, name='scheduled_messages'),
    path('api/scheduled-messages/<int:pk>/cancel/', scheduled_message_cancel_view, name='scheduled_message_cancel'),
    path('api/scheduled-messages/process/', scheduled_messages_process_view, name='scheduled_messages_process'),
    path('api/bges/upload-photo/', upload_bge_photo_view, name='bge_upload_photo'),
    path('api/bges/photos/', list_bge_photos_view, name='bge_list_photos'),
    path('api/bges/photos/<int:photo_id>/download/', download_bge_photo_view, name='bge_download_photo'),
    # Phase 3e: Submission completeness checks & admin notifications
    path('api/submission-checks/', submission_checks_list_view, name='submission_checks_list'),
    path('api/notifications/', admin_notifications_view, name='admin_notifications'),
    path('api/notifications/mark-read/', admin_notifications_mark_read_view, name='admin_notifications_mark_read'),
    # Diagnostic Analytics & Progress Reporting
    path('api/diagnostics/analytics/summary/', DiagnosticSummaryAnalyticsView.as_view(), name='diagnostic_summary_analytics'),
    path('api/diagnostics/analytics/cohorts/', DiagnosticCohortComparisonView.as_view(), name='diagnostic_cohort_analytics'),
    path('api/diagnostics/analytics/export-excel/', DiagnosticExcelExportView.as_view(), name='diagnostic_export_excel'),
    path('api/diagnostics/msmes/<int:pk>/progress/', MSMEProgressDetailView.as_view(), name='msme_progress_detail'),
]
