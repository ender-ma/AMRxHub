from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    GOOGLE_CLIENT_ID="",
    GOOGLE_CLIENT_SECRET="",
)
class AuthenticationPageTests(TestCase):
    def test_login_and_signup_pages_render_with_csrf_cookie(self):
        for url_name in ("authentication:login", "authentication:signup"):
            response = self.client.get(reverse(url_name))
            self.assertEqual(response.status_code, 200)
            self.assertIn("csrftoken", response.cookies)

    def test_email_login_accepts_valid_credentials(self):
        User = get_user_model()
        email = "login-test@example.com"
        password = "TestPassword123!"
        User.objects.create_user(
            email=email,
            password=password,
            first_name="Login",
            last_name="Test",
        )

        response = self.client.post(
            reverse("authentication:login"),
            {"email": email, "password": password},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/")

    def test_google_buttons_are_post_forms_with_csrf_token(self):
        for url_name, process in (("authentication:login", "login"), ("authentication:signup", "signup")):
            with self.subTest(page=url_name):
                html = self.client.get(reverse(url_name)).content.decode()
                form_start = html.index('class="google-form"')
                form = html[html.rindex("<form", 0, form_start):html.index("</form>", form_start)]
                self.assertIn('method="post"', form)
                self.assertIn(f'action="/accounts/google/login/?process={process}&amp;next=%2F"', form)
                self.assertIn("csrfmiddlewaretoken", form)
