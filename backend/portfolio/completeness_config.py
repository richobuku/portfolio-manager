"""
Configurable completeness thresholds and notification settings for Phase 3e.

Edit values here (or override templates/channels via Django Admin -> NotificationSettings)
without touching rule evaluation logic.
"""

# Minimum character length for required MSMEReport narrative fields
MIN_NARRATIVE_LENGTHS = {
    'support_provided': 25,
    'recommendations': 20,
    'action_plan': 20,
    'next_steps': 15,
}

# Human-friendly labels & one-line "how to fix" hints for each check item
NARRATIVE_LABELS = {
    'support_provided': (
        'Support provided',
        'Describe the coaching, advice, or support delivered during the visit (at least {min_len} characters).',
    ),
    'recommendations': (
        'Recommendations',
        'Add your follow-up recommendations for the business (at least {min_len} characters).',
    ),
    'action_plan': (
        'Action plan',
        'List the concrete actions agreed with the MSME owner (at least {min_len} characters).',
    ),
    'next_steps': (
        'Next steps',
        'State the next steps for the following visit (at least {min_len} characters).',
    ),
}

# Minimum character length for group / training / mentor report summary narratives
MIN_GROUP_SUMMARY_LENGTH = 20

# Suppress duplicate BGE acknowledgements for the same (object, trigger, status) within N minutes
IDEMPOTENCY_WINDOW_MINUTES = 10

# Digest reporting thresholds
STALE_INCOMPLETE_DAYS = 3
INACTIVE_BGE_DAYS = 14
HOURLY_DIGEST_MIN_GAP_MINUTES = 55
DIGEST_TIMEZONE = 'Africa/Kampala'

# Work order types that expect group/training reports instead of individual MSME visit reports
GROUP_WO_TYPES = {'group_rotation', 'bcp_facilitation'}
TRAINING_WO_TYPES = {
    'training_facilitation',
    'bankable_docs_training',
    'market_activation',
}
