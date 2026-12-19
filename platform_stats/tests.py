from datetime import date, timedelta

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from linkcheck.actions import system_user
from resources.models import ResourceItem
from tools.models import Tool

from . import stats
from .countries import ALIASES, parse, to_code
from .forms import OverlapError, UploadForm, coverage
from .models import AnalyticsCountryCount, AnalyticsUpload, PlatformStat

User = get_user_model()
K = PlatformStat.Key


def make_upload(start, end, views=100, countries=(), visitors=None):
    upload = AnalyticsUpload.objects.create(period_start=start, period_end=end, page_views=views, visitors=visitors)
    for code, count in countries:
        AnalyticsCountryCount.objects.create(upload=upload, country_code=code, visitors=count)
    return upload


def value(key):
    return next(stat for stat in stats.all_stats() if stat["key"] == key)


class StatsTestCase(TestCase):
    fixtures = ["test_catalog"]

    def setUp(self):
        caches["shared"].clear()


class DisplayedValueTests(StatsTestCase):
    def test_rules(self):
        stat = PlatformStat(automatic_value=100, adjustment=20)
        self.assertEqual(stat.displayed_value(), 120)
        stat.mode, stat.manual_value = "manual", 5000
        self.assertEqual(stat.displayed_value(), 5000)

    def test_manual_mode_needs_a_value(self):
        stat = PlatformStat.objects.get(key=K.TOOLS)
        stat.mode = "manual"
        with self.assertRaises(Exception):
            stat.full_clean()

    def test_recalculating_keeps_staff_settings(self):
        PlatformStat.objects.filter(key=K.VIEWS).update(mode="manual", adjustment=300, manual_value=9000)
        PlatformStat.objects.filter(key=K.TOOLS).update(adjustment=7)
        make_upload(date(2026, 6, 1), date(2026, 6, 30), views=1000)
        stats.recalculate()
        views, tools = PlatformStat.objects.get(key=K.VIEWS), PlatformStat.objects.get(key=K.TOOLS)
        self.assertEqual((views.mode, views.adjustment, views.manual_value), ("manual", 300, 9000))
        self.assertEqual(views.automatic_value, 1000)
        self.assertIsNotNone(views.calculated_at)
        self.assertEqual(value(K.VIEWS)["value"], 9000)
        self.assertEqual(value(K.TOOLS)["value"], Tool.public.count() + 7)

    def test_five_rows_exist(self):
        self.assertEqual(list(PlatformStat.objects.values_list("key", flat=True)),
                         ["views", "registrations", "tools", "resources", "countries"])

    def test_rounding(self):
        cases = {0: "0", 999: "999", 1000: "1k", 1240: "1.2k", 1299: "1.2k", 12400: "12k", 999999: "999k",
                 1_500_000: "1.5M", 12_000_000: "12M"}
        for number, text in cases.items():
            self.assertEqual(stats.compact(number), text, number)


