from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Platform identity shared by Django authentication and administration."""
