FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 13011 --create-home educator && install -d -o educator -g educator -m 700 /app/data
COPY --chown=educator:educator . .
USER educator
CMD ["python", "start.py", "--serve"]
