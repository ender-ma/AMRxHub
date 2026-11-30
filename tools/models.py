from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone

class ToolCategory(models.Model):
    CATEGORY_TYPE_CHOICES = (
        ('organism', 'Organism Specific'),
        ('general', 'General Use'),
    )
    name = models.CharField(max_length=100, unique=True, db_index=True)
    description = models.TextField()
    icon = models.CharField(max_length=50, default='fas fa-tools')
    color = models.CharField(max_length=7, default='#667eea')
    order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)
    category_type = models.CharField(
        max_length=10,
        choices=CATEGORY_TYPE_CHOICES,
        default='general',
        db_index=True,
    )
    detailed_description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Tool Category"
        verbose_name_plural = "Tool Categories"
        ordering = ['order', 'name']
    
    def __str__(self):
        return self.name
    
    def get_tools_count(self):
        return self.tools.filter(is_active=True, approval_status='approved').count()
    
    def get_absolute_url(self):
        return reverse('tools:category_tools', args=[self.id])

class Tool(models.Model):
    TOOL_TYPES = [
        ('web', 'Web-based Tool'),
        ('download', 'Downloadable Software'),
        ('api', 'API Service'),
        ('database', 'Database/Resource'),
        ('standalone', 'Standalone Application'),
    ]
    
    APPROVAL_STATUS = [
        ('pending', 'Pending Review'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]
    
    # Basic Information
    name = models.CharField(max_length=200, db_index=True)
    description = models.TextField()
    short_description = models.CharField(max_length=300)
    category = models.ForeignKey(ToolCategory, on_delete=models.CASCADE, related_name='tools')
    url = models.URLField()
    tool_type = models.CharField(max_length=20, choices=TOOL_TYPES, default='web', db_index=True)
    ...
    approval_status = models.CharField(
        max_length=20,
        choices=APPROVAL_STATUS,
        default='approved',
        db_index=True,
    )
    is_active = models.BooleanField(default=True, db_index=True)

    # Additional Information
    institution = models.CharField(max_length=200, blank=True)
    author = models.CharField(max_length=200, blank=True)
    version = models.CharField(max_length=50, blank=True)
    license = models.CharField(max_length=100, blank=True)
    
    # Media
    logo = models.ImageField(
        upload_to='tool_logos/', 
        blank=True, 
        null=True,
        help_text="Tool logo/icon (recommended: 200x200px)"
    )
    screenshot = models.ImageField(
        upload_to='tool_screenshots/', 
        blank=True, 
        null=True,
        help_text="Tool screenshot (optional)"
    )
    
    # Requirements/Features
    requirements = models.TextField(
        blank=True,
        help_text="System requirements or prerequisites"
    )
    features = models.TextField(
        blank=True,
        help_text="Key features (one per line)"
    )
    
    # Admin/Management (approval_status is defined above, with its index)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True,
        related_name='added_tools'
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='approved_tools'
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_tools'
    )

    rejection_reason = models.TextField(blank=True)
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    
    # Status (is_active is defined above, with its index)
    is_featured = models.BooleanField(default=False)  # unpaid curators' pick, never sold

    # Sponsorship: a paid, labelled placement (Sponsorship and Advertising Policy).
    # It never changes the tool's normal listing, description or search position.
    is_sponsored = models.BooleanField(default=False, db_index=True)
    sponsor_name = models.CharField(max_length=100, blank=True, help_text="Shown on the Sponsored label.")
    sponsored_from = models.DateField(null=True, blank=True, help_text="First day of the placement.")
    sponsored_until = models.DateField(null=True, blank=True, help_text="Last day of the placement. It ends automatically.")
    
    # Analytics
    click_count = models.IntegerField(default=0)
    
    class Meta:
        verbose_name = "Tool"
        verbose_name_plural = "Tools"
        ordering = ['-is_featured', '-created_at']
    
    def __str__(self):
        return f"{self.name} ({self.category.name})"
    
    def clean(self):
        super().clean()
        if self.is_sponsored:
            errors = {}
            if not self.sponsor_name.strip():
                errors['sponsor_name'] = 'A sponsored placement must name its sponsor.'
            if not self.sponsored_from:
                errors['sponsored_from'] = 'Set the first day of the placement.'
            if not self.sponsored_until:
                errors['sponsored_until'] = 'Set the last day of the placement.'
            elif self.sponsored_from and self.sponsored_until < self.sponsored_from:
                errors['sponsored_until'] = 'The last day must be on or after the first day.'
            if self.approval_status != 'approved' or not self.is_active:
                errors['is_sponsored'] = 'Only approved, active tools can be sponsored.'
            if errors:
                raise ValidationError(errors)

    @classmethod
    def sponsored_on(cls, day=None):
        """Approved, active tools whose sponsorship covers `day` (default today)."""
        day = day or timezone.localdate()
        return cls.objects.filter(
            is_sponsored=True, sponsored_from__lte=day, sponsored_until__gte=day,
            is_active=True, approval_status='approved',
        )

    @property
    def is_approved(self):
        return self.approval_status == 'approved'
    
    def get_absolute_url(self):
        return reverse('tools:tool_detail', args=[self.id])
    
    def get_features_list(self):
        if self.features:
            return [feature.strip() for feature in self.features.split('\n') if feature.strip()]
        return []

class ToolClick(models.Model):
    """One anonymous click on a tool's access link.

    No IP address or account is stored. Unique visitors are counted with a
    random daily value that is destroyed after a day (see tracking.py).
    """
    tool = models.ForeignKey(Tool, on_delete=models.CASCADE, related_name='clicks')
    visitor_hash = models.CharField(max_length=64, blank=True, db_index=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Tool Click"
        verbose_name_plural = "Tool Clicks"
        indexes = [models.Index(fields=['tool', 'timestamp'])]

