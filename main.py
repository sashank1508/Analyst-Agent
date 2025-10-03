from fastapi import FastAPI, Depends, HTTPException, status, File, UploadFile, Form, Query
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import or_
from datetime import datetime, timedelta
from typing import Optional, List
from markdown_text_clean import clean_text
import re
import jwt
import bcrypt
import uuid
import os
import shutil
from pathlib import Path
import logging
import traceback
import json
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Local imports
from database import get_db, engine, Base
from models import User, Collection, FileRecord, CeleryTask
from schemas import UserCreate, UserLogin, UserResponse, CollectionCreate, CollectionResponse, FileResponse, IndexingStatus, QueryRequest, QueryResponse
from celery_app import start_indexing_task, get_task_status
from config import settings
from query_processor import MultiDatasetQueryProcessor

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Create tables
Base.metadata.create_all(bind=engine)

# Initialize FastAPI app
app = FastAPI(
    title="Data Analyst API",
    description="Production-level backend for data analysis with Excel/CSV/Parquet processing and natural language querying",
    version="1.0.0",
    docs_url="/",  # Swagger UI at root
    redoc_url="/redoc"
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Security
security = HTTPBearer()

# Ensure collections directory exists
COLLECTIONS_DIR = Path("collections")
COLLECTIONS_DIR.mkdir(exist_ok=True)

# Initialize query processor (will be configured per request)
def get_query_processor(collection_path: str) -> MultiDatasetQueryProcessor:
    """Get a configured query processor for a specific collection"""
    try:
        openai_api_key = os.getenv("OPENAI_API_KEY")
        if not openai_api_key:
            logger.error("OpenAI API key not found in environment variables")
            raise HTTPException(
                status_code=500, 
                detail="OpenAI API key not configured. Please set OPENAI_API_KEY environment variable in .env file."
            )
        
        # Get model name from environment or settings
        llm_model = os.getenv("OPENAI_MODEL_NAME") or getattr(settings, 'LLM_MODEL', "gpt-4o-mini")
        
        logger.info(f"Creating query processor for collection path: {collection_path}")
        logger.info(f"Using OpenAI model: {llm_model}")
        
        processor = MultiDatasetQueryProcessor(
            data_folder=collection_path,
            openai_api_key=openai_api_key,
            llm_model=llm_model,
            temperature=getattr(settings, 'LLM_TEMPERATURE', 0.1)
        )
        
        logger.info("Query processor created successfully")
        return processor
        
    except Exception as e:
        logger.error(f"Error creating query processor: {str(e)}")
        logger.error(traceback.format_exc())
        raise

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8'))

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security), db: Session = Depends(get_db)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(credentials.credentials, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except jwt.PyJWTError:
        raise credentials_exception
    
    user = db.query(User).filter(User.username == username).first()
    if user is None:
        raise credentials_exception
    return user

# Authentication endpoints
@app.post("/auth/register", response_model=UserResponse, tags=["Authentication"])
def register(user: UserCreate, db: Session = Depends(get_db)):
    # Check if user exists
    db_user = db.query(User).filter(User.username == user.username).first()
    if db_user:
        raise HTTPException(status_code=400, detail="Username already registered")
    
    # Create new user
    hashed_password = hash_password(user.password)
    db_user = User(
        username=user.username,
        email=user.email,
        hashed_password=hashed_password
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    
    return UserResponse(
        id=db_user.id,
        username=db_user.username,
        email=db_user.email,
        created_at=db_user.created_at
    )

@app.post("/auth/login", tags=["Authentication"])
def login(user: UserLogin, db: Session = Depends(get_db)):
    db_user = db.query(User).filter(User.username == user.username).first()
    if not db_user or not verify_password(user.password, db_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password"
        )
    
    access_token = create_access_token(data={"sub": user.username})
    return {"access_token": access_token, "token_type": "bearer"}

# Collection endpoints
@app.post("/collections", response_model=CollectionResponse, tags=["Collections"])
def create_collection(
    collection: CollectionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Check if collection name already exists
    existing_collection = db.query(Collection).filter(
        Collection.collection_name == collection.collection_name
    ).first()
    
    if existing_collection:
        raise HTTPException(status_code=400, detail="Collection name already exists")
    
    # Create collection directory structure
    collection_id = str(uuid.uuid4())
    collection_dir = COLLECTIONS_DIR / collection.collection_name
    collection_dir.mkdir(exist_ok=True)
    
    # Create subdirectories
    (collection_dir / "uploaded_files").mkdir(exist_ok=True)
    (collection_dir / "parquet_files").mkdir(exist_ok=True)
    (collection_dir / "description_files").mkdir(exist_ok=True)
    
    # Create database record
    db_collection = Collection(
        collection_id=collection_id,
        collection_name=collection.collection_name,
        user_id=current_user.id,
        indexing_status="EMPTY"
    )
    db.add(db_collection)
    db.commit()
    db.refresh(db_collection)
    
    return CollectionResponse(
        id=db_collection.id,
        collection_id=db_collection.collection_id,
        collection_name=db_collection.collection_name,
        indexing_status=db_collection.indexing_status,
        created_at=db_collection.created_at,
        updated_at=db_collection.updated_at
    )

@app.post("/collections/{collection_id}/files", response_model=FileResponse, tags=["Files"])
async def upload_file(
    collection_id: str,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Verify collection exists and belongs to user
    collection = db.query(Collection).filter(
        Collection.collection_id == collection_id,
        Collection.user_id == current_user.id
    ).first()
    
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    
    # Check file extension
    if not file.filename.endswith(('.xlsx', '.xls', '.csv')):
        raise HTTPException(status_code=400, detail="Only Excel and CSV files are supported")
    
    # Check if filename already exists in collection
    existing_file = db.query(FileRecord).filter(
        FileRecord.collection_id == collection.id,
        FileRecord.file_name == file.filename
    ).first()
    
    if existing_file:
        raise HTTPException(status_code=400, detail="File name already exists in this collection")
    
    # Save file to uploaded_files subdirectory
    collection_dir = COLLECTIONS_DIR / collection.collection_name
    uploaded_files_dir = collection_dir / "uploaded_files"
    file_path = uploaded_files_dir / file.filename
    
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    
    # Create database record
    file_id = str(uuid.uuid4())
    db_file = FileRecord(
        file_id=file_id,
        file_name=file.filename,
        file_path=str(file_path),
        collection_id=collection.id,
        indexed=False
    )
    db.add(db_file)
    
    # Update collection status to PENDING
    collection.indexing_status = "PENDING"
    collection.updated_at = datetime.utcnow()
    
    db.commit()
    db.refresh(db_file)
    
    return FileResponse(
        id=db_file.id,
        file_id=db_file.file_id,
        file_name=db_file.file_name,
        indexed=db_file.indexed,
        upload_time=db_file.upload_time
    )

@app.post("/collections/{collection_id}/files/bulk", tags=["Files"])
async def upload_multiple_files(
    collection_id: str,
    files: List[UploadFile] = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Verify collection exists and belongs to user
    collection = db.query(Collection).filter(
        Collection.collection_id == collection_id,
        Collection.user_id == current_user.id
    ).first()
    
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    
    # Ensure collection directory structure exists
    collection_dir = COLLECTIONS_DIR / collection.collection_name
    uploaded_files_dir = collection_dir / "uploaded_files"
    parquet_files_dir = collection_dir / "parquet_files"
    description_files_dir = collection_dir / "description_files"
    
    # Create subdirectories if they don't exist
    uploaded_files_dir.mkdir(parents=True, exist_ok=True)
    parquet_files_dir.mkdir(parents=True, exist_ok=True)
    description_files_dir.mkdir(parents=True, exist_ok=True)
    
    uploaded_files = []
    errors = []
    
    for file in files:
        try:
            # Check file extension
            if not file.filename.endswith(('.xlsx', '.xls', '.csv')):
                errors.append(f"{file.filename}: Only Excel and CSV files are supported")
                continue
            
            # Check if filename already exists in collection
            existing_file = db.query(FileRecord).filter(
                FileRecord.collection_id == collection.id,
                FileRecord.file_name == file.filename
            ).first()
            
            if existing_file:
                errors.append(f"{file.filename}: File name already exists in this collection")
                continue
            
            # Save file to uploaded_files subdirectory
            file_path = uploaded_files_dir / file.filename
            
            with open(file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
            
            # Create database record
            file_id = str(uuid.uuid4())
            db_file = FileRecord(
                file_id=file_id,
                file_name=file.filename,
                file_path=str(file_path),
                collection_id=collection.id,
                indexed=False
            )
            db.add(db_file)
            uploaded_files.append(db_file)
            
        except Exception as e:
            errors.append(f"{file.filename}: {str(e)}")
    
    # Update collection status and commit BEFORE building response
    if uploaded_files:
        collection.indexing_status = "PENDING"
        collection.updated_at = datetime.utcnow()
    
    db.commit()
    
    # Refresh all objects to get populated default values
    for db_file in uploaded_files:
        db.refresh(db_file)
    
    # Build final response with refreshed data
    uploaded_files_response = [
        {
            "id": db_file.id,
            "file_id": db_file.file_id,
            "file_name": db_file.file_name,
            "indexed": db_file.indexed,
            "upload_time": db_file.upload_time
        }
        for db_file in uploaded_files
    ]
    
    return {
        "message": f"Uploaded {len(uploaded_files)} files successfully",
        "uploaded_files": uploaded_files_response,
        "errors": errors,
        "total_attempted": len(files),
        "successful": len(uploaded_files),
        "failed": len(errors)
    }

@app.post("/collections/{collection_id}/start-indexing", tags=["Indexing"])
def start_indexing(
    collection_id: str,
    force_reindex: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Verify collection exists and belongs to user
    collection = db.query(Collection).filter(
        Collection.collection_id == collection_id,
        Collection.user_id == current_user.id
    ).first()
    
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    
    # Start celery task
    task = start_indexing_task.delay(collection.id, force_reindex)
    
    # Save task info
    celery_task = CeleryTask(
        task_id=task.id,
        collection_id=collection.id,
        task_type="indexing",
        status="PENDING"
    )
    db.add(celery_task)
    
    # Update collection status
    collection.indexing_status = "PROCESSING"
    collection.indexing_started_at = datetime.utcnow()
    
    db.commit()
    
    return {"message": "Indexing started", "task_id": task.id}

@app.get("/collections/{collection_id}/indexing-status", tags=["Indexing"])
def get_indexing_status(
    collection_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    collection = db.query(Collection).filter(
        Collection.collection_id == collection_id,
        Collection.user_id == current_user.id
    ).first()
    
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    
    # Get file count and indexed count
    total_files = db.query(FileRecord).filter(FileRecord.collection_id == collection.id).count()
    indexed_files = db.query(FileRecord).filter(
        FileRecord.collection_id == collection.id,
        FileRecord.indexed == True
    ).count()
    
    return IndexingStatus(
        collection_id=collection.collection_id,
        collection_name=collection.collection_name,
        status=collection.indexing_status,
        total_files=total_files,
        indexed_files=indexed_files,
        indexing_started_at=collection.indexing_started_at,
        indexing_completed_at=collection.indexing_completed_at
    )

def normalize_text(text: str) -> str:
    # Apply markdown_text_clean's clean_text first
    text = clean_text(text)

    # Replace common escaped sequences with spaces/newlines
    text = text.replace("\\n", " ")
    text = text.replace("\\r", " ")
    text = text.replace("\\t", " ")
    
    # Replace escaped quotes with actual quotes
    text = text.replace('\\"', '"')
    
    # Remove zero-width and non-breaking spaces
    text = re.sub(r'[\u200b\u00a0]', ' ', text)
    
    # Collapse multiple spaces into one
    text = " ".join(text.split())
    
    return text.strip()

# NEW ENDPOINT: Natural Language Query Processing
@app.post("/collections/{collection_id}/query", response_model=QueryResponse, tags=["Query"])
def query_collection(
    collection_id: str,
    query_request: QueryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Process natural language queries against a collection's datasets
    
    This endpoint uses LangGraph and LLM to:
    1. Discover available datasets in the collection
    2. Select relevant datasets for the query
    3. Generate appropriate SQL queries
    4. Execute queries with error correction
    5. Provide comprehensive natural language answers
    """
    try:
        logger.info(f"Processing query for collection {collection_id}: {query_request.query}")
        
        # Verify collection exists and belongs to user
        collection = db.query(Collection).filter(
            Collection.collection_id == collection_id,
            Collection.user_id == current_user.id
        ).first()
        
        if not collection:
            logger.error(f"Collection {collection_id} not found for user {current_user.id}")
            raise HTTPException(status_code=404, detail="Collection not found")
        
        logger.info(f"Collection found: {collection.collection_name}, status: {collection.indexing_status}")
        
        # Check if collection has been indexed
        if collection.indexing_status != "COMPLETED":
            logger.error(f"Collection indexing not completed. Status: {collection.indexing_status}")
            raise HTTPException(
                status_code=400, 
                detail=f"Collection indexing not completed. Status: {collection.indexing_status}. Please complete indexing before querying."
            )
        
        # Check if collection has any indexed files
        indexed_files_count = db.query(FileRecord).filter(
            FileRecord.collection_id == collection.id,
            FileRecord.indexed == True
        ).count()
        
        logger.info(f"Found {indexed_files_count} indexed files in collection")
        
        if indexed_files_count == 0:
            logger.error("No indexed files found in collection")
            raise HTTPException(
                status_code=400, 
                detail="No indexed files found in collection. Please upload and index files before querying."
            )
        
        # Get collection directory path
        collection_dir = COLLECTIONS_DIR / collection.collection_name
        logger.info(f"Collection directory: {collection_dir}")
        
        if not collection_dir.exists():
            logger.error(f"Collection directory not found: {collection_dir}")
            raise HTTPException(
                status_code=500, 
                detail=f"Collection directory not found on filesystem: {collection_dir}"
            )
        
        # Check for parquet files in parquet_files subdirectory
        parquet_files_dir = collection_dir / "parquet_files"
        parquet_files = list(parquet_files_dir.glob("*.parquet"))
        logger.info(f"Found {len(parquet_files)} parquet files: {[f.name for f in parquet_files]}")
        
        if not parquet_files:
            logger.error("No processed parquet files found in collection")
            raise HTTPException(
                status_code=400, 
                detail="No processed parquet files found in collection. Please reindex the collection."
            )
        
        # Check for OpenAI API key early
        openai_api_key = os.getenv("OPENAI_API_KEY")
        if not openai_api_key:
            logger.error("OpenAI API key not configured")
            raise HTTPException(
                status_code=500, 
                detail="OpenAI API key not configured. Please set OPENAI_API_KEY environment variable."
            )
        
        logger.info("Initializing query processor...")
        
        # Initialize query processor for this collection
        processor = get_query_processor(str(collection_dir))
        
        logger.info("Starting query processing...")
        
        # Process the query
        start_time = datetime.utcnow()
        answer = processor.process_query(query_request.query)
        end_time = datetime.utcnow()
        
        processing_time = (end_time - start_time).total_seconds()
        
        logger.info(f"Query processed successfully in {processing_time:.2f} seconds")
        
        return QueryResponse(
            query=query_request.query,
            answer=normalize_text(answer),
            collection_name=collection.collection_name,
            datasets_used=len(parquet_files),
            processing_time_seconds=processing_time,
            timestamp=end_time
        )
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        # Log the full error details
        error_msg = str(e)
        error_traceback = traceback.format_exc()
        
        logger.error(f"Unexpected error processing query for collection {collection_id}")
        logger.error(f"Error message: {error_msg}")
        logger.error(f"Full traceback: {error_traceback}")
        
        # Return a more detailed error message
        raise HTTPException(
            status_code=500, 
            detail=f"Error processing query: {error_msg}. Check server logs for details."
        )

@app.delete("/collections/{collection_id}", tags=["Collections"])
def delete_collection(
    collection_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    collection = db.query(Collection).filter(
        Collection.collection_id == collection_id,
        Collection.user_id == current_user.id
    ).first()
    
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    
    # Delete files from filesystem
    collection_dir = COLLECTIONS_DIR / collection.collection_name
    if collection_dir.exists():
        shutil.rmtree(collection_dir)
    
    # Delete from database (cascade will handle related records)
    db.delete(collection)
    db.commit()
    
    return {"message": "Collection deleted successfully"}

@app.delete("/files/{file_id}", tags=["Files"])
def delete_file(
    file_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    file_record = db.query(FileRecord).join(Collection).filter(
        FileRecord.file_id == file_id,
        Collection.user_id == current_user.id
    ).first()
    
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")
    
    # Delete file from filesystem
    file_path = Path(file_record.file_path)
    if file_path.exists():
        file_path.unlink()
    
    # Delete parquet and description files if they exist
    if file_record.parquet_file_name:
        parquet_path = file_path.parent / "parquet_files" / file_record.parquet_file_name
        if parquet_path.exists():
            parquet_path.unlink()

    if file_record.description_file_name:
        desc_path = file_path.parent / "description_files" / file_record.description_file_name
        if desc_path.exists():
            desc_path.unlink()
    
    # Delete from database
    db.delete(file_record)
    db.commit()
    
    return {"message": "File deleted successfully"}

@app.get("/collections", tags=["Collections"])
def list_collections(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    collections = db.query(Collection).filter(Collection.user_id == current_user.id).all()
    return [CollectionResponse(
        id=col.id,
        collection_id=col.collection_id,
        collection_name=col.collection_name,
        indexing_status=col.indexing_status,
        created_at=col.created_at,
        updated_at=col.updated_at
    ) for col in collections]

@app.get("/collections/{collection_id}/files", tags=["Files"])
def list_files_in_collection(
    collection_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Verify collection exists and belongs to user
    collection = db.query(Collection).filter(
        Collection.collection_id == collection_id,
        Collection.user_id == current_user.id
    ).first()

    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")

    # Get only ORIGINAL files (not sheet sub-records)
    files = db.query(FileRecord).filter(
        FileRecord.collection_id == collection.id,
        FileRecord.parent_file_id.is_(None)  # Only original files, not sheet records
    ).all()

    file_responses = []
    for file in files:
        # Parse excel metadata if available
        is_multi_sheet = False
        if file.excel_metadata:
            try:
                metadata = json.loads(file.excel_metadata)
                is_multi_sheet = metadata.get("total_sheets", 1) > 1
            except:
                pass
        
        file_responses.append(
            FileResponse(
                id=file.id,
                file_id=file.file_id,
                file_name=file.file_name,
                indexed=file.indexed,
                upload_time=file.upload_time,
                total_datasets_created=file.total_datasets_created or 0,
                original_sheet_name=file.original_sheet_name,
                is_multi_sheet=is_multi_sheet
            )
        )

    return file_responses

@app.get("/collections/{collection_id}/files/{file_id}/sheets", tags=["Files"])
def list_file_sheets(
    collection_id: str,
    file_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get all sheet records for a specific file (useful for multi-sheet Excel files)"""
    # Verify collection and file
    collection = db.query(Collection).filter(
        Collection.collection_id == collection_id,
        Collection.user_id == current_user.id
    ).first()
    
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    
    # Get the original file
    original_file = db.query(FileRecord).filter(
        FileRecord.file_id == file_id,
        FileRecord.collection_id == collection.id
    ).first()
    
    if not original_file:
        raise HTTPException(status_code=404, detail="File not found")
    
    # Get all sheets (original + sub-sheets)
    all_sheets = db.query(FileRecord).filter(
        or_(
            FileRecord.file_id == file_id,
            FileRecord.parent_file_id == file_id
        ),
        FileRecord.collection_id == collection.id
    ).all()
    
    return [
        {
            "id": sheet.id,
            "file_id": sheet.file_id,
            "sheet_name": sheet.original_sheet_name or "Default",
            "file_name": sheet.file_name,
            "indexed": sheet.indexed,
            "parquet_file": sheet.parquet_file_name,
            "description_file": sheet.description_file_name
        }
        for sheet in all_sheets
    ]

@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "healthy"}

# Add debug endpoint to help troubleshoot
@app.get("/collections/{collection_id}/debug", tags=["Collections"])
def debug_collection(
    collection_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Debug endpoint to inspect collection state"""
    try:
        collection = db.query(Collection).filter(
            Collection.collection_id == collection_id,
            Collection.user_id == current_user.id
        ).first()
        
        if not collection:
            return {"error": "Collection not found"}
        
        collection_dir = COLLECTIONS_DIR / collection.collection_name
        
        # Check directory contents
        files_in_dir = []
        if collection_dir.exists():
            files_in_dir = [f.name for f in collection_dir.iterdir()]
        
        # Get database records
        db_files = db.query(FileRecord).filter(FileRecord.collection_id == collection.id).all()
        
        # Check environment
        has_openai_key = bool(os.getenv("OPENAI_API_KEY"))
        
        return {
            "collection_id": collection_id,
            "collection_name": collection.collection_name,
            "indexing_status": collection.indexing_status,
            "directory_exists": collection_dir.exists(),
            "directory_path": str(collection_dir),
            "files_in_directory": files_in_dir,
            "db_files": [
                {
                    "name": f.file_name,
                    "indexed": f.indexed,
                    "parquet_file": f.parquet_file_name,
                    "description_file": f.description_file_name
                }
                for f in db_files
            ],
            "has_openai_api_key": has_openai_key,
            "total_files": len(db_files),
            "indexed_files": sum(1 for f in db_files if f.indexed)
        }
        
    except Exception as e:
        logger.error(f"Debug endpoint error: {str(e)}")
        logger.error(traceback.format_exc())
        return {"error": str(e), "traceback": traceback.format_exc()}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)