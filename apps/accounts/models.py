from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Platform identity shared by Django authentication and administration."""




class LoginWindow(models.Model):
    """Shared throttle across web workers, independent of tenant membership."""
    key = models.CharField(primary_key=True, max_length=64)
    attempts = models.PositiveIntegerField(default=0)
    expires = models.DateTimeField(db_index=True)
