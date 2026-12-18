"""Send email after the response, so a slow mail provider never delays a page.

The email is handed to a daemon thread once the current database transaction
commits (straight away outside a transaction). Failures are logged, never
raised. A worker that restarts mid-send loses that one email, which is
acceptable for these notices; anything that must not be lost needs a queue.
"""
import logging
import threading

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection, send_mail
from django.db import transaction

logger = logging.getLogger(__name__)


def _send(subject, message, recipient_list, from_email, html_message, label, cc=(), reply_to=()):
    try:
        timeout = min(getattr(settings, "EMAIL_TIMEOUT", 5), 10)
        if not cc and not reply_to:
            send_mail(
                subject,
                message,
                from_email or settings.DEFAULT_FROM_EMAIL,
                recipient_list,
                fail_silently=False,
                html_message=html_message,
                connection=get_connection(timeout=timeout),
            )
            return
        email = EmailMultiAlternatives(
            subject,
            message,
            from_email or settings.DEFAULT_FROM_EMAIL,
            recipient_list,
            cc=list(cc),
            reply_to=list(reply_to),
            connection=get_connection(timeout=timeout),
        )
        if html_message:
            email.attach_alternative(html_message, "text/html")
        email.send(fail_silently=False)
    except Exception:
        logger.exception("Could not send %s email", label)


def send_email_later(subject, message, recipient_list, from_email=None, html_message=None, label="an",
                     cc=(), reply_to=()):
    """Queue an email. `label` names it in the log if sending fails; never put
    the recipient's address in it."""
    args = (subject, message, list(recipient_list), from_email, html_message, label, tuple(cc), tuple(reply_to))

    if not getattr(settings, "SEND_EMAIL_IN_BACKGROUND", True):
        _send(*args)  # tests: send at once so mail.outbox can be checked
        return

    def start_thread():
        threading.Thread(target=_send, args=args, daemon=True, name=f"email-{label}").start()

    transaction.on_commit(start_thread)


def send_email_now(subject, message, recipient_list, from_email=None, label="an", reply_to=()):
    """Send straight away and say whether it worked, for emails whose delivery
    must be recorded (decision emails) and for management commands, which may
    exit before a background thread has sent anything. Never raises."""
    try:
        timeout = min(getattr(settings, "EMAIL_TIMEOUT", 5), 10)
        EmailMultiAlternatives(
            subject, message, from_email or settings.DEFAULT_FROM_EMAIL, list(recipient_list),
            reply_to=list(reply_to), connection=get_connection(timeout=timeout),
        ).send(fail_silently=False)
        return True
    except Exception:
        logger.exception("Could not send %s email", label)
        return False
