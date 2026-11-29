FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Dependencies only, so this layer is reused until these files change.
COPY pyproject.toml constraints.txt ./
RUN pip install --no-cache-dir -c constraints.txt .

# The app runs from /app; it is not installed a second time into site-packages.
COPY . .

# docker-compose.prod.yml runs as this user. Local compose still runs as root so
# that existing local upload volumes keep working.
RUN useradd --system --uid 10001 --no-create-home app \
    && mkdir -p uploads && chown -R app:app /app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
