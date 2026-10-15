bind = "0.0.0.0:8000"
workers = 1
threads = 16
worker_class = "gthread"
timeout = 120
accesslog = "-"
errorlog = "-"


def post_worker_init(worker):
    from app import app
    from mapgarage import start_reconciler

    start_reconciler(app)
