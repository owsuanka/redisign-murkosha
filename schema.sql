PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS roles (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    role_id INTEGER NOT NULL REFERENCES roles(id),
    username TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cat_statuses (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS publication_statuses (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS cats (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    birth_date TEXT,
    sex TEXT,
    character TEXT,
    care TEXT,
    with_children INTEGER,
    with_animals INTEGER,
    status_id INTEGER NOT NULL REFERENCES cat_statuses(id),
    publication_id INTEGER NOT NULL REFERENCES publication_statuses(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS cat_status_history (
    id INTEGER PRIMARY KEY,
    cat_id INTEGER NOT NULL REFERENCES cats(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    old_status_id INTEGER REFERENCES cat_statuses(id),
    new_status_id INTEGER NOT NULL REFERENCES cat_statuses(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS request_types (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS request_statuses (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY,
    request_key TEXT NOT NULL UNIQUE,
    type_id INTEGER NOT NULL REFERENCES request_types(id),
    cat_id INTEGER REFERENCES cats(id),
    status_id INTEGER NOT NULL REFERENCES request_statuses(id),
    name TEXT NOT NULL,
    contact TEXT NOT NULL,
    message TEXT NOT NULL,
    internal_note TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS request_status_history (
    id INTEGER PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES requests(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    old_status_id INTEGER NOT NULL REFERENCES request_statuses(id),
    new_status_id INTEGER NOT NULL REFERENCES request_statuses(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    parent_id INTEGER REFERENCES categories(id),
    path TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS materials (
    id INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id),
    publication_id INTEGER NOT NULL REFERENCES publication_statuses(id),
    cat_id INTEGER REFERENCES cats(id),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    published_on TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL,
    mime TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS cat_photos (
    id INTEGER PRIMARY KEY,
    cat_id INTEGER NOT NULL REFERENCES cats(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES files(id)
);
CREATE TABLE IF NOT EXISTS material_files (
    id INTEGER PRIMARY KEY,
    material_id INTEGER NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES files(id)
);
CREATE TABLE IF NOT EXISTS needs (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    priority TEXT NOT NULL,
    publication_id INTEGER NOT NULL REFERENCES publication_statuses(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    value TEXT NOT NULL
);

INSERT OR IGNORE INTO roles VALUES (1, 'Сотрудник'), (2, 'Администратор');
INSERT OR IGNORE INTO cat_statuses VALUES
    (1, 'Ищет семью'), (2, 'Передача согласована'), (3, 'Дома');
INSERT OR IGNORE INTO publication_statuses VALUES
    (1, 'Черновик'), (2, 'Опубликовано');
INSERT OR IGNORE INTO request_types VALUES
    (1, 'Знакомство'), (2, 'Вопрос'), (3, 'Помощь товарами'), (4, 'Волонтёрство');
INSERT OR IGNORE INTO request_statuses VALUES
    (1, 'Получено'), (2, 'Обработано'), (3, 'Одобрено'), (4, 'Завершено'),
    (5, 'Отклонено'), (6, 'Отменено');
INSERT OR IGNORE INTO categories VALUES
    (1, 'Страницы', NULL, '/stranitsy'),
    (2, 'Новости', NULL, '/novosti'),
    (3, 'Истории пристройства', 2, '/istorii'),
    (4, 'Отчёты', 2, '/otchety'),
    (5, 'Результаты помощи', 2, '/rezultaty'),
    (6, 'Уход за кошкой', NULL, '/nashi-stati'),
    (7, 'Содержание и уход', 6, '/nashi-stati/soderzhanie-i-ukhod'),
    (8, 'Поведение кошек', 6, '/nashi-stati/povedenie-koshek'),
    (9, 'Дети и животные', 6, '/nashi-stati/deti-i-zhivotnye'),
    (10, 'Волонтёрство', 6, '/nashi-stati/zhizn-volonterov'),
    (11, 'Бездомные кошки', 6, '/nashi-stati/bezdomnye-koshki-i-poteryashki');
INSERT OR IGNORE INTO settings VALUES
    (1, 'donation_url', 'https://murkosha.ru/kak-pomoch'),
    (2, 'phone', '+7 (495) 135-51-03'),
    (3, 'address', 'Москва, ул. Осташковская, 14, стр. 2'),
    (4, 'hours', 'Ежедневно с 09:00 до 21:00'),
    (5, 'email', 'info@murkosha.ru');
