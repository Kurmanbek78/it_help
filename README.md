# FixDesk — сервис заявок на ремонт в колледже

Веб-сервис для приёма и сопровождения заявок на ремонт техники и помещений в колледже (ТЗ «08. FixDesk»). Заявитель создаёт заявку и прикладывает до 3 фото, диспетчер назначает исполнителя и приоритет или отклоняет заявку с причиной, исполнитель берёт её в работу и указывает результат ремонта, а автор подтверждает решение либо возвращает заявку в работу с объяснением.

Семестровый проект, 3 курс.
Стек: **Python 3.13** (проверено на 3.13.16), Django 6.1.2, Pillow 13.0.0, SQLite (по умолчанию) или PostgreSQL, HTML/CSS/JS.

## Роли

| Роль | Код в БД | Как получить | Что может |
|---|---|---|---|
| Заявитель | `applicant` | Регистрация на сайте | Создаёт заявки с фото, видит только свои, подтверждает решение или возвращает в работу, комментирует |
| Диспетчер | `dispatcher` | Назначает админ в `/admin/` | Видит все заявки, назначает исполнителя и приоритет, отклоняет с причиной, смотрит отчёт |
| Исполнитель | `executor` | Назначает админ в `/admin/` | Видит только назначенные ему заявки, берёт в работу, указывает результат ремонта, комментирует |
| Администратор | `admin` | `python manage.py createsuperuser` | Ведёт справочники и пользователей в `/admin/`, видит все заявки и отчёт |

Для всех ролей доступны вход, выход и страница профиля `/profile/` (редактирование имени, фамилии и email). Роль нельзя выбрать при регистрации и нельзя изменить через профиль — служебные роли задаёт только администратор. Все проверки прав выполняются на сервере.

## Статусы заявки

- Основной поток: `Новая → Назначена → В работе → Решена → Закрыта`.
- Возврат автором: `Решена → В работе` (требуется причина, `resolved_at` очищается).
- Отклонение диспетчером: `Новая / Назначена → Отклонена` (требуется причина).
- При переводе в статус `Решена` обязательно описание результата ремонта.

Смена статуса и назначение происходят атомарно через метод `Ticket.change_status()` внутри `transaction.atomic()` с условным `UPDATE ... WHERE id=? AND status=old_status`. Это защищает от двойного нажатия как в SQLite, так и в PostgreSQL (в SQLite `select_for_update` не работает). Каждое изменение сохраняется в `TicketHistory`.

## Запуск с нуля (Windows, PowerShell)

Требуется **Python 3.13**.

```powershell
git clone https://github.com/Kurmanbek78/it_help.git
cd it_help
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

В файле `.env` замените `SECRET_KEY` на свой ключ. Сгенерировать его можно командой:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Убедитесь, что в `.env` указано `DEBUG=True` (это нужно для создания демо-данных), затем выполните:

```powershell
python manage.py migrate
python manage.py seed_demo
python manage.py createsuperuser
python manage.py runserver
```

Сайт: http://127.0.0.1:8000/

## Демо-аккаунты и данные

Команда `python manage.py seed_demo` **создаёт демо-аккаунты и демо-данные только при `DEBUG=True`**. При `DEBUG=False` команда выводит предупреждение и ничего не создаёт.

При первом запуске создаются: 6 кабинетов, 4 категории, 6 аккаунтов, 25 заявок (на разных этапах, с историей переходов) и 3 учебных PNG-фото, сгенерированных через Pillow. Повторный запуск безопасен: дубли заявок и фото не создаются, пароли существующих пользователей не перезаписываются.

| Логин | Пароль | Роль |
|---|---|---|
| `dispatcher1` | `demo12345` | Диспетчер |
| `executor1` | `demo12345` | Исполнитель |
| `executor2` | `demo12345` | Исполнитель |
| `executor3` | `demo12345` | Исполнитель |
| `student1` | `demo12345` | Заявитель |
| `student2` | `demo12345` | Заявитель |

Аккаунт администратора создаётся командой `python manage.py createsuperuser`.

## Тесты

```powershell
python manage.py test
```

В `tickets/tests.py` 22 автоматических проверки: полный цикл и история, обновление `updated_at`, обязательные причины/результат, возврат с очисткой `resolved_at` и пересчёт отчёта по последнему решению, запрещённые переходы, двойная смена статуса, защита чужих заявок/фото/комментариев (`403`), права диспетчера и исполнителя, обычный и AJAX-комментарий, лимит 3 фото, профиль и регистрация, поиск по-русски без учёта регистра и по `#`/`№`, обработка нечисловых Unicode-цифр в поиске и фильтрах, отчёт без решённых заявок, read-only поля и ограничения добавления в админке, поведение `seed_demo`.

## PostgreSQL (необязательно)

```powershell
pip install "psycopg[binary]"
```

Раскомментируйте строки `DB_*` в `.env`, создайте пустую базу `it_help` и выполните `python manage.py migrate`.

## Маршруты

