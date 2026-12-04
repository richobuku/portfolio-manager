function getApiBaseUrl() {
  if (typeof window !== 'undefined') {
    const { hostname } = window.location;
    // Always use official custom domain when on bds.glowi.africa
    if (hostname === 'bds.glowi.africa') {
      return 'https://api.bds.glowi.africa';
    }
  }

  const envUrl = (process.env.REACT_APP_API_URL || '').trim().replace(/[\r\n\s]+/g, '').replace(/\/+$/, '');
  // Discard deprecated onrender.com URLs baked into Vercel build environment
  if (envUrl && !envUrl.includes('onrender.com')) {
    return envUrl;
  }

  if (typeof window !== 'undefined') {
    const { hostname, protocol } = window.location;
    // Production deployments (custom domain or Vercel preview)
    if (hostname === 'bds.glowi.africa' || hostname.endsWith('vercel.app')) {
      return 'https://api.bds.glowi.africa';
    }
    // Any HTTPS site cannot connect to insecure HTTP 127.0.0.1 due to Mixed Content
    if (protocol === 'https:') {
      return 'https://api.bds.glowi.africa';
    }
  }
  return 'http://127.0.0.1:8000';
}

const API_BASE_URL = getApiBaseUrl().trim().replace(/[\r\n\s]+/g, '').replace(/\/+$/, '');

export const API_ENDPOINTS = {
  HEALTH:             `${API_BASE_URL}/api/health/`,
  LOGIN:              `${API_BASE_URL}/api/auth/login/`,
  LOGOUT:             `${API_BASE_URL}/api/auth/logout/`,
  GOOGLE_LOGIN:       `${API_BASE_URL}/api/auth/google/`,
  PASSWORD_RESET:         `${API_BASE_URL}/api/auth/password-reset/`,
  PASSWORD_RESET_CONFIRM: `${API_BASE_URL}/api/auth/password-reset/confirm/`,
  MSMES:              `${API_BASE_URL}/api/msmes/`,
  EXPERTS:            `${API_BASE_URL}/api/experts/`,
  COHORTS:            `${API_BASE_URL}/api/cohorts/`,
  BGE_GROUPS:         `${API_BASE_URL}/api/bge-groups/`,
  REPORTS:            `${API_BASE_URL}/api/reports/`,
  GROUP_REPORTS:      `${API_BASE_URL}/api/group-reports/`,
  GROUP_REPORT_CONTRIBUTIONS: `${API_BASE_URL}/api/group-report-contributions/`,
  GROUP_REPORT_ATTENDANCE:    `${API_BASE_URL}/api/group-report-attendance/`,
  WORK_ORDERS:        `${API_BASE_URL}/api/work-orders/`,
  BGE_USERS:          `${API_BASE_URL}/api/bge-users/`,
  SUPPORT_REQUESTS:   `${API_BASE_URL}/api/support-requests/`,
  TRAINING_SESSIONS:  `${API_BASE_URL}/api/training-sessions/`,
  ATTENDANCE:              `${API_BASE_URL}/api/attendance/`,
  ATTENDANCE_SUMMARY:      `${API_BASE_URL}/api/attendance/summary/`,
  TRAINING_TOPICS:    `${API_BASE_URL}/api/training-topics/`,
  MSME_ANALYTICS:     `${API_BASE_URL}/api/msmes/analytics/`,
  EXPERT_LEADERBOARD: `${API_BASE_URL}/api/experts/leaderboard/`,
  UPLOAD_MSMES:       `${API_BASE_URL}/api/msmes/upload/`,
  UPLOAD_MSMES_TEMPLATE: `${API_BASE_URL}/api/msmes/upload-template/`,
  UPLOAD_EXPERTS:     `${API_BASE_URL}/api/experts/upload/`,
  PROGRAMME_GROUPS:   `${API_BASE_URL}/api/programme-groups/`,
  GROWTH_SNAPSHOTS:   `${API_BASE_URL}/api/growth-snapshots/`,
  VISIT_TEMPLATES:            `${API_BASE_URL}/api/visit-templates/`,
  FACILITATION_ASSIGNMENTS:  `${API_BASE_URL}/api/facilitation-assignments/`,
  TRAINING_REPORTS:          `${API_BASE_URL}/api/training-reports/`,
  ANNUAL_REVIEWS:            `${API_BASE_URL}/api/annual-reviews/`,
  BULK_EMAIL:                `${API_BASE_URL}/api/bulk-email/`,
  MENTOR_REPORTS:            `${API_BASE_URL}/api/mentor-reports/`,
  PARTICIPANT_TRAINING_REPORTS: `${API_BASE_URL}/api/participant-training-reports/`,
  TSHIRT_RECEIPTS:           `${API_BASE_URL}/api/tshirt-receipts/`,
  TSHIRT_ENTRIES:            `${API_BASE_URL}/api/tshirt-entries/`,
  WORK_ORDER_SUBMISSIONS:    `${API_BASE_URL}/api/work-order-submissions/`,
  WORK_ORDER_PAYMENTS:       `${API_BASE_URL}/api/work-order-payments/`,
  WORK_ORDER_ATTACHMENTS:    `${API_BASE_URL}/api/work-order-attachments/`,
  PLANNED_VISITS:            `${API_BASE_URL}/api/planned-visits/`,
  ENTERPRISE_IMPROVEMENT_PLANS: `${API_BASE_URL}/api/enterprise-improvement-plans/`,
  TBIP_MEETINGS:              `${API_BASE_URL}/api/tbip-meetings/`,
  FINANCIAL_IMPROVEMENT_PLANS:  `${API_BASE_URL}/api/financial-improvement-plans/`,
  DIAGNOSTIC_SUMMARY:        `${API_BASE_URL}/api/diagnostics/analytics/summary/`,
  DIAGNOSTIC_COHORTS:        `${API_BASE_URL}/api/diagnostics/analytics/cohorts/`,
  DIAGNOSTIC_EXPORT_EXCEL:   `${API_BASE_URL}/api/diagnostics/analytics/export-excel/`,
  SUBMISSION_CHECKS:         `${API_BASE_URL}/api/submission-checks/`,
  NOTIFICATIONS:             `${API_BASE_URL}/api/notifications/`,
  NOTIFICATIONS_MARK_READ:   `${API_BASE_URL}/api/notifications/mark-read/`,
};

