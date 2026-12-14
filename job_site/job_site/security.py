"""Shared security, authorization, upload, rate-limit, and privacy helpers."""

from functools import wraps
import os
import posixpath
import uuid
from urllib.parse import urlsplit

from PIL import Image, UnidentifiedImageError
from django.conf import settings as django_settings
from django.core.cache import cache
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.static import serve

from account.models import (
    Employee,
    EmployeeProfile,
    Employer,
    EmployerProfile,
    UserSettings,
)
from dashb1.models import JobApplication
from dashb2.models import Job

ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
ALLOWED_RESUME_EXTENSIONS = {'.pdf', '.doc', '.docx'}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB

ALLOWED_VISIBILITIES = {'public', 'recruiters', 'private'}
ALLOWED_THEMES = {'system', 'light', 'dark'}


def is_employee_user(user):
    """Return True if the authenticated user is a registered employee or staff."""
    if not user or not user.is_authenticated or not user.is_active:
        return False
    if user.is_staff or user.is_superuser:
        return True
    return Employee.objects.filter(username=user, is_employee=True).exists()


def is_employer_user(user):
    """Return True if the authenticated user is a registered employer or staff."""
    if not user or not user.is_authenticated or not user.is_active:
        return False
    if user.is_staff or user.is_superuser:
        return True
    return Employer.objects.filter(username=user, is_employer=True).exists()


def _is_api_request(request):
    accept = (request.headers.get('Accept') or '').lower()
    return '/api/' in request.path or 'application/json' in accept


def employee_required(view_func):
    """Require an authenticated employee (or staff); deny employers with HTTP 403."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            if _is_api_request(request):
                return JsonResponse({'error': 'Authentication required'}, status=401)
            return redirect(f'/account/login/?next={request.get_full_path()}')
        if not is_employee_user(request.user):
            if _is_api_request(request):
                return JsonResponse({'error': 'Employee account required'}, status=403)
            return HttpResponseForbidden('Access denied: candidate account required.')
        return view_func(request, *args, **kwargs)
    return _wrapped


def employer_required(view_func):
    """Require an authenticated employer (or staff); deny candidates with HTTP 403."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            if _is_api_request(request):
                return JsonResponse({'error': 'Authentication required'}, status=401)
            return redirect(f'/account/emp_login/?next={request.get_full_path()}')
        if not is_employer_user(request.user):
            if _is_api_request(request):
                return JsonResponse({'error': 'Employer account required'}, status=403)
            return HttpResponseForbidden('Access denied: employer account required.')
        return view_func(request, *args, **kwargs)
    return _wrapped


