"""
URL configuration for job_site project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.views.static import serve
from .security import protected_resume_serve

urlpatterns = [
    path('admin/', admin.site.urls),
    path('',include('site1.urls')),
    path('employer/',include('site2.urls')),
    path('dashboard1/',include('dashb1.urls')),
    path('dashboard2/',include('dashb2.urls')),
    path('account/',include('account.urls')),
    re_path(
        r'^media/applications/resumes/(?P<path>.*)$',
        protected_resume_serve,
    ),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif getattr(settings, 'IS_SERVERLESS', False):
    urlpatterns += [
        re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
    ]
