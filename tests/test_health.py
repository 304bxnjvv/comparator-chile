from django.conf import settings
from django.test import TestCase
from django.urls import reverse


class HealthEndpointTests(TestCase):
    def test_health_url_name_resolves(self):
        url = reverse("core:health")
        self.assertEqual(url, "/health/")

    def test_health_returns_200(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)

    def test_health_returns_status_ok(self):
        response = self.client.get("/health/")
        self.assertJSONEqual(response.content, {"status": "ok"})


class DjangoSettingsTests(TestCase):
    def test_language_code_es_cl(self):
        self.assertEqual(settings.LANGUAGE_CODE, "es-cl")

    def test_time_zone_santiago(self):
        self.assertEqual(settings.TIME_ZONE, "America/Santiago")
