# Sunucuya kurulum

Ubuntu 24.04, 4 çekirdek, 8 GB RAM'li bir VPS için yazıldı. Sunucuda üç servis çalışır:

- **caddy**: HTTPS sertifikasını alır ve yeniler; dışarıya açık tek servistir (80 ve 443)
- **app**: site, yönetici paneli ve gece görevi
- **db**: PostgreSQL; dışarıya kapalıdır

`SUNUCU_IP` ve `ime.ornek.com` yazan yerlere kendi değerlerinizi koyun.
**[PC]** adımları kendi bilgisayarınızda PowerShell'de, **[SUNUCU]** adımları SSH ile bağlıyken yapılır.

## 1. Alan adı

Alan adınızın DNS ayarlarında, sunucunun IP adresini gösteren bir **A kaydı** açın (ör. `ime` -> `SUNUCU_IP`).
AAAA (IPv6) kaydı eklemeyin. HTTPS sertifikası için alan adı gereklidir; yalnızca IP ile bu kurulum çalışmaz.

**[PC]** `nslookup ime.ornek.com` sunucunun IP'sini göstermeli. Göstermeden 6. adıma geçmeyin.

## 2. Sunucuya güvenli giriş

**[PC]** Anahtarınız yoksa oluşturun (sorulan parolayı boş bırakmayın) ve ekrana yazdırın:

```powershell
ssh-keygen -t ed25519
Get-Content $HOME\.ssh\id_ed25519.pub
ssh root@SUNUCU_IP
```

**[SUNUCU]** Güncelleyin, `ime` kullanıcısını açın ve anahtarı ekleyin:

```bash
apt update && apt upgrade -y && apt install -y git ufw unattended-upgrades
adduser ime
usermod -aG sudo ime
install -d -m 700 -o ime -g ime /home/ime/.ssh
nano /home/ime/.ssh/authorized_keys      # id_ed25519.pub satırını yapıştırıp kaydedin
chown ime:ime /home/ime/.ssh/authorized_keys && chmod 600 /home/ime/.ssh/authorized_keys
```

**[PC]** Root penceresini **kapatmadan** yeni bir pencerede deneyin: `ssh ime@SUNUCU_IP`.
Sunucunun `ime` parolası sorulmadan girebiliyorsanız devam edin.

**[SUNUCU, root penceresi]** Parolayla ve root olarak girişi kapatın:

```bash
printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n' > /etc/ssh/sshd_config.d/00-ime.conf
sshd -t && systemctl restart ssh
sshd -T | grep -E '^(passwordauthentication|permitrootlogin)'     # ikisi de "no" olmalı
```

Yeni bir pencerede `ssh ime@SUNUCU_IP` ile tekrar girebildiğinizi gördükten sonra root penceresini kapatın.
Dışarıda kalırsanız Contabo panelindeki VNC konsolundan girebilirsiniz.

## 3. Güvenlik duvarı ve Docker

**[SUNUCU, ime]** Buradan sonrası hep `ime` kullanıcısıyla:

```bash
sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
sudo ufw enable
sudo dpkg-reconfigure -plow unattended-upgrades     # "Yes": güvenlik güncellemeleri otomatik
curl -fsSL https://get.docker.com -o get-docker.sh && sudo sh get-docker.sh
sudo usermod -aG docker ime && exit
```

Yeniden bağlanın; `docker ps` hata vermemeli.

## 4. Kodu indirme

Depo özel olduğu için sunucuya **salt okunur** bir anahtar verilir.

**[SUNUCU]**

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""
cat ~/.ssh/id_ed25519.pub
```

Çıkan satırı GitHub'da deponun **Settings -> Deploy keys -> Add deploy key** sayfasına ekleyin;
"Allow write access" **işaretsiz** kalsın. Sonra:

```bash
git clone git@github.com:zeynepgungoren/ime-chatBot.git     # ilk bağlantıda "yes" yazın
cd ime-chatBot
```

## 5. Ayarlar (.env)

**[SUNUCU]** Bilgisayarınızdaki `.env`'i kopyalamayın; sunucunun kendi şifreleri olsun.

```bash
cp .env.example .env && chmod 600 .env
openssl rand -hex 24     # POSTGRES_PASSWORD için
openssl rand -hex 32     # SECRET_KEY için
nano .env
```

| Ayar | Değer |
|---|---|
| `POSTGRES_PASSWORD` | ilk üretilen değer |
| `SECRET_KEY` | ikinci üretilen değer |
| `GROQ_API_KEY` | sunucu için ayrı bir anahtar |
| `PUBLIC_BASE_URL` | `https://ime.ornek.com` (sonunda `/` yok) |
| `SMTP_...`, `ALERT_EMAIL_TO` | e-posta gönderilecekse |

Değerin içinde `$` varsa değeri tek tırnak içine alın. `POSTGRES_HOST` ve `POSTGRES_PORT`'a dokunmayın;
sunucuda kendiliğinden ayarlanır. Veritabanı ilk kez açıldıktan sonra `POSTGRES_PASSWORD`'ü yalnızca burada değiştirmek yetmez.
`REQUIRE_ADMIN_2FA=true` kalsın, `ENABLE_API_DOCS` boş kalsın.

