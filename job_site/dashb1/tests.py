import datetime
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from account.models import Employee, Employer, EmployeeProfile, UserSettings
from dashb1.models import JobApplication
from dashb2.models import Job


class CandidateDashboardIsolationAndUATTests(TestCase):
    def setUp(self):
        cache.clear()
        self.media_dir = tempfile.mkdtemp(prefix='livik_test_d1_')
        self.override = override_settings(MEDIA_ROOT=self.media_dir, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
        self.override.enable()

        self.emp1 = User.objects.create_user(username='cand1', email='cand1@example.com', password='StrongPassword!99')
        Employee.objects.create(username=self.emp1, password='', is_employee=True)

        self.emp2 = User.objects.create_user(username='cand2', email='cand2@example.com', password='StrongPassword!99')
        Employee.objects.create(username=self.emp2, password='', is_employee=True)

        self.empr_user = User.objects.create_user(username='empr1', email='empr1@company.com', password='StrongPassword!99')
        Employer.objects.create(username=self.empr_user, password='', is_employer=True)

        deadline = datetime.date.today() + datetime.timedelta(days=30)
        self.pub_job = Job.objects.create(
            user=self.empr_user,
            job_title='Published Role',
            description='Open role',
            company_name='Acme Co',
            job_type='Fulltime',
            last_date=deadline,
            is_published=True,
        )
        self.draft_job = Job.objects.create(
            user=self.empr_user,
            job_title='Secret Draft Role',
            description='Unpublished draft',
            company_name='Secret Co',
            job_type='Fulltime',
            last_date=deadline,
            is_published=False,
        )
        self.client = Client()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_dir, ignore_errors=True)
        cache.clear()

    def test_unauthenticated_and_employer_blocked_from_candidate_dashboard(self):
        for route in ['/dashboard1/index/', '/dashboard1/profile/', '/dashboard1/my_job_grid/', '/dashboard1/settings/', '/dashboard1/recruiters/']:
            r = self.client.get(route)
            self.assertEqual(r.status_code, 302)
            self.assertIn('/account/login/', r['Location'])
        self.assertEqual(self.client.get('/dashboard1/api/stats/').status_code, 401)

        self.client.force_login(self.empr_user)
        for route in ['/dashboard1/index/', '/dashboard1/profile/', '/dashboard1/my_job_grid/', '/dashboard1/settings/', '/dashboard1/recruiters/', '/dashboard1/api/stats/']:
            self.assertEqual(self.client.get(route).status_code, 403)
        self.assertFalse(EmployeeProfile.objects.filter(user=self.empr_user).exists())

    def test_candidate_stats_and_applications_are_strictly_isolated(self):
        JobApplication.objects.create(
            job=self.pub_job,
            applicant_user=self.emp2,
            applicant_name='Candidate Two',
            email='cand2@example.com',
            phone='9999999999',
            status='hired',
        )

        self.client.force_login(self.emp1)
        stats_resp = self.client.get('/dashboard1/api/stats/')
        self.assertEqual(stats_resp.status_code, 200)
        data = stats_resp.json()
        # Candidate 1 must NOT see Candidate 2's application or hire counts
        self.assertEqual(data['metrics']['total_applications'], 0)
        self.assertEqual(data['metrics']['hired_applications'], 0)

        # Unpublished jobs must not appear to candidates
        grid_resp = self.client.get('/dashboard1/my_job_grid/')
        self.assertEqual(grid_resp.status_code, 200)
        self.assertContains(grid_resp, 'Published Role')
        self.assertNotContains(grid_resp, 'Secret Draft Role')
        jobs_page = grid_resp.context['jobs']
        self.assertFalse(next(j for j in jobs_page if j.id == self.pub_job.id).has_applied)

    def test_resume_validation_and_duplicate_application_guard(self):
        self.client.force_login(self.emp1)
        bad_resume = SimpleUploadedFile('evil.html', b'<script>alert(1)</script>', content_type='text/html')
        resp_bad = self.client.post('/dashboard1/my_job_grid/', {
            'job_id': self.pub_job.id,
            'applicant_name': 'Cand One',
            'email': 'cand1@example.com',
            'phone': '1234567890',
            'resume': bad_resume,
        })
        self.assertEqual(resp_bad.status_code, 302)
        self.assertEqual(JobApplication.objects.count(), 0)

        good_pdf = SimpleUploadedFile('cv.pdf', b'%PDF-1.4\n%test', content_type='application/pdf')
        resp_ok = self.client.post('/dashboard1/my_job_grid/', {
            'job_id': self.pub_job.id,
            'applicant_name': 'Cand One',
            'email': 'cand1@example.com',
            'phone': '1234567890',
            'experience_years': '2',
            'resume': good_pdf,
        })
        self.assertEqual(resp_ok.status_code, 302)
        self.assertEqual(JobApplication.objects.filter(applicant_user=self.emp1).count(), 1)

        # Duplicate application blocked cleanly without IntegrityError crash
        resp_dup = self.client.post('/dashboard1/my_job_grid/', {
            'job_id': self.pub_job.id,
            'applicant_name': 'Cand One',
            'email': 'cand1@example.com',
            'phone': '1234567890',
        })
        self.assertEqual(resp_dup.status_code, 302)
        self.assertEqual(JobApplication.objects.filter(applicant_user=self.emp1).count(), 1)

    def test_profile_blocks_javascript_urls_and_settings_whitelists_options(self):
        self.client.force_login(self.emp1)
        self.client.post('/dashboard1/profile/', {
            'full_name': 'Cand One',
            'email': 'cand1@example.com',
            'website': 'javascript:alert(1)',
        })
        prof = EmployeeProfile.objects.get(user=self.emp1)
        self.assertEqual(prof.website, '')

        self.client.post('/dashboard1/settings/', {
            'action': 'privacy',
            'profile_visibility': 'hacked_value',
        })
        s = UserSettings.objects.get(user=self.emp1)
        self.assertIn(s.profile_visibility, {'public', 'recruiters', 'private'})
