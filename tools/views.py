from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.contrib import messages
from .models import ToolCategory, Tool
from .tracking import record_tool_click
from django.urls import reverse
from rapidfuzz import process
from django.db.models import Count, Q
from django.contrib.contenttypes.models import ContentType
from history.models import History, record_view
from history.signals import object_viewed_signal
from history.mixins import ObjectViewMixin
from django.views.generic.detail import DetailView
from .models import Tool
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from history.signals import object_viewed_signal
from authentication.utils import email_verified_required
import json
from django.conf import settings
from main.mail import send_email_later
from django.views.decorators.http import require_POST
from django.core.cache import caches


def my_view(request, pk):
    obj = get_object_or_404(Tool, pk=pk)
    if request.user.is_authenticated:
        object_viewed_signal.send(obj.__class__, instance=obj, request=request)
    ...

@csrf_exempt  # Or use @csrf_protect and pass the token in JS
def history_delete(request, pk):
    if request.method == 'POST' and request.user.is_authenticated:
        History.objects.filter(pk=pk, user=request.user).delete()
        return HttpResponse(status=204)
    return HttpResponse(status=403)

class ToolDetailView(ObjectViewMixin, DetailView):
    model = Tool
    template_name = 'tools/tool_detail.html'
    context_object_name = 'tool'
    
def tool_access(request, tool_id):
    tool = get_object_or_404(Tool, pk=tool_id, is_active=True, approval_status='approved')
    record_tool_click(request, tool)
    if request.user.is_authenticated:
        record_view(request.user, tool)
    return redirect(tool.url)

@login_required
def use_tool(request, tool_id):
    tool = get_object_or_404(Tool, id=tool_id, is_active=True, approval_status='approved')
    if request.method == 'POST':
        description = request.POST.get('description', '')
        uploaded_file = request.FILES.get('uploaded_file')
        # Record generic history entry
        ct = ContentType.objects.get_for_model(tool)
        History.objects.create(user=request.user, content_type=ct, object_id=tool.pk)
        messages.success(request, f"Usage of {tool.name} recorded.")
        return redirect('tools:history')
    return render(request, 'tools/tool_use.html', {'tool': tool})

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
    return render(request, 'tools/tools.html', {
        'featured_tools': featured_tools,
        'organism_categories': organism_categories,
        'general_categories': general_categories
    })

def tools(request):
    return redirect('tools:tools_home')

def category_tools(request, category_id):
    category = get_object_or_404(ToolCategory, id=category_id, is_active=True)
    tools_qs = Tool.objects.filter(category=category, is_active=True, approval_status='approved').order_by('-is_featured', 'name')
    return render(request, 'tools/category_tools.html', {'category': category, 'tools': tools_qs})

def tool_detail(request, tool_id):
    tool = get_object_or_404(Tool, id=tool_id, is_active=True, approval_status='approved')
    if request.user.is_authenticated:
        record_view(request.user, tool)
    return render(request, 'tools/tool_detail.html', {'tool': tool})

@login_required
def workflow(request):
    return render(request, 'tools/workflow.html')

@login_required
def admin_dashboard(request):
    if not request.user.is_staff:
        messages.error(request, 'Access denied. Admin privileges required.')
        return redirect('tools:tools_home')
    context = {
        'total_categories': ToolCategory.objects.count(),
        'active_categories': ToolCategory.objects.filter(is_active=True).count(),
        'total_tools': Tool.objects.count(),
        'approved_tools': Tool.objects.filter(approval_status='approved').count(),
        'pending_tools': Tool.objects.filter(approval_status='pending').count()
    }
    return render(request, 'tools/admin_dashboard.html', context)

@login_required
@require_POST
def flag_tool(request):
    data = json.loads(request.body)
    tool = get_object_or_404(Tool, id=data.get("tool_id"))
    reason = data.get("reason", "").strip()

    if not reason:
        return JsonResponse({
            "success": False,
            "message": "Please provide a reason."
        }, status=400)

    cooldown_key = f"tool-flag-cooldown:{request.user.pk}"

    if not caches["shared"].add(cooldown_key, True, timeout=30):
        return JsonResponse({
            "success": False,
            "message": "Please wait 30 seconds before sending another flag."
        }, status=429)

    # Sent in the background so the user gets a reply straight away
    send_email_later(
        f"Tool flagged: {tool.name}",
        (
            f"Tool: {tool.name}\n"
            f"Tool URL: {tool.url}\n"
            f"Tool ID: {tool.id}\n"
            f"Tool Category: {tool.category.name}\n"
            f"Tool Created: {tool.created_at}\n"
            f"Tool Last Updated: {tool.updated_at}\n"
            f"Tool Creator: {tool.added_by or 'Unknown'}\n"
            f"Flagged by: {request.user.email}\n\n"
            f"Reason:\n{reason}"
        ),
        [settings.TOOL_FLAG_EMAIL],
        label="tool flag",
    )

    return JsonResponse({
        "success": True,
        "message": "Thank you. The tool has been flagged."
    })