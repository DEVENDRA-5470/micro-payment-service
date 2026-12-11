FROM python:3.12-slim

# Logs flush immediately (Cloud Logging sees them in real time);
# no .pyc files and no pip cache inside the image.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Non-root user: if the app is compromised, the attacker is not root inside the container
RUN useradd --system --uid 10001 --no-create-home appuser

# Dependencies first: this layer is cached until requirements.txt changes
COPY requirements.txt .
RUN pip install -r requirements.txt

# Only the application code - never .env, __pycache__, .git
COPY app ./app

USER 10001
EXPOSE 8006

# Shell form only to expand $PORT; 'exec' makes uvicorn PID 1 so it receives SIGTERM directly
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8006}"]