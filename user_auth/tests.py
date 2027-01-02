from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

PASSWORD = "a-long-test-passphrase-42"


class SignInTests(TestCase):
    """Sign-up, log-in and log-out through django-allauth"""

    def setUp(self):
        # allauth counts sign-in attempts in the cache
        cache.clear()

    def sign_up(self, email="alice@example.com"):
        return self.client.post(
            reverse("account_signup"),
            {"email": email, "password1": PASSWORD, "password2": PASSWORD},
        )

    def log_in(self, email, password=PASSWORD, **extra):
        return self.client.post(
            reverse("account_login"),
            {"login": email, "password": password}, **extra,
        )

    def test_sign_up_needs_only_email_and_password_and_logs_in(self):
        response = self.sign_up()
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        user = User.objects.get(email="alice@example.com")
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))

    def test_log_out_then_log_in_ignoring_email_case(self):
        self.sign_up()
        self.client.get(reverse("account_logout"))
        self.assertNotIn("_auth_user_id", self.client.session)
        response = self.log_in("Alice@Example.com")
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertIn("_auth_user_id", self.client.session)

    def test_wrong_password_shows_an_error_and_does_not_log_in(self):
        self.sign_up()
        self.client.get(reverse("account_logout"))
        response = self.log_in("alice@example.com", "wrong")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response.context["email_errors"]
            or response.context["password_errors"])
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sign_up_with_mismatched_passwords_shows_an_error(self):
        response = self.client.post(
            reverse("account_signup"),
            {"email": "bob@example.com", "password1": PASSWORD,
             "password2": "different"},
        )
        self.assertTrue(response.context["password2_errors"])
        self.assertFalse(User.objects.filter(email="bob@example.com").exists())

    def test_account_pages_render(self):
        for name in ("account_login", "account_signup",
                     "account_reset_password"):
            with self.subTest(name):
                self.assertEqual(
                    self.client.get(reverse(name)).status_code, 200)
        self.sign_up()
        for name in ("account_email", "account_change_password"):
            with self.subTest(name):
                self.assertEqual(
                    self.client.get(reverse(name)).status_code, 200)

    def test_one_visitors_failures_do_not_lock_out_another(self):
        """The site runs behind one proxy, so limits must use the visitor's
        own address rather than the proxy's"""
        self.sign_up()
        self.client.get(reverse("account_logout"))
        for attempt in range(12):
            self.log_in(f"nobody{attempt}@example.com", "wrong",
                        HTTP_X_FORWARDED_FOR="203.0.113.5")
        self.log_in("alice@example.com", HTTP_X_FORWARDED_FOR="198.51.100.7")
        self.assertIn("_auth_user_id", self.client.session)

    def test_a_forged_forwarded_address_does_not_avoid_the_limit(self):
        """The proxy appends the real address, so only the last one counts"""
        self.sign_up()
        self.client.get(reverse("account_logout"))
        for attempt in range(12):
            self.log_in(f"nobody{attempt}@example.com", "wrong",
                        HTTP_X_FORWARDED_FOR=f"192.0.2.{attempt}, 203.0.113.5")
        self.log_in("alice@example.com",
                    HTTP_X_FORWARDED_FOR="192.0.2.99, 203.0.113.5")
        self.assertNotIn("_auth_user_id", self.client.session)
