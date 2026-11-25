from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, ForeignKey, LargeBinary
from sqlalchemy.orm import relationship
from pgvector.sqlalchemy import Vector
from app.core.database import Base


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    doc_type = Column(String(50), nullable=False)       # 'yonerge', 'takvim', 'duyuru'
    title = Column(String(255), nullable=False)
    source_url = Column(Text, nullable=True)
    file_hash = Column(String(64), nullable=False, index=True)
    academic_year = Column(String(20), nullable=True)   # '2025-2026'
    raw_pdf = Column(LargeBinary, nullable=True)        # Orijinal PDF verisi
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    chunks = relationship("DocumentChunk", back_populates="document", cascade="all, delete-orphan")


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    article_no = Column(String(100), nullable=True)     # 'Madde 11(1)-k'
    topic = Column(String(150), nullable=True)          # 'Devamsızlık', 'AGNO'
    content = Column(Text, nullable=False)
    embedding = Column(Vector(1024), nullable=True)     # bge-m3 vektör boyutu

    document = relationship("Document", back_populates="chunks")


class FaqItem(Base):
    __tablename__ = "faq_items"

    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(100), nullable=False)      # 'Başvuru', 'Firma Seçimi', 'Takvim', 'Belgeler'
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    reference_article = Column(String(100), nullable=True)
    question_embedding = Column(Vector(1024), nullable=True)
    is_approved = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class Template(Base):
    __tablename__ = "templates"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)          # 'İME İşbirliği Protokolü'
    file_path = Column(Text, nullable=False)            # Sunucudaki dosya yolu
    file_format = Column(String(20), nullable=False)    # 'DOCX', 'PDF', 'PPTX'
    keywords = Column(Text, nullable=True)              # 'protokol, sözleşme, imza'