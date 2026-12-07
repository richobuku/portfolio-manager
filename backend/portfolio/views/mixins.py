import re
from rest_framework.exceptions import PermissionDenied
from ..models import CohortAdmin


def _managed_groups(user):
    """Return the ProgrammeGroup IDs a programme manager can access,
    or None for superusers/staff (meaning no restriction)."""
    if user.is_staff or user.is_superuser:
        return None
    try:
        return list(user.cohort_admin_profile.managed_groups.values_list('id', flat=True))
    except CohortAdmin.DoesNotExist:
        return None


def _is_viewer(user):
    """True for accounts in the 'Viewer' Django group, approved viewer accounts,
    or designated reviewer accounts (like Stephen and Mathias)."""
    if not user or not user.is_authenticated:
        return False
    if user.is_staff or user.is_superuser:
        return False
    if hasattr(user, 'cohort_admin_profile') or hasattr(user, 'bge_profile'):
        return False
    if user.groups.filter(name='Viewer').exists():
        return True
    try:
        sec = user.security_profile
        if getattr(sec, 'viewer_approved', False):
            return True
    except Exception:
        pass
    uname = (user.username or '').lower()
    uemail = (user.email or '').lower()
    if uname in ('stephen', 'stephen.opwonya', 'mathias', 'stella', 'stella.abote') or uemail in (
        'stephenmaxi.opwonya@gopa.eu', 'stephen.opwonyamaxi@gopa.eu', 'mathias@gopa.eu', 'stella.abote@gopa.eu'
    ):
        return True
    return False


def _is_programme_manager(user):
    """True for cohort_admin accounts that are NOT full staff/superuser."""
    if user.is_staff or user.is_superuser:
        return False
    return hasattr(user, 'cohort_admin_profile')


class ViewerReadOnlyMixin:
    """Block create/update/delete for viewer accounts."""
    def _check_not_viewer(self):
        if _is_viewer(self.request.user):
            raise PermissionDenied("Viewer accounts have read-only access.")

    def create(self, request, *args, **kwargs):
        self._check_not_viewer()
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        self._check_not_viewer()
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        self._check_not_viewer()
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        self._check_not_viewer()
        return super().destroy(request, *args, **kwargs)


class ProgrammeManagerReadOnlyMixin:
    """Block create/update/delete for programme-manager (cohort_admin) accounts."""
    def _check_not_pm(self):
        if _is_programme_manager(self.request.user):
            raise PermissionDenied("Programme Managers have read-only access to this resource.")

    def create(self, request, *args, **kwargs):
        self._check_not_pm()
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        self._check_not_pm()
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        self._check_not_pm()
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        self._check_not_pm()
        return super().destroy(request, *args, **kwargs)


def _safe_filename(name):
    """Strip characters that could break or inject into a Content-Disposition header."""
    name = re.sub(r'[\r\n"]', '', str(name))
    return name.strip() or 'download'


def _streaming_file_response(data_bytes, content_type, filename, disposition='attachment', chunk_size=65536):
    """Return a StreamingHttpResponse that yields bytes in fixed-size chunks."""
    from django.http import StreamingHttpResponse

    buf = memoryview(data_bytes)
    total_len = len(buf)

    def _chunk_iter():
        for offset in range(0, total_len, chunk_size):
            yield bytes(buf[offset:offset + chunk_size])

    resp = StreamingHttpResponse(_chunk_iter(), content_type=content_type)
    resp['Content-Disposition'] = f'{disposition}; filename="{_safe_filename(filename)}"'
    resp['Content-Length'] = str(total_len)
    return resp
