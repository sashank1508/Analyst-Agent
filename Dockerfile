FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Create collections directory
RUN mkdir -p collections

# Expose port
EXPOSE 8080

# Default command
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]

# init.sql (for database initialization)
-- Create database if it doesn't exist
CREATE DATABASE IF NOT EXISTS analyst_db;

-- Create user if it doesn't exist
DO
$do$
BEGIN
IF NOT EXISTS (
SELECT FROM pg_catalog.pg_roles
WHERE  rolname = 'analyst_user') THEN

CREATE USER analyst_user WITH PASSWORD 'analyst_password';
END IF;
END
$do$;

-- Grant permissions
GRANT ALL PRIVILEGES ON DATABASE analyst_db TO analyst_user;
