import json
import os
import urllib.error
import urllib.request

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, models
from django.db.models import Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from account.models import Employee, EmployeeProfile, Employer, EmployerProfile
from dashb1.models import JobApplication
from dashb2.models import Job
from job_site.security import (
    build_landing_context,
    can_view_profile,
    check_rate_limit,
    filter_visible_profiles,
    validate_resume_upload,
)

from .models import Contact


def index(request):
    return render(request, 'index.html', build_landing_context())


def job_my_resume(request):
    return render(request, 'job_my_resume.html')


def job_cv_manager(request):
    return render(request, 'job_cv_manager.html')


def about_us(request):
    return render(request, 'about_us.html')


def companies(request):
    company_names = (
        Job.objects
        .filter(is_published=True)
        .exclude(company_name__isnull=True)
        .exclude(company_name__exact='')
        .values_list('company_name', flat=True)
        .distinct()
        .order_by('company_name')
    )
    return render(request, 'companies.html', {'companies': company_names})


def chat_response(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    if not check_rate_limit(request, 'chat', limit=20, window_seconds=60):
        return JsonResponse({'error': 'Too many chat requests. Please wait a moment.'}, status=429)

    if len(request.body) > 16384:
        return JsonResponse({'error': 'Payload too large.'}, status=400)

    use_ollama = os.environ.get('USE_OLLAMA', '').strip().lower() in {'1', 'true', 'yes'}
    api_key = os.environ.get('OPENAI_API_KEY', '').strip()

    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'error': 'Invalid JSON'}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({'error': 'Invalid payload'}, status=400)

    raw_messages = payload.get('messages', [])
    if isinstance(payload.get('use_ollama'), bool):
        use_ollama = payload['use_ollama']
    if not api_key and not use_ollama:
        use_ollama = True
    if not isinstance(raw_messages, list):
        return JsonResponse({'error': 'Invalid messages'}, status=400)

    # Whitelist roles strictly (prevent system/developer prompt injection) and cap size.
    sanitized_messages = []
    for item in raw_messages[-8:]:
        if not isinstance(item, dict):
            continue
        role = item.get('role')
        content = item.get('content')
        if role not in ('user', 'assistant') or not isinstance(content, str):
            continue
        trimmed = content.strip()[:1000]
        if trimmed:
            sanitized_messages.append({'role': role, 'content': trimmed})

    if not sanitized_messages:
        return JsonResponse({'error': 'Please enter a valid message.'}, status=400)

    model = os.environ.get('OLLAMA_MODEL', 'llama2') if use_ollama else os.environ.get('OPENAI_MODEL', 'gpt-5')
    system_prompt = 'You are a helpful job portal assistant. Be concise and practical.'

    latest_user_text = ''
    for msg in reversed(sanitized_messages):
        if msg['role'] == 'user':
            latest_user_text = msg['content']
            break
    query_lower = latest_user_text.lower()

    if any(token in query_lower for token in ('job', 'jobs', 'company', 'companies', 'openings', 'vacancy', 'vacancies', 'list')):
        try:
            recent_jobs = (
                Job.objects
                .filter(is_published=True, is_closed=False)
                .order_by('-created_at')[:10]
            )
            company_names = (
                Job.objects
                .filter(is_published=True)
                .exclude(company_name__isnull=True)
                .exclude(company_name__exact='')
                .values_list('company_name', flat=True)
                .distinct()[:10]
            )
            job_lines = [
                f'- {job.job_title} | {job.company_name or "Unknown company"} | {job.location or "Location not set"} | {job.job_type} | {job.salary or "Salary not set"}'
                for job in recent_jobs
            ]
            companies_line = ', '.join(company_names) if company_names else 'No companies found.'
            context_block = (
                'Current database snapshot:\n'
                'Jobs:\n' + ('\n'.join(job_lines) if job_lines else 'No open jobs found.') + '\n'
                'Companies:\n' + companies_line
            )
            system_prompt = system_prompt + '\n' + context_block
        except Exception:
            pass

    if use_ollama:
        ollama_messages = [{'role': 'system', 'content': system_prompt}] + sanitized_messages
        request_body = json.dumps({
            'model': model,
            'messages': ollama_messages,
            'stream': False,
            'options': {'num_predict': 128},
        }).encode('utf-8')
        req = urllib.request.Request(
            'http://localhost:11434/api/chat',
            data=request_body,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
    else:
        request_body = json.dumps({
            'model': model,
            'input': [{'role': 'system', 'content': system_prompt}, *sanitized_messages],
        }).encode('utf-8')
        req = urllib.request.Request(
            'https://api.openai.com/v1/responses',
            data=request_body,
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {api_key}',
            },
            method='POST',
        )

    try:
        timeout_seconds = 15 if not use_ollama else 30
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        if use_ollama:
            text = (data.get('message') or {}).get('content', '')
        else:
            output_items = data.get('output') or []
            text = ''
            for item in output_items:
                if item.get('type') != 'message':
                    continue
                for content_item in item.get('content') or []:
                    if content_item.get('type') == 'output_text':
                        text = content_item.get('text', '')
                        break
                if text:
                    break
        return JsonResponse({'text': text.strip()})
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            return JsonResponse({'error': 'Assistant is temporarily busy. Please try again shortly.'}, status=429)
        return JsonResponse({'error': 'Assistant service is unavailable right now.'}, status=502)
    except Exception:
        return JsonResponse({'error': 'Assistant service is unavailable right now.'}, status=502)


