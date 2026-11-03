FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py smoke_test.py rag_test.py cloud_test.py folder_test.py ./

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
