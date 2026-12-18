"""Phase 3: query counts, background email, start-up config and static files."""
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.contrib.staticfiles import finders
from django.core import mail
from django.core.management import call_command
from django.template.utils import get_app_template_dirs
from django.test import TestCase, override_settings
from django.urls import reverse

from feedback.antispam import started_token
from main.mail import send_email_later
from resources.models import ResourceCategory, ResourceItem
from tools.models import Tool, ToolCategory

BROWSER = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0'


class QueryCountTests(TestCase):
    """Page queries must not grow with the number of categories."""
    fixtures = ['test_catalog']

    def add_categories(self, n):
        for i in range(n):
            category = ToolCategory.objects.create(name=f'Extra {i}', description='d', category_type='general')
            Tool.objects.create(name=f'Extra tool {i}', description='d', short_description='s',
                                category=category, url='https://example.com/')
            resources = ResourceCategory.objects.create(name=f'Extra resources {i}', description='d')
            ResourceItem.objects.create(category=resources, title=f'Item {i}', description='d', approval_status='approved')

    def assert_queries(self, expected, name, *args):
        for extra in (0, 5):
            self.add_categories(extra)
            with self.subTest(page=name, extra_categories=extra), self.assertNumQueries(expected):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200)

    def test_tools_home(self):
        self.assert_queries(4, 'tools:tools_home')  # sponsored, featured and two category lists

    def test_tools_home_shows_counts(self):
        self.assertContains(self.client.get(reverse('tools:tools_home')), 'Escherichia coli')

    def test_resources_list(self):
        self.assert_queries(1, 'resources:resources_list')

    def test_category_resources(self):
        self.assert_queries(2, 'resources:category_resources', 9201)

    def test_home_queries(self):
        with self.assertNumQueries(2):  # live adverts, announcements
            self.client.get(reverse('home'))

    def test_home_hides_empty_advert_panel(self):
        self.assertNotContains(self.client.get(reverse('home')), 'id="advertsCarousel"')

    def test_home_shows_live_advert(self):
        from datetime import timedelta
        from django.utils import timezone
        from main.models import Advertisement
        now = timezone.now()
        live = dict(image='adverts/x.png', url='https://example.com',
                    start_date=now - timedelta(days=1), end_date=now + timedelta(days=1))
        Advertisement.objects.create(title='Live ad', sponsor_name='Acme', **live)
        Advertisement.objects.create(title='Expired ad', url='https://example.com', image='adverts/y.png',
                                     start_date=now - timedelta(days=3), end_date=now - timedelta(days=2))
        response = self.client.get(reverse('home'))
        self.assertContains(response, 'Live ad')
        self.assertContains(response, 'Sponsored · Acme')
        self.assertNotContains(response, 'Expired ad')

    def test_advert_without_url_is_image_only(self):
        from datetime import timedelta
        from django.utils import timezone
        from main.models import Advertisement
        now = timezone.now()
        Advertisement.objects.create(title='No link ad', image='adverts/z.png',
                                     start_date=now - timedelta(days=1), end_date=now + timedelta(days=1))
        response = self.client.get(reverse('home'))
        self.assertContains(response, 'No link ad')
        self.assertNotContains(response, 'rel="noopener sponsored"')

    def test_board_folds_when_advert_has_no_image(self):
        from datetime import timedelta
        from django.utils import timezone
        from main.models import Advertisement
        now = timezone.now()
        Advertisement.objects.create(title='Imageless ad', url='https://example.com',
                                     start_date=now - timedelta(days=1), end_date=now + timedelta(days=1))
        response = self.client.get(reverse('home'))
        self.assertNotContains(response, 'Imageless ad')
        self.assertNotContains(response, 'id="advertsCarousel"')


class NotificationPollingTests(TestCase):
    def test_script_only_for_signed_in_users(self):
        self.assertNotContains(self.client.get(reverse('home')), 'notifications/js/notifications.js')
        user = get_user_model().objects.create_user(email='u@example.com', password='pw-12345678')
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse('home')), 'notifications/js/notifications.js')

    def test_polls_every_two_minutes_while_visible(self):
        script = Path(finders.find('notifications/js/notifications.js')).read_text()
        self.assertIn('POLL_MS = 120000', script)
        self.assertIn("document.visibilityState === 'visible'", script)
        self.assertIn("addEventListener('visibilitychange'", script)
        self.assertNotIn('30000', script)