**Groq kotası:** Ücretsiz Groq anahtarında `openai/gpt-oss-120b` için günde yaklaşık 200.000 token ve 100 istek sınırı vardır.
Bir cevap 2-3 istek ve yaklaşık 5.500 token harcar; yani ücretsiz anahtar günde **en fazla 35-40 cevap** verir
(gece görevi de bu kotadan yer). Sınır dolunca öğrenciler cevap alamaz. Öğrencilere açmadan önce
[console.groq.com](https://console.groq.com) üzerinden ücretli (Developer) plana geçin ve güncel sınırları oradaki
*Limits* sayfasından kontrol edin.

## 6. Verileri aktarma ve başlatma

Belgeler, SSS, şablonlar ve yönetici hesapları taşınır; öğrenci soruları, geri bildirimler ve oturumlar **taşınmaz**.

**[PC]** PowerShell'de (veritabanı çalışırken):

```powershell
docker exec ime-db pg_dump -U ime -d ime_db -Fc --exclude-table-data=question_logs --exclude-table-data=answer_feedback --exclude-table-data=forwarded_questions --exclude-table-data=admin_sessions --exclude-table-data=admin_tokens --exclude-table-data=admin_audit_log --exclude-table-data=nightly_runs -f /tmp/ime.dump
docker cp ime-db:/tmp/ime.dump $HOME\ime.dump
scp $HOME\ime.dump ime@SUNUCU_IP:
ssh ime@SUNUCU_IP chmod 600 ime.dump
```

**[SUNUCU]** Derleme ve modelin inmesi ilk seferde uzun sürebilir. `restore.sh` onay ister: `evet` yazın.

```bash
docker compose -f docker-compose.prod.yml build
bash deploy/restore.sh ~/ime.dump
docker compose -f docker-compose.prod.yml run --rm --no-deps app python -c "from sentence_transformers import SentenceTransformer as S; S('BAAI/bge-m3')"
docker compose -f docker-compose.prod.yml up -d
docker compose -f docker-compose.prod.yml ps      # app: healthy
rm ~/ime.dump
```

Aktarım dosyasında yönetici şifre özetleri vardır. İş bitince bilgisayardan da silin:

```powershell
docker exec ime-db rm /tmp/ime.dump
Remove-Item $HOME\ime.dump
```

Yönetici hesabınız aynı e-posta, şifre ve doğrulama uygulamasıyla çalışır. Girdikten sonra
**Yöneticiler ve hesabım** sayfasında deneme için açılmış hesap varsa silin.

Veri aktarmadan başlarsanız ilk yöneticiyi açın. Şifre ekranda görünmeden iki kez sorulur:

```bash
docker compose -f docker-compose.prod.yml exec app python -m app.scripts.create_admin --email siz@ornek.com --name "Ad Soyad"
```

## 7. Kontrol

- `https://ime.ornek.com` açılıyor ve kilit simgesi var; bir soru sorunca cevap geliyor
- `http://ime.ornek.com` yazınca `https://` adresine geçiyor
- `https://ime.ornek.com/admin` iki adımlı giriş istiyor
- `https://ime.ornek.com/docs` açılmıyor (404)
- `docker compose -f docker-compose.prod.yml logs app | grep "Güvenlik ayarı"` boş
- `sudo ss -tlnp | grep 5432` boş (veritabanı dışarıya açık değil)

## 8. Günlük yedek

```bash
bash deploy/backup.sh      # bir kez elle deneyin
(crontab -l 2>/dev/null; echo '30 2 * * * cd ~/ime-chatBot && bash deploy/backup.sh >> ~/ime-backup.log 2>&1') | crontab -
```

Yedekler `~/ime-backups` içinde 14 gün tutulur. Sunucu giderse onlar da gider; haftada bir **[PC]**'ye kopya alın
ve öğrenci verisi içerdikleri için kimseyle paylaşmayın:

```powershell
New-Item -ItemType Directory -Force $HOME\ime-backups | Out-Null
scp "ime@SUNUCU_IP:ime-backups/*.dump" $HOME\ime-backups\
```

Geri yükleme: `bash deploy/restore.sh ~/ime-backups/DOSYA.dump`, sonra `docker compose -f docker-compose.prod.yml up -d`.

## Sık işler

| İş | Komut (`~/ime-chatBot` içinde) |
|---|---|
| Güncelleme | `bash deploy/backup.sh && git pull && docker compose -f docker-compose.prod.yml up -d --build` |
| `.env` değişince | `docker compose -f docker-compose.prod.yml up -d` |
| Günlükler | `docker compose -f docker-compose.prod.yml logs -f app` |
| Durdurma | `docker compose -f docker-compose.prod.yml stop` |
| Telefon ve yedek kodlar kaybolduysa | `docker compose -f docker-compose.prod.yml exec app python -m app.scripts.create_admin --email siz@ornek.com --disable-2fa` |
| Eski imajları silme | `docker image prune -f` |
| Yeniden başlatma gerekiyor mu (ayda bir bakın) | `ls /var/run/reboot-required` dosyayı gösterirse `sudo reboot`; servisler kendiliğinden açılır |

`down -v` komutunu **kullanmayın**: veritabanını da siler.

## Başka sunucuya taşıma (ör. üniversite)

1. Eski sunucuda `bash deploy/backup.sh` çalıştırın, yedeği yeni sunucuya kopyalayın.
2. Yeni sunucuda 1-5. adımları yapın: yeni şifreler, yeni `PUBLIC_BASE_URL`.
3. `bash deploy/restore.sh` ile yükleyip başlatın. Öğrenci soruları ve kayıtlar taşınmasın isterseniz
   eski sunucuda yedeği şöyle alın:

   ```bash
   docker compose -f docker-compose.prod.yml exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --exclude-table-data=question_logs --exclude-table-data=answer_feedback --exclude-table-data=forwarded_questions --exclude-table-data=admin_sessions --exclude-table-data=admin_tokens --exclude-table-data=admin_audit_log --exclude-table-data=nightly_runs' > ~/ime-tasima.dump
   ```
4. Yenisi çalışınca eski sunucudaki verileri, yedekleri ve `.env`'i silin.