class AutomaticValueTests(StatsTestCase):
    def test_registrations(self):
        before = value(K.REGISTRATIONS)["value"]
        User.objects.create_user(email="verified@example.com", password="x", is_email_verified=True)
        User.objects.create_user(email="unverified@example.com", password="x")  # counted too
        User.objects.create_user(email="staff@example.com", password="x", is_staff=True)
        User.objects.create_superuser(email="root@example.com", password="x")
        User.objects.create_user(email="gone@example.com", password="x", is_active=False)
        User.objects.create_user(email="robot@amrxhub.invalid", password="x")
        system_user()
        stats.clear_cache()
        self.assertEqual(value(K.REGISTRATIONS)["value"], before + 2)

    def test_tools_and_resources_are_public_only(self):
        tools, resources = value(K.TOOLS)["value"], value(K.RESOURCES)["value"]
        self.assertEqual(tools, Tool.public.count())
        self.assertEqual(resources, ResourceItem.public.count())
        tool = Tool.public.first()
        Tool.objects.filter(pk=tool.pk).update(approval_status="pending")
        stats.clear_cache()
        self.assertEqual(value(K.TOOLS)["value"], tools - 1)

    def test_views_and_countries_across_uploads(self):
        make_upload(date(2026, 6, 1), date(2026, 6, 30), views=1000, countries=[("NG", 50), ("GB", 10), ("US", 0)])
        make_upload(date(2026, 7, 1), date(2026, 7, 31), views=500, countries=[("NG", 40), ("KE", 3)])
        self.assertEqual(value(K.VIEWS)["value"], 1500)
        self.assertEqual(value(K.COUNTRIES)["value"], 3)  # NG once; US had 0 visitors

    def test_cache_cleared_on_changes(self):
        upload = make_upload(date(2026, 6, 1), date(2026, 6, 30), views=1000)
        self.assertEqual(value(K.VIEWS)["value"], 1000)
        upload.page_views = 1200
        upload.save()
        self.assertEqual(value(K.VIEWS)["value"], 1200)
        stat = PlatformStat.objects.get(key=K.VIEWS)
        stat.adjustment = 50
        stat.save()
        self.assertEqual(value(K.VIEWS)["value"], 1250)
        upload.delete()
        self.assertTrue(value(K.VIEWS)["hidden"])  # no uploads left: hidden, even with an adjustment


class ParsingTests(TestCase):
    def test_commas_tabs_header_quotes_and_blanks(self):
        parsed = parse('Country\tVisitors\n\n  Nigeria \t "1,234" \nkenya, 12\nGB,3\n')
        self.assertEqual([(r.code, r.visitors) for r in parsed.rows], [("NG", 1234), ("KE", 12), ("GB", 3)])
        self.assertEqual(parsed.problems, [])

    def test_umami_percentage_column_is_ignored(self):
        parsed = parse("Nigeria\t1,234\t45%\nGhana\t56\t2.5%\n")
        self.assertEqual([(r.code, r.visitors) for r in parsed.rows], [("NG", 1234), ("GH", 56)])

    def test_codes_case_and_accents(self):
        for text, code in [("ng", "NG"), ("NG", "NG"), ("NIGERIA", "NG"), ("cote d'ivoire", "CI"),
                           ("Côte d’Ivoire", "CI"), ("türkiye", "TR"), ("Curaçao", "CW"), ("St. Lucia", "LC"),
                           ("Bosnia & Herzegovina", "BA")]:
            self.assertEqual(to_code(text), code, text)

    def test_every_alias(self):
        for code, names in ALIASES.items():
            for name in names:
                self.assertEqual(to_code(name), code, name)
        brief = {"United States": "US", "USA": "US", "US": "US", "United Kingdom": "GB", "UK": "GB",
                 "Great Britain": "GB", "Côte d'Ivoire": "CI", "Ivory Coast": "CI",
                 "Democratic Republic of the Congo": "CD", "DR Congo": "CD", "Congo (Kinshasa)": "CD",
                 "Republic of the Congo": "CG", "Congo (Brazzaville)": "CG", "Russia": "RU", "South Korea": "KR",
                 "Iran": "IR", "Vietnam": "VN", "Tanzania": "TZ", "Türkiye": "TR", "Turkey": "TR", "Czechia": "CZ",
                 "Czech Republic": "CZ", "Eswatini": "SZ", "Swaziland": "SZ"}
        for name, code in brief.items():
            self.assertEqual(to_code(name), code, name)

    def test_problems_with_line_numbers(self):
        parsed = parse("Nigeria,10\nAtlantis,5\nGhana,abc\nKenya\nTogo,1.5\n")
        self.assertEqual([(p.line, p.visitors) for p in parsed.problems], [(2, 5), (3, None), (4, None), (5, None)])
        self.assertIn("Atlantis", parsed.problems[0].reason)

    def test_duplicates(self):
        parsed = parse("Nigeria,10\nGhana,3\nNG,4\n")
        self.assertEqual(parsed.duplicates, [("NG", [1, 3])])


