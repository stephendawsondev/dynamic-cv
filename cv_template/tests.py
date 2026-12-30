from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from profiles.models import ContactInformation, Skill

from .models import CVAnalysis, CVTemplate


class TwoUserTestCase(TestCase):
    """Two users: Alice owns a CV with an analysis, Mallory owns nothing"""

    def setUp(self):
        self.alice = User.objects.create_user("alice", password="pw")
        self.mallory = User.objects.create_user("mallory", password="pw")
        contact, _ = ContactInformation.objects.update_or_create(
            user=self.alice,
            defaults={
                "first_name": "Alice",
                "last_name": "Private",
                "email": "alice.private@example.com",
                "phone_number": "0871234567",
            },
        )
        self.cv = CVTemplate.objects.create(
            user=self.alice,
            cv_name="alice-cv",
            position_title="Secret Role",
            summary="<p>Alice summary</p>",
            contact_information=contact,
        )
        self.analysis = self.make_analysis(self.alice)

    def make_analysis(self, user):
        return CVAnalysis.objects.create(
            user=user, cv=self.cv, match_per=42,
            potential_skills=["Alice potential skill"],
        )

    def make_analysis_stale(self):
        CVAnalysis.objects.filter(cv=self.cv).update(
            created_at=timezone.now() - timedelta(days=1))


class OwnershipTests(TwoUserTestCase):

    def urls(self):
        return {
            "generated_cv": reverse("generated_cv", args=[self.cv.pk]),
            "analyze_cv": reverse("analyze_cv", args=[self.cv.pk]),
            "view_analysis": reverse("view_analysis", args=[self.analysis.pk]),
            "update_cv": reverse("update_cv", args=[self.cv.pk]),
            "delete_cv": reverse("delete_cv", args=[self.cv.pk]),
        }

    def test_anonymous_user_is_sent_to_login(self):
        urls = {**self.urls(), "cv_list": reverse("cv_list")}
        for name, url in urls.items():
            with self.subTest(name):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn("login", response.url)

    def test_owner_can_view_cv_and_analysis(self):
        self.client.force_login(self.alice)
        response = self.client.get(self.urls()["generated_cv"])
        self.assertContains(response, "alice.private@example.com")
        self.assertContains(response, self.urls()["view_analysis"])
        response = self.client.get(self.urls()["view_analysis"])
        self.assertContains(response, "Secret Role")

    def test_other_user_cannot_view_cv(self):
        self.client.force_login(self.mallory)
        response = self.client.get(self.urls()["generated_cv"])
        self.assertEqual(response.status_code, 404)

    def test_other_user_cannot_view_analysis(self):
        self.client.force_login(self.mallory)
        response = self.client.get(self.urls()["view_analysis"])
        self.assertEqual(response.status_code, 404)

    def test_other_user_cannot_update_or_delete_cv(self):
        self.client.force_login(self.mallory)
        for name in ("update_cv", "delete_cv"):
            with self.subTest(name):
                response = self.client.post(self.urls()[name])
                self.assertEqual(response.status_code, 403)
        self.assertTrue(CVTemplate.objects.filter(pk=self.cv.pk).exists())

    def test_cv_list_only_shows_own_cvs(self):
        self.client.force_login(self.mallory)
        self.assertNotContains(
            self.client.get(reverse("cv_list")), "alice-cv")

    @patch("cv_template.views.CVAnalyzer")
    def test_other_user_cannot_send_cv_to_openai(self, analyzer):
        self.make_analysis_stale()
        self.client.force_login(self.mallory)
        response = self.client.get(self.urls()["analyze_cv"])
        self.assertEqual(response.status_code, 404)
        analyzer.assert_not_called()
        self.assertFalse(
            CVAnalysis.objects.filter(user=self.mallory).exists())

    def test_analysis_made_by_another_user_is_not_served(self):
        """Rows created through the old hole are hidden from both users"""
        foreign = self.make_analysis(self.mallory)
        url = reverse("view_analysis", args=[foreign.pk])
        for user in (self.alice, self.mallory):
            with self.subTest(user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.alice)
        response = self.client.get(self.urls()["generated_cv"])
        self.assertNotContains(response, url)
        self.assertContains(response, self.urls()["view_analysis"])

    @patch("cv_template.views.CVAnalyzer")
    def test_owner_can_analyze_despite_another_users_analysis(self, analyzer):
        self.make_analysis(self.mallory)
        self.make_analysis_stale()
        cv = analyzer.return_value
        cv.get_position_skills.return_value = {}
        cv.check_spelling_errors.return_value = []
        cv.get_match_on_top_skills.return_value = (77, [])
        cv.get_potential_missing_skills.return_value = []
        cv.get_suggested_roles.return_value = []
        self.client.force_login(self.alice)
        response = self.client.get(self.urls()["analyze_cv"])
        self.assertRedirects(response, self.urls()["view_analysis"])
        self.analysis.refresh_from_db()
        self.assertEqual(self.analysis.match_per, 77)


class EscapingTests(TwoUserTestCase):

    PAYLOAD = (
        '<p>Hello <strong>bold</strong> <i>italic</i></p>'
        '<script>alert("xss-script")</script>'
        '<img src="x" onerror="alert(\'xss-img\')">'
        '<a href="javascript:alert(\'xss-link\')">link</a>'
        '<p onclick="alert(\'xss-click\')">para</p>'
    )

    def assert_sanitised(self, html):
        self.assertIn(
            "<p>Hello <strong>bold</strong> <i>italic</i></p>", html)
        for marker in ("xss-script", "xss-img", "xss-link", "xss-click"):
            self.assertNotIn(marker, html)

    def test_summary_is_sanitised_on_cv_and_edit_pages(self):
        self.cv.summary = self.PAYLOAD
        self.cv.save()
        self.client.force_login(self.alice)
        html = self.client.get(
            reverse("generated_cv", args=[self.cv.pk])).content.decode()
        self.assert_sanitised(html)
        html = self.client.get(
            reverse("update_cv", args=[self.cv.pk])).content.decode()
        preview = html.split('id="preview-summary">')[1].split("</section>")[0]
        self.assert_sanitised(preview)

    def test_plain_fields_are_escaped(self):
        self.cv.position_title = "<script>alert('xss-title')</script>"
        self.cv.save()
        self.cv.skills.add(Skill.objects.create(
            user=self.alice, name="<script>alert(1)</script>"))
        self.client.force_login(self.alice)
        response = self.client.get(
            reverse("generated_cv", args=[self.cv.pk]))
        self.assertContains(response, "&lt;script&gt;alert(&#x27;xss-title")
        self.assertNotContains(response, "<script>alert(")

    def test_clean_html_keeps_editor_formatting_and_handles_empty(self):
        from .templatetags.helper_tags import clean_html

        html = "<h2>A</h2><h3>B</h3><h4>C</h4><p><strong>x</strong><br>y</p>"
        self.assertEqual(clean_html(html), html)
        self.assertEqual(clean_html(None), "")
