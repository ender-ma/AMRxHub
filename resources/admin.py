from django.contrib import admin, messages
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.html import format_html
from feedback.record_admin import SubmissionLockMixin, open_submission
from linkcheck.filters import LinkStatusFilter
from .models import ResourceCategory, ResourceClick, ResourceItem
from .tracking import click_statistics
from tools.tracking import period_starts

AUDIT_FIELDS = ['added_by', 'created_at', 'updated_by', 'updated_at', 'approved_by', 'approved_at']


def stamp_audit(obj, user, changed_data):
    """Fill audit fields from the admin who is saving."""
    if not obj.pk:
        obj.added_by = user
    obj.updated_by = user
    if obj.approval_status == 'approved':
        # Record the approver when it becomes approved (or was never recorded)
        if not obj.approved_by_id or 'approval_status' in changed_data:
            obj.approved_by = user
            obj.approved_at = timezone.now()
    else:
        obj.approved_by = None
        obj.approved_at = None
    obj.person_changed(changed_data, 'link')


class ResourceItemInline(admin.TabularInline):
    model = ResourceItem
    extra = 1
    readonly_fields = ['file_preview'] + AUDIT_FIELDS
    exclude = ['rejection_reason', 'suggested_by_name']  # shown on the resource's own page

    def file_preview(self, obj):
        html = ""
        if obj.image:
            html += format_html('<img src="{}" width="100" height="auto" /><br>', obj.image.url)
        if obj.pdf_file:
            html += format_html('<a href="{}" target="_blank">View PDF</a>', obj.pdf_file.url)
        return html or "No files"
    file_preview.short_description = 'Preview'

@admin.register(ResourceCategory)
class ResourceCategoryAdmin(admin.ModelAdmin):
    inlines = [ResourceItemInline]
    list_display = ('name', 'description')

    def save_formset(self, request, form, formset, change):
        if formset.model is not ResourceItem:
            return super().save_formset(request, form, formset, change)
        changed = {id(f.instance): f.changed_data for f in formset.forms}
        instances = formset.save(commit=False)
        for obj in instances:
            changed_data = changed.get(id(obj), [])
            if open_submission(obj) and any(name in changed_data for name in ('approval_status', 'rejection_reason')):
                # A public suggestion under review is decided from its submission
                saved = ResourceItem.objects.get(pk=obj.pk)
                obj.approval_status, obj.rejection_reason = saved.approval_status, saved.rejection_reason
                changed_data = [name for name in changed_data if name not in ('approval_status', 'rejection_reason')]
                self.message_user(request, f'"{obj}" is a public suggestion under review: its status was not changed. '
                                           'Decide it from its submission.', messages.WARNING)
            stamp_audit(obj, request.user, changed_data)
            obj.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()

@admin.register(ResourceItem)
class ResourceItemAdmin(SubmissionLockMixin, admin.ModelAdmin):
    list_display = ('title', 'category', 'display_image', 'has_pdf', 'approval_status', 'clicks_7d', 'clicks_30d', 'click_count', 'link_checked_at', 'link_fail_count', 'approved_by', 'updated_by')
    list_filter = ('approval_status', LinkStatusFilter, 'category')
    fields = ('category', 'title', 'description', 'link', 'link_text', 'link_icon', 'pdf_file', 'image', 'image_preview', 'pdf_preview', 'approval_status', 'rejection_reason', 'is_active', *AUDIT_FIELDS, 'click_count', 'suggested_by_name')
    readonly_fields = ['image_preview', 'pdf_preview'] + AUDIT_FIELDS + ['click_count', 'suggested_by_name']

    def get_queryset(self, request):
        starts = period_starts()
        return super().get_queryset(request).annotate(
            clicks_7d=Count('clicks', filter=Q(clicks__timestamp__gte=starts['week']), distinct=True),
            clicks_30d=Count('clicks', filter=Q(clicks__timestamp__gte=starts['month']), distinct=True),
        )

    @admin.display(description='Clicks (7d)', ordering='clicks_7d')
    def clicks_7d(self, obj):
        return obj.clicks_7d

    @admin.display(description='Clicks (30d)', ordering='clicks_30d')
    def clicks_30d(self, obj):
        return obj.clicks_30d

    def save_model(self, request, obj, form, change):
        stamp_audit(obj, request.user, form.changed_data)
        super().save_model(request, obj, form, change)

    def display_image(self, obj):
        if obj.image:
            return format_html('<img src="{}" width="50" height="50" />', obj.image.url)
        return "No Image"
    display_image.short_description = 'Image'

    def has_pdf(self, obj):
        if obj.pdf_file:
            return format_html('<a href="{}" target="_blank">View PDF</a>', obj.pdf_file.url)
        return "No PDF"
    has_pdf.short_description = 'PDF File'

    def image_preview(self, obj):
        if obj.image:
            return format_html('<img src="{}" width="300" height="auto" />', obj.image.url)
        return "No Image"
    image_preview.short_description = 'Image Preview'

    def pdf_preview(self, obj):
        if obj.pdf_file:
            return format_html('<a href="{}" target="_blank" class="button">View PDF</a>', obj.pdf_file.url)
        return "No PDF file uploaded"
    pdf_preview.short_description = 'PDF Preview'



@admin.register(ResourceClick)
class ResourceClickAdmin(admin.ModelAdmin):
    change_list_template = 'admin/resources/resourceclick/change_list.html'
    list_display = ['resource', 'resource_category', 'timestamp']
    list_filter = ['timestamp', 'resource__category']
    search_fields = ['resource__title']
    date_hierarchy = 'timestamp'
    list_select_related = ['resource__category']
    fields = ['resource', 'timestamp']
    readonly_fields = ['resource', 'timestamp']

    @admin.display(description='Category', ordering='resource__category__name')
    def resource_category(self, obj):
        return obj.resource.category

    def changelist_view(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), 'stats': click_statistics()}
        return super().changelist_view(request, extra_context=extra_context)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