class FormTests(StatsTestCase):
    def data(self, **overrides):
        return {"period_start": "2026-06-01", "period_end": "2026-06-30", "page_views": "1000", "visitors": "",
                "source": "Umami Cloud", "note": "", "countries_text": "Nigeria,10\nGhana,5", **overrides}

    def form(self, instance=None, files=None, **overrides):
        return UploadForm(self.data(**overrides), files, instance=instance or AnalyticsUpload())

    def test_valid(self):
        form = self.form()
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual([r["code"] for r in form.country_rows()], ["NG", "GH"])

    def test_dates(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        self.assertIn("in the future", str(self.form(period_end=tomorrow.isoformat()).errors))
        self.assertIn("before the start", str(self.form(period_end="2026-05-01").errors))

    def test_negative_numbers(self):
        self.assertIn("page_views", self.form(page_views="-1").errors)
        self.assertIn("visitors", self.form(visitors="-3").errors)

    def test_overlap_refused(self):
        make_upload(date(2026, 6, 15), date(2026, 7, 15))
        self.assertIn("overlaps", str(self.form().errors))
        self.assertTrue(self.form(period_start="2026-07-16", period_end="2026-07-31").is_valid())

    def test_two_uploads_at_the_same_moment(self):
        first, second = self.form(), self.form(period_start="2026-06-10", period_end="2026-06-20")
        self.assertTrue(first.is_valid() and second.is_valid())  # both checked before either is saved
        user = User.objects.create_user(email="a@example.com", password="x", is_staff=True)
        first.save_upload(user)
        with self.assertRaises(OverlapError):
            second.save_upload(user)
        self.assertEqual(AnalyticsUpload.objects.count(), 1)

    def test_problems_block_until_left_out(self):
        form = self.form(countries_text="Nigeria,10\nAtlantis,5")
        self.assertIn("leave_out", form.errors)
        form = self.form(countries_text="Nigeria,10\nAtlantis,5", leave_out="on")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(len(form.parsed.rows), 1)

    def test_duplicate_country_is_an_error(self):
        self.assertIn("listed more than once", str(self.form(countries_text="Nigeria,10\nNG,3").errors))

    def test_warnings(self):
        form = self.form(page_views="0", period_start="2026-01-01", period_end="2026-06-30", visitors="10",
                         countries_text="Nigeria,10\nGhana,5")
        self.assertTrue(form.is_valid(), form.errors)
        text = " ".join(form.warnings)
        self.assertIn("Page views are 0", text)
        self.assertIn("181 days long", text)
        self.assertIn("add up to 15", text)

    def test_csv_file(self):
        file = SimpleUploadedFile("c.csv", "country,visitors\nNigeria,\"1,200\"\n".encode("utf-8-sig"))
        form = self.form(files={"countries_file": file}, countries_text="")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.parsed.rows[0].visitors, 1200)

    def test_coverage_and_missing_months(self):
        make_upload(date(2026, 6, 1), date(2026, 6, 30))
        make_upload(date(2026, 9, 1), date(2026, 11, 30))
        start, end, missing = coverage(AnalyticsUpload.objects.all())
        self.assertEqual((start, end, missing), ("1 Jun 2026", "30 Nov 2026", ["July 2026", "August 2026"]))


