"""İlk yönetici hesabını (ya da şifresini unutan ve e-postası çalışmayan bir yöneticiyi)
komut satırından oluşturur/günceller. Diğer yöneticiler panelden eklenir.

Kullanım (backend klasöründen):
    python -m app.scripts.create_admin --email ad.soyad@balikesir.edu.tr --name "Ad Soyad"

Şifre ekranda görünmeden iki kez sorulur; komut satırına yazılmaz (geçmişte kalmasın).

Telefonunu kaybeden ve yedek kodlarına da erişemeyen yöneticinin doğrulama uygulamasını
kapatmak için (başka yönetici yoksa; varsa panelden "Doğrulamayı sıfırla"):
    python -m app.scripts.create_admin --email ad.soyad@balikesir.edu.tr --disable-2fa
"""

import argparse
import getpass
import sys
from datetime import datetime

from app.core import config  # noqa: F401  # .env'i yükler
from app.core.database import SessionLocal
from app.models.document import AdminUser
from app.services.admin_auth_service import (
    disable_totp,
    end_all_sessions,
    hash_password,
    normalize_email,
    password_problem,
)
from app.services.forward_service import is_valid_email


def main() -> int:
    parser = argparse.ArgumentParser(description="Yönetici hesabı oluştur ya da şifresini değiştir.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", help="Ad Soyad (yeni hesapta gerekli)")
    parser.add_argument("--disable-2fa", action="store_true",
                        help="Yalnızca doğrulama uygulamasını kapat (şifre değişmez)")
    args = parser.parse_args()

    email = normalize_email(args.email)
    if not is_valid_email(email):
        print("Geçerli bir e-posta adresi girin.")
        return 1

    db = SessionLocal()
    try:
        user = db.query(AdminUser).filter(AdminUser.email == email).first()
        if args.disable_2fa:
            if user is None:
                print("Bu e-postayla bir yönetici yok.")
                return 1
            disable_totp(db, user)
            end_all_sessions(db, user.id)
            db.commit()
            print(f"Doğrulama uygulaması kapatıldı: {user.email}. Girişte yalnızca şifre istenecek.")
            return 0
        if user is None and not args.name:
            print("Yeni hesap için --name \"Ad Soyad\" verin.")
            return 1

        while True:
            password = getpass.getpass("Şifre (en az 10 karakter, ekranda görünmez): ")
            problem = password_problem(password, email)
            if problem:
                print(problem)
                continue
            if getpass.getpass("Şifre (tekrar): ") != password:
                print("Şifreler aynı değil.")
                continue
            break

        now = datetime.utcnow()
        if user is None:
            user = AdminUser(email=email, name=args.name.strip(), is_active=True, created_at=now)
            db.add(user)
            action = "oluşturuldu"
        else:
            if args.name:
                user.name = args.name.strip()
            user.is_active = True
            action = "güncellendi"
        user.password_hash = hash_password(password)
        user.password_changed_at = now
        db.flush()
        end_all_sessions(db, user.id)
        db.commit()
        print(f"Yönetici hesabı {action}: {user.name} <{user.email}>. Giriş: /admin")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
