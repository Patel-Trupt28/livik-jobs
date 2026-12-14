from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.db import models
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render

from account.models import Employee, EmployeeProfile, Employer, EmployerProfile
from dashb2.models import Job
from job_site.security import (
    build_landing_context,
    can_view_profile,
    filter_visible_profiles,
)


def emp_index(request):
    return render(request, 'emp_index.html', build_landing_context())


def emp_about_us(request):
    return render(request, 'emp_about_us.html')


def emp_companies(request):
    company_names = (
        Job.objects
        .filter(is_published=True)
        .exclude(company_name__isnull=True)
        .exclude(company_name__exact='')
        .values_list('company_name', flat=True)
        .distinct()
        .order_by('company_name')
    )
    return render(request, 'emp_companies.html', {'companies': company_names})


def emp_dlogin(request):
    return redirect('/account/emp_login/')


def emp_register(request):
    return redirect('/account/emp_register/')


def emp_blog_classic(request):
    return render(request, 'emp_blog_classic.html')


@login_required(login_url='/account/emp_login/')
def emp_search(request):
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

    return render(request, 'emp_search_results.html', {
        'query': query,
        'employee_profiles': employee_profiles,
        'employer_profiles': employer_profiles,
        'companies': companies,
    })


@login_required(login_url='/account/emp_login/')
def emp_public_employee_profile(request, username):
    profile = get_object_or_404(EmployeeProfile, user__username=username)
    allowed, show_email = can_view_profile(request.user, profile.user)
    if not allowed:
        return HttpResponseForbidden('This profile is private.')
    if not show_email:
        profile.email = ''
    employee = Employee.objects.filter(username=profile.user).first()
    photo_url = employee.photo.url if employee and employee.photo else None
    skill_list = [s.strip() for s in (profile.skills or '').split(',') if s.strip()]
    return render(request, 'emp_public_employee_profile.html', {
        'profile': profile,
        'photo_url': photo_url,
        'skill_list': skill_list,
    })


@login_required(login_url='/account/emp_login/')
def emp_public_employer_profile(request, username):
    profile = get_object_or_404(EmployerProfile, user__username=username)
    allowed, show_email = can_view_profile(request.user, profile.user)
    if not allowed:
        return HttpResponseForbidden('This profile is private.')
    if not show_email:
        profile.email = ''
    employer = Employer.objects.filter(username=profile.user).first()
    photo_url = employer.photo.url if employer and employer.photo else None
    skill_list = [s.strip() for s in (profile.skills or '').split(',') if s.strip()]
    return render(request, 'emp_public_employer_profile.html', {
        'profile': profile,
        'photo_url': photo_url,
        'skill_list': skill_list,
    })


def Logout(request):
    logout(request)
    messages.success(request, 'Logged Out Successfully!')
    return redirect('/')


def emp_browse_job_list(request):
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
    return render(request, 'emp_browse_job_list.html', {
        'jobs': jobs,
        'search_query': search_query,
        'search_location': search_location,
    })
