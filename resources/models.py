from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from linkcheck.mixins import LinkCheckedModel
from main.slugs import category_slug_taken, unique_slug


class PublicResourceCategoryManager(models.Manager):
    """Active resource categories: the only ones the public API and export show."""

    def get_queryset(self):
        return super().get_queryset().filter(is_active=True)


class PublicResourceItemManager(models.Manager):
    """Approved, active resources in an active category, with their category loaded.

    The public API and the catalogue export read resources only through this.
    """

    def get_queryset(self):
        return (
            super().get_queryset()
            .filter(approval_status='approved', is_active=True, category__is_active=True)
            .select_related('category')
        )


class ResourceCategory(models.Model):
    name = models.CharField(max_length=100, db_index=True)
    slug = models.SlugField(
        max_length=120, unique=True, blank=True,
        help_text="Public identifier used by the API. Filled in from the name and never changed afterwards.",
    )
    icon = models.CharField(max_length=50, help_text="FontAwesome icon class, e.g. 'fas fa-book'")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    # Declared first so it stays the default manager and the admin sees every category
    objects = models.Manager()
    public = PublicResourceCategoryManager()

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.slug and category_slug_taken(self.slug, self):
            raise ValidationError({'slug': 'A tool or resource category already uses this slug.'})

    def save(self, *args, **kwargs):
        taken = lambda s: category_slug_taken(s, self)
        # A new record (including a copy saved with pk=None) never reuses a slug
        if not self.slug or (self.pk is None and taken(self.slug)):
            self.slug = unique_slug(self.name, 120, taken, 'category')
        elif taken(self.slug):
            raise ValidationError({'slug': 'A tool or resource category already uses this slug.'})
        super().save(*args, **kwargs)

class ResourceItem(LinkCheckedModel):
    category = models.ForeignKey(ResourceCategory, related_name='items', on_delete=models.CASCADE)
    title = models.CharField(max_length=200, db_index=True)
    slug = models.SlugField(
        max_length=220, unique=True, blank=True,
        help_text="Public identifier used by the API. Filled in from the title and never changed afterwards.",
    )
    description = models.TextField()
    link = models.URLField(blank=True)
    link_text = models.CharField(max_length=100, blank=True)
    link_icon = models.CharField(max_length=50, blank=True)
    pdf_file = models.FileField(upload_to='resources/pdfs/', blank=True, null=True)
    image = models.ImageField(upload_to='resources/images/', null=True, blank=True)
    APPROVAL_STATUS = [
        ('pending', 'Pending Review'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]
    approval_status = models.CharField(
        max_length=20,
        choices=APPROVAL_STATUS,
        default='approved',
        db_index=True,
    )
    rejection_reason = models.TextField(
        blank=True, default='', db_default='',
        help_text="Why the resource was rejected or needs review. Never shown on the site.",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_resource_items'
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='added_resource_items'
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_resource_items'
    )
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)
    click_count = models.IntegerField(default=0)
    # "Suggested by" credit (task 3.3); see Tool.suggested_by_name
    suggested_by_name = models.CharField(max_length=100, blank=True, default="", db_default="")
    suggested_by_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="suggested_resources", editable=False,
    )

    # Declared first so it stays the default manager and the admin sees every resource
    objects = models.Manager()
    public = PublicResourceItemManager()

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        taken = lambda s: ResourceItem.objects.filter(slug=s).exclude(pk=self.pk).exists()
        # A new record (including a copy saved with pk=None) never reuses a slug
        if not self.slug or (self.pk is None and taken(self.slug)):
            self.slug = unique_slug(self.title, 220, taken, 'resource')
        super().save(*args, **kwargs)

    @property
    def is_approved(self):
        return self.approval_status == 'approved'

class ResourceClick(models.Model):
    """One anonymous click on a resource's link or PDF.

    No IP address or account is stored. Unique visitors are counted with the
    same random daily value as tool clicks (see tools/tracking.py).
    """
    resource = models.ForeignKey(ResourceItem, on_delete=models.CASCADE, related_name='clicks')
    visitor_hash = models.CharField(max_length=64, blank=True, db_index=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Resource Click"
        verbose_name_plural = "Resource Clicks"
        indexes = [models.Index(fields=['resource', 'timestamp'])]


class Resource(models.Model):
    title = models.CharField(max_length=255)
    file = models.FileField(upload_to='resources/')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)