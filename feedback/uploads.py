"""Files uploaded with a suggestion, all optional: a logo and a screenshot for
a tool; an image and a PDF for a resource. Each kind is named after the model
field it fills.

Images: file size, format (PNG, JPEG or WebP; never SVG), then the required
dimensions. Every image is re-encoded before it is stored, which removes
metadata such as a photo's location and anything hidden in the file.

PDFs: file size, a real PDF structure, and no active content (JavaScript,
launch actions or embedded files). A PDF is stored as it was sent.

Storage limits: each person may upload SUBMISSION_UPLOAD_USER_DAILY_MB in 24
hours, and all stored submission files together may not pass
SUBMISSION_UPLOAD_TOTAL_MB. Files never attached to a suggestion are deleted
by the daily job after a day.
"""
import io
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db.models import Sum
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import SubmissionUpload

MB = 1024 * 1024
FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
ACCEPT = "image/png,image/jpeg,image/webp"
TOKEN_SALT = "feedback.submission-upload"
TOKEN_MAX_AGE = 60 * 60 * 24
ABANDONED_AFTER = timedelta(days=1)


@dataclass(frozen=True)
class Rule:
    label: str
    folder: str  # the model field's upload_to
    max_bytes: int
    help_text: str
    min_size: tuple = ()
    max_size: tuple = ()
    ratio: tuple = ()  # width : height
    is_pdf: bool = False


LANDSCAPE_HELP = ("Optional. A landscape 16:9 image, from 1280 × 720 to 3840 × 2160 pixels, for example "
                  "1920 × 1080. PNG, JPEG or WebP, up to 2 MB.")
RULES = {
    # Tools
    "logo": Rule(
        "logo", "tool_logos/", 1 * MB,
        "Optional. A square image (the same width and height), from 200 × 200 to 1000 × 1000 pixels. "
        "PNG, JPEG or WebP, up to 1 MB.",
        (200, 200), (1000, 1000), (1, 1),
    ),
    "screenshot": Rule("screenshot", "tool_screenshots/", 2 * MB, LANDSCAPE_HELP, (1280, 720), (3840, 2160), (16, 9)),
    # Resources
    "image": Rule("image", "resources/images/", 2 * MB, LANDSCAPE_HELP, (1280, 720), (3840, 2160), (16, 9)),
    "pdf_file": Rule(
        "PDF file", "resources/pdfs/", 10 * MB,
        "Optional. The resource itself as a PDF, if you may share it, up to 10 MB. If you add one, its page "
        "offers the PDF to download.",
        is_pdf=True,
    ),
}
PDF_ACTIVE_CONTENT = (b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile", b"/RichMedia", b"/XFA")
RATIO_TOLERANCE = 0.01  # 1%, so 1366 × 768 counts as 16:9

QUOTA_USER = "You've uploaded a lot of files today. Please try again tomorrow, or send your suggestion " \
             "without files: a reviewer can add them."
QUOTA_TOTAL = "We can't accept uploads at the moment. Please send your suggestion without files: a " \
              "reviewer can add them."


@dataclass
class Prepared:
    """A checked file (images re-encoded), not yet stored."""
    kind: str
    content: bytes
    extension: str
    width: int = 0
    height: int = 0


def check(file, kind):
    """Check an uploaded file against its rule; return it ready to store, or
    raise ValidationError with a message for the person."""
    rule = RULES[kind]
    if file.size > rule.max_bytes:
        raise ValidationError(f"The {rule.label} is {file.size / MB:.1f} MB. The most we accept is "
                              f"{rule.max_bytes // MB} MB.")
    if rule.is_pdf:
        return check_pdf(file, kind)
    try:
        image = Image.open(file)
        image_format = image.format
        if image_format not in FORMATS:
            raise ValidationError(f"The {rule.label} must be a PNG, JPEG or WebP image.")
        # The header gives the size before any pixels are decoded, which
        # stops a small file that would expand into a huge image.
        if max(image.size) > max(rule.max_size):
            raise_size(rule, *image.size)
        image.load()
        image = ImageOps.exif_transpose(image)  # phone photos store their rotation separately
    except ValidationError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError):
        raise ValidationError(f"We couldn't read the {rule.label}. Please upload a PNG, JPEG or WebP image.")

    width, height = image.size
    want_w, want_h = rule.ratio
    if abs(width * want_h - height * want_w) > RATIO_TOLERANCE * height * want_w:
        shape = "square (the same width and height)" if rule.ratio == (1, 1) else \
            f"in the proportion {want_w}:{want_h}, landscape"
        raise ValidationError(f"The {rule.label} must be {shape}. Yours is {width} × {height} pixels.")
    if width < rule.min_size[0] or height < rule.min_size[1] or width > rule.max_size[0] \
            or height > rule.max_size[1]:
        raise_size(rule, width, height)
    return Prepared(kind, encode(image, image_format), FORMATS[image_format], width, height)


