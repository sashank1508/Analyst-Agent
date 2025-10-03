# Data Analyst API

A production-level backend system for intelligent data analysis with natural language querying capabilities. Upload Excel/CSV files, let the system index them, and query your data using plain English questions powered by LLM and LangGraph.

## Features

### Core Capabilities
- **Multi-format Support**: Upload Excel (.xlsx, .xls) and CSV files
- **Multi-sheet Excel Handling**: Automatically detects and processes multiple sheets in Excel files
- **Intelligent Indexing**: Converts files to optimized Parquet format with detailed metadata
- **Natural Language Queries**: Ask questions in plain English about your data
- **Multi-dataset Analysis**: Automatically selects and joins relevant datasets to answer complex queries
- **SQL Generation & Execution**: LLM generates and executes SQL queries with automatic error correction
- **User Authentication**: Secure JWT-based authentication system
- **Collection Management**: Organize files into logical collections
- **Asynchronous Processing**: Background task processing with Celery

### Technical Highlights
- **LangGraph Workflow**: Sophisticated multi-node workflow for query processing
- **Automatic Dataset Discovery**: Intelligently selects relevant datasets for each query
- **SQL Error Correction**: Up to 2 automatic correction attempts for failed queries
- **Multi-query Planning**: Breaks down complex queries into multiple SQL operations
- **Comprehensive Metadata**: Extracts detailed statistics, data types, and quality metrics

## Architecture

### System Components

```
┌─────────────────┐
│   FastAPI App   │ ← REST API endpoints
└────────┬────────┘
         │
    ┌────┴────┐
    │         │
┌───▼──┐  ┌──▼────┐
│ Auth │  │ Query │
│System│  │Process│
└──────┘  └───┬───┘
              │
      ┌───────┴────────┐
      │                │
  ┌───▼───┐      ┌────▼─────┐
  │Celery │      │LangGraph │
  │Worker │      │ Workflow │
  └───┬───┘      └────┬─────┘
      │               │
  ┌───▼────┐     ┌───▼────┐
  │ Redis  │     │ DuckDB │
  └────────┘     └────────┘
      │
  ┌───▼────────┐
  │PostgreSQL  │
  └────────────┘
```

### LangGraph Query Workflow

```
User Query
    ↓
[Discover Datasets] → Scans collection directory
    ↓
[Select Datasets] → LLM chooses relevant datasets
    ↓
[Plan SQL Queries] → LLM creates multi-query execution plan
    ↓
[Execute SQL] → Run current query
    ↓
[Error?] → Yes → [Correct SQL] → (retry)
    ↓ No
[More Queries?] → Yes → [Execute SQL] (next query)
    ↓ No
[Generate Answer] → LLM synthesizes comprehensive response
    ↓
Return to User
```

## Installation

### Prerequisites
- Python 3.9+
- PostgreSQL 12+
- Redis 6+
- OpenAI API Key
- Docker & Docker Compose (for containerized deployment)
- Make (optional, for using Makefile commands)

## Quick Start with Docker (Recommended)

### Step 1: Clone Repository
```bash
git clone https://github.com/sashank1508/Analyst-Agent.git
cd Analyst-Agent
```

### Step 2: Environment Configuration
Create a `.env` file in the project root:

```env
# Database Configuration
DATABASE_URL=postgresql://analyst_user:analyst_password@postgres:5432/analyst_db

# JWT Security
SECRET_KEY=your-super-secret-key-change-in-production
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30

# Celery Configuration
CELERY_BROKER_URL=redis://redis:6379/0
CELERY_RESULT_BACKEND=redis://redis:6379/0

# OpenAI Configuration (REQUIRED for query processing)
OPENAI_API_KEY=sk-your-openai-api-key-here
OPENAI_MODEL_NAME=gpt-4o-mini

# LLM Settings
LLM_MODEL=gpt-4o-mini
LLM_TEMPERATURE=0.1

# File Settings
MAX_FILE_SIZE=104857600
COLLECTIONS_DIR=collections
```

### Step 3: Build and Run with Docker
```bash
# Build Docker images
make docker-build
# OR
docker-compose build

# Start all services
make docker-up
# OR
docker-compose up -d

# View logs
make docker-logs
# OR
docker-compose logs -f
```

### Step 4: Access the Application
- API: http://localhost:8080
- Swagger UI: http://localhost:8080/
- Flower (Celery monitoring): http://localhost:5555

### Stop Services
```bash
make docker-down
# OR
docker-compose down
```

## Manual Installation (Without Docker)

