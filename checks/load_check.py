"""Пятиминутная проверка ТЗ на отдельной SQLite и HTTP-сервере."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import cycle
from math import ceil
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor
from uuid import uuid4

from werkzeug.serving import WSGIRequestHandler, make_server

from app import create_app
from app.db import db
from app.demo import seed_demo


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def visit(base, deadline):
    opener = build_opener(HTTPCookieProcessor())
    with opener.open(base + "/obrashchenie/vopros/", timeout=8) as response:
        csrf = re.search(rb'name="csrf" value="([^"]+)"', response.read())[1].decode()
    samples = []
    for path in cycle(("/pokazat-vsekh?sex=%D0%9A%D0%BE%D1%82", "/pitomtsy/1", "/obrashchenie/vopros/")):
        started = monotonic()
        if started >= deadline:
            return samples
        data = None
        if path.startswith("/obrashchenie"):
            data = urlencode(dict(csrf=csrf, ticket=uuid4().hex, name="Test", contact="load@example.test", message="Demo")).encode()
        with opener.open(base + path, data=data, timeout=8) as response:
            response.read()
            assert response.status == 200
        samples.append(monotonic() - started)
        sleep(max(0, 1 + started - monotonic()))
    return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=300)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        root = Path(folder)
        app = create_app({"DATABASE": root / "load.sqlite", "UPLOADS": root / "uploads", "TESTING": True})
        with app.app_context():
            seed_demo()
            with db():
                db().executemany("""
                    INSERT INTO cats (name, sex, birth_date, status_id, publication_id)
                    VALUES (?, 'Кот', '2022-01-01', 1, 2)
                """, ((f"Test cat {number}",) for number in range(990)))
        server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=QuietHandler)
        serving = Thread(target=server.serve_forever)
        serving.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            with ThreadPoolExecutor(max_workers=20) as pool:
                deadline = monotonic() + args.seconds
                jobs = [pool.submit(visit, base, deadline) for _ in range(20)]
                samples = sorted(sample for job in jobs for sample in job.result())
            p95 = samples[ceil(len(samples) * .95) - 1]
            print(f"{args.seconds}s, 1000 cats, 20 clients, {len(samples)} scenarios, p95={p95:.3f}s, max={samples[-1]:.3f}s")
            assert p95 <= 3
        finally:
            server.shutdown()
            server.server_close()
            serving.join()


if __name__ == "__main__":
    main()

