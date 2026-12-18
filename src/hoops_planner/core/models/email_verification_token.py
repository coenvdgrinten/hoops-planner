"""Email verification token model."""

from django.db import models


class EmailVerificationToken(models.Model):
    """One-time token for email verification, with expiry."""

    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="email_verification_tokens",
    )
    token = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at"]

    def is_valid(self) -> bool:
        """True if the token is unexpired (single-use; deleted on verification)."""
        from django.utils import timezone

        return self.expires_at >= timezone.now()
