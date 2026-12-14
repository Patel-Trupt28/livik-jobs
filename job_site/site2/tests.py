import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from account.models import Employee, EmployeeProfile, UserSettings


class Site2EmployerPortalSecurityAndUATTests(TestCase):
    def setUp(self):
        cache.clear()
        self.media_dir = tempfile.mkdtemp(prefix='livik_test_s2_')
        self.override = override_settings(MEDIA_ROOT=self.media_dir, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
        self.override.enable()

        self.priv_user = User.objects.create_user(username='s2_priv', email='s2priv@example.com', password='StrongPassword!99')
        Employee.objects.create(username=self.priv_user, password='', is_employee=True)
        EmployeeProfile.objects.create(user=self.priv_user, full_name='S2 Private Candidate', email='s2priv@example.com')
        UserSettings.objects.create(user=self.priv_user, profile_visibility='private', show_email=False, account_active=True)

        self.viewer = User.objects.create_user(username='s2_viewer', email='viewer@example.com', password='StrongPassword!99')
        Employee.objects.create(username=self.viewer, password='', is_employee=True)
        self.client = Client()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_dir, ignore_errors=True)
        cache.clear()

    def test_legacy_emp_dlogin_and_emp_register_redirect_safely(self):
        r_login = self.client.get('/employer/emp_dlogin/')
        self.assertEqual(r_login.status_code, 302)
        self.assertEqual(r_login['Location'], '/account/emp_login/')

        r_reg = self.client.get('/employer/emp_register/')
        self.assertEqual(r_reg.status_code, 302)
        self.assertEqual(r_reg['Location'], '/account/emp_register/')

        # POST to legacy bypass must NOT create user or log in
        self.client.post('/employer/emp_register/', {'dzName': 'Bad', 'dzLname': 'Actor', 'username': 'backdoor', 'dzPassword': '123'})
        self.assertFalse(User.objects.filter(username='backdoor').exists())

    def test_employer_portal_privacy_and_landing_isolation(self):
        home = self.client.get('/employer/')
        self.assertEqual(home.status_code, 200)
        self.assertNotContains(home, 'S2 Private Candidate')
        self.assertEqual(home['X-Frame-Options'], 'DENY')

        self.client.force_login(self.viewer)
        search = self.client.get('/employer/emp_search/?q=Private')
        self.assertEqual(search.status_code, 200)
        self.assertNotContains(search, 'S2 Private Candidate')
        self.assertEqual(self.client.get('/employer/profile/employee/s2_priv/').status_code, 403)
