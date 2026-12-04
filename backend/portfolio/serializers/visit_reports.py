from rest_framework import serializers
from ..models import MSMEReport, GroupReport, GroupReportContribution, GroupReportAttendance


class MSMEReportSerializer(serializers.ModelSerializer):
    msme_name     = serializers.CharField(source='msme.business_name', read_only=True)
    msme_code     = serializers.CharField(source='msme.msme_code',     read_only=True)
    bge_name      = serializers.CharField(source='bge.name',           read_only=True)
    template_name = serializers.SerializerMethodField()
    payment_submitted_by_name = serializers.SerializerMethodField()
    has_submitted_pdf = serializers.SerializerMethodField()
    latest_check = serializers.SerializerMethodField()

    def get_latest_check(self, obj):
        checks_map = self.context.get('latest_checks')
        if checks_map is not None:
            return checks_map.get(obj.pk)
        from ..views.notifications import build_latest_checks_map
        return build_latest_checks_map(MSMEReport, [obj.pk]).get(obj.pk)

    def get_template_name(self, obj):
        return obj.template.name if obj.template_id else None

    def get_payment_submitted_by_name(self, obj):
        if not obj.payment_submitted_by_id:
            return None
        name = obj.payment_submitted_by.get_full_name().strip()
        return name or obj.payment_submitted_by.username

    def get_has_submitted_pdf(self, obj):
        if hasattr(obj, 'annotated_has_submitted_pdf'):
            return bool(obj.annotated_has_submitted_pdf)
        return bool(obj.submitted_pdf)

    def to_internal_value(self, data):
        data = data.copy() if hasattr(data, 'copy') else dict(data)
        for field in ('visit_latitude', 'visit_longitude'):
            val = data.get(field)
            if val not in (None, '', 'null'):
                try:
                    data[field] = round(float(val), 6)
                except (ValueError, TypeError):
                    pass
        return super().to_internal_value(data)

    class Meta:
        model = MSMEReport
        # Never expose submitted_pdf_data (bytea) in list or detail JSON.
        # Serve PDFs exclusively via the streaming /pdf/ endpoint.
        exclude = ('submitted_pdf_data',)
        read_only_fields = ['bge', 'created_at', 'updated_at']


class MSMEReportListSerializer(MSMEReportSerializer):
    """Lightweight list serializer — omits heavy narrative TextFields and bytea."""

    class Meta(MSMEReportSerializer.Meta):
        exclude = (
            'submitted_pdf_data',
            'business_overview',
            'challenges_identified',
            'recommendations',
            'action_plan',
            'next_steps',
            'additional_notes',
            'advice_delivered',
            'concrete_takeaway',
            'msme_visible_next_step',
            'data_collection_challenges',
            'owner_certainty_observation',
            'visit_objectives',
            'tools_provided',
            'stated_purpose',
        )


class GroupReportSerializer(serializers.ModelSerializer):
    group_name      = serializers.CharField(source='group.name', read_only=True)
    group_objectives= serializers.CharField(source='group.objectives', read_only=True)
    team_lead_name  = serializers.CharField(source='team_lead.name', read_only=True)
    payment_submitted_by_name = serializers.SerializerMethodField()
    msme_count      = serializers.SerializerMethodField()
    msmes_detail    = serializers.SerializerMethodField()
    attendees_detail   = serializers.SerializerMethodField()
    contributions_detail = serializers.SerializerMethodField()

    def get_payment_submitted_by_name(self, obj):
        if not obj.payment_submitted_by_id:
            return None
        name = obj.payment_submitted_by.get_full_name().strip()
        return name or obj.payment_submitted_by.username

    class Meta:
        model = GroupReport
        fields = '__all__'
        read_only_fields = ['team_lead', 'created_at', 'updated_at',
                            'submitted_at', 'approved_at']

    def get_msme_count(self, obj):
        if hasattr(obj, 'annotated_msme_count'):
            return obj.annotated_msme_count
        return len(list(obj.msmes_supported.all()))

    def get_msmes_detail(self, obj):
        return [
            {'id': m.id, 'business_name': m.business_name, 'msme_code': m.msme_code}
            for m in list(obj.msmes_supported.all())[:50]
        ]

    def get_attendees_detail(self, obj):
        return [
            {'id': bge.id, 'name': bge.name, 'bge_code': bge.bge_code}
            for bge in obj.attendees.all()
        ]

    def get_contributions_detail(self, obj):
        # Iterate prefetched obj.contributions.all() so we don't trigger N+1 queries.
        return [
            {
                'id':              c.id,
                'bge_id':          c.bge_id,
                'bge_name':        c.bge.name if c.bge_id else '',
                'updated_at':      c.updated_at.isoformat() if c.updated_at else None,
                'has_notes':       bool((c.notes or '').strip()),
                'msmes_observed':  [m.id for m in c.msmes_observed.all()],
            }
            for c in obj.contributions.all()
        ]


class GroupReportListSerializer(GroupReportSerializer):
    """Lightweight list serializer for Group Reports."""

    class Meta(GroupReportSerializer.Meta):
        fields = None
        exclude = (
            'challenges_identified',
            'interventions_delivered',
            'outcomes_achieved',
            'next_steps',
            'additional_notes',
        )


class GroupReportContributionSerializer(serializers.ModelSerializer):
    bge_name      = serializers.CharField(source='bge.name', read_only=True)
    bge_code      = serializers.CharField(source='bge.bge_code', read_only=True)
    group_name    = serializers.CharField(source='group_report.group.name', read_only=True)
    group_id      = serializers.IntegerField(source='group_report.group_id', read_only=True)

    class Meta:
        model = GroupReportContribution
        fields = '__all__'
        read_only_fields = ['bge', 'created_at', 'updated_at']


class GroupReportAttendanceSerializer(serializers.ModelSerializer):
    msme_name   = serializers.CharField(source='msme.business_name', read_only=True, allow_null=True)
    msme_code   = serializers.CharField(source='msme.msme_code',     read_only=True, allow_null=True)

    class Meta:
        model = GroupReportAttendance
        fields = '__all__'
        read_only_fields = ['created_at']
