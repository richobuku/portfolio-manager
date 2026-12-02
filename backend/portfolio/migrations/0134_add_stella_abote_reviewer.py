from django.db import migrations
from django.utils import timezone


def add_stella_reviewer(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    User = apps.get_model('auth', 'User')
    UserSecurityProfile = apps.get_model('portfolio', 'UserSecurityProfile')

    viewer_group, _ = Group.objects.get_or_create(name='Viewer')

    stella_user = (
        User.objects.filter(username__in=['stella.abote', 'stella']).first()
        or User.objects.filter(email__iexact='stella.abote@gopa.eu').first()
    )

    if not stella_user:
        stella_user = User.objects.create(
            username='stella.abote',
            email='stella.abote@gopa.eu',
            first_name='Stella',
            last_name='Abote',
            is_active=True,
            password='!',
        )

    stella_user.is_active = True
    stella_user.first_name = stella_user.first_name or 'Stella'
    stella_user.last_name = stella_user.last_name or 'Abote'
    stella_user.email = 'stella.abote@gopa.eu'
    stella_user.save(update_fields=['is_active', 'first_name', 'last_name', 'email'])
    stella_user.groups.add(viewer_group)

    sec, _ = UserSecurityProfile.objects.get_or_create(user=stella_user)
    sec.viewer_approved = True
    sec.must_change_password = False
    sec.password_last_changed = timezone.now()
    sec.save(update_fields=['viewer_approved', 'must_change_password', 'password_last_changed'])

    print("[Migration 0134] Configured Stella Abote (stella.abote@gopa.eu) as reviewer with Viewer access.")


def revert_stella(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('portfolio', '0133_fix_msme_kampala_coordinates'),
    ]

    operations = [
        migrations.RunPython(add_stella_reviewer, revert_stella),
    ]
