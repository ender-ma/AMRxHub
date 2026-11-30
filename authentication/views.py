from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from .models import CustomUser
from django.contrib import messages
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.cache import never_cache
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm, SetPasswordForm
import logging
from django.urls import reverse
from django.core.mail import get_connection, send_mail
from django.template.loader import render_to_string
from django.utils.encoding import force_bytes, force_str
from django.conf import settings
from django.utils import timezone
from django.contrib.auth.tokens import default_token_generator
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_encode, urlsafe_base64_decode
from django.views.decorators.http import require_POST, require_safe
from main import ratelimit
from .tokens import email_verification_token

# Set up logging
logger = logging.getLogger(__name__)

User = get_user_model()

# Sign-up: 5 per hour per IP. Password reset: 3 per hour per email and per IP.
SIGNUP_LIMIT = (5, 60 * 60)
PASSWORD_RESET_LIMIT = (3, 60 * 60)
PASSWORD_RESET_MESSAGE = "If an account with that email exists, a reset link has been sent."


def _user_ref(user):
    """What log lines use to identify a user: never the email address."""
    return getattr(user, "pk", None) or "unknown"


def send_mail_with_short_timeout(*args, **kwargs):
    timeout = min(getattr(settings, "EMAIL_TIMEOUT", 5), 5)
    kwargs.setdefault("connection", get_connection(timeout=timeout))
    return send_mail(*args, **kwargs)


def _safe_redirect_target(request):
    next_page = request.POST.get("next") or request.GET.get("next")
    if next_page and url_has_allowed_host_and_scheme(
        next_page,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_page
    return None


def send_verification_email(request, user):
    uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
    token = email_verification_token.make_token(user)
    protocol = "https" if request.is_secure() else "http"
    domain = request.get_host()

    message = render_to_string("registration/verification_email.html", {
        "protocol": protocol,
        "domain": domain,
        "uidb64": uidb64,
        "token": token,
        "user": user,
    })

    send_mail_with_short_timeout(
        "Verify your AMRx Hub email",
        message,
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
    )

def verify_email_view(request, uidb64, token):
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    if user and email_verification_token.check_token(user, token):
        user.is_email_verified = True
        user.save(update_fields=["is_email_verified"])
        messages.success(request, "Email verified successfully.")
        return redirect("authentication:login")

    messages.error(request, "Verification link is invalid or expired.")
    return redirect("authentication:login")

@login_required
@require_POST
def resend_verification_email(request):
    if request.user.is_email_verified:
        return JsonResponse({"success": True, "message": "Email already verified."})

    try:
        send_verification_email(request, request.user)
        return JsonResponse({"success": True, "message": "Verification email sent."})
    except Exception:
        logger.exception("Could not send verification email to user %s", _user_ref(request.user))
        return JsonResponse({"success": False, "message": "Could not send verification email."}, status=500)

@never_cache
@ensure_csrf_cookie
def auth_page(request):
    """Main authentication page with login/register forms"""
    return render(request, 'authentication/main_auth.html')

@never_cache
@ensure_csrf_cookie
def register_user(request):
    """The only sign-up handler: the sign-up page posts here."""

    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()

        if not ratelimit.allow_ip(request, 'signup', *SIGNUP_LIMIT):
            messages.error(request, 'Too many sign-up attempts. Please try again in an hour.')
            return render(request, 'authentication/signup.html', status=429)

        # Validation
        if not all([email, password, confirm_password, first_name, last_name]):
            messages.error(request, 'All fields are required.')
            return render(request, 'authentication/signup.html')

        if password != confirm_password:
            messages.error(request, 'Passwords do not match.')
            return render(request, 'authentication/signup.html')

        try:
            validate_password(
                password,
                user=CustomUser(email=email, first_name=first_name, last_name=last_name),
            )
        except ValidationError as errors:
            for error in errors.messages:
                messages.error(request, error)
            return render(request, 'authentication/signup.html')

        if CustomUser.objects.filter(email__iexact=email).exists():
            messages.error(request, 'Email already registered. Please use another email.')
            return render(request, 'authentication/signup.html')

        try:
            user = CustomUser.objects.create_user(
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                terms_version=settings.LEGAL_TERMS_VERSION,
                terms_accepted_at=timezone.now(),
            )
        except Exception:
            logger.exception('Database error during user creation')
            messages.error(request, 'Failed to create account. Please try again.')
            return render(request, 'authentication/signup.html')

        # A mail failure must never block sign-up
        try:
            send_mail_with_short_timeout(
                "Welcome to AMRx Hub!",
                "Thank you for registering at AMRx Hub. If you have any questions, feel free to reach out to us. Or if you would prefer, " \
                "you can watch our tutorial videos here: https://youtu.be/DFF-EhoydX8?si=9CQ0YXwB0Rf85-RN, on how to use the platform. We hope you enjoy your experience",
                "no-reply@amrxhub.com",
                [email],
                fail_silently=False,
            )
        except Exception:
            logger.exception('Could not send welcome email to user %s', _user_ref(user))
        try:
            send_verification_email(request, user)
        except Exception:
            logger.exception('Could not send verification email to user %s', _user_ref(user))

        # Auto-login user after registration
        authenticated = authenticate(request, email=email, password=password)
        if authenticated:
            login(request, authenticated)
            return redirect('home')
        logger.warning('User %s created but auto-login failed', _user_ref(user))
        messages.success(request, 'Account created successfully! You can now log in.')
        return redirect('authentication:auth_page')

    # GET request or any other method
    return render(request, 'authentication/signup.html')

@never_cache
def login_user(request):
    """Handle user login with email-based authentication"""
    if request.method == 'POST':
        try:
            email = request.POST.get('email', '').strip().lower()
            password = request.POST.get('password', '')

            if not email or not password:
                messages.error(request, 'Email and password are required.')
                return redirect('authentication:auth_page')

            # Authenticate with email
            user = authenticate(request, email=email, password=password)

            if user is not None:
                if user.is_active:
                    login(request, user)
                    logger.info('User %s logged in', _user_ref(user))
                    messages.success(request, f'Welcome back, {user.get_full_name() or email}!')

                    # Redirect to next page or home
                    next_page = _safe_redirect_target(request)
                    if next_page:
                        return redirect(next_page)
                    return redirect('home')
                else:
                    messages.error(request, 'Your account has been disabled.')
            else:
                logger.warning('Email login failed for user unknown')
                messages.error(request, 'Invalid email or password. Please try again.')

        except Exception:
            logger.exception('Login error')
            messages.error(request, 'Login failed. Please try again.')

    return redirect('authentication:auth_page')

@never_cache
def logout_user(request):
    """Handle user logout"""
    user_ref = _user_ref(request.user) if request.user.is_authenticated else 'unknown'
    try:
        logout(request)
        messages.success(request, 'You have been logged out successfully.')
        logger.info('User %s logged out', user_ref)
    except Exception:
        logger.exception('Logout error')
        messages.error(request, 'Logout failed.')

    return redirect('authentication:auth_page')

@login_required
def change_password_view(request):
    """Handle password change"""
    if request.method == 'POST':
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, 'Password changed successfully!')
            return redirect('profil:profile')
        else:
            for error in form.errors.values():
                messages.error(request, error[0])

    return redirect('profil:profile')

