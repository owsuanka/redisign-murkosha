import os
import re
from contextlib import closing
from datetime import date
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from shutil import copytree
from uuid import UUID, uuid4
from xml.etree import ElementTree as XML

import click
from flask import (
    Flask, Response, abort, flash, g, redirect, render_template, request,
    send_from_directory, session, url_for,
)
from werkzeug.security import generate_password_hash

from .db import ROOT, all_rows, close_db, connect, db, initialize, one
from .demo import ADAPT, ADOPT, CARE, seed_demo
from .staff import staff

CAT_SELECT = """
    SELECT cats.*, cat_statuses.name AS status,
           (SELECT files.filename FROM cat_photos JOIN files ON files.id = cat_photos.file_id
            WHERE cat_photos.cat_id = cats.id ORDER BY cat_photos.id LIMIT 1) AS photo
    FROM cats JOIN cat_statuses ON cat_statuses.id = cats.status_id
"""

HELP = "/kak-pomoch"
CONTACT = "/kontakty"
CATALOG = "/pokazat-vsekh"
NEWS = "/novosti"
NAV = [(CATALOG, "Взять котика"), (HELP, "Помочь приюту"), ("/o-priyute", "О приюте"),
       (NEWS, "Новости"), (CARE, "Уход за кошкой"), (CONTACT, "Контакты")]


def age_label(value):
    if not value:
        return "Возраст уточняется"
    birthday = date.fromisoformat(value)
    today = date.today()
    months = max(0, (today.year - birthday.year) * 12 + today.month - birthday.month
                 - (today.day < birthday.day))
    number = months if months < 12 else months // 12
    words = ("месяц", "месяца", "месяцев") if months < 12 else ("год", "года", "лет")
    word = words[2]
    if not 11 <= number % 100 <= 14:
        if number % 10 == 1:
            word = words[0]
        elif 2 <= number % 10 <= 4:
            word = words[1]
    return f"{number} {word}" if number else "Меньше месяца"


