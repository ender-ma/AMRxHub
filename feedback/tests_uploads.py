import io
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from tools.models import Tool

from . import decisions, uploads
from .models import Submission, SubmissionUpload
from .tests_submissions import SubmissionTestCase, resource_data, tool_data


def image_file(width, height, fmt="PNG", name=None, exif=False):
    out = io.BytesIO()
    image = Image.new("RGB", (width, height), (200, 30, 30))
    extra = {}
    if exif:
        data = Image.Exif()
        data[0x010F] = "SecretCam"  # camera make
        extra["exif"] = data.tobytes()
    image.save(out, fmt, **extra)
    ext = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp", "GIF": "gif"}[fmt]
    return SimpleUploadedFile(name or f"img.{ext}", out.getvalue(), content_type=f"image/{ext}")


def logo(**kwargs):
    return image_file(400, 400, **kwargs)


def screenshot(**kwargs):
    return image_file(1920, 1080, **kwargs)


class UploadTestCase(SubmissionTestCase):
    def post_form(self, **overrides):
        return self.client.post(reverse("feedback:suggest_form", args=["tool"]), tool_data(**overrides))

    def errors(self, response, field):
        return " ".join(response.context["form"].errors.get(field, []))


class SuggestWithImagesTests(UploadTestCase):
    def test_logo_and_screenshot_are_saved_on_the_tool(self):
        submission = self.submitted(logo=logo(), screenshot=screenshot())
        tool = submission.tool
        self.assertTrue(tool.logo.name.startswith("tool_logos/"))
        self.assertTrue(tool.screenshot.name.startswith("tool_screenshots/"))
        self.assertTrue(default_storage.exists(tool.logo.name))
        self.assertEqual(set(submission.uploads.values_list("kind", flat=True)), {"logo", "screenshot"})
        self.assertEqual(submission.revisions.first().data["logo"], tool.logo.name)
        page = self.client.get(reverse("feedback:submission_detail", args=[submission.pk]))
        self.assertContains(page, tool.logo.url)

    def test_images_are_optional(self):
        tool = self.submitted().tool
        self.assertFalse(tool.logo)
        self.assertFalse(tool.screenshot)
        self.assertFalse(SubmissionUpload.objects.exists())

    def test_metadata_is_removed(self):
        tool = self.submitted(logo=logo(fmt="JPEG", exif=True)).tool
        with default_storage.open(tool.logo.name) as stored:
            content = stored.read()
        self.assertNotIn(b"SecretCam", content)
        self.assertEqual(Image.open(io.BytesIO(content)).format, "JPEG")

    def test_preview_shows_the_images(self):
        self.post_form(logo=logo())
        preview = self.client.get(reverse("feedback:suggest_preview", args=["tool"]))
        upload = SubmissionUpload.objects.get()
        self.assertContains(preview, uploads.url(upload.name))

    def test_both_forms_take_files(self):
        for kind in ("tool", "resource"):
            page = self.client.get(reverse("feedback:suggest_form", args=[kind]))
            self.assertContains(page, 'type="file"')
            self.assertContains(page, 'enctype="multipart/form-data"')
        resource_page = self.client.get(reverse("feedback:suggest_form", args=["resource"]))
        self.assertContains(resource_page, 'accept="application/pdf"')
        self.assertNotContains(resource_page, 'name="logo"')


class DimensionAndFormatTests(UploadTestCase):
    def assert_refused(self, field, file, text):
        response = self.post_form(**{field: file})
        self.assertEqual(response.status_code, 400)
        self.assertIn(text, self.errors(response, field))
        self.assertFalse(SubmissionUpload.objects.exists())

    def test_logo_must_be_square(self):
        self.assert_refused("logo", image_file(400, 300), "must be square")

    def test_logo_size_limits(self):
        self.assert_refused("logo", image_file(100, 100), "from 200 × 200 to 1000 × 1000 pixels")
        self.assert_refused("logo", image_file(1200, 1200), "Yours is 1200 × 1200 pixels")

    def test_screenshot_must_be_16_by_9(self):
        self.assert_refused("screenshot", image_file(1600, 1200), "in the proportion 16:9")
        self.assert_refused("screenshot", image_file(1080, 1920), "in the proportion 16:9")

    def test_screenshot_size_limits(self):
        self.assert_refused("screenshot", image_file(640, 360), "from 1280 × 720 to 3840 × 2160 pixels")

    def test_near_16_by_9_is_accepted(self):
        self.assertEqual(self.post_form(screenshot=image_file(1366, 768)).status_code, 302)

    def test_file_size_limit(self):
        big = SimpleUploadedFile("big.png", b"\x89PNG" + b"0" * (uploads.MB + 10), content_type="image/png")
        self.assert_refused("logo", big, "The most we accept is 1 MB")

    def test_only_png_jpeg_webp(self):
        self.assert_refused("logo", image_file(400, 400, fmt="GIF"), "must be a PNG, JPEG or WebP image")
        svg = SimpleUploadedFile("logo.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>", content_type="image/svg+xml")
        self.assert_refused("logo", svg, "We couldn't read the logo")

    def test_webp_accepted(self):
        self.assertEqual(self.post_form(logo=logo(fmt="WEBP")).status_code, 302)


