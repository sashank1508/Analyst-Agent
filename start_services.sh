echo "🚀 Starting Data Analyst Backend Services..."

# Function to check if a service is running
check_service() {
    if pgrep -f "$1" > /dev/null; then
        echo "✅ $2 is already running"
        return 0
    else
        echo "❌ $2 is not running"
        return 1
    fi
}

# Start PostgreSQL and Redis (if using Docker)
if command -v docker-compose &> /dev/null; then
    echo "🐳 Starting PostgreSQL and Redis with Docker..."
    docker-compose up -d postgres redis
    sleep 5
fi

# Run database migrations
echo "🔄 Running database migrations..."
alembic upgrade head

# Start services in background
echo "🎯 Starting FastAPI application..."
uvicorn main:app --host 0.0.0.0 --port 8080 --reload &
APP_PID=$!

echo "👷 Starting Celery worker..."
celery -A celery_app worker --loglevel=info --concurrency=2 &
WORKER_PID=$!

echo "⏰ Starting Celery beat..."
celery -A celery_app beat --loglevel=info &
BEAT_PID=$!

echo "🌸 Starting Flower monitoring..."
celery -A celery_app flower --port=5555 &
FLOWER_PID=$!

# Save PIDs to file for cleanup
echo $APP_PID $WORKER_PID $BEAT_PID $FLOWER_PID > .service_pids

echo ""
echo "🎉 All services started!"
echo ""
echo "📊 Service URLs:"
echo "  📡 API (Swagger UI): http://localhost:8080"
echo "  🌸 Flower (Celery): http://localhost:5555"
echo ""
echo "📝 Service PIDs saved to .service_pids"
echo "🛑 To stop all services, run: ./stop_services.sh"
echo ""
echo "📋 To check logs:"
echo "  Main app: tail -f logs/app.log"
echo "  Celery: tail -f logs/celery.log"
