FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV LOADOUT_HOST=0.0.0.0
ENV LOADOUT_PORT=5000

VOLUME /app/data
EXPOSE 5000

CMD ["python", "run.py"]
