from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    doc_type = Column(String(50), nullable=False)  # 'yonerge', 'takvim', 'duyuru', 'sss'
    title = Column(String(255), nullable=False)
    source_url = Column(Text, nullable=True)
    file_hash = Column(String(64), nullable=False, index=True)
    academic_year = Column(String(20), nullable=True)  # '2025-2026'
    published_at = Column(Date, nullable=True)  # Duyurular: yayın tarihi (güncellik notu için)
    raw_pdf = Column(LargeBinary, nullable=True)  # Orijinal PDF (arşiv; site değişirse kaynak elde kalır)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    chunks = relationship(
        "DocumentChunk", back_populates="document", cascade="all, delete-orphan"
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(
        Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    article_no = Column(String(100), nullable=True)  # 'Madde 11(1)-k'
    content = Column(Text, nullable=False)
    embedding = Column(Vector(1024), nullable=True)  # bge-m3 vektör boyutu

    document = relationship("Document", back_populates="chunks")


class FaqItem(Base):
    """Herkese açık SSS başlığı: aynı anlamdaki soruların derlenmiş hâli.

    question_logs tablosundan gece çalışan görevle (faq_service.rebuild_faq) üretilir.
    """

    __tablename__ = "faq_items"

    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(100), nullable=False)  # Konu: faq_service.CATEGORIES
    question = Column(Text, nullable=False)  # Dil modelinin yazdığı temiz, genel soru
    answer = Column(Text, nullable=False)  # Temiz sorudan, güncel belgelerle üretilen cevap
    reference_article = Column(Text, nullable=True)  # Kaynaklar, "; " ile ayrılmış
    source_document_ids = Column(ARRAY(Integer), nullable=True)  # Cevabın dayandığı belgeler
    question_embedding = Column(Vector(1024), nullable=True)
    ask_count = Column(Integer, default=1, nullable=False)  # Bu başlığa düşen soru sayısı
    is_approved = Column(Boolean, default=False, nullable=False)  # False: listede gizli
    # Gece görevinin açtığı başlık yönetici onaylayana ya da reddedene kadar True (ve gizli):
    # soru metninde kalmış bir isim onaysız yayımlanmasın
    awaiting_approval = Column(Boolean, default=False, nullable=False)
    # True: cevabı yönetici yazdı. Gece görevi bu cevabı yeniden üretmez ve başlığı
    # silmez; dayandığı belge değişirse yalnızca "gözden geçirilmeli" diye işaretlenir.
    is_manual = Column(Boolean, default=False, nullable=False)
    edited_at = Column(DateTime, nullable=True)  # Yöneticinin cevabı son kaydettiği zaman
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)  # Cevabın son üretildiği zaman
    # Cevap üretildiğindeki bilgi tabanı özeti (faq_service.knowledge_fingerprint).
    # Özet değişince botun ürettiği cevap bayat sayılır ve gece yeniden üretilir.
    kb_fingerprint = Column(String(64), nullable=True)
    last_asked_at = Column(DateTime, nullable=True)

    logs = relationship("QuestionLog", back_populates="faq_item")


class QuestionLog(Base):
    """Sorulan her soru ve verilen cevap. Gizlidir; SSS bundan derlenir.
    QUESTION_RETENTION_DAYS gün sonra silinir."""

    __tablename__ = "question_logs"

    id = Column(Integer, primary_key=True, index=True)
    question = Column(Text, nullable=False)  # Kişisel veriler gizlenmiş hâli
    answer = Column(Text, nullable=False)
    sources = Column(Text, nullable=True)  # "; " ile ayrılmış
    question_embedding = Column(Vector(1024), nullable=True)
    is_answered = Column(Boolean, nullable=False)  # Resmi bir kaynağa dayalı cevap verildi mi
    faq_id = Column(
        Integer, ForeignKey("faq_items.id", ondelete="SET NULL"), nullable=True, index=True
    )  # Henüz bir SSS başlığına atanmadıysa boş
    clustered_at = Column(DateTime, nullable=True)  # SSS görevinin bu kaydı işlediği zaman
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    faq_item = relationship("FaqItem", back_populates="logs")


