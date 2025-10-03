from pydantic import BaseModel, EmailStr
from datetime import datetime
from typing import Optional, List

class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str

class UserLogin(BaseModel):
    username: str
    password: str

class UserResponse(BaseModel):
    id: int
    username: str
    email: str
    created_at: datetime
    
    class Config:
        from_attributes = True

class CollectionCreate(BaseModel):
    collection_name: str

class CollectionResponse(BaseModel):
    id: int
    collection_id: str
    collection_name: str
    indexing_status: str
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True

class FileResponse(BaseModel):
    id: int
    file_id: str
    file_name: str
    indexed: bool
    upload_time: datetime
    total_datasets_created: Optional[int] = 0
    original_sheet_name: Optional[str] = None
    is_multi_sheet: Optional[bool] = False
    
    class Config:
        from_attributes = True

class IndexingStatus(BaseModel):
    collection_id: str
    collection_name: str
    status: str
    total_files: int
    indexed_files: int
    indexing_started_at: Optional[datetime]
    indexing_completed_at: Optional[datetime]

# Query-related schemas
class QueryRequest(BaseModel):
    query: str
    
    class Config:
        json_schema_extra = {
            "example": {
                "query": "What are the most common types of queries in this dataset?"
            }
        }

class QueryResponse(BaseModel):
    query: str
    answer: str
    collection_name: str
    datasets_used: int
    processing_time_seconds: float
    timestamp: datetime
    
    class Config:
        json_schema_extra = {
            "example": {
                "query": "What are the most common types of queries in this dataset?",
                "answer": "Based on the analysis of your datasets, the most common query types are...",
                "collection_name": "my_collection",
                "datasets_used": 2,
                "processing_time_seconds": 3.45,
                "timestamp": "2025-08-30T10:30:00Z"
            }
        }