class AdminTests(StatsTestCase):
    def setUp(self):
        super().setUp()
        self.staff = User.objects.create_superuser(email="curator@example.com", password="x", first_name="Cora")
        self.client.force_login(self.staff)
        self.add_url = reverse("admin:platform_stats_analyticsupload_add")

    def post(self, url, **data):
        base = {"period_start": "2026-06-01", "period_end": "2026-06-30", "page_views": "1240", "visitors": "",
                "source": "Umami Cloud", "note": "", "countries_text": "Nigeria\t1,000\nGhana\t40"}
        return self.client.post(url, {**base, **data})

    def test_check_preview_confirm(self):
        preview = self.post(self.add_url, stage="check")
        self.assertContains(preview, "Nigeria")
        self.assertContains(preview, "Confirm")
        self.assertFalse(AnalyticsUpload.objects.exists())
        carried = {name: value for name, value in preview.context["carried"]}
        self.assertEqual(carried["countries_text"], "NG,1000\nGH,40")
        self.client.post(self.add_url, {**carried, "stage": "confirm"})
        upload = AnalyticsUpload.objects.get()
        self.assertEqual((upload.page_views, upload.countries.count(), upload.uploaded_by), (1240, 2, self.staff))
        self.assertTrue(LogEntry.objects.filter(user=self.staff, object_id=str(upload.pk)).exists())
        self.assertEqual(value(K.VIEWS)["value"], 1240)
        self.assertEqual(value(K.COUNTRIES)["value"], 2)

    def test_left_out_lines_shown_in_preview(self):
        preview = self.post(self.add_url, stage="check", countries_text="Nigeria,10\nAtlantis,5", leave_out="on")
        self.assertContains(preview, "Atlantis,5")
        self.assertContains(preview, "left out")

    def test_problems_listed_with_line_numbers(self):
        page = self.post(self.add_url, stage="check", countries_text="Nigeria,10\nAtlantis,5")
        self.assertContains(page, "We don&#x27;t recognise the country &#x27;Atlantis&#x27;")
        self.assertContains(page, "<td>2</td>", html=False)

    def test_edit_and_delete_update_the_numbers(self):
        upload = make_upload(date(2026, 6, 1), date(2026, 6, 30), views=1000, countries=[("NG", 5)])
        self.assertEqual(value(K.VIEWS)["value"], 1000)
        url = reverse("admin:platform_stats_analyticsupload_change", args=[upload.pk])
        self.assertContains(self.client.get(url), "NG,5")
        preview = self.post(url, stage="check", page_views="2000", countries_text="NG,5\nKE,2")
        self.client.post(url, {**dict(preview.context["carried"]), "stage": "confirm"})
        self.assertEqual(value(K.VIEWS)["value"], 2000)
        self.assertEqual(value(K.COUNTRIES)["value"], 2)
        delete_url = reverse("admin:platform_stats_analyticsupload_delete", args=[upload.pk])
        self.assertContains(self.client.get(delete_url), "Are you sure")
        self.client.post(delete_url, {"post": "yes"})
        self.assertFalse(AnalyticsUpload.objects.exists())
        self.assertTrue(value(K.VIEWS)["hidden"])

    def test_list_shows_coverage(self):
        make_upload(date(2026, 6, 1), date(2026, 6, 30))
        make_upload(date(2026, 8, 1), date(2026, 8, 31))
        page = self.client.get(reverse("admin:platform_stats_analyticsupload_changelist"))
        self.assertContains(page, "Figures cover 1 Jun 2026 to 31 Aug 2026")
        self.assertContains(page, "No upload covers: July 2026")
        self.assertContains(page, "Upload analytics figures")

    def test_template_csv(self):
        response = self.client.get(reverse("admin:platform_stats_analyticsupload_template"))
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(b"country,visitors", response.content)

    def test_permission_required(self):
        plain_staff = User.objects.create_user(email="helper@example.com", password="x", is_staff=True)
        self.client.force_login(plain_staff)
        self.assertEqual(self.client.get(self.add_url).status_code, 403)

    def test_stat_list_and_edit(self):
        page = self.client.get(reverse("admin:platform_stats_platformstat_changelist"))
        self.assertContains(page, "Page views")
        stat = PlatformStat.objects.get(key=K.TOOLS)
        url = reverse("admin:platform_stats_platformstat_change", args=[stat.pk])
        self.client.post(url, {"mode": "manual", "adjustment": "0", "manual_value": "321", "note": ""})
        self.assertEqual(value(K.TOOLS)["value"], 321)
        self.assertTrue(LogEntry.objects.filter(user=self.staff, object_id=str(stat.pk)).exists())