@login_required(login_url='/account/login/')
def global_search(request):
    query = (request.GET.get('q') or '').strip()[:100]
    employee_profiles = []
    employer_profiles = []
    companies = []

    if query:
        emp_qs = (
            EmployeeProfile.objects
            .filter(user__is_active=True)
            .filter(
                Q(full_name__icontains=query) |
                Q(user__username__icontains=query) |
                Q(user__first_name__icontains=query) |
                Q(user__last_name__icontains=query)
            )
            .select_related('user')
            .order_by('full_name')[:20]
        )
        empr_qs = (
            EmployerProfile.objects
            .filter(user__is_active=True)
            .filter(
                Q(full_name__icontains=query) |
                Q(user__username__icontains=query) |
                Q(user__first_name__icontains=query) |
                Q(user__last_name__icontains=query)
            )
            .select_related('user')
            .order_by('full_name')[:20]
        )
        employee_profiles = filter_visible_profiles(request.user, emp_qs, Employee)
        employer_profiles = filter_visible_profiles(request.user, empr_qs, Employer)
        companies = (
            Job.objects
            .filter(is_published=True, company_name__icontains=query)
            .exclude(company_name__isnull=True)
            .exclude(company_name__exact='')
            .values_list('company_name', flat=True)
            .distinct()
            .order_by('company_name')[:20]
        )

    return render(request, 'search_results.html', {
        'query': query,
        'employee_profiles': employee_profiles,
        'employer_profiles': employer_profiles,
        'companies': companies,
    })