export const EXPERT_SEND_EMAIL_URL  = (id) => `${API_BASE_URL}/api/experts/${id}/send-email/`;
export const EXPERT_PREVIEW_EMAIL_URL = (id) => `${API_BASE_URL}/api/experts/${id}/preview-email/`;
export const EXPERT_UPLOAD_SIGNATURE_URL  = (id) => `${API_BASE_URL}/api/experts/${id}/upload-signature/`;
export const EXPERT_ROTATE_SIGNATURE_URL  = (id) => `${API_BASE_URL}/api/experts/${id}/rotate-signature/`;
export const EXPERT_CLEAN_SIGNATURE_URL   = (id) => `${API_BASE_URL}/api/experts/${id}/clean-signature/`;
export const WORK_ORDER_ISSUE_URL = (id) => `${API_BASE_URL}/api/work-orders/${id}/issue/`;
export const WORK_ORDER_SIGN_URL  = (id) => `${API_BASE_URL}/api/work-orders/${id}/sign/`;
export const WORK_ORDER_WITHDRAW_URL = (id) => `${API_BASE_URL}/api/work-orders/${id}/withdraw/`;
export const WORK_ORDER_PDF_URL        = (id) => `${API_BASE_URL}/api/work-orders/${id}/pdf/`;
export const TRAINING_REPORT_PDF_URL   = (id) => `${API_BASE_URL}/api/training-reports/${id}/pdf/`;
export const MENTOR_REPORT_PDF_URL     = (id) => `${API_BASE_URL}/api/mentor-reports/${id}/pdf/`;
export const TSHIRT_RECEIPT_PDF_URL    = (id) => `${API_BASE_URL}/api/tshirt-receipts/${id}/pdf/`;
export const TSHIRT_RECEIPT_BULK_SIGN  = (id) => `${API_BASE_URL}/api/tshirt-receipts/${id}/bulk-sign/`;
export const TSHIRT_ENTRY_SIGN_URL     = (id) => `${API_BASE_URL}/api/tshirt-entries/${id}/sign/`;
export const TBIP_PDF_URL              = (id) => `${API_BASE_URL}/api/enterprise-improvement-plans/${id}/export_pdf/`;
export const TBIP_EXCEL_URL            = (id) => `${API_BASE_URL}/api/enterprise-improvement-plans/${id}/export_excel/`;
export const TBIP_SUBMIT_URL           = (id) => `${API_BASE_URL}/api/enterprise-improvement-plans/${id}/submit/`;
export const TBIP_APPROVE_URL          = (id) => `${API_BASE_URL}/api/enterprise-improvement-plans/${id}/approve/`;
export const TBIP_REJECT_URL           = (id) => `${API_BASE_URL}/api/enterprise-improvement-plans/${id}/reject/`;
export const TBIP_PLAN_BOOK_MEETING_URL= (id) => `${API_BASE_URL}/api/enterprise-improvement-plans/${id}/book-meeting/`;
export const TBIP_MEETING_ICS_URL      = (id) => `${API_BASE_URL}/api/tbip-meetings/${id}/export-ics/`;
export const TBIP_MEETING_RESEND_URL   = (id) => `${API_BASE_URL}/api/tbip-meetings/${id}/resend-invite/`;
export const TBIP_MEETING_CANCEL_URL   = (id) => `${API_BASE_URL}/api/tbip-meetings/${id}/cancel/`;
export const TBIP_MEETINGS             = `${API_BASE_URL}/api/tbip-meetings/`;



