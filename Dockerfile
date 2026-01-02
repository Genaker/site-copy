FROM python:3.11-slim

# Install Node.js and npm for Wrangler CLI
RUN apt-get update && apt-get install -y \
    curl \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install Wrangler globally
RUN npm install -g wrangler

# Set working directory
WORKDIR /app

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files
COPY copy_tool.py .
COPY processors/ ./processors/

# Make script executable
RUN chmod +x copy_tool.py

# Default command
CMD ["python", "copy_tool.py"]




