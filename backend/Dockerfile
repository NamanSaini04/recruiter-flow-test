FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY assets/ ./assets/
RUN groupadd --gid 10001 recruiter \
    && useradd --uid 10001 --gid 10001 --no-create-home --no-log-init --shell /usr/sbin/nologin recruiter \
    && install -d -m 0700 -o recruiter -g recruiter /var/lib/recruiter

ENV DEMO_DB=/var/lib/recruiter/demo.sqlite3
ENV PYTHONDONTWRITEBYTECODE=1

USER 10001:10001
CMD ["sh","-c","exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-access-log"]
