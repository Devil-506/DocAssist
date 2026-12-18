FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8080

# Port is fixed to 8080 inside the container; map it to whatever host port
# you want (docker-compose.yml maps it to 8000 by default).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