class OptionalPageViewsTests(StatsTestCase):
    def test_upload_without_page_views(self):
        form = UploadForm({"period_start": "2026-06-01", "period_end": "2026-06-30", "page_views": "",
                           "visitors": "", "source": "Umami Cloud", "note": "", "countries_text": "Nigeria,10"},
                          instance=AnalyticsUpload())
        self.assertTrue(form.is_valid(), form.errors)
        user = User.objects.create_user(email="a@example.com", password="x", is_staff=True)
        upload = form.save_upload(user)
        self.assertIsNone(upload.page_views)
        self.assertTrue(value(K.VIEWS)["hidden"])  # no page views uploaded yet
        self.assertFalse(value(K.COUNTRIES)["hidden"])
        page = self.client.get(reverse("about"))
        self.assertNotContains(page, "Page views")
        self.assertContains(page, "From our analytics up to 30 Jun 2026, counting only visitors who allow analytics: "
                                  "countries.")

    def test_views_sum_skips_uploads_without_them(self):
        make_upload(date(2026, 6, 1), date(2026, 6, 30), views=1000)
        make_upload(date(2026, 7, 1), date(2026, 7, 31), views=None, countries=[("NG", 4)])
        views = value(K.VIEWS)
        self.assertEqual(views["value"], 1000)
        self.assertIn("up to 30 Jun 2026", views["note"])  # the last period with page views

    def test_preview_says_not_given(self):
        staff = User.objects.create_superuser(email="curator@example.com", password="x")
        self.client.force_login(staff)
        preview = self.client.post(reverse("admin:platform_stats_analyticsupload_add"), {
            "period_start": "2026-06-01", "period_end": "2026-06-30", "page_views": "", "visitors": "",
            "source": "Umami Cloud", "note": "", "countries_text": "Nigeria,10", "stage": "check"})
        self.assertContains(preview, "<strong>Page views:</strong> Not given", html=False)
        self.client.post(reverse("admin:platform_stats_analyticsupload_add"),
                         {**dict(preview.context["carried"]), "stage": "confirm"})
        self.assertIsNone(AnalyticsUpload.objects.get().page_views)


class AboutPageTests(StatsTestCase):
    def test_numbers_without_data_are_hidden(self):
        page = self.client.get(reverse("about"))
        self.assertContains(page, "AMRx Hub in Numbers")
        self.assertContains(page, "Tools")
        self.assertContains(page, "Live counts: registered users, tools and resources.")
        self.assertNotContains(page, "Page views")
        self.assertNotContains(page, "From our analytics")

    def test_uploaded_figures_shown(self):
        make_upload(date(2026, 6, 1), date(2026, 11, 30), views=12400, countries=[("NG", 5)])
        page = self.client.get(reverse("about"))
        self.assertContains(page, "Page views")
        self.assertContains(page, "12k")
        self.assertContains(page, 'value="12400"')
        self.assertContains(page, "From our analytics up to 30 Nov 2026, counting only visitors who allow analytics: "
                                  "page views and countries.")

    def test_staff_can_hide_a_number(self):
        make_upload(date(2026, 6, 1), date(2026, 11, 30), views=12400, countries=[("NG", 5)])
        PlatformStat.objects.filter(key=K.VIEWS).update(show_on_site=False)
        stats.clear_cache()
        page = self.client.get(reverse("about"))
        self.assertNotContains(page, "Page views")
        self.assertContains(page, "counting only visitors who allow analytics: countries.")
        self.assertEqual(value(K.VIEWS)["value"], 12400)  # still worked out, just not shown

    def test_manual_value_shown_without_uploads(self):
        PlatformStat.objects.filter(key=K.VIEWS).update(mode="manual", manual_value=1240)
        page = self.client.get(reverse("about"))
        self.assertContains(page, "1.2k")
