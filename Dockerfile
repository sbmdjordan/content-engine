# Render deploy. An always-on container (not serverless) - LLM/scraping calls here
# can run several minutes, same reasoning as the Meta Ads tool's backend.
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Render provides $PORT at runtime. gunicorn with a generous timeout so long
# LLM/YouTube calls don't get killed mid-request (Flask's own threaded=True
# is dev-only - gunicorn's threads flag is the production equivalent).
CMD gunicorn -w 1 --threads 4 --timeout 900 -b 0.0.0.0:$PORT wsgi:app