def create_app(test_config=None):
    app = Flask(
        __name__,
        template_folder=ROOT / "templates",
        static_folder=ROOT / "static",
        instance_path=str(ROOT / "instance"),
    )
    live = os.getenv("MURKOSHA_HTTPS") == "1"
    secret = os.getenv("MURKOSHA_SECRET")
    if live and not secret:
        raise RuntimeError("Укажите MURKOSHA_SECRET для сетевого размещения.")
    app.config.from_mapping(
        SECRET_KEY=secret or token_urlsafe(48),
        SESSION_COOKIE_SECURE=live,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=9 * 1024 * 1024,
        DATABASE=Path(app.instance_path) / "murkosha.sqlite",
        UPLOADS=Path(app.instance_path) / "uploads",
        SITE_URL=os.getenv("MURKOSHA_SITE_URL", "").rstrip("/"),
        ALLOW_INDEXING=os.getenv("MURKOSHA_ALLOW_INDEXING") == "1",
    )
    if test_config:
        app.config.update(test_config)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOADS"]).mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    app.add_template_filter(age_label, "age")
    app.register_blueprint(staff)

    @app.before_request
    def load_user_and_check_form():
        if request.endpoint == "static":
            return
        g.user = one("SELECT * FROM users WHERE id = ? AND active = 1", (session["user_id"],)) if "user_id" in session else None
        if request.method == "POST":
            expected = session.get("csrf", "")
            supplied = request.form.get("csrf", "")
            if not expected or not compare_digest(expected.encode(), supplied.encode()):
                abort(400, "Срок действия формы истёк. Откройте страницу заново.")

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = token_urlsafe(32)
        return session["csrf"]

    @app.context_processor
    def template_context():
        settings = {row["name"]: row["value"] for row in all_rows("SELECT name, value FROM settings")}
        return dict(settings=settings, csrf_token=csrf_token, nav=NAV, adopt=ADOPT,
                    catalog_path=CATALOG, care_path=CARE, adapt_path=ADAPT,
                    help_path=HELP, contacts_path=CONTACT,
                    canonical=(app.config["SITE_URL"] or request.url_root.rstrip("/")) + request.path)

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.path in ("/login", "/login/", "/staff") or request.path.startswith("/staff/"):
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def home():
        cats = all_rows(CAT_SELECT + " WHERE cats.publication_id = 2 AND cats.status_id = 1 ORDER BY cats.id LIMIT 4")
        return render_template("home.html", cats=cats)

    @app.get(CATALOG)
    @app.get("/kotyata")
    def catalog():
        kittens = request.path == "/kotyata"
        values = {key: request.args.get(key, "").strip() for key in ("q", "sex", "age", "children", "animals", "status")}
        if kittens:
            values["age"] = "kitten"
        filters = ["cats.publication_id = 2"]
        params = []
        if values["q"]:
            filters.append("instr(fold(cats.name), ?) > 0")
            params.append(values["q"][:80].casefold())
        if values["sex"] in ("Кот", "Кошка"):
            filters.append("cats.sex = ?")
            params.append(values["sex"])
        ages = {
            "kitten": "cats.birth_date > date('now', '-1 year')",
            "adult": "cats.birth_date <= date('now', '-1 year') AND cats.birth_date > date('now', '-8 years')",
            "senior": "cats.birth_date <= date('now', '-8 years')",
            "unknown": "cats.birth_date IS NULL",
        }
        if values["age"] in ages:
            filters.append(ages[values["age"]])
        for key, column in (("children", "with_children"), ("animals", "with_animals")):
            if values[key] in ("0", "1"):
                filters.append(f"cats.{column} = ?")
                params.append(int(values[key]))
        if values["status"] in ("1", "2", "3"):
            filters.append("cats.status_id = ?")
            params.append(int(values["status"]))
        where = " WHERE " + " AND ".join(filters)
        total = one("SELECT count(*) FROM cats" + where, params)[0]
        per_page = 8
        pages = max(1, (total + per_page - 1) // per_page)
        page = min(pages, max(1, request.args.get("page", 1, type=int)))
        cats = all_rows(CAT_SELECT + where + " ORDER BY cats.status_id, cats.id LIMIT ? OFFSET ?",
                        [*params, per_page, (page - 1) * per_page])
        query = {key: value for key, value in values.items() if value and not (kittens and key == "age")}
        return render_template("catalog.html", cats=cats, values=values, kittens=kittens,
                               total=total, page=page, pages=pages, query=query)

    @app.get("/pitomtsy/<int:cat_id>")
    @app.get("/laskovie-koshki-i-kotyata/kompis", defaults={"cat_id": 5})
    def cat_detail(cat_id):
        cat = one(CAT_SELECT + " WHERE cats.id = ? AND cats.publication_id = 2", (cat_id,))
        if cat is None:
            abort(404)
        photos = all_rows("""
            SELECT files.* FROM files JOIN cat_photos ON cat_photos.file_id = files.id
            WHERE cat_photos.cat_id = ? ORDER BY cat_photos.id
        """, (cat_id,))
        return render_template("cat.html", cat=cat, photos=photos)

    @app.route("/obrashchenie/<kind>/", methods=["GET", "POST"])
    @app.route("/obrashchenie/znakomstvo/<int:cat_id>/", defaults={"kind": "znakomstvo"}, methods=["GET", "POST"])
    def inquiry(kind, cat_id=None):
        types = {"znakomstvo": 1, "vopros": 2, "tovary": 3, "volonter": 4}
        type_id = types.get(kind)
        if not type_id or (type_id == 1 and cat_id is None):
            abort(404)
        cat = one("SELECT * FROM cats WHERE id = ? AND publication_id = 2", (cat_id,)) if cat_id else None
        title = {1: "Записаться на знакомство", 2: "Задать вопрос", 3: "Предложить помощь товарами", 4: "Стать волонтёром"}[type_id]
        values = {key: request.form.get(key, "").strip() for key in ("name", "contact", "message")}
        errors = {}
        ticket = request.form.get("ticket", "") if request.method == "POST" else uuid4().hex
        try:
            ticket = UUID(ticket).hex
        except ValueError:
            abort(400, "Откройте форму заново.")
        if request.method == "POST":
            connection = db()
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                previous = one("SELECT id, type_id, cat_id FROM requests WHERE request_key = ?", (ticket,))
                if previous:
                    if previous["type_id"] != type_id or previous["cat_id"] != cat_id:
                        abort(400, "Откройте форму заново.")
                else:
                    for key, label, maximum in (("name", "Имя", 100), ("contact", "Контакт", 160), ("message", "Сообщение", 3000)):
                        if not values[key] or len(values[key]) > maximum:
                            errors[key] = f"Заполните поле «{label}» (до {maximum} символов)."
                    if type_id == 1:
                        cat = one("SELECT * FROM cats WHERE id = ? AND publication_id = 2", (cat_id,))
                        if cat is None or cat["status_id"] != 1:
                            errors["cat"] = "Запись на знакомство с этой кошкой сейчас недоступна."
                    if not errors:
                        connection.execute("""
                            INSERT INTO requests (request_key, type_id, cat_id, status_id, name, contact, message)
                            VALUES (?, ?, ?, 1, ?, ?, ?)
                        """, (ticket, type_id, cat_id, values["name"], values["contact"], values["message"]))
            if not errors:
                flash("Обращение получено. Сотрудник свяжется с вами по указанному контакту.")
                return redirect(url_for("received"), code=303)
        elif type_id == 1 and (cat is None or cat["status_id"] != 1):
            errors["cat"] = "Запись на знакомство с этой кошкой сейчас недоступна."
        return render_template("inquiry.html", title=title, cat=cat, errors=errors,
                               values=values, ticket=ticket), 422 if errors else 200

    @app.get("/obrashchenie/polucheno")
    def received():
        if "_flashes" not in session:
            return redirect("/")
        return render_template("received.html")

    @app.get(HELP)
    def help_page():
        page = public_material(HELP)
        needs = all_rows("SELECT * FROM needs WHERE publication_id = 2 ORDER BY priority = 'Высокий' DESC, updated_at DESC")
        return render_template("help.html", needs=needs, page=page)

    @app.get(CONTACT)
    @app.get(ADOPT)
    def information():
        return content(request.path.lstrip("/"))

    @app.get("/o-nas")
    def about_redirect():
        return redirect("/komanda-murkoshi", code=301)



    @app.get("/media/<path:filename>")
    def media(filename):
        entry = one("""
            SELECT * FROM files WHERE filename = ? AND (
                EXISTS (SELECT 1 FROM cat_photos p JOIN cats c ON c.id = p.cat_id
                        WHERE p.file_id = files.id AND c.publication_id = 2)
                OR EXISTS (SELECT 1 FROM material_files p JOIN materials m ON m.id = p.material_id
                           WHERE p.file_id = files.id AND m.publication_id = 2)
            )
        """, (filename,))
        if g.user:
            entry = one("SELECT * FROM files WHERE filename = ?", (filename,))
        if not entry:
            abort(404)
        folder = ROOT / "static" / "images" if filename in DEMO_PHOTOS else app.config["UPLOADS"]
        response = send_from_directory(folder, filename, mimetype=entry["mime"],
                                       as_attachment=not entry["mime"].startswith("image/"),
                                       max_age=0)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.get("/robots.txt")
    def robots():
        source = app.config["SITE_URL"]
        if not app.config["ALLOW_INDEXING"] or not source.startswith("https://"):
            return Response("User-agent: *\nDisallow: /\n", mimetype="text/plain")
        return Response(f"User-agent: *\nAllow: /\n\nSitemap: {source}/sitemap.xml\n",
                        mimetype="text/plain")

    @app.get("/sitemap.xml")
    def sitemap():
        base = app.config["SITE_URL"] or request.url_root.rstrip("/")
        root = XML.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
        paths = {"/", CATALOG, "/kotyata"}
        for row in all_rows("SELECT path FROM categories WHERE id <> 1 UNION SELECT path FROM materials WHERE publication_id = 2"):
            paths.add(row["path"])
        for cat in all_rows("SELECT id FROM cats WHERE publication_id = 2"):
            paths.add(url_for("cat_detail", cat_id=cat["id"]))
        for path in sorted(paths):
            XML.SubElement(XML.SubElement(root, "url"), "loc").text = base + path
        return Response(XML.tostring(root, encoding="utf-8", xml_declaration=True), mimetype="application/xml")

    @app.get("/<path:path>")
    def content(path):
        path = "/" + path
        category = one("SELECT * FROM categories WHERE path = ? AND id <> 1", (path,))
        if category:
            rows = all_rows("""
                SELECT materials.*, categories.name AS category FROM materials
                JOIN categories ON categories.id = materials.category_id
                WHERE publication_id = 2 AND (category_id = ? OR categories.parent_id = ?)
                ORDER BY published_on DESC, materials.id DESC
            """, (category["id"], category["id"]))
            root = category["parent_id"] or category["id"]
            children = all_rows("SELECT * FROM categories WHERE id = ? OR parent_id = ? ORDER BY id", (root, root))
            return render_template("feed.html", category=category, rows=rows, children=children)
        page = public_material(path)
        files = all_rows("""
            SELECT files.* FROM files JOIN material_files ON material_files.file_id = files.id
            WHERE material_id = ? ORDER BY material_files.id
        """, (page["id"],))
        linked_cat = one("SELECT id, name FROM cats WHERE publication_id = 2 AND id = ?", (page["cat_id"],)) if page["cat_id"] else None
        return render_template("material.html", page=page, files=files, linked_cat=linked_cat)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(500)
    def error_page(error):
        messages = {400: error.description, 403: "У вас нет доступа к этой странице.",
                    404: "Страница не найдена.", 413: "Запрос слишком большой. Уменьшите размер файлов.",
                    500: "Не удалось выполнить запрос. Попробуйте позже."}
        return render_template("error.html", message=messages[error.code], code=error.code), error.code

    @app.cli.command("init-db")
    @click.option("--demo", is_flag=True)
    def init_db_command(demo):
        initialize()
        if demo:
            seed_demo()
        click.echo("База данных готова.")

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.option("--name", prompt="Имя")
    @click.password_option()
    def create_admin(username, name, password):
        if not re.fullmatch(r"[a-zA-Z0-9._-]{3,50}", username) or not name.strip() or len(password) < 8:
            raise click.ClickException("Укажите логин из 3–50 латинских символов, имя и пароль от 8 символов.")
        if one("SELECT id FROM users WHERE username = ?", (username.lower(),)):
            raise click.ClickException("Такой логин уже есть.")
        with db():
            db().execute("INSERT INTO users (role_id, username, name, password_hash) VALUES (2, ?, ?, ?)",
                         (username.lower(), name.strip(), generate_password_hash(password)))
        click.echo("Учётная запись администратора создана.")

    @app.cli.command("backup")
    @click.argument("folder", type=click.Path(path_type=Path))
    def backup(folder):
        database = Path(app.config["DATABASE"])
        if not database.is_file():
            raise click.ClickException("Файл базы данных не найден.")
        folder = folder.resolve()
        if folder.is_relative_to(Path(app.instance_path)):
            raise click.ClickException("Выберите отдельное место хранения резервной копии.")
        folder.mkdir(parents=True, exist_ok=False)
        with closing(connect(folder / "murkosha.sqlite")) as destination:
            db().backup(destination)
        copytree(app.config["UPLOADS"], folder / "uploads")
        click.echo(f"Резервная копия создана в {folder}")

    with app.app_context():
        initialize()
    return app


def public_material(path):
    item = one("""
        SELECT materials.*, categories.name AS category, categories.path AS category_path
        FROM materials JOIN categories ON categories.id = materials.category_id
        WHERE materials.path = ? AND materials.publication_id = 2
    """, (path,))
    if item is None:
        abort(404)
    return item


DEMO_PHOTOS = {"ginger.webp", "tabby.webp", "tuxedo.webp", "kitten.webp"}
app = create_app()

