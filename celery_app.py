# celery_app.py
from celery import Celery
from config import settings
import pandas as pd
import polars as pl
from pathlib import Path
import os
from datetime import datetime
from sqlalchemy.orm import Session
from database import SessionLocal
from models import Collection, FileRecord, CeleryTask
import json
import uuid

# Initialize Celery
celery_app = Celery(
    "data_analyst",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=['celery_app']
)

# Celery configuration
celery_app.conf.update(
    task_serializer='json',
    accept_content=['json'],
    result_serializer='json',
    timezone='UTC',
    enable_utc=True,
    task_track_started=True,
    task_routes={
        'celery_app.start_indexing_task': {'queue': 'indexing'},
    }
)

def get_db_session():
    """Get database session for Celery tasks"""
    return SessionLocal()

def extract_dataframe_details(df, file_path: str) -> str:
    """Extract detailed information from a pandas DataFrame"""
    details = []
    
    # Basic information
    details.append(f"File: {Path(file_path).name}")
    details.append(f"Processing Time: {datetime.now().isoformat()}")
    details.append("-" * 50)
    
    # Shape and structure
    details.append(f"Shape: {df.shape} (rows: {df.shape[0]}, columns: {df.shape[1]})")
    details.append(f"Total Elements: {df.size}")
    details.append(f"Dimensions: {df.ndim}")
    details.append(f"Memory Usage: {df.memory_usage(deep=True).sum() / 1024**2:.2f} MB")
    details.append("")
    
    # Column information
    details.append("COLUMNS:")
    for i, col in enumerate(df.columns):
        details.append(f"  {i+1}. {col}")
    details.append("")
    
    # Data types
    details.append("DATA TYPES:")
    for col, dtype in df.dtypes.items():
        null_count = df[col].isnull().sum()
        null_pct = (null_count / len(df)) * 100
        details.append(f"  {col}: {dtype} (nulls: {null_count}/{len(df)}, {null_pct:.1f}%)")
    details.append("")
    
    # Index information
    details.append(f"INDEX:")
    details.append(f"  Type: {type(df.index).__name__}")
    details.append(f"  Range: {df.index.min()} to {df.index.max()}")
    details.append("")
    
    # Summary statistics for numeric columns
    numeric_cols = df.select_dtypes(include=['number']).columns
    if len(numeric_cols) > 0:
        details.append("NUMERIC COLUMNS SUMMARY:")
        summary = df[numeric_cols].describe()
        details.append(summary.to_string())
        details.append("")
    
    # Summary for categorical/object columns
    categorical_cols = df.select_dtypes(include=['object', 'category']).columns
    if len(categorical_cols) > 0:
        details.append("CATEGORICAL COLUMNS SUMMARY:")
        for col in categorical_cols:
            unique_count = df[col].nunique()
            most_common = str(df[col].mode().iloc[0]) if len(df[col].mode()) > 0 else "N/A"
            details.append(f"  {col}:")
            details.append(f"    Unique values: {unique_count}")
            details.append(f"    Most common: {most_common}")
            if unique_count <= 10:  # Show all unique values if <= 10
                unique_vals = [str(v) for v in df[col].unique()]
                details.append(f"    All values: {list(unique_vals)}")
        details.append("")
    
    # Data quality checks
    details.append("DATA QUALITY:")
    details.append(f"  Total null values: {df.isnull().sum().sum()}")
    details.append(f"  Duplicate rows: {df.duplicated().sum()}")
    details.append("")
    
    # First few rows
    details.append("FIRST 5 ROWS:")
    details.append(df.head().to_string())
    details.append("")
    
    # Last few rows
    details.append("LAST 5 ROWS:")
    details.append(df.tail().to_string())
    details.append("")
    
    # Additional metadata
    details.append("ADDITIONAL INFO:")
    details.append(f"  File size: {os.path.getsize(file_path) / 1024**2:.2f} MB")
    
    return "\n".join(details)