def terms_view(request):
    """Display terms and conditions"""
    return render(request, 'authentication/terms.html')

@never_cache
@ensure_csrf_cookie
def login_view(request):
    """Display the login page"""
    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        password = request.POST.get('password', '')

        if not email or not password:
            messages.error(request, 'Email and password are required.')
            return render(request, 'authentication/login.html')

        try:
            user = authenticate(request, email=email, password=password)

            if user is None:
                logger.warning("Email login failed for user unknown")
                messages.error(request, 'Invalid email or password.')
                return render(request, 'authentication/login.html')

            if not user.is_active:
                logger.warning("Inactive account login blocked for user %s", _user_ref(user))
                messages.error(request, 'Your account has been disabled.')
                return render(request, 'authentication/login.html')

            login(request, user)
            logger.info("Email login succeeded for user %s", _user_ref(user))

            next_page = _safe_redirect_target(request)
            if next_page:
                return redirect(next_page)
            return redirect('home')
        except Exception:
            logger.exception("Email login raised an exception")
            messages.error(request, 'Login failed. Please try again.')

    return render(request, 'authentication/login.html')

@never_cache
@ensure_csrf_cookie
@require_safe
def signup_view(request):
    """Display the signup page. The form posts to register_user."""
    return render(request, 'authentication/signup.html')

@login_required
def delete_account(request):
    if request.method == 'POST':
        confirmation = request.POST.get('confirmation', '')
        if confirmation == 'delete my account':
            user = request.user
            try:
                logout(request)
                user.delete()
                messages.success(request, 'Your account has been deleted successfully.')
                return redirect('home')
            except Exception:
                logger.exception('Error deleting account for user %s', _user_ref(user))
                messages.error(request, 'We could not delete your account. Please try again or contact us.')
                return redirect('home')
        else:
            messages.error(request, 'Please type "delete my account" to confirm deletion.')

    return render(request, 'authentication/delete_account.html')

def password_reset_request(request):
    if request.method == "POST":
        form = PasswordResetForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"].strip()
            # Both limits are counted on every request. A limited request gets
            # the same reply as any other, so it reveals nothing.
            ip_allowed = ratelimit.allow_ip(request, "password-reset-ip", *PASSWORD_RESET_LIMIT)
            email_allowed = ratelimit.allow("password-reset-email", email, *PASSWORD_RESET_LIMIT)
            users = get_user_model().objects.filter(email__iexact=email)

            if ip_allowed and email_allowed and users.exists():
                user = users.first()
                subject = "Password Reset Requested"
                token = default_token_generator.make_token(user)
                uid = urlsafe_base64_encode(force_bytes(user.pk))

                reset_url = request.build_absolute_uri(
                    reverse("authentication:password_reset_confirm", args=[uid, token])
                )

                message = render_to_string(
                    "registration/password_reset_email.html",
                    {
                        "user": user,
                        "reset_url": reset_url,
                    },
                )

                send_mail_with_short_timeout(
                    subject,
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    [user.email],
                    fail_silently=False,
                )
            elif not (ip_allowed and email_allowed):
                logger.warning("Password reset rate limit reached")

            messages.success(request, PASSWORD_RESET_MESSAGE)
            return redirect("authentication:password_reset_done")
    else:
        form = PasswordResetForm()

    return render(request, "registration/password_reset_form.html", {"form": form})

def password_reset_done(request):
    return render(request, "registration/password_reset_done.html")

def password_reset_confirm(request, uidb64, token):
    User = get_user_model()
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    if user is not None and default_token_generator.check_token(user, token):
        if request.method == "POST":
            form = SetPasswordForm(user, request.POST)
            if form.is_valid():
                form.save()
                messages.success(request, "Your password has been set. You may log in now.")
                return redirect("authentication:login")
        else:
            form = SetPasswordForm(user)
        return render(request, "registration/password_reset_confirm.html", {"form": form, "validlink": True})
    else:
        messages.error(request, "The reset link is invalid or has expired.")
        return render(request, "registration/password_reset_confirm.html", {"validlink": False})

def password_reset_complete(request):
    return render(request, "registration/password_reset_complete.html")
