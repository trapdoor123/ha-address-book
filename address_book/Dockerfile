# The Supervisor passes BUILD_FROM, but this add-on uses the official Python
# image so that every dependency installs from prebuilt wheels.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY addressbook /app/addressbook

EXPOSE 8099
CMD ["python", "-m", "uvicorn", "addressbook.main:app", "--host", "0.0.0.0", "--port", "8099"]
