# Inkline Blog

A small full-stack blogging platform with registration, login, authenticated post management, comments, REST APIs, and SQLite persistence.

## Run

```bash
python3 app.py
```

Open `http://127.0.0.1:8000`.

## Features

- Register and log in with session-token authentication
- Create, edit, and delete your own blog posts
- Comment on posts while signed in
- Search posts by title, body, or author
- SQLite database stored at `data/blog.sqlite3`

## API

- `POST /api/register`
- `POST /api/login`
- `POST /api/logout`
- `GET /api/me`
- `GET /api/posts`
- `POST /api/posts`
- `PUT /api/posts/:id`
- `DELETE /api/posts/:id`
- `POST /api/posts/:id/comments`
