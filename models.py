from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, ForeignKey, JSON
from sqlalchemy.orm import relationship
from datetime import datetime
from database import Base

class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    collections = relationship("Collection", back_populates="user", cascade="all, delete-orphan")

class Collection(Base):
    __tablename__ = "collections"
    
    id = Column(Integer, primary_key=True, index=True)
    collection_id = Column(String, unique=True, index=True, nullable=False)
    collection_name = Column(String, unique=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    indexing_status = Column(String, default="EMPTY")  # EMPTY, PENDING, PROCESSING, COMPLETED
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    indexing_started_at = Column(DateTime, nullable=True)
    indexing_completed_at = Column(DateTime, nullable=True)
    
    # Relationships
    user = relationship("User", back_populates="collections")
    files = relationship("FileRecord", back_populates="collection", cascade="all, delete-orphan")
    celery_tasks = relationship("CeleryTask", back_populates="collection", cascade="all, delete-orphan")

class FileRecord(Base):
    __tablename__ = "files"
    
    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(String, unique=True, index=True, nullable=False)
    file_name = Column(String, nullable=False)
    file_path = Column(String, nullable=False)
    collection_id = Column(Integer, ForeignKey("collections.id"), nullable=False)
    indexed = Column(Boolean, default=False)
    upload_time = Column(DateTime, default=datetime.utcnow)
    parquet_file_name = Column(String, nullable=True)
    description_file_name = Column(String, nullable=True)
    file_size = Column(Integer, nullable=True)
    
    excel_metadata = Column(Text, nullable=True)  # JSON string storing sheet info
    total_datasets_created = Column(Integer, default=0)  # Track datasets from this file
    original_sheet_name = Column(String, nullable=True)  # For sheet-specific records
    parent_file_id = Column(String, nullable=True)  # Link sheet records to original file
    
    # Relationships
    collection = relationship("Collection", back_populates="files")

class CeleryTask(Base):
    __tablename__ = "celery_tasks"
    
    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(String, unique=True, index=True, nullable=False)
    collection_id = Column(Integer, ForeignKey("collections.id"), nullable=False)
    task_type = Column(String, nullable=False)  # indexing, processing, etc.
    status = Column(String, default="PENDING")  # PENDING, STARTED, SUCCESS, FAILURE
    result = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    
    # Relationships
    collection = relationship("Collection", back_populates="celery_tasks")