"""Fixtures communes : Home Assistant de test avec l'intégration chargée."""
import pytest


@pytest.fixture
def auto_enable_custom_integrations(enable_custom_integrations):
    """À demander dans les tests qui chargent l'intégration dans Home Assistant."""
    yield
