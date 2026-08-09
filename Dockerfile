FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN groupadd --system app && useradd --system --gid app --home-dir /app app

COPY pyproject.toml requirements.txt ./
COPY src ./src
RUN pip install --no-cache-dir . && chown -R app:app /app

USER app

CMD ["python", "-m", "wb_rnp.cli", "run"]

