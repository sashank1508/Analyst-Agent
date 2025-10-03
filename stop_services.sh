# stop_services.sh - Stop all services

echo "🛑 Stopping Data Analyst Backend Services..."

# Read PIDs if file exists
if [ -f .service_pids ]; then
    read -r APP_PID WORKER_PID BEAT_PID FLOWER_PID < .service_pids
    
    echo "🔌 Stopping FastAPI application (PID: $APP_PID)..."
    kill -TERM $APP_PID 2>/dev/null || echo "  Process already stopped"
    
    echo "👷 Stopping Celery worker (PID: $WORKER_PID)..."
    kill -TERM $WORKER_PID 2>/dev/null || echo "  Process already stopped"
    
    echo "⏰ Stopping Celery beat (PID: $BEAT_PID)..."
    kill -TERM $BEAT_PID 2>/dev/null || echo "  Process already stopped"
    
    echo "🌸 Stopping Flower (PID: $FLOWER_PID)..."
    kill -TERM $FLOWER_PID 2>/dev/null || echo "  Process already stopped"
    
    rm -f .service_pids
else
    echo "📄 No PID file found. Attempting to stop by process name..."
    
    pkill -f "uvicorn main:app" || echo "  No FastAPI process found"
    pkill -f "celery.*worker" || echo "  No Celery worker found"
    pkill -f "celery.*beat" || echo "  No Celery beat found"
    pkill -f "celery.*flower" || echo "  No Flower process found"
fi

# Stop Docker services if using Docker Compose
if command -v docker-compose &> /dev/null; then
    echo "🐳 Stopping Docker services..."
    docker-compose down
fi

echo "✅ All services stopped!"
