import io
import shutil
import tempfile

from PIL import Image
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from account.models import AppEmailConfig, Employee, Employer, UserSettings


def _make_png_bytes():
    buf = io.BytesIO()
    Image.new('RGB', (16, 16), color=(37, 99, 235)).save(buf, format='PNG')
    return buf.getvalue()


class AccountSecurityAndUATTests(TestCase):
    def setUp(self):
        cache.clear()
        self.media_dir = tempfile.mkdtemp(prefix='livik_test_media_')
        self.override = override_settings(MEDIA_ROOT=self.media_dir, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
        self.override.enable()
        self.client = Client()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_dir, ignore_errors=True)
        cache.clear()

    def test_employee_registration_no_plaintext_password_and_collision_prevented(self):
        photo = SimpleUploadedFile('avatar.png', _make_png_bytes(), content_type='image/png')
        resp = self.client.post('/account/register/', {
            'dzName': 'Jane',
            'dzLname': 'Doe',
            'username': 'janedoe',
            'email': 'Jane@Example.com',
            'dzPassword': 'StrongPassword!99',
            'user_photo': photo,
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp['Location'], '/account/login/')

        user = User.objects.get(username='janedoe')
        self.assertEqual(user.email, 'jane@example.com')
        emp = Employee.objects.get(username=user)
        self.assertEqual(emp.password, '')
        self.assertTrue(emp.photo.name.endswith('.png'))
        self.assertNotIn('avatar.png', emp.photo.name)

        # Duplicate username/email collision blocked cleanly
        resp_dup = self.client.post('/account/register/', {
            'dzName': 'Jane2',
            'dzLname': 'Doe',
            'username': 'JaneDoe',
            'email': 'other@example.com',
            'dzPassword': 'StrongPassword!99',
        })
        self.assertEqual(resp_dup.status_code, 302)
        self.assertEqual(User.objects.count(), 1)

        resp_dup_email = self.client.post('/account/register/', {
            'dzName': 'Jane2',
            'dzLname': 'Doe',
            'username': 'otheruser',
            'email': 'JANE@example.com',
            'dzPassword': 'StrongPassword!99',
        })
        self.assertEqual(resp_dup_email.status_code, 302)
        self.assertEqual(User.objects.count(), 1)

    def test_weak_password_and_malicious_image_rejected(self):
        svg_xss = SimpleUploadedFile('xss.svg', b'<svg onload="alert(1)"></svg>', content_type='image/svg+xml')
        resp_bad_img = self.client.post('/account/register/', {
            'username': 'badimguser',
            'email': 'bad@example.com',
            'dzPassword': 'StrongPassword!99',
            'user_photo': svg_xss,
        })
        self.assertEqual(resp_bad_img.status_code, 302)
        self.assertFalse(User.objects.filter(username='badimguser').exists())

        resp_weak = self.client.post('/account/emp_register/', {
            'username1': 'weakemp',
            'email1': 'weak@example.com',
            'dzPassword1': '123456',
        })
        self.assertEqual(resp_weak.status_code, 302)
        self.assertFalse(User.objects.filter(username='weakemp').exists())

    def test_employer_registration_stores_no_plaintext_password(self):
        resp = self.client.post('/account/emp_register/', {
            'dzName1': 'Acme',
            'dzLname1': 'Corp',
            'username1': 'acmecorp',
            'email1': 'hr@acmecorp.io',
            'dzPassword1': 'StrongCorp!2026',
        })
        self.assertEqual(resp.status_code, 302)
        empr = Employer.objects.get(username__username='acmecorp')
        self.assertEqual(empr.password, '')

    def test_cross_role_login_blocked_and_no_fuzzy_username_collision(self):
        u1 = User.objects.create_user(username='alice_1', email='a1@example.com', password='StrongPassword!99')
        Employee.objects.create(username=u1, password='', is_employee=True)
        u2 = User.objects.create_user(username='alice1', email='a2@example.com', password='DifferentPassword!99')
        Employee.objects.create(username=u2, password='', is_employee=True)

        # Employee cannot log into employer portal
        resp_cross = self.client.post('/account/emp_login/', {
            'username1': 'alice_1',
            'password1': 'StrongPassword!99',
        }, follow=True)
        self.assertFalse(resp_cross.wsgi_request.user.is_authenticated)

        # Fuzzy separator stripping must NOT match alice_1 when trying alice-1
        resp_fuzzy = self.client.post('/account/login/', {
            'username': 'alice-1',
            'password': 'StrongPassword!99',
        }, follow=True)
        self.assertFalse(resp_fuzzy.wsgi_request.user.is_authenticated)

    def test_open_redirect_blocked_on_login(self):
        u = User.objects.create_user(username='safeuser', email='safe@example.com', password='StrongPassword!99')
        Employee.objects.create(username=u, password='', is_employee=True)
        resp = self.client.post('/account/login/', {
            'username': 'safeuser',
            'password': 'StrongPassword!99',
            'next': 'https://evil.example/phish',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp['Location'], '/')

    def test_smtp_settings_staff_only(self):
        resp_anon = self.client.get('/account/smtp_settings/')
        self.assertEqual(resp_anon.status_code, 302)
        self.assertIn('/admin/login/', resp_anon['Location'])

        u = User.objects.create_user(username='nonstaff', email='ns@example.com', password='StrongPassword!99')
        Employee.objects.create(username=u, password='', is_employee=True)
        self.client.force_login(u)
        self.assertEqual(self.client.get('/account/smtp_settings/').status_code, 403)
        self.assertEqual(self.client.post('/account/smtp_settings/', {'host': 'evil.com'}).status_code, 403)
        self.assertFalse(AppEmailConfig.objects.filter(host='evil.com').exists())

        admin = User.objects.create_superuser(username='admin_test', email='adm@example.com', password='AdminPassword!99')
        self.client.force_login(admin)
        self.assertEqual(self.client.get('/account/smtp_settings/').status_code, 200)

    def test_otp_bruteforce_invalidates_after_5_attempts(self):
        u = User.objects.create_user(username='otpuser', email='otp@example.com', password='StrongPassword!99')
        Employee.objects.create(username=u, password='', is_employee=True)
        UserSettings.objects.create(user=u, two_factor_enabled=True)
        AppEmailConfig.objects.create(id=1, username='bot@example.com', app_password='abcd efgh ijkl mnop', is_active=True)

        session = self.client.session
        session['otp_user_id'] = u.id
        session['otp_code'] = '654321'
        session['otp_attempts'] = 0
        from django.utils import timezone
        from datetime import timedelta
        session['otp_expires_at'] = (timezone.now() + timedelta(minutes=5)).isoformat()
        session['otp_role'] = 'employee'
        session.save()

        for _ in range(5):
            r = self.client.post('/account/login/', {'otp_code': '000000'})
        # Session OTP must be cleared after 5th failure even if attacker finally sends real OTP
        r_final = self.client.post('/account/login/', {'otp_code': '654321'}, follow=True)
        self.assertFalse(r_final.wsgi_request.user.is_authenticated)
