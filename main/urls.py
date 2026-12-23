from django.contrib import admin
from django.urls import path, include
from . import views 
from . import api
from . import errors
from . import csp
from django.contrib.auth import views as auth_views
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.sitemaps.views import sitemap
from django.views.decorators.cache import cache_page
from tools.views import flag_tool
from .sitemaps import SITEMAPS

# Admin site customization
admin.site.site_header = "AMRx Hub Administration"
admin.site.site_title = "AMRx Hub Admin"
admin.site.index_title = "Welcome to AMRx Hub Administration"

admin.site.password_change = None
admin.site.password_change_done = None
admin.site.password_reset = None
admin.site.password_reset_done = None
admin.site.password_reset_confirm = None
admin.site.password_reset_complete = None

urlpatterns = [
    path("api/search-catalog/", api.search_catalog, name="search_catalog"),
    path("api/v1/", include("api.urls", namespace="api")),
    path('auth/', include('authentication.urls')),
    path('accounts/', include('allauth.urls')),  # Include Allauth URLs for social authentication
    path('profile/', include('profil.urls')),  # Updated to use profil app
    path(settings.ADMIN_URL, admin.site.urls),
    path('', views.home_view, name='home'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('notifications/', include('notifications.urls', namespace='notifications')),
    path('history/', include('history.urls', namespace='history')),
    
    path('tools/', include('tools.urls', namespace='tools')),
    path('resources/', include('resources.urls', namespace='resources')),
    path('about/', views.about, name='about'),
    path('help/', views.help, name='help'),
    path('privacy_policy/', views.privacy_policy, name='privacy_policy'),
    path('cookie-policy/', views.cookie_policy, name='cookie_policy'),
    path('sponsorship-policy/', views.sponsorship_policy, name='sponsorship_policy'),
    path('curation-policy/', views.curation_policy, name='curation_policy'),
    path('release-notes/', views.release_notes, name='release_notes'),
    path('cookie-consent/', include('cookie_consent.urls')),
    path('glossary/', views.glossary, name='glossary'),
    path('collaborators/', views.collaborators, name='collaborators'),
    path('affiliations/', views.affiliations, name='affiliations'),
    path('documentation/', views.documentation, name='documentation'),
    path('announcements/', views.all_announcements, name='all_announcements'),

    path("api/flag-tool", flag_tool, name="flag_tool"),
    path('', include('feedback.urls', namespace='feedback')),


    path('sitemap.xml', cache_page(60 * 60)(sitemap), {'sitemaps': SITEMAPS}, name='sitemap'),
    path('robots.txt', views.robots_txt, name='robots_txt'),
    path('csp-report/', csp.csp_report, name='csp_report'),
] 

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns.append(path('error-preview/<int:status>/', errors.error_preview))

handler400 = errors.bad_request
handler403 = errors.permission_denied
handler404 = errors.page_not_found
handler500 = errors.server_error