export const FIAP_PDF_URL              = (id) => `${API_BASE_URL}/api/financial-improvement-plans/${id}/pdf/`;
export const FIAP_SUBMIT_URL           = (id) => `${API_BASE_URL}/api/financial-improvement-plans/${id}/submit/`;
export const FIAP_APPROVE_URL          = (id) => `${API_BASE_URL}/api/financial-improvement-plans/${id}/approve/`;
export const FIAP_BOOK_MEETING_URL     = (id) => `${API_BASE_URL}/api/financial-improvement-plans/${id}/book-meeting/`;
export const FIAP_TEMPLATES_URL        = `${API_BASE_URL}/api/financial-improvement-plans/templates/`;
export const FIAP_SUMMARY_URL          = `${API_BASE_URL}/api/financial-improvement-plans/summary/`;
export const FIAP_MEETINGS             = `${API_BASE_URL}/api/fiap-meetings/`;

export const WORK_ORDER_SUBMISSION_TIMESHEET_URL = (id) => `${API_BASE_URL}/api/work-order-submissions/${id}/download-timesheet/`;
export const WORK_ORDER_SUBMISSION_INVOICE_URL   = (id) => `${API_BASE_URL}/api/work-order-submissions/${id}/download-invoice/`;
export const WORK_ORDER_PAYMENT_NOTIFY_URL  = (id) => `${API_BASE_URL}/api/work-order-payments/${id}/notify/`;
export const WORK_ORDER_PAYMENT_CONFIRM_URL = (id) => `${API_BASE_URL}/api/work-order-payments/${id}/confirm/`;
// legacy alias kept for any existing references
export const MSME_SET_GROUPS_URL = (id) => `${API_BASE_URL}/api/msmes/${id}/set-groups/`;
export const REPORT_REVERT_URL              = (id) => `${API_BASE_URL}/api/reports/${id}/revert/`;
export const WORK_ORDER_ATTACHMENT_DOWNLOAD_URL = (id) => `${API_BASE_URL}/api/work-order-attachments/${id}/download/`;
export const REPORTS_BGE_SUMMARY_URL = (params) => `${API_BASE_URL}/api/reports/bge-summary/?${params}`;
export const REPORTS_QUARTERLY_PDF_URL = (params) => `${API_BASE_URL}/api/reports/quarterly-pdf/?${params}`;
export const REPORTS_ACTIVITY_PDF_URL   = (params) => `${API_BASE_URL}/api/reports/activity-pdf/?${params}`;
export const REPORTS_ACTIVITY_EXCEL_URL = (params) => `${API_BASE_URL}/api/reports/activity-excel/?${params}`;
export const GROUP_REPORT_REVERT_URL        = (id) => `${API_BASE_URL}/api/group-reports/${id}/revert/`;
export const TRAINING_REPORT_REVERT_URL     = (id) => `${API_BASE_URL}/api/training-reports/${id}/revert/`;
export const MENTOR_REPORT_REVERT_URL       = (id) => `${API_BASE_URL}/api/mentor-reports/${id}/revert/`;
export const PARTICIPANT_TRAINING_REPORT_PDF_URL    = (id) => `${API_BASE_URL}/api/participant-training-reports/${id}/pdf/`;
export const PARTICIPANT_TRAINING_REPORT_REVERT_URL = (id) => `${API_BASE_URL}/api/participant-training-reports/${id}/revert/`;
export const PARTICIPANT_TRAINING_REPORTS = `${API_BASE_URL}/api/participant-training-reports/`;
export const EXPERT_EMAIL_URL = EXPERT_SEND_EMAIL_URL;
export const CHANGE_PASSWORD_URL = `${API_BASE_URL}/api/auth/change-password/`;
export const BULK_EMAIL = API_ENDPOINTS.BULK_EMAIL;
export const BULK_EMAIL_LOG = `${API_BASE_URL}/api/bulk-email/log/`;
export const BULK_SMS = `${API_BASE_URL}/api/bulk-sms/`;
export const BULK_SMS_LOG = `${API_BASE_URL}/api/bulk-sms/log/`;
export const BULK_SMS_BALANCE = `${API_BASE_URL}/api/bulk-sms/balance/`;
export const SCHEDULED_MESSAGES = `${API_BASE_URL}/api/scheduled-messages/`;
export const SCHEDULED_MESSAGES_PROCESS = `${API_BASE_URL}/api/scheduled-messages/process/`;
export const SCHEDULED_MESSAGE_CANCEL = (id) => `${API_BASE_URL}/api/scheduled-messages/${id}/cancel/`;
export const MENTOR_REPORTS = API_ENDPOINTS.MENTOR_REPORTS;
export const SMART_ASSIGN_URL        = `${API_BASE_URL}/api/msmes/smart-assign/`;
export const SMART_ASSIGN_EXPORT_URL = `${API_BASE_URL}/api/msmes/smart-assign/export/`;

