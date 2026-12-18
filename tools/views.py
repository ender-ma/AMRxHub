import json

from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from authentication.utils import email_verified_required
from feedback.flags import public_listing, submit_flag
from feedback.models import ListingFlag
from history.models import History, record_view

from .models import Tool, ToolCategory
from .tracking import record_tool_click


def tool_access(request, tool_id):
    tool = get_object_or_404(Tool, pk=tool_id, is_active=True, approval_status='approved')
    record_tool_click(request, tool)
    if request.user.is_authenticated:
        record_view(request.user, tool)
    return redirect(tool.url)

@login_required
@email_verified_required
def history(request):
    ct = ContentType.objects.get_for_model(Tool)
    history_items = History.objects.filter(user=request.user, content_type=ct).order_by('-viewed_on')
    return render(request, 'history/history.html', {'history_items': history_items})

def tool_redirect(request, tool_id):
    """Old URL. tool_access counts the click and records history."""
    return redirect('tools:tool_access', tool_id=tool_id, permanent=True)

def tools_home(request):
    # One query per list: each category carries its count of public tools
    categories = ToolCategory.objects.filter(is_active=True).annotate(
        public_tools_count=Count('tools', filter=Q(tools__is_active=True, tools__approval_status='approved'))
    ).order_by('order', 'name')
    organism_categories = categories.filter(category_type='organism')
    general_categories = categories.filter(category_type='general')
    featured_tools = Tool.objects.filter(is_featured=True, is_active=True, approval_status='approved').select_related('category')[:6]
    sponsored_tools = Tool.sponsored_on().select_related('category').order_by('sponsored_from', 'name')
    return render(request, 'tools/tools.html', {
        'sponsored_tools': sponsored_tools,
        'featured_tools': featured_tools,
        'organism_categories': organism_categories,
        'general_categories': general_categories
    })

def tools(request):
    return redirect('tools:tools_home')

def category_tools(request, category_id):
    category = get_object_or_404(ToolCategory, id=category_id, is_active=True)
    tools_qs = Tool.objects.filter(category=category, is_active=True, approval_status='approved').order_by('-is_featured', 'name')
    flagged_tool_ids = set()
    if request.user.is_authenticated:
        flagged_tool_ids = set(ListingFlag.objects.filter(
            user=request.user, status=ListingFlag.Status.OPEN, tool__category=category,
        ).values_list('tool_id', flat=True))
    return render(request, 'tools/category_tools.html', {
        'category': category, 'tools': tools_qs, 'flagged_tool_ids': flagged_tool_ids,
    })

def tool_detail(request, tool_id):
    tool = get_object_or_404(Tool, id=tool_id, is_active=True, approval_status='approved')
    if request.user.is_authenticated:
        record_view(request.user, tool)
    return render(request, 'tools/tool_detail.html', {'tool': tool})

@login_required
@require_POST
def flag_tool(request):
    """The original flag endpoint, kept for existing callers. It accepts JSON
    (tool_id or resource_id, reason, comment) or a form post, and shares its
    checks, saving and email to TOOL_FLAG_EMAIL with the flag form page."""
    if request.content_type == "application/json":
        try:
            data = json.loads(request.body or b"{}")
        except ValueError:
            return JsonResponse({"success": False, "message": "Invalid request."}, status=400)
        if not isinstance(data, dict):
            return JsonResponse({"success": False, "message": "Invalid request."}, status=400)
    else:
        data = request.POST
    kind, pk = ("resource", data.get("resource_id")) if data.get("resource_id") else ("tool", data.get("tool_id"))
    try:
        listing = public_listing(kind, int(pk))
    except (TypeError, ValueError):
        listing = None
    if listing is None:
        raise Http404("No such listing.")
    outcome = submit_flag(request, listing, data)
    return JsonResponse(outcome.as_json(), status=outcome.status)