def staff_required(view_func):
    """Require an authenticated staff/superuser account."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f'/admin/login/?next={request.get_full_path()}')
        if not (request.user.is_staff or request.user.is_superuser):
            return HttpResponseForbidden('Access denied: administrator privileges required.')
        return view_func(request, *args, **kwargs)
    return _wrapped


def get_safe_redirect_url(request, candidate_url, fallback):
    """Validate next/redirect URL belongs to the same host and scheme."""
    if not candidate_url:
        return fallback
    candidate_url = candidate_url.strip()
    if any(ch in candidate_url for ch in ('\r', '\n', '\x00')):
        return fallback
    if url_has_allowed_host_and_scheme(
        candidate_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate_url
    return fallback


def validate_safe_url(value):
    """Allow empty string or an http/https URL with a valid host; reject script URIs."""
    cleaned = (value or '').strip()
    if not cleaned:
        return ''
    if any(ch in cleaned for ch in ('\r', '\n', '\x00')):
        raise ValueError('Invalid characters in URL.')
    parts = urlsplit(cleaned)
    if parts.scheme.lower() not in ('http', 'https') or not parts.netloc:
        raise ValueError('URL must start with http:// or https://.')
    return cleaned


def clean_email_header(value):
    """Strip CR/LF/NUL characters to prevent MIME/SMTP header injection."""
    return (value or '').replace('\r', '').replace('\n', '').replace('\x00', '').strip()


def validate_image_upload(file_obj, max_bytes=MAX_UPLOAD_BYTES):
    """Validate uploaded image extension, size, and binary integrity via Pillow."""
    if not file_obj:
        return None
    if getattr(file_obj, 'size', 0) > max_bytes:
        raise ValueError('Image size must not exceed 5 MB.')
    ext = os.path.splitext(os.path.basename(file_obj.name or ''))[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError('Only JPG, JPEG, PNG, and WEBP images are allowed.')
    try:
        file_obj.seek(0)
        with Image.open(file_obj) as img:
            img.verify()
        file_obj.seek(0)
    except (UnidentifiedImageError, Exception) as exc:
        raise ValueError('Uploaded file is not a valid image.') from exc
    file_obj.name = f'{uuid.uuid4().hex}{ext}'
    return file_obj


def validate_resume_upload(file_obj, max_bytes=MAX_UPLOAD_BYTES):
    """Validate uploaded resume extension, size, and document magic bytes."""
    if not file_obj:
        return None
    if getattr(file_obj, 'size', 0) > max_bytes:
        raise ValueError('Resume file must not exceed 5 MB.')
    ext = os.path.splitext(os.path.basename(file_obj.name or ''))[1].lower()
    if ext not in ALLOWED_RESUME_EXTENSIONS:
        raise ValueError('Only PDF, DOC, and DOCX resumes are allowed.')
    file_obj.seek(0)
    header = file_obj.read(8)
    file_obj.seek(0)
    if ext == '.pdf' and not header.startswith(b'%PDF-'):
        raise ValueError('Invalid PDF file.')
    if ext == '.docx' and not header.startswith(b'PK\x03\x04'):
        raise ValueError('Invalid DOCX file.')
    if ext == '.doc' and not header.startswith(b'\xd0\xcf\x11\xe0'):
        raise ValueError('Invalid DOC file.')
    file_obj.name = f'{uuid.uuid4().hex}{ext}'
    return file_obj


def get_client_ip(request):
    """Extract client IP address cleanly."""
    xff = (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',')[0].strip()
    return xff or request.META.get('REMOTE_ADDR') or 'unknown'


def check_rate_limit(request, bucket, limit=15, window_seconds=300, key_suffix=''):
    """Return True if under limit (recording hit), False if rate limit exceeded."""
    ip = get_client_ip(request)
    cache_key = f'rl:{bucket}:{ip}:{key_suffix}'
    count = cache.get(cache_key)
    if count is None:
        cache.set(cache_key, 1, timeout=window_seconds)
        return True
    if count >= limit:
        return False
    try:
        cache.incr(cache_key)
    except ValueError:
        cache.set(cache_key, int(count) + 1, timeout=window_seconds)
    return True


def is_public_landing_profile(user):
    """Return True only for active accounts explicitly set to public visibility."""
    if not user or not user.is_active:
        return False
    user_settings = UserSettings.objects.filter(user=user).first()
    if user_settings:
        return user_settings.account_active and user_settings.profile_visibility == 'public'
    return True


def can_view_profile(viewer, target_user):
    """Enforce profile visibility settings; returns (allowed, show_email)."""
    if not target_user or not target_user.is_active:
        return False, False
    if viewer and viewer.is_authenticated and (viewer == target_user or viewer.is_staff or viewer.is_superuser):
        return True, True

    user_settings = UserSettings.objects.filter(user=target_user).first()
    if user_settings and not user_settings.account_active:
        return False, False

    visibility = user_settings.profile_visibility if user_settings else 'public'
    show_email = bool(user_settings.show_email) if user_settings else False

    if visibility == 'private':
        return False, False
    if visibility == 'recruiters':
        if viewer and viewer.is_authenticated and (
            viewer.is_staff or viewer.is_superuser or Employer.objects.filter(username=viewer, is_employer=True).exists()
        ):
            return True, show_email
        return False, False
    if visibility == 'public':
        if viewer and viewer.is_authenticated:
            return True, show_email
        return False, False
    return False, False


def protected_resume_serve(request, path, document_root=None):
    """Serve uploaded applicant resumes only to applicant, owning employer, or staff."""
    if not request.user.is_authenticated:
        return HttpResponseForbidden('Authentication required to access candidate resumes.')

    clean_rel = posixpath.normpath(path).lstrip('/')
    if clean_rel.startswith('..') or clean_rel == '.':
        raise Http404('Invalid path.')

    resume_field_path = f'applications/resumes/{clean_rel}'
    application = (
        JobApplication.objects
        .select_related('job', 'applicant_user')
        .filter(resume=resume_field_path)
        .first()
    )
    if not application:
        raise Http404('Resume not found.')

    is_authorized = (
        request.user.is_staff
        or request.user.is_superuser
        or application.applicant_user_id == request.user.id
        or application.job.user_id == request.user.id
    )
    if not is_authorized:
        return HttpResponseForbidden('You do not have permission to view this resume.')

    base_root = document_root or django_settings.MEDIA_ROOT
    return serve(request, clean_rel, document_root=os.path.join(base_root, 'applications', 'resumes'))


def _attach_profile_photos(profiles, model_cls):
    if not profiles:
        return {}
    users = [p.user for p in profiles]
    photo_map = {}
    for obj in model_cls.objects.filter(username__in=users).select_related('username'):
        if obj.photo:
            photo_map[obj.username_id] = obj.photo.url
    for p in profiles:
        p.photo_url = photo_map.get(p.user_id)
    return photo_map


def build_landing_context():
    """Build landing page context showing only explicitly public, active profiles without emails."""
    recent_jobs = Job.objects.filter(is_published=True, is_closed=False).order_by('-created_at')[:5]
    total_jobs = Job.objects.filter(is_published=True).count()
    total_employees = Employee.objects.filter(username__is_active=True).count()
    total_employers = Employer.objects.filter(username__is_active=True).count()
    total_applications = JobApplication.objects.count()

    public_filter = {
        'user__is_active': True,
        'user__user_settings__account_active': True,
        'user__user_settings__profile_visibility': 'public',
    }
    latest_employee_profiles = list(
        EmployeeProfile.objects.filter(**public_filter).select_related('user').order_by('-id')[:3]
    )
    latest_employer_profiles = list(
        EmployerProfile.objects.filter(**public_filter).select_related('user').order_by('-id')[:3]
    )

    employee_photo_map = _attach_profile_photos(latest_employee_profiles, Employee)
    employer_photo_map = _attach_profile_photos(latest_employer_profiles, Employer)

    for p in latest_employee_profiles:
        p.email = ''
    for p in latest_employer_profiles:
        p.email = ''

    testimonials = []
    for p in EmployeeProfile.objects.filter(**public_filter).exclude(bio='').select_related('user').order_by('-id')[:2]:
        testimonials.append({
            'name': p.full_name or p.user.username,
            'role': 'Employee',
            'bio': p.bio,
            'photo_url': employee_photo_map.get(p.user_id),
        })
    for p in EmployerProfile.objects.filter(**public_filter).exclude(bio='').select_related('user').order_by('-id')[:2]:
        testimonials.append({
            'name': p.full_name or p.user.username,
            'role': 'Employer',
            'bio': p.bio,
            'photo_url': employer_photo_map.get(p.user_id),
        })

    return {
        'recent_jobs': recent_jobs,
        'total_jobs': total_jobs,
        'total_employees': total_employees,
        'total_employers': total_employers,
        'total_applications': total_applications,
        'latest_employee_profiles': latest_employee_profiles,
        'latest_employer_profiles': latest_employer_profiles,
        'testimonials': testimonials[:3],
    }


def filter_visible_profiles(viewer, profiles_qs, account_model):
    """Filter a profile queryset by can_view_profile and mask hidden emails."""
    visible = []
    for profile in profiles_qs:
        allowed, show_email = can_view_profile(viewer, profile.user)
        if not allowed:
            continue
        if not show_email:
            profile.email = ''
        visible.append(profile)
    _attach_profile_photos(visible, account_model)
    return visible
