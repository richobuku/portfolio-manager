"""
Regression tests for Programme Manager vs stale Viewer group precedence
when creating/editing work orders (synthetic data only).
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.test import TestCase
from rest_framework.test import APIClient

from portfolio.models import BusinessGrowthExpert, CohortAdmin, WorkOrder


class ProgrammeManagerWorkOrderPermissionTests(TestCase):
    def setUp(self):
        self.viewer_group, _ = Group.objects.get_or_create(name='Viewer')

        # Synthetic Programme Manager who ALSO still has a stale Viewer group attached
        self.pm_user = User.objects.create_user(
            username='syn_pm_stale_viewer',
            email='syn_pm@example.test',
            password='TestPassword123!',
        )
        self.pm_user.groups.add(self.viewer_group)
        CohortAdmin.objects.create(user=self.pm_user)

        # Pure read-only Viewer
        self.viewer_user = User.objects.create_user(
            username='syn_pure_viewer',
            email='syn_viewer@example.test',
            password='TestPassword123!',
        )
        self.viewer_user.groups.add(self.viewer_group)

        self.bge = BusinessGrowthExpert.objects.create(
            name='Synthetic Target Expert',
            bge_code='BGE-PM-TEST-01',
            email='syn_bge_pm@example.test',
            status='active',
        )

    def test_pm_with_stale_viewer_group_can_create_and_edit_draft_work_order(self):
        client = APIClient()
        client.force_authenticate(user=self.pm_user)

        resp = client.post(
            '/api/work-orders/',
            {
                'work_order_number': 'WO-PM-TEST-001',
                'bge': self.bge.id,
                'issue_date': date(2026, 12, 1).isoformat(),
                'start_date': date(2026, 12, 1).isoformat(),
                'end_date': date(2026, 12, 15).isoformat(),
                'rate_per_day': str(Decimal('250000.00')),
                'max_days': 3,
                'objective': 'Synthetic coaching assignment',
            },
            format='json',
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        wo_id = resp.data['id']

        # PM can edit the draft work order
        patch_resp = client.patch(
            f'/api/work-orders/{wo_id}/',
            {'objective': 'Updated synthetic objective'},
            format='json',
        )
        self.assertEqual(patch_resp.status_code, 200)

        # PM is still blocked from deleting or issuing (admin-only)
        self.assertEqual(client.delete(f'/api/work-orders/{wo_id}/').status_code, 403)
        self.assertEqual(client.post(f'/api/work-orders/{wo_id}/issue/').status_code, 403)

    def test_pure_viewer_remains_blocked_from_creating_work_order(self):
        client = APIClient()
        client.force_authenticate(user=self.viewer_user)

        resp = client.post(
            '/api/work-orders/',
            {
                'work_order_number': 'WO-VIEWER-BLOCKED',
                'bge': self.bge.id,
                'issue_date': date(2026, 12, 1).isoformat(),
                'rate_per_day': str(Decimal('250000.00')),
                'max_days': 2,
            },
            format='json',
        )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(WorkOrder.objects.filter(work_order_number='WO-VIEWER-BLOCKED').exists())
