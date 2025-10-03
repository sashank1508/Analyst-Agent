from pydantic_settings import BaseSettings
from typing import Optional
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql://analyst_user:analyst_password@localhost/analyst_db"
    
    # JWT Settings
    SECRET_KEY: str = "your-super-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    
    # Celery Settings
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/0"
    
    # File Settings
    MAX_FILE_SIZE: int = 100 * 1024 * 1024  # 100MB
    ALLOWED_EXTENSIONS: list = ['.xlsx', '.xls', '.csv']
    
    # Directories
    COLLECTIONS_DIR: str = "collections"
    
    # OpenAI/LLM Settings for Query Processing
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL_NAME: str = "gpt-4o-mini"
    LLM_MODEL: str = "gpt-4o-mini"
    LLM_TEMPERATURE: float = 0.1
    
    class Config:
        env_file = ".env"
        extra = "ignore"

settings = Settings()

# Override with environment variables if they exist
if os.getenv("OPENAI_API_KEY"):
    settings.OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

if os.getenv("OPENAI_MODEL_NAME"):
    settings.OPENAI_MODEL_NAME = os.getenv("OPENAI_MODEL_NAME")
    settings.LLM_MODEL = os.getenv("OPENAI_MODEL_NAME")