class ForwardedQuestion(Base):
    """Botun cevaplayamadığı ("hüküm bulunmamaktadır") ve öğrencinin İME danışmanına
    iletilmesini istediği soru. Yönetici cevabı SSS'de yayımlar (öğrenci e-posta
    bıraktıysa ona da bildirilir) veya yalnızca öğrenciye e-postayla gönderir.

    E-posta adresi yalnızca cevabı bildirmek için tutulur: bildirim gönderilince
    veya soru kapatılınca silinir.
    """

    __tablename__ = "forwarded_questions"

    id = Column(Integer, primary_key=True, index=True)
    question = Column(Text, nullable=False)  # Kişisel veriler gizlenmiş hâli
    email = Column(String(254), nullable=True)
    status = Column(String(20), nullable=False, default="bekliyor", index=True)  # 'bekliyor', 'cevaplandi', 'kapatildi'
    faq_id = Column(Integer, ForeignKey("faq_items.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    answered_at = Column(DateTime, nullable=True)
    email_sent_at = Column(DateTime, nullable=True)
    email_error = Column(Text, nullable=True)  # Son gönderim denemesinin hatası
    answer = Column(Text, nullable=True)  # Yöneticinin cevabı
    # 'sss': SSS'de yayımlandı (bot da kullanır); 'eposta': yalnızca öğrenciye gönderildi
    answer_channel = Column(String(10), nullable=True)
    # Danışmana "yeni soru" e-postası gittiği zaman; boşsa bildirim bekliyor
    # (mesai saatleri dışında gelen sorular sabah toplu bildirilir)
    advisor_notified_at = Column(DateTime, nullable=True)

    faq_item = relationship("FaqItem")


class Template(Base):
    __tablename__ = "templates"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)  # 'İME İşbirliği Protokolü'
    file_path = Column(Text, nullable=False)  # Sunucudaki dosya yolu
    file_format = Column(String(20), nullable=False)  # 'DOCX', 'PDF', 'PPTX'
    keywords = Column(Text, nullable=True)  # 'protokol, sözleşme, imza'


class AnswerFeedback(Base):
    """Öğrencinin bir cevapta bildirdiği hata ya da asistana genel geri bildirimi.

    Anonimdir; soru ve cevap metni kişisel veriler gizlenerek saklanır. Yönetici
    panelinde bildirim olarak görünür ve ALERT_EMAIL_TO adresine e-postayla bildirilir.
    """

    __tablename__ = "answer_feedback"

    id = Column(Integer, primary_key=True, index=True)
    # 'hata': cevapta hata bildirimi, 'genel': asistan hakkında geri bildirim
    # ('iyi'/'kotu': eski beğen/beğenme oyları)
    rating = Column(String(10), nullable=False)
    reason = Column(String(30), nullable=True)  # 'yanlis', 'eksik', 'guncel_degil', 'anlasilmadi'
    comment = Column(Text, nullable=True)
    question = Column(Text, nullable=True)
    answer = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    read_at = Column(DateTime, nullable=True)  # Yönetici panelinde okundu işaretlendiğinde
    notified_at = Column(DateTime, nullable=True)  # E-postayla bildirildiğinde


class NightlyRun(Base):
    """Gece görevinin her çalıştırmasının raporu (yönetici ekranında gösterilir)."""

    __tablename__ = "nightly_runs"

    id = Column(Integer, primary_key=True, index=True)
    trigger = Column(String(20), nullable=False, default="zamanlayici")  # 'zamanlayici', 'elle'
    started_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    finished_at = Column(DateTime, nullable=True)
    report = Column(Text, nullable=True)  # Adım sonuçları (JSON)
    has_error = Column(Boolean, nullable=False, default=False)


class AdminUser(Base):
    """Yönetici ekranına giriş yapabilen kişi (İME danışmanı, komisyon üyesi).

    Şifre yalnızca scrypt özeti olarak saklanır (admin_auth_service.hash_password).
    password_hash boşsa kişi henüz davet bağlantısıyla şifresini belirlememiştir.
    """

    __tablename__ = "admin_users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(254), nullable=False, unique=True, index=True)  # küçük harfle
    name = Column(String(120), nullable=False)
    password_hash = Column(String(255), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    password_changed_at = Column(DateTime, nullable=True)
    last_login_at = Column(DateTime, nullable=True)
    # Doğrulama uygulaması (TOTP, RFC 6238). totp_secret kurulum sırasında yazılır,
    # kod doğrulanınca totp_enabled açılır. totp_last_step aynı kodun ikinci kez
    # kullanılmasını önler. Yedek kodlar yalnızca SHA-256 özetleriyle (JSON liste) saklanır.
    totp_secret = Column(String(64), nullable=True)
    totp_enabled = Column(Boolean, nullable=False, default=False)
    totp_last_step = Column(Integer, nullable=True)
    recovery_codes = Column(Text, nullable=True)


class AdminSession(Base):
    """Giriş yapmış bir tarayıcının oturumu. Çerezdeki rastgele değerin yalnızca SHA-256
    özeti saklanır; veritabanı sızsa da oturum ele geçirilemez."""

    __tablename__ = "admin_sessions"

    token_hash = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("admin_users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)


class AdminToken(Base):
    """Tek kullanımlık e-posta bağlantısı: davet (ilk şifre) ya da şifre sıfırlama."""

    __tablename__ = "admin_tokens"

    token_hash = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("admin_users.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose = Column(String(20), nullable=False)  # 'davet', 'sifirlama'
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)


class AdminAuditLog(Base):
    """Yöneticilerin yaptığı işlemler: kim, ne zaman, neyi değiştirdi.

    Öğrencinin yazdığı metin kaydedilmez (silinen bir soru burada kalmasın); yalnızca
    kayıt numarası yazılır. Yönetici silinse de kaydı adıyla kalır."""

    __tablename__ = "admin_audit_log"

    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    user_id = Column(Integer, ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True, index=True)
    user_name = Column(String(120), nullable=False)
    action = Column(String(120), nullable=False)
    target = Column(String(300), nullable=True)