def check_pdf(file, kind):
    file.seek(0)
    content = file.read()
    if not content.startswith(b"%PDF-") or b"%%EOF" not in content[-2048:]:
        raise ValidationError("We couldn't read the PDF file. Please upload a complete PDF.")
    # Names inside a PDF may hide characters as #xx escapes, such as /J#61vaScript
    unescaped = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), content)
    if any(re.search(re.escape(marker) + rb"(?![A-Za-z])", unescaped) for marker in PDF_ACTIVE_CONTENT):
        raise ValidationError("This PDF contains scripts, attachments or other active content, so we can't "
                              "accept it. Please save it again as a plain PDF, for example with 'Print to PDF'.")
    return Prepared(kind, content, "pdf")


def raise_size(rule, width, height):
    (min_w, min_h), (max_w, max_h) = rule.min_size, rule.max_size
    raise ValidationError(f"The {rule.label} must be from {min_w} × {min_h} to {max_w} × {max_h} pixels. "
                          f"Yours is {width} × {height} pixels.")


def encode(image, image_format):
    """Save the pixels again without the original file's metadata."""
    out = io.BytesIO()
    if image_format == "JPEG":
        image.convert("RGB").save(out, "JPEG", quality=85, optimize=True)
    elif image_format == "WEBP":
        image = image if image.mode in ("RGB", "RGBA") else image.convert("RGBA")
        image.save(out, "WEBP", quality=85)
    else:
        if image.mode not in ("1", "L", "LA", "P", "RGB", "RGBA"):
            image = image.convert("RGBA")
        image.save(out, "PNG", optimize=True)
    return out.getvalue()


def bytes_used(**filters):
    return SubmissionUpload.objects.filter(**filters).aggregate(total=Sum("size"))["total"] or 0


def quota_problem(user, new_bytes):
    """A message if storing `new_bytes` more would pass a storage limit."""
    if not new_bytes:
        return None
    since = timezone.now() - timedelta(days=1)
    if bytes_used(user=user, created_at__gte=since) + new_bytes > settings.SUBMISSION_UPLOAD_USER_DAILY_MB * MB:
        return QUOTA_USER
    if bytes_used(deleted_at__isnull=True) + new_bytes > settings.SUBMISSION_UPLOAD_TOTAL_MB * MB:
        return QUOTA_TOTAL
    return None


def store(user, prepared):
    rule = RULES[prepared.kind]
    name = default_storage.save(f"{rule.folder}{uuid.uuid4().hex}.{prepared.extension}",
                                ContentFile(prepared.content))
    return SubmissionUpload.objects.create(
        user=user, kind=prepared.kind, name=name, size=len(prepared.content),
        width=prepared.width, height=prepared.height,
    )


def token(upload):
    return signing.dumps(upload.pk, salt=TOKEN_SALT)


def from_token(value, user, kind):
    """The person's own unattached upload that a form token names, or None."""
    if not value or user is None:
        return None
    try:
        pk = signing.loads(value, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
    except signing.BadSignature:
        return None
    return SubmissionUpload.objects.filter(pk=pk, user=user, kind=kind, submission__isnull=True,
                                           deleted_at__isnull=True).first()


def url(name):
    return default_storage.url(name) if name else ""


def discard(upload):
    """Delete an upload's file and mark it deleted."""
    if upload.deleted_at is None:
        default_storage.delete(upload.name)
        SubmissionUpload.objects.filter(pk=upload.pk).update(deleted_at=timezone.now())


def discard_name(name):
    """Delete a stored image if it was uploaded by a submitter; leave reviewers' files alone."""
    for upload in SubmissionUpload.objects.filter(name=name, deleted_at__isnull=True):
        discard(upload)


def apply(record, choices, submission):
    """Put the chosen files on a record. `choices` maps "logo"/"screenshot" to
    an upload, None (remove) or KEEP. Returns the names of files to delete
    once the change is committed."""
    replaced = []
    for kind, choice in choices.items():
        if choice is KEEP:
            continue
        old = getattr(record, kind).name or ""
        new = choice.name if choice else ""
        if old == new:
            continue
        setattr(record, kind, new or None)
        if choice:
            SubmissionUpload.objects.filter(pk=choice.pk).update(submission=submission)
        if old:
            replaced.append(old)
    return replaced


def discard_for(submission):
    for upload in submission.uploads.filter(deleted_at__isnull=True):
        discard(upload)


def clean_abandoned(now=None):
    """Delete images that were never attached to a suggestion. Returns how many."""
    now = now or timezone.now()
    abandoned = SubmissionUpload.objects.filter(submission__isnull=True, deleted_at__isnull=True,
                                                created_at__lt=now - ABANDONED_AFTER)
    count = 0
    for upload in abandoned:
        discard(upload)
        count += 1
    return count


class Keep:
    def __repr__(self):
        return "KEEP"


KEEP = Keep()  # leave the record's current image as it is