### Step 1: Clone Repository
```bash
git clone https://github.com/sashank1508/Analyst-Agent.git
cd Analyst-Agent
```

### Step 2: Create Virtual Environment
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

### Step 3: Install Dependencies
```bash
make install
# OR
pip install -r requirements.txt
```

### Step 4: Environment Configuration
Create a `.env` file in the project root:

```env
# Database Configuration
DATABASE_URL=postgresql://analyst_user:analyst_password@localhost/analyst_db

# JWT Security
SECRET_KEY=your-super-secret-key-change-in-production
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30

# Celery Configuration
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/0

# OpenAI Configuration (REQUIRED for query processing)
OPENAI_API_KEY=sk-your-openai-api-key-here
OPENAI_MODEL_NAME=gpt-4o-mini

# LLM Settings
LLM_MODEL=gpt-4o-mini
LLM_TEMPERATURE=0.1

# File Settings
MAX_FILE_SIZE=104857600
COLLECTIONS_DIR=collections
```

### Step 5: Database Setup
```bash
# Create PostgreSQL database
createdb analyst_db

# Create user and grant permissions
psql -d analyst_db -c "CREATE USER analyst_user WITH PASSWORD 'analyst_password';"
psql -d analyst_db -c "GRANT ALL PRIVILEGES ON DATABASE analyst_db TO analyst_user;"

# Run migrations (if using Alembic)
make migrate
# OR
alembic upgrade head
```

### Step 6: Start Services

**Terminal 1 - Redis**
```bash
redis-server
```

**Terminal 2 - Celery Worker**
```bash
make worker
# OR
celery -A celery_app.celery_app worker -Q indexing --loglevel=info --concurrency=2
```

**Terminal 3 - Celery Beat (Optional - for scheduled tasks)**
```bash
make beat
# OR
celery -A celery_app.celery_app beat --loglevel=info
```

**Terminal 4 - Flower (Optional - for monitoring)**
```bash
make flower
# OR
celery -A celery_app.celery_app flower --port=5555
```

**Terminal 5 - FastAPI Application**
```bash
make dev
# OR
uvicorn main:app --host 0.0.0.0 --port 8080 --reload
```

## Makefile Commands

The project includes a Makefile for convenient command execution:

| Command | Description |
|---------|-------------|
| `make install` | Install Python dependencies |
| `make dev` | Run FastAPI app in development mode with auto-reload |
| `make worker` | Start Celery worker with 2 concurrent processes |
| `make beat` | Start Celery beat scheduler |
| `make flower` | Start Flower monitoring dashboard on port 5555 |
| `make docker-build` | Build Docker containers |
| `make docker-up` | Start all Docker services in detached mode |
| `make docker-down` | Stop and remove Docker containers |
| `make docker-logs` | View Docker container logs |
| `make migrate` | Run Alembic database migrations |
| `make test` | Run pytest test suite |
| `make clean` | Remove Python cache files and build artifacts |

## Usage Guide

### 1. Register User
```bash
curl -X POST "http://localhost:8080/auth/register" \
  -H "Content-Type: application/json" \
  -d '{
    "username": "analyst",
    "email": "analyst@example.com",
    "password": "securepassword"
  }'
```

### 2. Login
```bash
curl -X POST "http://localhost:8080/auth/login" \
  -H "Content-Type: application/json" \
  -d '{
    "username": "analyst",
    "password": "securepassword"
  }'
```

Response:
```json
{
  "access_token": "eyJhbGc...",
  "token_type": "bearer"
}
```

### 3. Create Collection
```bash
curl -X POST "http://localhost:8080/collections" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "collection_name": "sales_data"
  }'
```

### 4. Upload Files

**Single File**
```bash
curl -X POST "http://localhost:8080/collections/{collection_id}/files" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F "file=@data.xlsx"
```

**Multiple Files**
```bash
curl -X POST "http://localhost:8080/collections/{collection_id}/files/bulk" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F "files=@data1.xlsx" \
  -F "files=@data2.csv" \
  -F "files=@data3.xlsx"
```

### 5. Start Indexing
```bash
curl -X POST "http://localhost:8080/collections/{collection_id}/start-indexing" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

### 6. Check Indexing Status
```bash
curl -X GET "http://localhost:8080/collections/{collection_id}/indexing-status" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

### 7. Query Your Data
```bash
curl -X POST "http://localhost:8080/collections/{collection_id}/query" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "What are the top 5 products by revenue?"
  }'
```