| URL | Методы | Доступ | Назначение |
|---|---|---|---|
| `/` | GET | все | Главная |
| `/register/` | GET, POST | все | Регистрация (роль всегда `applicant`) |
| `/login/` | GET, POST | все | Вход |
| `/logout/` | POST | вошедшие | Выход |
| `/profile/` | GET, POST | вошедшие | Профиль пользователя (роль менять нельзя) |
| `/tickets/` | GET | вошедшие | Список заявок с учётом роли. Фильтры: `q`, `status`, `priority`, `location`, `category`, `assignee`, `page` |
| `/tickets/new/` | GET, POST | вошедшие | Создание заявки (до 3 фото, до 5 МБ каждое) |
| `/tickets/<id>/` | GET | по правам | Заявка: описание, фото, история, комментарии и доступные действия |
| `/tickets/<id>/comments/` | POST | по правам | Добавление комментария (поддерживает AJAX) |
| `/tickets/<id>/assign/` | POST | диспетчер | Назначение исполнителя и приоритета (`new → assigned`) |
| `/tickets/<id>/reject/` | POST | диспетчер | Отклонение с обязательной причиной (`new/assigned → rejected`) |
| `/tickets/<id>/start/` | POST | назначенный исполнитель | Взятие в работу (`assigned → in_progress`) |
| `/tickets/<id>/resolve/` | POST | назначенный исполнитель | Завершение с описанием результата (`in_progress → resolved`) |
| `/tickets/<id>/confirm/` | POST | автор | Подтверждение решения (`resolved → closed`) |
| `/tickets/<id>/reopen/` | POST | автор | Возврат в работу с причиной (`resolved → in_progress`) |
| `/attachments/<id>/` | GET | по правам | Защищённая выдача фото (чужим `403`) |
| `/report/` | GET | диспетчер, админ | Отчёт: открытые, решённые, среднее время до решения |
| `/admin/` | GET, POST | админ (`is_staff`) | Админ-панель (`status`/`priority`/`author`/`assignee`/`resolved_at` и `TicketHistory` только для чтения; создание заявок и добавление вложений запрещены, для фото `max_num=3`) |

## ER-диаграмма

```mermaid
erDiagram
    USER ||--o{ TICKET : "author"
    USER |o--o{ TICKET : "assignee"
    LOCATION ||--o{ TICKET : "location"
    CATEGORY ||--o{ TICKET : "category"
    TICKET ||--o{ ATTACHMENT : "attachments"
    TICKET ||--o{ COMMENT : "comments"
    USER ||--o{ COMMENT : "author"
    TICKET ||--o{ TICKET_HISTORY : "history"
    USER ||--o{ TICKET_HISTORY : "actor"

    USER {
        int id PK
        string username UK
        string password "хеш"
        string role "applicant, dispatcher, executor, admin"
    }
    LOCATION {
        int id PK
        string building
        string room
    }
    CATEGORY {
        int id PK
        string name UK
    }
    TICKET {
        int id PK
        string title
        text description
        text search_text "casefold для поиска в SQLite"
        string priority "low, medium, high"
        string status "new, assigned, in_progress, resolved, closed, rejected"
        int author_id FK
        int assignee_id FK "nullable"
        int location_id FK
        int category_id FK
        datetime created_at
        datetime updated_at
        datetime resolved_at "nullable"
    }
    ATTACHMENT {
        int id PK
        int ticket_id FK
        string file
        datetime created_at
    }
    COMMENT {
        int id PK
        int ticket_id FK
        int author_id FK
        text text
        datetime created_at
    }
    TICKET_HISTORY {
        int id PK
        int ticket_id FK
        int actor_id FK
        string old_status
        string new_status
        text note
        datetime created_at
    }
```

**Ограничения и `on_delete`:**
- `Location`: уникальная пара `(building, room)`.
- `Ticket`: индексы по `status`, `priority`, `created_at` и `CheckConstraint`, запрещающий непустой `resolved_at` вне статусов `resolved`/`closed`.
- Для `Ticket` (`location`, `category`, `author`, `assignee`), `Comment` (`ticket`, `author`) и `TicketHistory` (`ticket`, `actor`) используется `on_delete=PROTECT`, чтобы исторические записи и справочники нельзя было удалить каскадно.
- Для `Attachment` (`ticket`) используется `on_delete=CASCADE` (при удалении самой заявки связанные записи в БД удаляются; сами файлы на диске при этом не удаляются автоматически).

## Известные ограничения

- Поиск по-русски без учёта регистра реализован через отдельное поле `search_text` с `.casefold()`, так как встроенный `LIKE` в SQLite нечувствителен к регистру только для латиницы.
- Редактирование исходного текста заявки автором после создания не реализовано — уточнения добавляются комментариями.
- Диспетчер назначает исполнителя на странице заявки (`/tickets/<id>/`), а не прямо из таблицы очереди.
- Используется встроенный сервер Django для локального запуска (для продакшена предусмотрены `gunicorn` и `whitenoise`).
- Дополнительные функции вне обязательного минимума (уведомления, карта кабинетов, SLA по приоритету) не реализованы.
