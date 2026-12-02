from django.db.models import Count, Prefetch, Q
from django.shortcuts import render, get_object_or_404, redirect
from .models import ResourceCategory, ResourceItem
from .tracking import record_resource_click
from django.http import FileResponse, Http404
import os

# What the public may see: approved, active items in active categories
PUBLISHED_ITEM = Q(items__approval_status='approved', items__is_active=True)


def published_items():
    return ResourceItem.objects.filter(approval_status='approved', is_active=True, category__is_active=True)


def public_categories():
    """Active categories, each with `published_count`."""
    return ResourceCategory.objects.filter(is_active=True).annotate(
        published_count=Count('items', filter=PUBLISHED_ITEM)
    )


def resources_list(request):
    categories = public_categories()
    return render(request, 'resources/resources.html', {'categories': categories})


def category_resources(request, pk):
    category = get_object_or_404(
        public_categories().prefetch_related(
            Prefetch(
                'items',
                queryset=ResourceItem.objects.filter(approval_status='approved', is_active=True),
                to_attr='published_items',
            )
        ),
        pk=pk,
    )
    return render(request, 'resources/category_resources.html', {'category': category})

def resource_access(request, pk):
    """Count an anonymous click, then send the visitor to the PDF or link."""
    resource = get_object_or_404(published_items(), pk=pk)
    if resource.pdf_file:
        target = resource.pdf_file.url
    elif resource.link:
        target = resource.link
    else:
        raise Http404("This resource has no link or file.")
    record_resource_click(request, resource)
    return redirect(target)

def resource_detail(request, pk):
    resource = get_object_or_404(published_items(), pk=pk)
    return render(request, 'resources/resource_detail.html', {'resource': resource})

# def resource_detail(request, pk):
#     resource = get_object_or_404(ResourceItem, pk=pk)

#     # Prefer returning the PDF file if present and exists on disk
#     if resource.pdf_file:
#         file_path = resource.pdf_file.path
#         if os.path.exists(file_path):
#             return FileResponse(open(file_path, 'rb'), as_attachment=True, filename=os.path.basename(file_path))
#         # fall through to render detail page with a warning if file missing

#     # If the resource is an external link, redirect there
#     if resource.link:
#         return redirect(resource.link)

#     # Otherwise render a detail page (handles image-only or description-only resources)
#     return render(request, 'resources/resource_detail.html', {'resource': resource})


# def search_resources(request):
#     query = request.GET.get('q', '')
#     results = ResourceItem.objects.filter(title__icontains=query)
#     return render(request, 'resources/search_results.html', {'results': results, 'query': query})