Response:
```json
{
  "query": "What are the top 5 products by revenue?",
  "answer": "Based on the analysis of your sales data...",
  "collection_name": "sales_data",
  "datasets_used": 2,
  "processing_time_seconds": 3.45,
  "timestamp": "2025-10-03T10:30:00Z"
}
```

## API Documentation

Once the application is running, visit:
- **Swagger UI**: http://localhost:8080/
- **ReDoc**: http://localhost:8080/redoc

## Directory Structure

```
data-analyst-api/
├── main.py                 # FastAPI application
├── query_processor.py      # LangGraph query processing workflow
├── celery_app.py          # Celery tasks for indexing
├── models.py              # SQLAlchemy models
├── schemas.py             # Pydantic schemas
├── database.py            # Database configuration
├── config.py              # Settings and configuration
├── markdown_text_clean.py # Text cleaning utilities
├── Makefile               # Command shortcuts
├── docker-compose.yml     # Docker services configuration
├── Dockerfile             # Application container image
├── .env                   # Environment variables
├── requirements.txt       # Python dependencies
└── collections/           # Data storage (created automatically)
    └── {collection_name}/
        ├── uploaded_files/      # Original files
        ├── parquet_files/       # Converted Parquet files
        └── description_files/   # Metadata and descriptions
```

## Docker Architecture

The Docker setup includes the following services:

### Services Overview

```
┌─────────────────────────────────────────────┐
│           Docker Compose Services            │
├─────────────────────────────────────────────┤
│                                             │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐ │
│  │ FastAPI  │  │  Celery  │  │  Flower  │ │
│  │   App    │  │  Worker  │  │ Monitor  │ │
│  │  :8080   │  │          │  │  :5555   │ │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘ │
│       │             │             │        │
│  ┌────┴─────────────┴─────────────┴─────┐ │
│  │                                       │ │
│  │  ┌──────────┐        ┌──────────┐    │ │
│  │  │PostgreSQL│        │  Redis   │    │ │
│  │  │  :5432   │        │  :6379   │    │ │
│  │  └──────────┘        └──────────┘    │ │
│  │                                       │ │
│  └───────────────────────────────────────┘ │
│                                             │
└─────────────────────────────────────────────┘
```

### Service Details

| Service | Port | Description |
|---------|------|-------------|
| **api** | 8080 | FastAPI application server |
| **celery_worker** | - | Background task processor for file indexing |
| **celery_beat** | - | Scheduler for periodic tasks (optional) |
| **flower** | 5555 | Web-based Celery monitoring tool |
| **postgres** | 5432 | PostgreSQL database |
| **redis** | 6379 | Message broker and cache |

### Docker Compose Configuration

```yaml
# Example docker-compose.yml structure
version: '3.8'

services:
  postgres:
    image: postgres:15
    environment:
      - POSTGRES_DB=analyst_db
      - POSTGRES_USER=analyst_user
      - POSTGRES_PASSWORD=analyst_password
    ports:
      - "5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data

  redis:
    image: redis:7
    ports:
      - "6379:6379"
    volumes:
      - redis_data:/data

  api:
    build: .
    ports:
      - "8080:8080"
    depends_on:
      - postgres
      - redis
    environment:
      - DATABASE_URL=postgresql://analyst_user:analyst_password@postgres:5432/analyst_db
      - CELERY_BROKER_URL=redis://redis:6379/0
      - CELERY_RESULT_BACKEND=redis://redis:6379/0
    volumes:
      - ./collections:/app/collections
    command: uvicorn main:app --host 0.0.0.0 --port 8080

  celery_worker:
    build: .
    depends_on:
      - postgres
      - redis
    environment:
      - DATABASE_URL=postgresql://analyst_user:analyst_password@postgres:5432/analyst_db
      - CELERY_BROKER_URL=redis://redis:6379/0
      - CELERY_RESULT_BACKEND=redis://redis:6379/0
    volumes:
      - ./collections:/app/collections
    command: celery -A celery_app.celery_app worker -Q indexing --loglevel=info --concurrency=2

  flower:
    build: .
    ports:
      - "5555:5555"
    depends_on:
      - redis
    environment:
      - CELERY_BROKER_URL=redis://redis:6379/0
      - CELERY_RESULT_BACKEND=redis://redis:6379/0
    command: celery -A celery_app.celery_app flower --port=5555

volumes:
  postgres_data:
  redis_data:
```

### Docker Volume Management

Docker volumes persist data across container restarts:

- **postgres_data**: Database files
- **redis_data**: Redis persistence
- **./collections**: Mounted directory for uploaded files and processed data

