set -e

echo "🚀 Setting up Data Analyst Backend..."

# Create .env file if it doesn't exist
if [ ! -f .env ]; then
    echo "📝 Creating .env file..."
    cat > .env << EOF
DATABASE_URL=postgresql://analyst_user:analyst_password@localhost/analyst_db
SECRET_KEY=$(openssl rand -hex 32)
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/0
ACCESS_TOKEN_EXPIRE_MINUTES=30
MAX_FILE_SIZE=104857600
EOF
    echo "✅ .env file created with secure secret key"
fi

# Create necessary directories
echo "📁 Creating directories..."
mkdir -p collections
mkdir -p alembic/versions
mkdir -p logs

# Install Python dependencies
echo "📦 Installing Python dependencies..."
pip install -r requirements.txt

# Initialize Alembic (if not already initialized)
if [ ! -d "alembic/versions" ] || [ -z "$(ls -A alembic/versions)" ]; then
    echo "🔄 Initializing database migrations..."
    alembic revision --autogenerate -m "Initial migration"
fi

# Check if Docker is available
if command -v docker &> /dev/null && command -v docker-compose &> /dev/null; then
    echo "🐳 Docker detected. Starting services with Docker Compose..."
    docker-compose up -d postgres redis
    
    # Wait for services to be ready
    echo "⏳ Waiting for database to be ready..."
    sleep 10
    
    # Run migrations
    echo "🔄 Running database migrations..."
    alembic upgrade head
    
    echo "✅ Services started with Docker!"
    echo "🌐 You can start the application with: make dev"
    echo "👀 Access Swagger UI at: http://localhost:8080"
    echo "🌸 Access Flower (Celery monitoring) at: http://localhost:5555"
    
else
    echo "⚠️  Docker not found. Please install PostgreSQL and Redis manually."
    echo "📖 Database URL: postgresql://analyst_user:analyst_password@localhost/analyst_db"
    echo "📖 Redis URL: redis://localhost:6379/0"
    echo ""
    echo "After setting up PostgreSQL and Redis, run:"
    echo "  alembic upgrade head"
    echo "  make dev"
fi

echo ""
echo "🎉 Setup complete!"
echo ""
echo "📚 Next steps:"
echo "  1. Start the main application: make dev"
echo "  2. In another terminal, start Celery worker: make worker"
echo "  3. In another terminal, start Celery beat: make beat"
echo "  4. Optionally, start Flower monitoring: make flower"
echo ""
echo "🔧 Or use Docker Compose for everything:"
echo "  docker-compose up"
