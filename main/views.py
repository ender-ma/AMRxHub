from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from .models import Advertisement, Announcement
from django.utils import timezone
from .models import TeamMember, GlossaryCategory, GlossaryTerm
from django.db.models import Prefetch, Q
from django.shortcuts import redirect
from django.conf import settings
from django.http import HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_GET

def home_view(request):
    now = timezone.now()
    # list() so the template's {% if adverts %} and {% for %} share one query
    adverts = list(
        Advertisement.objects.filter(start_date__lte=now, end_date__gte=now)
        .exclude(image='')  # no image, no slide; the board folds when none are left
        .order_by('start_date', 'id')
    )
    announcements = Announcement.objects.filter(is_deleted=False).order_by('-date')[:5]
    return render(request, 'main/home.html', {
        'adverts': adverts,
        'announcements': announcements,
    })

@login_required
def all_announcements(request):
    announcements = Announcement.objects.filter(is_deleted=False).order_by('-date')
    return render(request, 'main/all_announcements.html', {'announcements': announcements})

def release_notes(request):
    """CHANGELOG.md as a page. A missing file shows a message, never an error page."""
    from .release_notes import load
    return render(request, 'main/release_notes.html', {'notes': load()})

def about(request):
    team_members = TeamMember.objects.filter(is_active=True)  # Meta.ordering: order, then name
    return render(request, 'main/about.html', {'team_members': team_members}) 
 
def help(request):  
    """
    Render the help page for authenticated users.
    """
    return render(request, 'main/help.html')

def privacy_policy(request):
    """
    Render the privacy policy page for authenticated users.
    """
    return render(request, 'main/privacy_policy.html')

def cookie_policy(request):
    return render(request, 'main/cookie_policy.html')

def sponsorship_policy(request):
    return render(request, 'main/sponsorship_policy.html')

def curation_policy(request):
    return render(request, 'main/curation_policy.html')

def glossary(request):
    """
    Render the glossary. Only approved, active terms in active categories are shown;
    terms are managed by admins/staff in the Django admin (Main > Glossary terms).
    """
    published = Q(approval_status='approved', is_active=True, category__is_active=True)
    terms = (
        GlossaryTerm.objects.filter(published)
        .select_related('category')
        .prefetch_related(Prefetch('related_terms', queryset=GlossaryTerm.objects.filter(published).only('slug')))
        .order_by('term')
    )
    term_data = [
        {
            'id': t.slug,
            'term': t.term,
            'abbreviation': t.abbreviation,
            'category': t.category.slug,
            'definition': t.definition,
            'context': t.context,
            'references': t.get_references_list(),
            'related': [r.slug for r in t.related_terms.all()],
        }
        for t in terms
    ]
    used = {t['category'] for t in term_data}
    category_data = [
        {'id': c.slug, 'name': c.name, 'icon': c.icon, 'description': c.description}
        for c in GlossaryCategory.objects.filter(is_active=True)
        if c.slug in used
    ]
    return render(request, 'main/glossary.html', {
        'glossary_data': {'categories': category_data, 'terms': term_data},
    })

def collaborators(request):
    """
    Render the collaborators page for authenticated users.
    """
    return render(request, 'main/collaborators.html')


def affiliations(request):
    """
    Render the affiliations page for authenticated users.
    """
    return render(request, 'main/affiliations.html')

def documentation(request):
    """
    Render the documentation page for authenticated users.
    """
    documents = [
        {
            'title': 'AMRx Hub Taxonomy System Hierarchy v0.5.0',
            'file': 'documents/AMRx_Hub_Taxonomy_System_Hierarchy_v0.5.0.docx',
        },
        {
            'title': 'AMRx Hub Admin Staff System v0.5.0',
            'file': 'documents/AMRx_Hub_Admin_Staff_System_v0.5.0.docx',
        },
        {
            'title': 'AMRx Hub Curation Policy',
            'file': 'documents/AMRx_Hub_Curation_Policy.docx',
        },
    ]
    return render(request, 'main/documentation.html', {'documents': documents})

@require_GET
def robots_txt(request):
    """Serve robots.txt from the project root, pointing at this site's sitemap."""
    path = settings.BASE_DIR / 'robots.txt'
    lines = [line for line in path.read_text(encoding='utf-8').splitlines()
             if not line.lower().startswith('sitemap:')]
    while lines and not lines[-1].strip():
        lines.pop()
    lines += ['', f"Sitemap: {request.build_absolute_uri(reverse('sitemap'))}"]
    return HttpResponse('\n'.join(lines) + '\n', content_type='text/plain; charset=utf-8')