class RunNow:
    """Stand-in for threading.Thread that runs the target on start()."""
    instances = []

    def __init__(self, target, args, daemon, name):
        self.target, self.args, self.daemon = target, args, daemon
        RunNow.instances.append(self)

    def start(self):
        self.target(*self.args)


@override_settings(SEND_EMAIL_IN_BACKGROUND=True, DEFAULT_FROM_EMAIL='AMRx Hub <hello@example.org>',
                   TOOL_FLAG_EMAIL='flags@example.com')
class BackgroundEmailTests(TestCase):
    def setUp(self):
        RunNow.instances = []
        patcher = mock.patch('main.mail.threading.Thread', RunNow)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sent_in_a_daemon_thread_after_commit(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            send_email_later('Subject', 'Body', ['a@example.com'], label='test')
        self.assertEqual(len(mail.outbox), 0)  # nothing until the transaction commits
        for callback in callbacks:
            callback()
        self.assertTrue(RunNow.instances[0].daemon)
        self.assertEqual(mail.outbox[0].from_email, 'AMRx Hub <hello@example.org>')

    def test_failures_are_logged_not_raised(self):
        with mock.patch('main.mail.send_mail', side_effect=OSError('down')), \
                self.assertLogs('main.mail', level='ERROR') as logs, \
                self.captureOnCommitCallbacks(execute=True):
            send_email_later('Subject', 'Body', ['a@example.com'], label='test')
        self.assertIn('Could not send test email', logs.output[0])
        self.assertNotIn('a@example.com', logs.output[0])

    def test_flag_tool_replies_before_the_email_is_sent(self):
        call_command('loaddata', 'test_catalog', verbosity=0)
        user = get_user_model().objects.create_user(email='u@example.com', password='pw-12345678')
        self.client.force_login(user)
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            # The flag form now carries a signed start time (feedback/antispam.py)
            data = {'tool_id': 9101, 'reason': 'Broken', 'started': started_token(at=time.time() - 10)}
            response = self.client.post(reverse('flag_tool'), json.dumps(data), content_type='application/json')
        self.assertTrue(response.json()['success'])
        self.assertEqual(len(mail.outbox), 0)
        for callback in callbacks:
            callback()
        self.assertEqual(mail.outbox[0].to, ['flags@example.com'])

    def test_signup_emails_use_default_from_email(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('authentication:register'), {
                'email': 'new@example.com', 'password': 'NewPassword123!', 'confirm_password': 'NewPassword123!',
                'first_name': 'New', 'last_name': 'User',
            })
        self.assertEqual([m.subject for m in mail.outbox], ['Welcome to AMRx Hub!', 'Verify your AMRx Hub email'])
        self.assertTrue(all(m.from_email == 'AMRx Hub <hello@example.org>' for m in mail.outbox))


class StartupConfigTests(TestCase):
    def load_gunicorn_conf(self, **env):
        path = Path(settings.BASE_DIR) / 'gunicorn.conf.py'
        with mock.patch.dict(os.environ, env):
            spec = importlib.util.spec_from_file_location('gunicorn_conf', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module

    def test_gunicorn_conf(self):
        conf = self.load_gunicorn_conf(PORT='9000', WEB_CONCURRENCY='5')
        self.assertEqual(conf.bind, '0.0.0.0:9000')
        self.assertEqual((conf.workers, conf.worker_class, conf.threads), (5, 'gthread', 2))
        self.assertEqual((conf.timeout, conf.graceful_timeout), (30, 30))
        self.assertEqual((conf.max_requests, conf.max_requests_jitter), (1000, 100))

    def test_start_commands_use_conf_and_skip_migrate(self):
        base = Path(settings.BASE_DIR)
        for name in ('procfile', 'nixpacks.toml', 'Dockerfile'):
            with self.subTest(file=name):
                text = (base / name).read_text()
                self.assertIn('gunicorn.conf.py', text)
                start = text[text.rindex('gunicorn') - 80:]
                self.assertNotIn('migrate', start)
                self.assertNotIn('setup_oauth', start)

    @override_settings(SITE_ID=1)
    def test_setup_oauth_updates_the_configured_site(self):
        sites_before = Site.objects.count()
        with mock.patch.dict(os.environ, {'SITE_DOMAIN': 'staging.example.org'}):
            call_command('setup_oauth', stdout=open(os.devnull, 'w'))
        self.assertEqual(Site.objects.get(pk=1).domain, 'staging.example.org')
        self.assertEqual(Site.objects.count(), sites_before)
        with mock.patch.dict(os.environ, {'SITE_DOMAIN': ''}):
            call_command('setup_oauth', stdout=open(os.devnull, 'w'))
        self.assertEqual(Site.objects.get(pk=1).domain, 'amrxhub.helixbiogeninstitute.org')

    @override_settings(SITE_ID=1)
    def test_setup_oauth_does_not_crash_when_another_site_has_the_domain(self):
        Site.objects.filter(pk=1).update(domain='example.com')
        other = Site.objects.create(domain='amrxhub.helixbiogeninstitute.org', name='AMRx Hub')
        out = io.StringIO()
        with mock.patch.dict(os.environ, {'SITE_DOMAIN': ''}):
            call_command('setup_oauth', stdout=out)
        self.assertIn(f'Set the SITE_ID environment variable to {other.pk}', out.getvalue())
        self.assertEqual(Site.objects.get(pk=1).domain, 'example.com')
        with override_settings(SITE_ID=other.pk), mock.patch.dict(os.environ, {'SITE_DOMAIN': ''}):
            call_command('setup_oauth', stdout=io.StringIO())
        self.assertEqual(Site.objects.get(pk=other.pk).domain, 'amrxhub.helixbiogeninstitute.org')

    def test_neon_pooler_disables_server_side_cursors(self):
        code = ('import django, os; os.environ["DJANGO_SETTINGS_MODULE"]="main.settings"; '
                'from django.conf import settings; '
                'print(settings.DATABASES["default"].get("DISABLE_SERVER_SIDE_CURSORS", False))')
        for host, expected in (('ep-x-pooler.eu-central-1.aws.neon.tech', 'True'), ('ep-x.eu-central-1.aws.neon.tech', 'False')):
            with self.subTest(host=host):
                env = {**os.environ, 'DATABASE_URL': f'postgresql://u:p@{host}/db', 'DEBUG': 'False',
                       'SECRET_KEY': 'x', 'ENVIRONMENT': 'development'}
                result = subprocess.run([sys.executable, '-c', code], cwd=settings.BASE_DIR, env=env,
                                        capture_output=True, text=True)
                self.assertEqual(result.stdout.strip(), expected, result.stderr)


class StaticFileTests(TestCase):
    def test_every_template_static_reference_exists(self):
        """With the manifest storage a missing file is a 500 in production."""
        base = Path(settings.BASE_DIR)
        template_dirs = [Path(d) for d in settings.TEMPLATES[0]['DIRS']]
        # Only our own apps: a virtualenv inside the project (.venv) also sits
        # under BASE_DIR, and third-party templates are not ours to check.
        template_dirs += [
            Path(d) for d in get_app_template_dirs('templates')
            if Path(d).is_relative_to(base) and 'site-packages' not in Path(d).parts
        ]
        missing = []
        for template in {t for d in template_dirs if d.exists() for t in d.rglob('*.html')}:
            text = template.read_text(encoding='utf-8', errors='replace')
            for path in re.findall(r"""{%\s*static\s+['"]([^'"]+)['"]""", text):
                if not finders.find(path):
                    missing.append(f'{template.relative_to(base)}: {path}')
        self.assertEqual(missing, [])

    def test_no_third_party_cdn_assets(self):
        response = self.client.get(reverse('home'))
        self.assertNotContains(response, 'cdnjs.cloudflare.com')
        self.assertNotContains(response, 'cdn.jsdelivr.net')
        self.assertContains(response, 'vendor/bootstrap-5.3.9/css/bootstrap.min.css')
        self.assertContains(response, 'vendor/fontawesome-6.7.2/css/all.min.css')
        self.assertContains(response, 'img/amrx-hub-logo.webp')

    def test_manifest_storage_in_both_branches(self):
        source = (Path(settings.BASE_DIR) / 'main' / 'settings.py').read_text()
        self.assertEqual(source.count('whitenoise.storage.CompressedManifestStaticFilesStorage'), 2)
        self.assertNotIn('"whitenoise.storage.CompressedStaticFilesStorage"', source)


class ToolIndexTests(TestCase):
    def test_status_fields_are_indexed(self):
        self.assertTrue(Tool._meta.get_field('approval_status').db_index)
        self.assertTrue(Tool._meta.get_field('is_active').db_index)