### Accessing Services in Docker

Once running, access:

```bash
# API
curl http://localhost:8080/health

# Swagger UI
open http://localhost:8080

# Flower Dashboard
open http://localhost:5555

# View logs for specific service
docker-compose logs -f api
docker-compose logs -f celery_worker
docker-compose logs -f postgres

# Execute commands in containers
docker-compose exec api bash
docker-compose exec postgres psql -U analyst_user -d analyst_db

# Restart specific service
docker-compose restart api
docker-compose restart celery_worker
```

### Docker Development Workflow

```bash
# Initial setup
make docker-build
make docker-up

# Check all services are running
docker-compose ps

# View aggregated logs
make docker-logs

# Make code changes (with volume mounting, changes reflect automatically)

# Rebuild after dependency changes
make docker-build
make docker-up

# Clean up
make docker-down

# Complete cleanup (removes volumes)
docker-compose down -v
```

## Query Processing Workflow

### Node 1: Discover Datasets
- Scans `parquet_files` and `description_files` directories
- Loads metadata including schema, row counts, and sample data
- Builds comprehensive dataset catalog

### Node 2: Select Datasets
- LLM analyzes user query against available datasets
- Selects relevant datasets (up to 3 for performance)
- Determines if multi-dataset joins are needed
- Provides reasoning for selections

### Node 3: Plan SQL Queries
- Creates execution plan with multiple queries if beneficial
- Breaks complex analysis into logical steps
- Maximum 4 queries per request for performance
- Each query has a specific purpose

### Node 4: Execute SQL
- Runs SQL query using DuckDB
- Converts results to structured format
- Captures execution errors for correction

### Node 5: Correct SQL (if needed)
- Up to 2 automatic correction attempts
- Uses detailed schema information
- Fixes common issues (column names, table paths, syntax)
- Updates query with corrections

### Node 6: Decide Next Query
- Checks if more queries are planned
- Moves to next query or proceeds to answer generation

### Node 7: Generate Answer
- Synthesizes results from all executed queries
- Provides comprehensive natural language response
- References specific datasets and query results
- Includes context about data sources

## Query Examples

### Simple Queries
```json
{
  "query": "How many rows are in each dataset?"
}

{
  "query": "What are the column names in the sales dataset?"
}

{
  "query": "Show me the first 10 records"
}
```

### Analytical Queries
```json
{
  "query": "What is the average order value by customer segment?"
}

{
  "query": "Which products have declining sales trends?"
}

{
  "query": "Calculate year-over-year growth rates"
}
```

### Multi-dataset Queries
```json
{
  "query": "Join customer data with sales data and show top customers by revenue"
}

{
  "query": "Compare performance metrics across different sheets"
}
```

## Troubleshooting

### Common Issues

**1. OpenAI API Key Error**
```
Error: OpenAI API key not configured
Solution: Ensure OPENAI_API_KEY is set in .env file
```

**2. Collection Not Found**
```
Error: Collection directory not found on filesystem
Solution: Verify collection exists and indexing completed successfully
```

**3. SQL Execution Errors**
```
Error: Column "X" not found
Solution: System will automatically attempt correction. Check column names in description files.
```

**4. Indexing Stuck**
```
Status: PROCESSING for extended period
Solution: Check Celery worker logs, restart worker if needed
```

### Docker-Specific Issues

**1. Port Already in Use**
```bash
Error: Bind for 0.0.0.0:8080 failed: port is already allocated

Solution:
# Find and kill process using the port
lsof -ti:8080 | xargs kill -9

# Or change port in docker-compose.yml
ports:
  - "8081:8080"  # Use 8081 instead
```

**2. Database Connection Refused**
```bash
Error: could not connect to server: Connection refused

Solution:
# Check if postgres container is running
docker-compose ps

# View postgres logs
docker-compose logs postgres

# Restart postgres
docker-compose restart postgres

# Ensure DATABASE_URL uses correct hostname
DATABASE_URL=postgresql://analyst_user:analyst_password@postgres:5432/analyst_db
# Note: Use 'postgres' not 'localhost' in Docker
```

**3. Volume Permission Issues**
```bash
Error: Permission denied when writing to /app/collections

Solution:
# On Linux, fix permissions
sudo chown -R $USER:$USER ./collections

# Or run with appropriate user in docker-compose.yml
services:
  api:
    user: "${UID}:${GID}"
```

