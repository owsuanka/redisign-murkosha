import io
import re
import shutil
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from werkzeug.security import generate_password_hash

from app import create_app
from app.db import db
from app.demo import seed_demo


class SiteFlows(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app = create_app({
            "TESTING": True, "DATABASE": self.root / "source.sqlite", "UPLOADS": self.root / "uploads",
        })
        self.client = self.app.test_client()
        self.password = uuid4().hex
        with self.app.app_context():
            seed_demo()
            with db():
                for login, role in (("editor", 1), ("admin", 2)):
                    db().execute("INSERT INTO users (role_id, username, name, password_hash) VALUES (?, ?, ?, ?)",
                                 (role, login, login, generate_password_hash(self.password)))

    def form(self, url, data, client=None):
        client = client or self.client
        with client.session_transaction() as session:
            token = session["csrf"]
        return client.post(url, data={"csrf": token, **data})

    def login(self, username="editor"):
        self.client.get("/login/")
        self.assertEqual(self.form("/login/", {"username": username, "password": self.password}).status_code, 303)
        self.assertEqual(self.client.get("/staff/").status_code, 200)

    def test_public_pages_and_filters(self):
        for path in ("/", "/pokazat-vsekh", "/kotyata", "/pitomtsy/1", "/laskovie-koshki-i-kotyata/kompis",
                     "/novosti", "/istorii", "/kontakty", "/o-priyute", "/komanda-murkoshi",
                     "/otzyvy", "/faq", "/kak-pomoch", "/kak-eto-proiskhodit", "/nashi-stati",
                     "/novosti/ocharovashka-smeshinka-doma",
                     "/sitemap.xml", "/robots.txt", "/media/ginger.webp"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                response.close()
        attributes = {"q": "тИ", "sex": "Кот", "children": "1", "animals": "1", "age": "adult"}
        html = self.client.get("/pokazat-vsekh", query_string=attributes).get_data(as_text=True)
        self.assertIn("Тиша", html)
        self.assertNotIn("Карточка питомца Персик", html)
        response = self.client.get("/pokazat-vsekh?q=123").get_data(as_text=True)
        self.assertIn("Подходящих питомцев пока нет", response)
        self.assertIn("Страница 2 из 2", self.client.get("/pokazat-vsekh?page=2").get_data(as_text=True))
        self.assertNotIn("/login/", self.client.get("/").get_data(as_text=True))

    def test_idempotent_request_and_validation(self):
        url = "/obrashchenie/znakomstvo/1/"
        page = self.client.get(url).get_data(as_text=True)
        ticket = re.search(r'name="ticket" value="([^"]+)"', page)[1]
        data = {"ticket": ticket, "name": "", "contact": "sample@example.test", "message": "Тест"}
        invalid = self.form(url, data)
        self.assertEqual(invalid.status_code, 422)
        self.assertIn("Заполните поле «Имя»", invalid.get_data(as_text=True))
        data["name"] = "Тест"
        with self.client.session_transaction() as session:
            token = session["csrf"]
        cookie = self.client.get_cookie("session").value

        def submit(_):
            with self.app.test_client() as client:
                client.set_cookie("session", cookie)
                return client.post(url, data={"csrf": token, **data}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(submit, range(2))), [303, 303])
        with self.app.app_context():
            self.assertEqual(db().execute("SELECT count(*) FROM requests").fetchone()[0], 1)
            with db():
                db().execute("UPDATE cats SET status_id = 3 WHERE id = 1")
        self.assertEqual(self.form(url, data).status_code, 303)
        self.assertEqual(self.form(url, {**data, "ticket": uuid4().hex}).status_code, 422)
        self.assertEqual(self.client.post(url, data=data).status_code, 400)

    def test_roles_and_passwords(self):
        self.assertEqual(self.client.get("/staff/requests/").status_code, 302)
        self.login()
        self.assertEqual(self.client.get("/staff/users/").status_code, 403)
        self.assertEqual(self.client.get("/staff/settings/").status_code, 403)
        self.assertEqual(self.form("/staff/logout/", {}).status_code, 303)
        self.login("admin")
        self.assertEqual(self.client.get("/staff/users/").status_code, 200)
        data = {"username": "colleague", "name": "Тест", "role_id": "1", "active": "1", "password": self.password}
        self.assertEqual(self.form("/staff/users/new/", data).status_code, 303)
        with self.app.app_context():
            value = db().execute("SELECT password_hash FROM users WHERE username = 'colleague'").fetchone()[0]
            self.assertNotEqual(value, self.password)
            self.assertTrue(value.startswith("scrypt:"))

    def test_status_history_publication_and_dependencies(self):
        self.client.get("/obrashchenie/znakomstvo/1/")
        created = self.form("/obrashchenie/znakomstvo/1/", {
            "ticket": uuid4().hex, "name": "Тест", "contact": "sample@example.test", "message": "Тест",
        })
        self.assertEqual(created.status_code, 303)
        self.login()
        self.assertEqual(self.form("/staff/requests/1/", {"status_id": "2", "internal_note": "Внутренний текст"}).status_code, 303)
        self.assertIn("Внутренний текст", self.client.get("/staff/requests/1/").get_data(as_text=True))
        cat_data = {"name": "Персик", "status_id": "3", "publication_id": "2"}
        self.assertEqual(self.form("/staff/cats/1/", cat_data).status_code, 422)
        self.assertEqual(self.form("/staff/cats/1/", {**cat_data, "reviewed": "1"}).status_code, 303)
        self.assertIn("Дома", self.client.get("/pitomtsy/1").get_data(as_text=True))
        self.assertNotIn("Внутренний текст", self.client.get("/pitomtsy/1").get_data(as_text=True))
        self.assertEqual(self.form("/staff/cats/1/delete/", {}).status_code, 303)
        self.assertEqual(self.form("/staff/cats/1/", {**cat_data, "publication_id": "1"}).status_code, 303)
        self.assertEqual(self.client.get("/pitomtsy/1").status_code, 404)
        with self.app.app_context():
            for table, expected in (("cat_status_history", 3), ("request_status_history", 2)):
                row = db().execute(f"SELECT * FROM {table}").fetchone()
                self.assertEqual(row["user_id"], 1)
                self.assertEqual(row["new_status_id"], expected)
            self.assertEqual(db().execute("SELECT count(*) FROM requests").fetchone()[0], 1)

    def test_material_files_and_separate_restore(self):
        self.login()
        path = "/novosti/primer-proverki"
        data = {"title": "Проверка", "body": "Пример отчёта", "category_id": "4", "publication_id": "1",
                "path": path, "published_on": "2026-12-01", "file_label": "Отчёт"}
        bad = self.form("/staff/materials/new/", {**data, "attachments": (io.BytesIO(b"bad"), "document.pdf")})
        self.assertEqual(bad.status_code, 422)
        good = self.form("/staff/materials/new/", {**data, "attachments": (io.BytesIO(b"%PDF-1.4\n%%EOF"), "document.pdf")})
        self.assertEqual(good.status_code, 303)
        edit = good.location
        with self.app.app_context():
            uploaded = db().execute("SELECT filename FROM files WHERE mime = 'application/pdf'").fetchone()[0]
        self.assertEqual(self.app.test_client().get("/media/" + uploaded).status_code, 404)
        self.assertEqual(self.form(edit, {**data, "publication_id": "2"}).status_code, 303)
        self.assertEqual(self.client.get(path).status_code, 200)
        self.assertIn("Проверка", self.client.get("/otchety").get_data(as_text=True))
        folder = self.root / "backup"
        outcome = self.app.test_cli_runner().invoke(args=["backup", str(folder)])
        self.assertEqual(outcome.exit_code, 0, outcome.output)
        restored = self.root / "restored"
        shutil.copytree(folder, restored)
        app = create_app({"TESTING": True, "DATABASE": restored / "murkosha.sqlite", "UPLOADS": restored / "uploads"})
        with app.test_client() as client:
            response = client.get("/media/" + uploaded)
            self.assertEqual(response.status_code, 200)
            self.assertIn("attachment", response.headers["Content-Disposition"])
            self.assertEqual(response.data, b"%PDF-1.4\n%%EOF")
            response.close()
            self.assertEqual(client.get(path).status_code, 200)
        with app.app_context():
            self.assertEqual(db().execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_help_questions_needs_and_payment_page(self):
        for kind in ("tovary", "volonter", "vopros"):
            url = f"/obrashchenie/{kind}/"
            self.assertEqual(self.client.get(url).status_code, 200)
            self.assertEqual(self.form(url, {"ticket": uuid4().hex, "name": "Тест", "contact": "test@example.test",
                                             "message": "Проверка формы"}).status_code, 303)
        self.login("admin")
        self.assertEqual(self.form("/staff/settings/1/", {"value": "https://payments.example.test/test"}).status_code, 303)
        self.assertEqual(self.form("/staff/needs/new/", {"title": "Тестовый корм", "description": "Пример",
                                                         "priority": "Высокий", "publication_id": "2"}).status_code, 303)
        help_page = self.client.get("/kak-pomoch").get_data(as_text=True)
        self.assertIn("https://payments.example.test/test", help_page)
        self.assertIn("Тестовый корм", help_page)
        self.assertNotIn("платёж успешен", help_page.lower())


if __name__ == "__main__":
    unittest.main()