class KeepingImagesTests(UploadTestCase):
    def test_image_survives_an_error_elsewhere(self):
        response = self.post_form(name="", logo=logo())
        self.assertEqual(response.status_code, 400)
        upload = SubmissionUpload.objects.get()
        self.assertContains(response, uploads.url(upload.name), status_code=400)
        ref = response.context["form"]["logo_upload"].value()
        self.assertTrue(ref)
        self.assertEqual(self.post_form(logo_upload=ref).status_code, 302)
        self.client.post(reverse("feedback:suggest_preview", args=["tool"]))
        self.assertEqual(Submission.objects.latest("pk").tool.logo.name, upload.name)

    def test_remove_ticked_sends_no_image(self):
        self.post_form(name="", logo=logo())
        ref = uploads.token(SubmissionUpload.objects.get())
        self.post_form(logo_upload=ref, logo_clear="on")
        self.client.post(reverse("feedback:suggest_preview", args=["tool"]))
        self.assertFalse(Submission.objects.latest("pk").tool.logo)

    def test_someone_elses_upload_is_ignored(self):
        other = self.make_user("eve@example.com")
        prepared = uploads.check(logo(), "logo")
        theirs = uploads.store(other, prepared)
        self.post_form(logo_upload=uploads.token(theirs))
        self.client.post(reverse("feedback:suggest_preview", args=["tool"]))
        self.assertFalse(Submission.objects.latest("pk").tool.logo)

    def test_forged_reference_is_ignored(self):
        self.post_form(logo_upload="1:forged")
        self.client.post(reverse("feedback:suggest_preview", args=["tool"]))
        self.assertFalse(Submission.objects.latest("pk").tool.logo)


class StorageLimitTests(UploadTestCase):
    @override_settings(SUBMISSION_UPLOAD_USER_DAILY_MB=0)
    def test_daily_limit_per_person(self):
        response = self.post_form(logo=logo())
        self.assertIn("You've uploaded a lot of files today", self.errors(response, "logo"))
        self.assertFalse(SubmissionUpload.objects.exists())

    @override_settings(SUBMISSION_UPLOAD_TOTAL_MB=0)
    def test_total_limit(self):
        response = self.post_form(screenshot=screenshot())
        self.assertIn("We can't accept uploads at the moment", self.errors(response, "screenshot"))
        self.assertEqual(self.post_form().status_code, 302)  # still possible without images

    def test_daily_limit_counts_earlier_uploads(self):
        SubmissionUpload.objects.create(user=self.user, kind="logo", name="x.png", size=20 * uploads.MB,
                                        width=400, height=400)
        response = self.post_form(logo=logo())
        self.assertIn("You've uploaded a lot of files today", self.errors(response, "logo"))

    def test_deleted_images_free_the_total(self):
        SubmissionUpload.objects.create(user=None, kind="logo", name="x.png", size=600 * uploads.MB,
                                        width=400, height=400, deleted_at=timezone.now())
        self.assertEqual(self.post_form(logo=logo()).status_code, 302)


class EditAndCleanupTests(UploadTestCase):
    def setUp(self):
        super().setUp()
        self.submission = self.submitted(logo=logo())
        self.old_name = self.submission.tool.logo.name

    def edit(self, **overrides):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("feedback:submission_edit", args=[self.submission.pk]),
                                    tool_data(**overrides))

    def test_replacing_the_logo_deletes_the_old_file(self):
        self.assertEqual(self.edit(logo=image_file(500, 500)).status_code, 302)
        tool = Tool.objects.get(pk=self.submission.tool_id)
        self.assertNotEqual(tool.logo.name, self.old_name)
        self.assertFalse(default_storage.exists(self.old_name))
        self.assertTrue(default_storage.exists(tool.logo.name))
        self.assertIn("logo", self.submission.revisions.first().data)

    def test_editing_without_a_file_keeps_the_logo(self):
        self.edit(version="2.0")
        self.assertEqual(Tool.objects.get(pk=self.submission.tool_id).logo.name, self.old_name)

    def test_removing_the_logo(self):
        self.edit(logo_clear="on")
        self.assertFalse(Tool.objects.get(pk=self.submission.tool_id).logo)
        self.assertFalse(default_storage.exists(self.old_name))

    def test_reviewer_added_logo_is_not_deleted(self):
        default_storage.save("tool_logos/reviewer.png", ContentFileFrom(logo()))
        Tool.objects.filter(pk=self.submission.tool_id).update(logo="tool_logos/reviewer.png")
        self.edit(logo_clear="on")
        self.assertTrue(default_storage.exists("tool_logos/reviewer.png"))
        default_storage.delete("tool_logos/reviewer.png")

    def test_spam_deletes_the_images(self):
        reviewer = self.make_staff()
        decisions.decide(self.submission, reviewer, decisions.D.SPAM, "submitted")
        self.assertFalse(default_storage.exists(self.old_name))
        self.assertIsNotNone(SubmissionUpload.objects.get(name=self.old_name).deleted_at)

    def test_daily_job_deletes_unattached_images(self):
        self.post_form(name="", logo=logo())  # stored, never sent
        abandoned = SubmissionUpload.objects.get(submission__isnull=True)
        later = timezone.now() + timedelta(days=1, minutes=1)
        with mock.patch("feedback.housekeeping.timezone.now", return_value=later):
            out = StringIO()
            call_command("process_submissions", stdout=out)
        self.assertIn("1 unused image(s) deleted", out.getvalue())
        self.assertFalse(default_storage.exists(abandoned.name))
        self.assertTrue(default_storage.exists(self.old_name))  # attached, so kept