**4. Container Keeps Restarting**
```bash
# Check logs for specific error
docker-compose logs -f api

# Common causes:
# - Missing .env file
# - Database not ready yet
# - Syntax error in code

# Solution: Add health checks and depends_on conditions
```

**5. Celery Worker Not Processing Tasks**
```bash
# Check if worker is running
docker-compose ps celery_worker

# View worker logs
docker-compose logs -f celery_worker

# Check Redis connection
docker-compose exec redis redis-cli ping
# Should return: PONG

# Restart worker
docker-compose restart celery_worker
```

**6. Collections Directory Not Persisting**
```bash
# Ensure volume is mounted in docker-compose.yml
volumes:
  - ./collections:/app/collections

# Create directory before starting
mkdir -p collections

# Check volume mounts
docker-compose exec api ls -la /app/collections
```

**7. Out of Memory Errors**
```bash
# Increase Docker memory limit (Docker Desktop)
# Settings > Resources > Memory > Increase to 4GB+

# Or limit Celery concurrency
command: celery -A celery_app.celery_app worker -Q indexing --concurrency=1
```

**8. Network Issues Between Containers**
```bash
# Verify containers are on same network
docker network ls
docker network inspect data-analyst-api_default

# Test connectivity
docker-compose exec api ping postgres
docker-compose exec api ping redis

# Solution: Ensure all services in same docker-compose.yml
```

### Useful Docker Commands

```bash
# View all containers (including stopped)
docker-compose ps -a

# Remove all stopped containers and volumes
docker-compose down -v

# Rebuild without cache
docker-compose build --no-cache

# View resource usage
docker stats

# Access container shell
docker-compose exec api bash
docker-compose exec postgres psql -U analyst_user -d analyst_db

# Copy files from container
docker-compose cp api:/app/collections ./backup_collections

# View specific container logs with timestamps
docker-compose logs -f --timestamps api

# Follow logs from multiple services
docker-compose logs -f api celery_worker

# Restart all services
docker-compose restart

# Scale workers (if configured)
docker-compose up -d --scale celery_worker=3
```

### Debug Endpoint
Use the debug endpoint to inspect collection state:
```bash
curl -X GET "http://localhost:8080/collections/{collection_id}/debug" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

## Performance Considerations

- **File Size**: Optimized for files up to 100MB
- **Query Complexity**: Up to 4 SQL queries per request
- **Dataset Limit**: Selects up to 3 datasets per query for performance
- **Correction Attempts**: Maximum 2 SQL correction attempts
- **Concurrent Users**: Supports multiple simultaneous users with separate collections
- **Celery Concurrency**: Default 2 workers; adjust based on CPU cores
- **Memory Usage**: DuckDB operates in-memory; monitor for large datasets

## Production Deployment

### Environment Preparation

**1. Security Configuration**
```env
# Generate strong secret key
SECRET_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(32))")

# Use production-grade passwords
DATABASE_URL=postgresql://prod_user:STRONG_PASSWORD@postgres:5432/analyst_prod_db

# Restrict CORS origins (in main.py)
allow_origins=["https://yourdomain.com"]
```

**2. Docker Production Setup**
```yaml
# docker-compose.prod.yml
version: '3.8'

services:
  api:
    restart: always
    environment:
      - DEBUG=False
    deploy:
      resources:
        limits:
          cpus: '2'
          memory: 4G
        reservations:
          cpus: '1'
          memory: 2G

  celery_worker:
    restart: always
    deploy:
      replicas: 3  # Scale based on workload
      resources:
        limits:
          memory: 2G

  postgres:
    restart: always
    volumes:
      - postgres_data:/var/lib/postgresql/data
      - ./backups:/backups  # For database backups

  redis:
    restart: always
    command: redis-server --appendonly yes --requirepass YOUR_REDIS_PASSWORD
```

**3. Health Monitoring**
```bash
# Set up monitoring endpoints
curl http://localhost:8080/health

# Monitor Celery with Flower
open http://localhost:5555

# Database health
docker-compose exec postgres pg_isready -U analyst_user
```

**4. Backup Strategy**
```bash
# Database backup script
docker-compose exec postgres pg_dump -U analyst_user analyst_db > backup_$(date +%Y%m%d).sql

# Collections backup
tar -czf collections_backup_$(date +%Y%m%d).tar.gz collections/