// Payment Tracking & Confirmation Endpoints
export const WORK_ORDER_SUBMIT_PAYMENT_URL = (id) => `${API_BASE_URL}/api/work-orders/${id}/submit-for-payment/`;
export const WORK_ORDER_CONFIRM_PAYMENT_URL = (id) => `${API_BASE_URL}/api/work-orders/${id}/confirm-payment/`;
export const WORK_ORDERS_CONFIRMED_PAYMENTS_URL = `${API_BASE_URL}/api/work-orders/confirmed-payments/`;
export const REPORTS_SUBMIT_PAYMENT_URL = `${API_BASE_URL}/api/reports/submit-for-payment/`;
export const REPORT_CONFIRM_PAYMENT_URL = (id) => `${API_BASE_URL}/api/reports/${id}/confirm-payment/`;
export const GROUP_REPORTS_SUBMIT_PAYMENT_URL = `${API_BASE_URL}/api/group-reports/submit-for-payment/`;
export const GROUP_REPORT_CONFIRM_PAYMENT_URL = (id) => `${API_BASE_URL}/api/group-reports/${id}/confirm-payment/`;

// Planned Visits & Calendar Planner Endpoints
export const PLANNED_VISIT_MARK_MISSED_URL    = (id) => `${API_BASE_URL}/api/planned-visits/${id}/mark-missed/`;
export const PLANNED_VISIT_MARK_COMPLETED_URL = (id) => `${API_BASE_URL}/api/planned-visits/${id}/mark-completed/`;
export const PLANNED_VISIT_RESCHEDULE_URL     = (id) => `${API_BASE_URL}/api/planned-visits/${id}/reschedule/`;
export const PLANNED_VISIT_ICS_URL            = (id) => `${API_BASE_URL}/api/planned-visits/${id}/ics/`;
export const PLANNED_VISITS_EXPORT_ICS_URL    = (params = '') => `${API_BASE_URL}/api/planned-visits/export-ics/${params ? `?${params}` : ''}`;
export const PLANNED_VISITS_SUMMARY_URL       = (params = '') => `${API_BASE_URL}/api/planned-visits/summary/${params ? `?${params}` : ''}`;

// Google Calendar OAuth & Sync Endpoints
export const GOOGLE_CALENDAR_CONNECT_URL    = `${API_BASE_URL}/api/auth/google-calendar/connect/`;
export const GOOGLE_CALENDAR_STATUS_URL     = `${API_BASE_URL}/api/auth/google-calendar/status/`;
export const GOOGLE_CALENDAR_DISCONNECT_URL = `${API_BASE_URL}/api/auth/google-calendar/disconnect/`;
export const GOOGLE_CALENDAR_SYNC_NOW_URL   = `${API_BASE_URL}/api/auth/google-calendar/sync-now/`;

export default API_BASE_URL;

