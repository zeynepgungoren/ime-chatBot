"""Uygulama içe aktarılmadan önce test ortamı (gerçek .env değerlerini ezer)."""

import os

os.environ["ALLOWED_HOSTS"] = "testserver"  # TestClient'ın Host başlığı
os.environ["PUBLIC_BASE_URL"] = ""
os.environ["REQUIRE_ADMIN_2FA"] = "false"  # zorunluluk kendi testinde açılır