def read_csv_robust(file_path: Path) -> pd.DataFrame:
    """
    Robustly read CSV files with multiple fallback strategies
    """
    encodings = ['utf-8', 'latin-1', 'cp1252', 'iso-8859-1']
    separators = [',', ';', '\t', '|']
    
    for encoding in encodings:
        for separator in separators:
            try:
                df = pd.read_csv(file_path, dtype=str, encoding=encoding, sep=separator)
                # Check if we got reasonable results (more than 1 column or reasonable row count)
                if len(df.columns) > 1 or len(df) > 0:
                    return df
            except Exception:
                continue
    
    # If all else fails, try with python engine
    try:
        df = pd.read_csv(file_path, dtype=str, engine='python')
        return df
    except Exception as e:
        raise ValueError(f"Could not read CSV file {file_path} with any method: {str(e)}")

@celery_app.task(bind=True)
def start_indexing_task(self, collection_id: int, force_reindex: bool = False):
    """Background task to index files in a collection"""
    db = get_db_session()
    
    try:
        # Update task status
        celery_task = db.query(CeleryTask).filter(CeleryTask.task_id == self.request.id).first()
        if celery_task:
            celery_task.status = "STARTED"
            celery_task.started_at = datetime.utcnow()
            db.commit()
        
        collection = db.query(Collection).filter(Collection.id == collection_id).first()
        if not collection:
            raise ValueError(f"Collection {collection_id} not found")
        
        # Get files in collection
        files = db.query(FileRecord).filter(FileRecord.collection_id == collection_id).all()
        
        if not files:
            collection.indexing_status = "EMPTY"
            db.commit()
            return {"status": "completed", "message": "No files to index"}
        
        processed_files = 0
        skipped_files = 0
        errors = []
        
        collection_dir = Path("collections") / collection.collection_name
        uploaded_files_dir = collection_dir / "uploaded_files"
        parquet_files_dir = collection_dir / "parquet_files"
        description_files_dir = collection_dir / "description_files"
        
        for file_record in files:
            try:
                file_path = Path(file_record.file_path)
                
                # Check if already indexed
                if file_record.indexed and not force_reindex:
                    skipped_files += 1
                    continue
                
                # If force_reindex, delete existing processed files
                if force_reindex and file_record.indexed:
                    if file_record.parquet_file_name:
                        parquet_path = parquet_files_dir / file_record.parquet_file_name
                        if parquet_path.exists():
                            parquet_path.unlink()
                    
                    if file_record.description_file_name:
                        desc_path = description_files_dir / file_record.description_file_name
                        if desc_path.exists():
                            desc_path.unlink()
                
                # Read file based on extension
                file_ext = file_path.suffix.lower()
                datasets_created = 0
                excel_metadata = {}
                
                if file_ext in ['.xlsx', '.xls']:
                    # Check for multiple sheets
                    excel_file = pd.ExcelFile(file_path)
                    sheet_names = excel_file.sheet_names
                    
                    excel_metadata = {
                        "sheet_names": sheet_names,
                        "total_sheets": len(sheet_names),
                        "processed_sheets": []
                    }
                    
                    if len(sheet_names) == 1:
                        # Single sheet - process normally
                        df = pd.read_excel(file_path, dtype=str)
                        pl_df = pl.from_pandas(df)
                        
                        base_name = file_path.stem
                        parquet_filename = f"{base_name}.parquet"
                        description_filename = f"{base_name}_description.txt"
                        
                        parquet_path = parquet_files_dir / parquet_filename
                        pl_df.write_parquet(parquet_path)
                        
                        details = extract_dataframe_details(df, str(file_path))
                        description_path = description_files_dir / description_filename
                        with open(description_path, 'w', encoding='utf-8') as f:
                            f.write(details)
                        
                        file_record.parquet_file_name = parquet_filename
                        file_record.description_file_name = description_filename
                        datasets_created = 1
                        excel_metadata["processed_sheets"].append(sheet_names[0])
                        
                    else:
                        # Multiple sheets - process each separately
                        base_name = file_path.stem
                        for i, sheet_name in enumerate(sheet_names):
                            try:
                                df = pd.read_excel(file_path, sheet_name=sheet_name, dtype=str)
                                if df.empty:
                                    continue
                                    
                                pl_df = pl.from_pandas(df)
                                
                                # Create unique names for each sheet
                                sheet_parquet_name = f"{base_name}_{sheet_name}.parquet"
                                sheet_description_name = f"{base_name}_{sheet_name}_description.txt"
                                
                                parquet_path = parquet_files_dir / sheet_parquet_name
                                pl_df.write_parquet(parquet_path)
                                
                                # Create sheet-specific description
                                sheet_details = f"SHEET: {sheet_name}\n\n" + extract_dataframe_details(df, str(file_path))
                                description_path = description_files_dir / sheet_description_name
                                with open(description_path, 'w', encoding='utf-8') as f:
                                    f.write(sheet_details)
                                
                                # Update records
                                if i == 0:
                                    # Update the original record for first sheet
                                    file_record.parquet_file_name = sheet_parquet_name
                                    file_record.description_file_name = sheet_description_name
                                    file_record.original_sheet_name = sheet_name
                                else:
                                    # Create new records for additional sheets
                                    sheet_file_id = str(uuid.uuid4())
                                    sheet_record = FileRecord(
                                        file_id=sheet_file_id,
                                        file_name=f"{file_record.file_name}#{sheet_name}",
                                        file_path=file_record.file_path,
                                        collection_id=collection.id,
                                        indexed=True,
                                        parquet_file_name=sheet_parquet_name,
                                        description_file_name=sheet_description_name,
                                        original_sheet_name=sheet_name,
                                        parent_file_id=file_record.file_id
                                    )
                                    db.add(sheet_record)
                                
                                datasets_created += 1
                                excel_metadata["processed_sheets"].append(sheet_name)
                                
                            except Exception as sheet_error:
                                error_msg = f"Error processing sheet '{sheet_name}': {str(sheet_error)}"
                                errors.append(error_msg)
                        
                        # If no sheets were processed successfully
                        if datasets_created == 0:
                            raise ValueError("No sheets could be processed from Excel file")
                
                elif file_ext == '.csv':
                    df = read_csv_robust(file_path)
                    pl_df = pl.from_pandas(df)
                    
                    base_name = file_path.stem
                    parquet_filename = f"{base_name}.parquet"
                    description_filename = f"{base_name}_description.txt"
                    
                    parquet_path = parquet_files_dir / parquet_filename
                    pl_df.write_parquet(parquet_path)
                    
                    details = extract_dataframe_details(df, str(file_path))
                    description_path = description_files_dir / description_filename
                    with open(description_path, 'w', encoding='utf-8') as f:
                        f.write(details)
                    
                    file_record.parquet_file_name = parquet_filename
                    file_record.description_file_name = description_filename
                    datasets_created = 1
                else:
                    raise ValueError(f"Unsupported file format: {file_ext}")
                
                # Update file record with metadata
                file_record.indexed = True
                file_record.file_size = os.path.getsize(file_path)
                file_record.total_datasets_created = datasets_created
                file_record.excel_metadata = json.dumps(excel_metadata) if excel_metadata else None
                
                processed_files += 1
                
                # Update progress
                self.update_state(
                    state='PROGRESS',
                    meta={
                        'current': processed_files + skipped_files,
                        'total': len(files),
                        'processed': processed_files,
                        'skipped': skipped_files
                    }
                )
                
            except Exception as e:
                error_msg = f"Error processing {file_record.file_name}: {str(e)}"
                errors.append(error_msg)
                print(error_msg)  # Log the error
        
        # Update collection status
        if processed_files > 0 or skipped_files == len(files):
            collection.indexing_status = "COMPLETED"
            collection.indexing_completed_at = datetime.utcnow()
        else:
            collection.indexing_status = "PENDING"
        
        # Update task status
        if celery_task:
            celery_task.status = "SUCCESS"
            celery_task.completed_at = datetime.utcnow()
            celery_task.result = {
                "processed_files": processed_files,
                "skipped_files": skipped_files,
                "errors": errors,
                "total_files": len(files)
            }
        
        db.commit()
        
        result = {
            "status": "completed",
            "processed_files": processed_files,
            "skipped_files": skipped_files,
            "total_files": len(files),
            "errors": errors
        }
        
        return result
        
    except Exception as e:
        # Update task status on failure
        if celery_task:
            celery_task.status = "FAILURE"
            celery_task.error_message = str(e)
            celery_task.completed_at = datetime.utcnow()
            db.commit()
        
        # Update collection status
        if 'collection' in locals():
            collection.indexing_status = "PENDING"
            db.commit()
        
        raise e
    
    finally:
        db.close()

def get_task_status(task_id: str):
    """Get the status of a Celery task"""
    result = celery_app.AsyncResult(task_id)
    return {
        "task_id": task_id,
        "status": result.status,
        "result": result.result if result.ready() else None,
        "info": result.info
    }