import os
import django

# Setup Django environment
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'job_site.settings')
django.setup()

from django.contrib.auth.models import User
from account.models import UserSettings


def seed():
    """Ensure a superuser exists when ADMIN_USERNAME and ADMIN_PASSWORD env vars are supplied."""
    username = (os.getenv('ADMIN_USERNAME') or '').strip()
    password = os.getenv('ADMIN_PASSWORD') or ''
    if not username or not password:
        return

    email = (os.getenv('ADMIN_EMAIL') or f'{username}@livikjobs.com').strip()
    admin_user, _ = User.objects.get_or_create(
        username=username,
        defaults={'email': email},
    )
    admin_user.first_name = 'Admin'
    admin_user.last_name = 'Livik'
    admin_user.email = email
    admin_user.is_staff = True
    admin_user.is_superuser = True
    admin_user.set_password(password)
    admin_user.save()
    UserSettings.objects.get_or_create(user=admin_user)
    print(f"  [+] Admin superuser verified from environment: {username}")


if __name__ == '__main__':
    seed()
