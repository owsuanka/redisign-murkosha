import re
import sqlite3
from datetime import date
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from flask import (
    Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import all_rows, db, one

staff = Blueprint("staff", __name__)
SECTIONS = {
    "cats": ("Карточки кошек", "name"),
    "requests": ("Обращения", "name"),
    "materials": ("Материалы", "title"),
    "needs": ("Список нужд", "title"),
    "users": ("Учётные записи", "name"),
    "settings": ("Настройки", "name"),
}
SETTING_LABELS = {
    "donation_url": "Ссылка для пожертвований",
    "phone": "Телефон",
    "address": "Адрес",
    "hours": "График работы",
    "email": "Электронная почта",
}
EDITABLE = {
    "cats": ("name", "birth_date", "sex", "character", "care", "with_children", "with_animals", "status_id", "publication_id"),
    "materials": ("category_id", "publication_id", "cat_id", "title", "body", "path", "published_on"),
    "needs": ("title", "description", "priority", "publication_id"),
    "requests": ("status_id", "internal_note"),
    "users": ("role_id", "username", "name", "active"),
    "settings": ("value",),
}
UPLOAD_TYPES = {
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".webp": ("image/webp", b"RIFF"),
    ".pdf": ("application/pdf", b"%PDF-"),
}


def login_required(view):
    @wraps(view)
    def protected(*args, **kwargs):
        if not g.user:
            return redirect(url_for("staff.login"))
        if kwargs.get("section") in ("users", "settings") and g.user["role_id"] != 2:
            abort(403)
        return view(*args, **kwargs)
    return protected


@staff.route("/login/", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("staff.panel"))
    error = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        user = one("SELECT * FROM users WHERE username = ? AND active = 1", (username,))
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            return redirect(url_for("staff.panel"), code=303)
        error = "Проверьте логин и пароль."
    return render_template("login.html", error=error), 401 if error else 200


@staff.post("/staff/logout/")
@login_required
def logout():
    session.clear()
    return redirect(url_for("staff.login"), code=303)


@staff.get("/staff/")
@staff.get("/staff/<section>/")
@login_required
def panel(section="cats"):
    if section not in SECTIONS:
        abort(404)
    if section == "cats":
        rows = all_rows("""
            SELECT cats.*, cat_statuses.name AS status, publication_statuses.name AS visibility
            FROM cats JOIN cat_statuses ON cats.status_id = cat_statuses.id
            JOIN publication_statuses ON cats.publication_id = publication_statuses.id ORDER BY cats.updated_at DESC, cats.id DESC
        """)
    elif section == "requests":
        rows = all_rows("""
            SELECT requests.*, request_statuses.name AS status, request_types.name AS kind, cats.name AS cat_name
            FROM requests JOIN request_statuses ON requests.status_id = request_statuses.id
            JOIN request_types ON requests.type_id = request_types.id LEFT JOIN cats ON cats.id = requests.cat_id
            ORDER BY requests.created_at DESC, requests.id DESC
        """)
    elif section in ("materials", "needs"):
        rows = all_rows(f"""
            SELECT item.*, publication_statuses.name AS visibility FROM {section} item
            JOIN publication_statuses ON item.publication_id = publication_statuses.id ORDER BY item.updated_at DESC, item.id DESC
        """)
    elif section == "users":
        rows = all_rows("SELECT users.*, roles.name AS role FROM users JOIN roles ON roles.id = users.role_id ORDER BY users.name")
    else:
        rows = all_rows("SELECT * FROM settings ORDER BY id")
    return render_template("staff/list.html", section=section, rows=rows, sections=SECTIONS, setting_labels=SETTING_LABELS)


def get_record(section, item_id):
    if section not in EDITABLE:
        abort(404)
    if item_id is None:
        if section in ("requests", "settings"):
            abort(404)
        return {}
    row = one(f"SELECT * FROM {section} WHERE id = ?", (item_id,))
    if not row:
        abort(404)
    return dict(row)


def select_id(value, table, label, optional=False):
    if not value and optional:
        return None
    if not value.isascii() or not value.isdecimal() or len(value) > 18 or not one(f"SELECT id FROM {table} WHERE id = ?", (int(value),)):
        raise ValueError(f"Выберите значение поля «{label}».")
    return int(value)


def read_fields(section, old):
    values = {key: request.form.get(key, "").strip() for key in EDITABLE[section]}
    titles = {"name": "Имя или кличка", "title": "Заголовок", "body": "Текст",
              "description": "Описание", "username": "Логин", "value": "Значение"}
    for key, label in titles.items():
        if key in values and not values[key]:
            raise ValueError(f"Заполните поле «{label}».")
    for key, table, label in [
        ("type_id", "request_types", "Вид обращения"), ("publication_id", "publication_statuses", "Публикация"),
        ("category_id", "categories", "Рубрика"), ("cat_id", "cats", "Связанная кошка"),
        ("role_id", "roles", "Роль"),
    ]:
        if key in values:
            values[key] = select_id(values[key], table, label, optional=key == "cat_id")
    if section in ("cats", "requests"):
        table = "cat_statuses" if section == "cats" else "request_statuses"
        values["status_id"] = select_id(values["status_id"], table, "Статус")
    if section in ("cats", "materials"):
        key = "birth_date" if section == "cats" else "published_on"
        raw = values[key]
        try:
            if key == "birth_date" and not raw:
                values[key] = None
            else:
                parsed = date.fromisoformat(raw)
                if key == "birth_date" and parsed > date.today():
                    raise ValueError
                values[key] = parsed.isoformat()
        except ValueError:
            raise ValueError("Укажите допустимую дату рождения или публикации.") from None
    if section == "cats":
        values["sex"] = values["sex"] if values["sex"] in ("Кот", "Кошка") else None
        for key in ("with_children", "with_animals"):
            values[key] = int(values[key]) if values[key] in ("0", "1") else None
        if values["publication_id"] == 2 and request.form.get("reviewed") != "1":
            raise ValueError("Подтвердите проверку сведений о здоровье и уходе перед публикацией.")
    if section == "materials":
        path = values["path"]
        if not re.fullmatch(r"/[a-z0-9-]+(?:/[a-z0-9-]+)*", path) or len(path) > 300:
            raise ValueError("Введите адрес вида /razdel/nazvanie латинскими буквами.")
        reserved = ["/login", "/staff", "/media", "/static", "/obrashchenie", "/pitomtsy", "/pokazat-vsekh", "/kotyata",
                    "/o-nas", "/laskovie-koshki-i-kotyata/kompis"]
        if any(path == prefix or path.startswith(prefix + "/") for prefix in reserved) or one("SELECT id FROM categories WHERE path = ?", (path,)):
            raise ValueError("Этот адрес занят разделом сайта.")
        if old.get("path") in ("/kak-pomoch", "/kontakty", "/chto-nuzhno-znat-esli-vy-reshili-vzyat-koshku-v-priyute") and old["path"] != path:
            raise ValueError("Адрес основного раздела закреплён в навигации.")
        if values["cat_id"] is not None and values["category_id"] != 3:
            raise ValueError("Связать кошку с материалом можно в рубрике «Истории пристройства».")
    if section == "needs" and values["priority"] not in ("Высокий", "Обычный"):
        raise ValueError("Выберите приоритет.")
    if section == "users":
        values["username"] = values["username"].lower()
        values["active"] = int(values["active"] == "1")
        if not re.fullmatch(r"[a-z0-9._-]{3,50}", values["username"]):
            raise ValueError("Логин должен содержать 3–50 латинских букв, цифр, точек, дефисов или подчёркиваний.")
        password = request.form.get("password", "")
        if password or not old:
            if len(password) < 8 or len(password) > 128:
                raise ValueError("Пароль должен содержать от 8 до 128 символов.")
            values["password_hash"] = generate_password_hash(password)
    if section == "settings" and old["name"] == "donation_url":
        try:
            link = urlsplit(values["value"])
            if link.scheme != "https" or not link.hostname or link.username or re.search(r"\s", values["value"]):
                raise ValueError
        except ValueError:
            raise ValueError("Введите полный HTTPS-адрес внешней страницы.") from None
    return values


def save_record(section, item_id, values):
    keys = list(values)
    if item_id is None:
        sql = f"INSERT INTO {section} ({', '.join(keys)}) VALUES ({', '.join('?' for key in keys)})"
        return db().execute(sql, list(values.values())).lastrowid
    fields = [f"{key} = ?" for key in keys]
    if section != "settings":
        fields.append("updated_at = CURRENT_TIMESTAMP")
    db().execute(f"UPDATE {section} SET {', '.join(fields)} WHERE id = ?", [*values.values(), item_id])
    return item_id


def validate_uploads(section):
    uploads = []
    for file in request.files.getlist("attachments"):
        if not file.filename:
            continue
        extension = Path(file.filename).suffix.lower()
        info = UPLOAD_TYPES.get(extension)
        if not info or (section == "cats" and extension == ".pdf"):
            raise ValueError("Допустимы JPG, PNG и WebP. Документы PDF добавляются только к материалам.")
        mime, signature = info
        data = file.read(4 * 1024 * 1024 + 1)
        if len(data) > 4 * 1024 * 1024:
            raise ValueError("Размер одного файла должен быть не более 4 МБ.")
        if not data.startswith(signature) or (extension == ".webp" and data[8:12] != b"WEBP"):
            raise ValueError("Содержимое файла не соответствует его формату.")
        label = request.form.get("file_label", "").strip() or Path(file.filename).name
        uploads.append((uuid4().hex + extension, mime, label[:160], data))
    return uploads


def attachment_table(section):
    return ("cat_photos", "cat_id") if section == "cats" else ("material_files", "material_id")


def store_attachments(section, item_id, uploads, written):
    table, parent = attachment_table(section)
    for link_id in request.form.getlist("remove_file"):
        db().execute(f"DELETE FROM {table} WHERE id = ? AND {parent} = ?", (link_id, item_id))
    for filename, mime, label, data in uploads:
        target = Path(current_app.config["UPLOADS"]) / filename
        written.append(target)
        target.write_bytes(data)
        file_id = db().execute("INSERT INTO files (filename, mime, label) VALUES (?, ?, ?)", (filename, mime, label)).lastrowid
        db().execute(f"INSERT INTO {table} ({parent}, file_id) VALUES (?, ?)", (item_id, file_id))


def record_status_change(section, item_id, before, after):
    if before == after:
        return
    table, key = ("cat_status_history", "cat_id") if section == "cats" else ("request_status_history", "request_id")
    db().execute(
        f"INSERT INTO {table} ({key}, user_id, old_status_id, new_status_id) VALUES (?, ?, ?, ?)",
        (item_id, g.user["id"], before, after),
    )


def history_rows(section, item_id):
    table, key, statuses = (
        ("cat_status_history", "cat_id", "cat_statuses") if section == "cats"
        else ("request_status_history", "request_id", "request_statuses")
    )
    return all_rows(f"""
        SELECT h.created_at, users.name AS author, old.name AS previous, new.name AS status
        FROM {table} h JOIN users ON users.id = h.user_id
        LEFT JOIN {statuses} old ON old.id = h.old_status_id
        JOIN {statuses} new ON new.id = h.new_status_id
        WHERE h.{key} = ? ORDER BY h.id DESC
    """, (item_id,))


@staff.route("/staff/<section>/new/", methods=["GET", "POST"])
@staff.route("/staff/<section>/<int:item_id>/", methods=["GET", "POST"])
@login_required
def edit(section, item_id=None):
    old = get_record(section, item_id)
    values = dict(old)
    error = ""
    if request.method == "POST":
        values.update({key: request.form.get(key, "") for key in EDITABLE[section]})
        written = []
        try:
            data = read_fields(section, old)
            uploads = validate_uploads(section) if section in ("cats", "materials") else []
            connection = db()
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                current = get_record(section, item_id)
                if section == "users" and item_id == g.user["id"] and (data["active"] != 1 or data["role_id"] != 2):
                    raise ValueError("Свою учётную запись администратора нельзя отключить или понизить.")
                saved_id = save_record(section, item_id, data)
                if section in ("cats", "requests"):
                    record_status_change(section, saved_id, current.get("status_id"), data["status_id"])
                if section in ("cats", "materials"):
                    store_attachments(section, saved_id, uploads, written)
            flash("Изменения сохранены.")
            return redirect(url_for("staff.edit", section=section, item_id=saved_id), code=303)
        except (ValueError, sqlite3.IntegrityError, OSError) as exc:
            for file in written:
                file.unlink(missing_ok=True)
            if isinstance(exc, ValueError):
                error = str(exc)
            elif isinstance(exc, sqlite3.IntegrityError):
                error = "Не удалось сохранить запись. Проверьте уникальность логина или адреса."
            else:
                current_app.logger.exception("Ошибка сохранения файла")
                error = "Файл не удалось сохранить. Попробуйте ещё раз."
    options = {
        "publication_id": all_rows("SELECT id, name FROM publication_statuses ORDER BY id"),
        "category_id": all_rows("SELECT id, name FROM categories ORDER BY id"),
        "role_id": all_rows("SELECT id, name FROM roles ORDER BY id"),
    }
    options["status_id"] = all_rows("SELECT id, name FROM request_statuses ORDER BY id" if section == "requests"
                                    else "SELECT id, name FROM cat_statuses ORDER BY id")
    options["cat_id"] = all_rows("SELECT id, name FROM cats ORDER BY name")
    files = []
    if section in ("cats", "materials") and item_id:
        table, parent = attachment_table(section)
        files = all_rows(f"SELECT p.id AS link_id, f.* FROM {table} p JOIN files f ON f.id = p.file_id WHERE p.{parent} = ?", (item_id,))
    history = history_rows(section, item_id) if item_id and section in ("cats", "requests") else []
    cat = one("SELECT id, name FROM cats WHERE id = ?", (old["cat_id"],)) if section == "requests" and old["cat_id"] else None
    return render_template("staff/edit.html", section=section, item_id=item_id, values=values, old=old,
                           error=error, options=options, files=files, history=history, cat=cat,
                           sections=SECTIONS, setting_labels=SETTING_LABELS, today=date.today().isoformat()), 422 if error else 200


@staff.post("/staff/<section>/<int:item_id>/delete/")
@login_required
def delete(section, item_id):
    if section not in ("cats", "materials", "needs"):
        abort(403)
    get_record(section, item_id)
    try:
        with db():
            db().execute(f"DELETE FROM {section} WHERE id = ?", (item_id,))
        flash("Запись удалена.")
    except sqlite3.IntegrityError:
        flash("Запись связана с обращениями или материалами. Снимите её с публикации, чтобы скрыть на сайте.")
        return redirect(url_for("staff.edit", section=section, item_id=item_id), code=303)
    return redirect(url_for("staff.panel", section=section), code=303)