def browse_job_list(request):
    if request.method == 'POST':
        if not request.user.is_authenticated:
            messages.error(request, 'Please log in or register to apply for a job.')
            return redirect('/account/login/')

        job_id = request.POST.get('job_id')
        job = get_object_or_404(Job, id=job_id, is_published=True, is_closed=False)

        applicant_name = request.POST.get('applicant_name', '').strip()[:150]
        email = request.POST.get('email', '').strip().lower()[:254]
        phone = request.POST.get('phone', '').strip()[:20]

        if not applicant_name or not email or not phone:
            messages.error(request, 'Name, email, and phone are required.')
            return redirect('/browse_job_list/')

        try:
            validate_email(email)
        except ValidationError:
            messages.error(request, 'Please provide a valid email address.')
            return redirect('/browse_job_list/')

        try:
            experience_years = max(0, int(request.POST.get('experience_years') or 0))
        except (TypeError, ValueError):
            messages.error(request, 'Experience years must be a valid non-negative number.')
            return redirect('/browse_job_list/')

        try:
            resume = validate_resume_upload(request.FILES.get('resume'))
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect('/browse_job_list/')

        duplicate_qs = JobApplication.objects.filter(job=job).filter(
            models.Q(applicant_user=request.user) |
            models.Q(email__iexact=email)
        )
        if duplicate_qs.exists():
            messages.warning(request, f'You have already applied for "{job.job_title}".')
            return redirect('/browse_job_list/')

        try:
            JobApplication.objects.create(
                job=job,
                applicant_user=request.user,
                applicant_name=applicant_name,
                email=email,
                phone=phone,
                current_location=request.POST.get('current_location', '').strip()[:150],
                experience_years=experience_years,
                cover_letter=request.POST.get('cover_letter', '').strip()[:5000],
                resume=resume,
            )
        except IntegrityError:
            messages.warning(request, f'You have already applied for "{job.job_title}".')
            return redirect('/browse_job_list/')

        messages.success(request, f'Application submitted for "{job.job_title}".')
        return redirect('/browse_job_list/')

    jobs = Job.objects.filter(is_published=True)
    search_query = (request.GET.get('q') or '').strip()[:100]
    search_location = (request.GET.get('location') or '').strip()[:100]
    if search_query:
        jobs = jobs.filter(
            models.Q(job_title__icontains=search_query) |
            models.Q(description__icontains=search_query) |
            models.Q(company_name__icontains=search_query)
        )
    if search_location:
        jobs = jobs.filter(location__icontains=search_location)
    jobs = jobs.order_by('-created_at')

    applied_job_ids = set()
    if request.user.is_authenticated:
        applied_job_ids = set(
            JobApplication.objects.filter(applicant_user=request.user).values_list('job_id', flat=True)
        )

    return render(request, 'browse_job_list.html', {
        'jobs': jobs,
        'applied_job_ids': applied_job_ids,
        'search_query': search_query,
        'search_location': search_location,
    })


@login_required(login_url='/account/login/')
def public_employee_profile(request, username):
    profile = get_object_or_404(EmployeeProfile, user__username=username)
    allowed, show_email = can_view_profile(request.user, profile.user)
    if not allowed:
        return HttpResponseForbidden('This profile is private.')
    if not show_email:
        profile.email = ''
    employee = Employee.objects.filter(username=profile.user).first()
    photo_url = employee.photo.url if employee and employee.photo else None
    skill_list = [s.strip() for s in (profile.skills or '').split(',') if s.strip()]
    return render(request, 'public_employee_profile.html', {
        'profile': profile,
        'photo_url': photo_url,
        'skill_list': skill_list,
    })


@login_required(login_url='/account/login/')
def public_employer_profile(request, username):
    profile = get_object_or_404(EmployerProfile, user__username=username)
    allowed, show_email = can_view_profile(request.user, profile.user)
    if not allowed:
        return HttpResponseForbidden('This profile is private.')
    if not show_email:
        profile.email = ''
    employer = Employer.objects.filter(username=profile.user).first()
    photo_url = employer.photo.url if employer and employer.photo else None
    skill_list = [s.strip() for s in (profile.skills or '').split(',') if s.strip()]
    return render(request, 'public_employer_profile.html', {
        'profile': profile,
        'photo_url': photo_url,
        'skill_list': skill_list,
    })


def contact(request):
    if request.method == 'POST':
        if not check_rate_limit(request, 'contact', limit=5, window_seconds=300):
            messages.error(request, 'Too many messages sent. Please wait a few minutes before retrying.')
            return redirect('/contact/')

        name = (request.POST.get('dzName') or '').strip()[:150]
        email = (request.POST.get('dzEmail') or '').strip().lower()[:254]
        message_text = (request.POST.get('dzMessage') or '').strip()[:3000]

        if not name or not email or not message_text:
            messages.error(request, 'Name, email, and message are all required.')
            return redirect('/contact/')

        try:
            validate_email(email)
        except ValidationError:
            messages.error(request, 'Please enter a valid email address.')
            return redirect('/contact/')

        Contact.objects.create(
            name=name,
            email=email,
            message=message_text,
        )
        messages.success(request, 'Your message has been sent successfully.')
        return redirect('/contact/')

    return render(request, 'contact.html')


def blog_classic(request):
    return render(request, 'blog_classic.html')


def Logout(request):
    logout(request)
    messages.success(request, 'Logged Out Successfully!')
    return redirect('/')
