import datetime
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from account.models import Employee, Employer, EmployerProfile
from dashb1.models import JobApplication
from dashb2.models import EmployerEmailConfig, Job


class EmployerDashboardSecurityAndIsolationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.media_dir = tempfile.mkdtemp(prefix='livik_test_d2_')
        self.override = override_settings(MEDIA_ROOT=self.media_dir, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
        self.override.enable()

        self.emp_user = User.objects.create_user(username='cand_only', email='cand@example.com', password='StrongPassword!99')
        Employee.objects.create(username=self.emp_user, password='', is_employee=True)

        self.empr_a = User.objects.create_user(username='empr_a', email='hr@companya.io', password='StrongPassword!99')
        Employer.objects.create(username=self.empr_a, password='', is_employer=True)

        self.empr_b = User.objects.create_user(username='empr_b', email='hr@companyb.io', password='StrongPassword!99')
        Employer.objects.create(username=self.empr_b, password='', is_employer=True)

        deadline = datetime.date.today() + datetime.timedelta(days=30)
        self.job_a = Job.objects.create(
            user=self.empr_a,
            job_title='Employer A Role',
            description='Desc A',
            company_name='Company A',
            job_type='Fulltime',
            last_date=deadline,
            is_published=True,
        )
        self.app_a = JobApplication.objects.create(
            job=self.job_a,
            applicant_user=self.emp_user,
            applicant_name='<script>alert(1)</script>',
            email='cand@example.com',
            phone='9876543210',
        )
        self.client = Client()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_dir, ignore_errors=True)
        cache.clear()

    def test_unauthenticated_and_employee_blocked_from_employer_dashboard(self):
        for route in ['/dashboard2/emp_index/', '/dashboard2/emp_profile/', '/dashboard2/emp_post_job/', '/dashboard2/emp_my_job_grid/', '/dashboard2/emp_settings/', '/dashboard2/emp_job_applications/', '/dashboard2/emp_google_auth/']:
            r = self.client.get(route)
            self.assertEqual(r.status_code, 302)
            self.assertIn('/account/emp_login/', r['Location'])
        self.assertEqual(self.client.get('/dashboard2/api/stats/').status_code, 401)

        self.client.force_login(self.emp_user)
        for route in ['/dashboard2/emp_index/', '/dashboard2/emp_profile/', '/dashboard2/emp_post_job/', '/dashboard2/emp_my_job_grid/', '/dashboard2/emp_settings/', '/dashboard2/emp_job_applications/', '/dashboard2/emp_google_auth/', '/dashboard2/api/stats/']:
            self.assertEqual(self.client.get(route).status_code, 403)
        self.assertFalse(EmployerProfile.objects.filter(user=self.emp_user).exists())
        self.assertFalse(EmployerEmailConfig.objects.filter(user=self.emp_user).exists())

    def test_employer_idor_isolation_on_jobs_applications_and_stats(self):
        self.client.force_login(self.empr_b)

        # Employer B stats & grids must NOT see Employer A data
        stats = self.client.get('/dashboard2/api/stats/').json()
        self.assertEqual(stats['metrics']['total_jobs'], 0)
        self.assertEqual(stats['metrics']['total_applications'], 0)

        grid = self.client.get('/dashboard2/emp_my_job_grid/')
        self.assertEqual(grid.status_code, 200)
        self.assertNotContains(grid, 'Employer A Role')

        apps = self.client.get('/dashboard2/emp_job_applications/')
        self.assertEqual(apps.status_code, 200)
        self.assertEqual(apps.context['total_applications'], 0)

        # Employer B cannot edit, delete, or shortlist Employer A's job or applications
        self.assertEqual(self.client.get(f'/dashboard2/edit_job/{self.job_a.id}/').status_code, 404)
        self.assertEqual(self.client.get(f'/dashboard2/emp_upadte_job/{self.job_a.id}/').status_code, 404)
        self.assertEqual(self.client.post(f'/dashboard2/delete_job/{self.job_a.id}/').status_code, 404)
        self.assertTrue(Job.objects.filter(id=self.job_a.id).exists())

        r_short = self.client.post('/dashboard2/emp_job_applications/', {
            'application_id': self.app_a.id,
            'action': 'shortlist',
        })
        self.assertEqual(r_short.status_code, 404)
        self.app_a.refresh_from_db()
        self.assertFalse(self.app_a.is_shortlisted)

    def test_post_job_validates_urls_dates_and_missing_fields_without_500(self):
        self.client.force_login(self.empr_a)
        deadline_str = (datetime.date.today() + datetime.timedelta(days=20)).isoformat()

        # Reject javascript: URI XSS payload
        self.client.post('/dashboard2/emp_post_job/', {
            'job_title': 'Evil XSS Job',
            'job_description': 'Desc',
            'company_name': 'Company A',
            'job_location': 'Remote',
            'workplace_type': 'Fulltime',
            'salary': '100k',
            'tags': 'Python',
            'last_date': deadline_str,
            'job_url': 'javascript:alert(1)',
        })
        self.assertFalse(Job.objects.filter(job_title='Evil XSS Job').exists())

        # Missing fields must not 500
        resp_missing = self.client.post('/dashboard2/emp_post_job/', {'job_title': 'Incomplete'})
        self.assertEqual(resp_missing.status_code, 302)

        # Valid job post works cleanly (UAT)
        self.client.post('/dashboard2/emp_post_job/', {
            'job_title': 'Clean Backend Engineer',
            'job_description': 'Build secure APIs',
            'company_name': 'Company A',
            'job_location': 'Remote',
            'workplace_type': 'Fulltime',
            'salary': '120k',
            'tags': 'Django',
            'last_date': deadline_str,
            'job_url': 'https://companya.io/careers',
            'is_published': 'true',
        })
        self.assertTrue(Job.objects.filter(user=self.empr_a, job_title='Clean Backend Engineer').exists())

    def test_gmail_oauth_disconnect_requires_post(self):
        cfg = EmployerEmailConfig.objects.create(
            user=self.empr_a,
            provider='gmail_oauth',
            google_refresh_token='refresh-secret',
            is_active=True,
        )
        self.client.force_login(self.empr_a)
        self.client.get('/dashboard2/gmail/disconnect/')
        cfg.refresh_from_db()
        self.assertEqual(cfg.google_refresh_token, 'refresh-secret')

        self.client.post('/dashboard2/gmail/disconnect/')
        cfg.refresh_from_db()
        self.assertEqual(cfg.google_refresh_token, '')
        self.assertFalse(cfg.is_active)
