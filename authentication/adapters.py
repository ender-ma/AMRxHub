import logging

from allauth.account.models import EmailAddress
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from profil.models import UserProfile

logger = logging.getLogger(__name__)


class CustomSocialAccountAdapter(DefaultSocialAccountAdapter):
    def pre_social_login(self, request, sociallogin):
        """Stop account takeover through Google sign-in.

        Anyone can register an email/password account with someone else's
        address. When the real owner later signs in with Google, the accounts
        are connected by email. If the local address was never verified, the
        password may belong to someone else, so it is wiped (which also ends
        the account's other sessions) before the login continues.
        """
        super().pre_social_login(request, sociallogin)

        user = sociallogin.user
        if sociallogin.account.provider != "google" or not user or not user.pk:
            return

        verified_emails = {
            address.email.strip().lower()
            for address in sociallogin.email_addresses
            if address.verified
        }
        if user.email.strip().lower() not in verified_emails:
            return

        if not user.is_email_verified:
            user.set_unusable_password()
            user.is_email_verified = True
            user.save(update_fields=["password", "is_email_verified"])
            logger.info("Unverified password wiped for user %s at Google sign-in", user.pk)

        # allauth wipes the password itself unless its own EmailAddress record
        # is verified. The address is now verified (by our link or by Google),
        # so record that and keep the owner's password.
        updated = EmailAddress.objects.filter(user=user, email__iexact=user.email).update(verified=True)
        if not updated:
            EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)

    def populate_user(self, request, sociallogin, data):
        user = sociallogin.user
        user.email = data.get("email", "")

        if sociallogin.account.provider == "google":
            user.first_name = data.get("given_name", "")
            user.last_name = data.get("family_name", "")

        if hasattr(user, "username") and not user.username:
            base_username = user.email.split("@")[0]
            user.username = base_username[:30]

        return user

    def save_user(self, request, sociallogin, form=None):
        # Only called for new accounts: record the Terms accepted at sign-up
        sociallogin.user.record_terms_acceptance()
        user = super().save_user(request, sociallogin, form)

        if sociallogin.account.provider == "google":
            first_name = sociallogin.account.extra_data.get("given_name", "")
            last_name = sociallogin.account.extra_data.get("family_name", "")

            if first_name and not user.first_name:
                user.first_name = first_name
            if last_name and not user.last_name:
                user.last_name = last_name

        if hasattr(user, "username") and not user.username:
            user.username = user.email.split("@")[0][:30]

        user.is_email_verified = True
        user.save()

        try:
            profile, created = UserProfile.objects.get_or_create(user=user)
            if created:
                profile.save()
        except Exception:
            logger.exception("Error creating profile for user %s", user.pk)

        return user
