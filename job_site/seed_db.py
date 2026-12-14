import os
import django

# Setup Django environment
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'job_site.settings')
django.setup()

from django.contrib.auth.models import User
from account.models import UserSettings


def seed():
    """Ensure only the default admin superuser exists without sample dataset rows."""
    admin_user, _ = User.objects.get_or_create(
        username='admin',
        defaults={'email': 'admin@livikjobs.com'},
    )
    admin_user.first_name = 'Admin'
    admin_user.last_name = 'Livik'
    admin_user.email = 'admin@livikjobs.com'
    admin_user.is_staff = True
    admin_user.is_superuser = True
    admin_user.set_password('12345')
    admin_user.save()
    UserSettings.objects.get_or_create(user=admin_user)
    print("  [+] Admin superuser verified: admin / 12345 (no sample data seeded)")


if __name__ == '__main__':
    seed()