def pdf_file(body=b"BT /F1 12 Tf (Hello) Tj ET", name="guide.pdf", size=None):
    content = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n" + body + b"\n"
    if size:
        content += b"0" * (size - len(content) - 6)
    content += b"%%EOF\n"
    return SimpleUploadedFile(name, content, content_type="application/pdf")


class ResourceFileTests(UploadTestCase):
    def post_resource(self, **overrides):
        return self.client.post(reverse("feedback:suggest_form", args=["resource"]), resource_data(**overrides))

    def test_image_and_pdf_are_saved_on_the_resource(self):
        submission = self.submitted("resource", image=screenshot(), pdf_file=pdf_file())
        resource = submission.resource
        self.assertTrue(resource.image.name.startswith("resources/images/"))
        self.assertTrue(resource.pdf_file.name.startswith("resources/pdfs/"))
        self.assertTrue(resource.pdf_file.name.endswith(".pdf"))
        with default_storage.open(resource.pdf_file.name) as stored:
            self.assertIn(b"(Hello)", stored.read())  # a PDF is stored as sent
        self.assertEqual(set(submission.uploads.values_list("kind", flat=True)), {"image", "pdf_file"})
        self.assertEqual(submission.revisions.first().data["pdf_file"], resource.pdf_file.name)
        page = self.client.get(reverse("feedback:submission_detail", args=[submission.pk]))
        self.assertContains(page, resource.pdf_file.url)
        self.assertContains(page, resource.image.url)

    def test_preview_links_the_pdf(self):
        self.post_resource(pdf_file=pdf_file())
        preview = self.client.get(reverse("feedback:suggest_preview", args=["resource"]))
        self.assertContains(preview, uploads.url(SubmissionUpload.objects.get().name))
        self.assertContains(preview, "fa-file-pdf")

    def test_resource_image_dimensions(self):
        response = self.post_resource(image=image_file(800, 800))
        self.assertIn("in the proportion 16:9", self.errors(response, "image"))

    def test_not_a_pdf(self):
        fake = SimpleUploadedFile("guide.pdf", b"MZ\x90\x00 not a pdf", content_type="application/pdf")
        self.assertIn("We couldn't read the PDF file", self.errors(self.post_resource(pdf_file=fake), "pdf_file"))
        self.assertFalse(SubmissionUpload.objects.exists())

    def test_pdf_with_active_content_is_refused(self):
        for body in (b"<< /S /JavaScript /JS (app.alert(1)) >>", b"<< /S /J#61vaScript >>", b"<< /S /Launch >>",
                     b"<< /Type /EmbeddedFile >>"):
            with self.subTest(body=body):
                response = self.post_resource(pdf_file=pdf_file(body))
                self.assertIn("active content", self.errors(response, "pdf_file"))
        self.assertFalse(SubmissionUpload.objects.exists())

    def test_pdf_size_limit(self):
        response = self.post_resource(pdf_file=pdf_file(size=10 * uploads.MB + 100))
        self.assertIn("The most we accept is 10 MB", self.errors(response, "pdf_file"))

    def test_replacing_the_pdf_when_editing(self):
        submission = self.submitted("resource", pdf_file=pdf_file())
        old = submission.resource.pdf_file.name
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("feedback:submission_edit", args=[submission.pk]),
                             resource_data(pdf_file=pdf_file(name="v2.pdf")))
        submission.resource.refresh_from_db()
        self.assertNotEqual(submission.resource.pdf_file.name, old)
        self.assertFalse(default_storage.exists(old))


def ContentFileFrom(uploaded):  # noqa: N802
    from django.core.files.base import ContentFile
    return ContentFile(uploaded.read())
