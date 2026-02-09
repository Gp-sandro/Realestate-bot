FROM python:3.11-slim

# Prevent Python from writing .pyc files and enable unbuffered output for logging
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first (cached layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY directives/ directives/
COPY execution/ execution/

# Create .tmp directory for runtime data
RUN mkdir -p .tmp

# Run the bot
CMD ["python", "execution/telegram_bot.py"]
