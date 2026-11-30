from django import template
from .. import services

register = template.Library()

@register.simple_tag(takes_context=True)
def get_unread_count(context):
    """Return unread notification count for current user."""
    request = context['request']
    if not request.user.is_authenticated:
        return 0
    
    return services.unread_count(request.user)

@register.inclusion_tag('notifications/recent_notifications.html', takes_context=True)
def get_recent_notifications(context, count=5):
    """Return N most recent notifications for display."""
    request = context['request']
    if not request.user.is_authenticated:
        return {'notifications': []}
    
    notifications = services.with_read_state(
        services.visible_to(request.user), request.user
    ).order_by('-created_at')[:count]
    
    return {'notifications': notifications}