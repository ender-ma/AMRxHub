import profile
import uuid
import logging
from django.core.mail import EmailMultiAlternatives
from django.conf import settings
from django.urls import reverse
from django.template.loader import render_to_string
import smtplib
import dns.resolver
from functools import wraps
from django.contrib import messages
from django.shortcuts import redirect
from django.contrib.auth.views import redirect_to_login

def email_verified_required(view_func=None, *, message="Please verify your email to access the history page.",
                            keep_next=False):
    """Signed-in users with a verified email only. Others go to sign in (with
    `next` back here when keep_next is set) or to their profile to verify."""
    def decorator(view):
        @wraps(view)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                if keep_next:
                    return redirect_to_login(request.get_full_path())
                return redirect("authentication:login")
            if not request.user.is_email_verified:
                messages.warning(request, message, extra_tags="auto-dismiss-5s")
                return redirect("profil:profile")
            return view(request, *args, **kwargs)
        return _wrapped
    return decorator(view_func) if view_func is not None else decorator


def generate_verification_token():
    """Generate a unique token for email verification"""
    return uuid.uuid4().hex


def verify_smtp_credentials():
    try:
        server = smtplib.SMTP(settings.EMAIL_HOST, settings.EMAIL_PORT)
        server.starttls()
        server.login(settings.EMAIL_HOST_USER, settings.EMAIL_HOST_PASSWORD)
        server.quit()
        return True
    except Exception as e:
        logging.error(f"SMTP verification failed: {e}")
        return False

def email_domain_has_mx(email):
    domain = email.split('@')[-1]
    try:
        dns.resolver.resolve(domain, 'MX')
        return True
    except Exception:
        return False

def axes_username(request, credentials):
    """The login name django-axes locks out on. The site's forms send `email`,
    the admin login form sends `username`. Lower-cased so case changes don't
    reset the count."""
    credentials = credentials or {}
    data = request.POST if request is not None else {}
    for source in (credentials, data):
        for field in ("email", "username"):
            value = source.get(field)
            if value:
                return str(value).strip().lower()
    return None
