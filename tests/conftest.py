import pytest
from django.contrib.auth import get_user_model


def _make(role, username):
    return get_user_model().objects.create_user(
        username=username, email=f"{username}@example.com", password="pass12345", role=role)


@pytest.fixture
def user(db):
    return _make("CUSTOMER", "ama")


@pytest.fixture
def other_user(db):
    return _make("CUSTOMER", "kofi")


@pytest.fixture
def staff(db):
    return _make("STAFF", "staffer")


@pytest.fixture
def admin_user(db):
    return _make("ADMIN", "boss")


@pytest.fixture
def rider(db):
    return _make("RIDER", "rider1")