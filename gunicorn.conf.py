"""Gunicorn settings: gunicorn main.wsgi:application -c gunicorn.conf.py"""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"

# Processes x threads. Raise WEB_CONCURRENCY on Railway if the plan has spare memory.
workers = int(os.environ.get("WEB_CONCURRENCY", "3"))
worker_class = "gthread"
threads = 2

timeout = 30
graceful_timeout = 30

# Restart each worker after about 1000 requests, so slow memory growth can't build up
max_requests = 1000
max_requests_jitter = 100