# Automated daily backups (add to crontab)
0 2 * * * /path/to/backup_script.sh
```

**5. SSL/TLS Configuration**
```bash
# Use reverse proxy (Nginx/Traefik) for HTTPS
# Example Nginx configuration
server {
    listen 443 ssl;
    server_name api.yourdomain.com;
    
    ssl_certificate /etc/nginx/ssl/cert.pem;
    ssl_certificate_key /etc/nginx/ssl/key.pem;
    
    location / {
        proxy_pass http://localhost:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

**6. Logging Configuration**
```python
# Enhanced logging for production
import logging
from logging.handlers import RotatingFileHandler

handler = RotatingFileHandler(
    'logs/app.log', 
    maxBytes=10000000,  # 10MB
    backupCount=5
)
handler.setFormatter(logging.Formatter(
    '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
))
logger.addHandler(handler)
```

**7. Performance Optimization**
```bash
# Use production ASGI server (Gunicorn + Uvicorn)
pip install gunicorn

# Run with multiple workers
gunicorn main:app \
  --workers 4 \
  --worker-class uvicorn.workers.UvicornWorker \
  --bind 0.0.0.0:8080 \
  --timeout 120 \
  --access-logfile - \
  --error-logfile -

# Scale Celery workers
docker-compose up -d --scale celery_worker=5
```

**8. Monitoring and Alerts**
```bash
# Install monitoring tools
pip install prometheus-client
pip install sentry-sdk

# Add to main.py
import sentry_sdk
sentry_sdk.init(
    dsn="YOUR_SENTRY_DSN",
    traces_sample_rate=1.0,
)
```

### Cloud Deployment Options

**AWS ECS/Fargate**
```bash
# Build and push to ECR
docker tag data-analyst-api:latest <account-id>.dkr.ecr.region.amazonaws.com/data-analyst-api:latest
docker push <account-id>.dkr.ecr.region.amazonaws.com/data-analyst-api:latest

# Deploy using ECS task definitions
# Use RDS for PostgreSQL and ElastiCache for Redis
```

**Google Cloud Run**
```bash
# Build and deploy
gcloud builds submit --tag gcr.io/PROJECT-ID/data-analyst-api
gcloud run deploy data-analyst-api --image gcr.io/PROJECT-ID/data-analyst-api --platform managed
```

**Azure Container Instances**
```bash
# Push to Azure Container Registry
az acr build --registry myregistry --image data-analyst-api:latest .
az container create --resource-group mygroup --name data-analyst-api --image myregistry.azurecr.io/data-analyst-api:latest
```

**Kubernetes (K8s)**
```yaml
# deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: data-analyst-api
spec:
  replicas: 3
  selector:
    matchLabels:
      app: data-analyst-api
  template:
    metadata:
      labels:
        app: data-analyst-api
    spec:
      containers:
      - name: api
        image: data-analyst-api:latest
        ports:
        - containerPort: 8080
        env:
        - name: DATABASE_URL
          valueFrom:
            secretKeyRef:
              name: db-secret
              key: url
```

### Maintenance Tasks

```bash
# Regular cleanup of old collections (example script)
find collections/ -mtime +30 -type d -exec rm -rf {} \;

# Database vacuum (PostgreSQL optimization)
docker-compose exec postgres vacuumdb -U analyst_user -d analyst_db -z

# Redis memory cleanup
docker-compose exec redis redis-cli FLUSHDB

# Check disk space
df -h
docker system df

# Prune unused Docker resources
docker system prune -a --volumes
```

## Security Features

- JWT-based authentication
- User-isolated collections
- Password hashing with bcrypt
- CORS protection
- Input validation and sanitization

## Technology Stack

- **FastAPI**: High-performance web framework
- **LangGraph**: Workflow orchestration
- **LangChain**: LLM integration
- **OpenAI**: Natural language processing
- **DuckDB**: In-process SQL analytics
- **Polars**: High-performance data processing
- **Celery**: Asynchronous task processing
- **Redis**: Message broker and caching
- **PostgreSQL**: Primary database
- **SQLAlchemy**: ORM
- **Pydantic**: Data validation

## Contributing

Contributions are welcome! Areas for improvement:
- Additional file format support (JSON, XML, etc.)
- Advanced visualization generation
- Query result caching
- Real-time query progress updates
- Multi-language support

## License

None

## Support

For issues and questions:
- Check the API documentation at http://localhost:8080/
- Review logs in console output
- Use the `/debug` endpoint for troubleshooting
- Check Celery worker logs for indexing issues

## Changelog

### Version 1.0.0
- Initial release
- Multi-dataset query processing
- LangGraph workflow integration
- Excel multi-sheet support
- Automatic SQL error correction
- JWT authentication
- Celery background processing