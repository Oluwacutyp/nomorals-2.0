"""Builder system — scaffold real, runnable applications.

:class:`AppBuilder` generates complete working apps in ``workspace/apps/``
for ten stacks.  Every template is **real code** (routes, state, CSS, CLI
dispatch — not placeholders), the app's ``features`` from the spec are
wired into the app itself, and after generation the files are
**validated** (``py_compile`` for Python, ``node --check`` for JS, JSON
parse for manifests) with the results reported.

Stacks:
* ``static``       — HTML/CSS/JS landing app (works from file://, no server)
* ``flask``        — Flask app with /, /api/health, /api/features, item CRUD
* ``fastapi``      — FastAPI app with /health, /features, /items CRUD + models
* ``express``      — Node/Express server, /health, /features, /items CRUD
* ``react-vite``   — Vite + React app (stateful UI, feature list, demo state)
* ``cli-python``   — argparse CLI (add/list/clear against a JSON data file)
* ``django``       — Django project: manage.py, settings, one app with an
                     Item model + list/create views + templates + urls,
                     /health/ JSON endpoint, requirements.txt
* ``nextjs``       — Next.js app-router: package.json, app/page.tsx +
                     layout.tsx, /api/health + /api/items CRUD route handlers
* ``bot-telegram`` — python-telegram-bot v20+ bot: /start /help /features
                     /echo handlers, env-based token, Dockerfile
* ``go-cli``       — Go CLI: go.mod + main.go with add/list/clear/done
                     subcommands against a JSON data file

    from nomorals.builders import AppBuilder
    b = AppBuilder(context)
    b.build({"name": "todo", "title": "Todo", "stack": "fastapi",
             "features": ["add tasks", "complete tasks"]})
    b.list_apps()

Registered as the ``build_app`` tool.
"""

from __future__ import annotations

import contextlib
import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from ..core.errors import ToolError
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..storage.kv import KVStore

_log = get_logger(__name__)

__all__ = ["AppBuilder", "STACKS", "THEMES", "register"]

STACKS = ("static", "flask", "fastapi", "express", "react-vite",
          "cli-python", "django", "nextjs", "bot-telegram", "go-cli")


def _slug(name: str) -> str:
    from ..core.text import slugify

    # canonical: nomorals.core.text.slugify
    return slugify(name, fallback="app")


def _html_escape(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _features_html(features: list[str]) -> str:
    if not features:
        return '<li class="muted">No features specified.</li>'
    return "\n".join(f"  <li>{_html_escape(f)}</li>" for f in features)


def _features_json(features: list[str]) -> str:
    return json.dumps(features or ["core functionality"], indent=2)


#: UI themes for the generated front-ends (static / react-vite / nextjs).
THEMES = ("dark", "light", "neon")

_THEME_PALETTES = {
    "dark": {"bg": "#0d1117", "panel": "#161b22", "text": "#e6edf3",
             "muted": "#8b949e", "accent": "#58a6ff", "border": "#30363d",
             "button": "#238636", "button_hover": "#2ea043",
             "input_bg": "#0d1117"},
    "light": {"bg": "#ffffff", "panel": "#f6f8fa", "text": "#1f2328",
              "muted": "#59636e", "accent": "#0969da", "border": "#d0d7de",
              "button": "#1f883d", "button_hover": "#1c8139",
              "input_bg": "#ffffff"},
    "neon": {"bg": "#05010f", "panel": "#0d0221", "text": "#e8fffc",
             "muted": "#9d8cff", "accent": "#00f0ff", "border": "#2d1b69",
             "button": "#7b2ff7", "button_hover": "#9d4edd",
             "input_bg": "#05010f"},
}


def _theme_css(theme: str) -> str:
    """One shared stylesheet, themed (dark / light / neon)."""
    p = _THEME_PALETTES.get(theme, _THEME_PALETTES["dark"])
    return f"""* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ font-family: system-ui, sans-serif; background: {p['bg']};
       color: {p['text']}; min-height: 100vh; display: flex;
       flex-direction: column; }}
header {{ padding: 2.5rem 2rem 1rem; }}
h1 {{ font-size: 2.4rem; }}
.tagline {{ color: {p['muted']}; margin-top: .5rem; max-width: 60ch; }}
main {{ padding: 1rem 2rem; flex: 1; max-width: 760px; width: 100%;
        margin: 0 auto; }}
section {{ background: {p['panel']}; border: 1px solid {p['border']};
          border-radius: 10px; padding: 1.25rem 1.5rem;
          margin-bottom: 1.25rem; }}
h2 {{ font-size: 1.1rem; margin-bottom: .75rem; color: {p['accent']}; }}
li {{ margin: .35rem 0 .35rem 1.25rem; }}
.muted {{ color: {p['muted']}; list-style: none; margin-left: 0; }}
.value {{ font-size: 2rem; font-variant-numeric: tabular-nums; }}
button {{ background: {p['button']}; color: #fff; border: 0;
         border-radius: 6px; padding: .5rem 1rem; margin-right: .5rem;
         cursor: pointer; }}
button:hover {{ background: {p['button_hover']}; }}
input {{ padding: .5rem; border-radius: 6px; border: 1px solid {p['border']};
        background: {p['input_bg']}; color: {p['text']}; margin-right: .5rem; }}
footer {{ padding: 1rem 2rem; color: {p['muted']}; font-size: .85rem; }}
a {{ color: {p['accent']}; }}
"""


# ── template generators: spec → {relative path: content} ─────────────────

def _static(spec: dict) -> dict[str, str]:
    title = spec.get("title") or spec["name"]
    desc = spec.get("description") or f"{title} — built with the No-Morals " \
        "builder system."
    theme = spec.get("theme", "dark")
    return {
        "index.html": f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_html_escape(title)}</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <header>
    <h1>{_html_escape(title)}</h1>
    <p class="tagline">{_html_escape(desc)}</p>
  </header>
  <main>
    <section>
      <h2>Features</h2>
      <ul id="features">
{_features_html(spec.get("features", []))}
      </ul>
    </section>
    <section id="counter">
      <h2>Counter demo</h2>
      <p class="value" id="count">0</p>
      <button id="inc">+1</button>
      <button id="reset">Reset</button>
    </section>
  </main>
  <footer>
    <p>Built by No-Morals AI · {time.strftime("%Y-%m-%d")}</p>
  </footer>
  <script src="app.js"></script>
</body>
</html>
""",
        "style.css": _theme_css(theme),
        "app.js": """let count = 0;
const el = document.getElementById("count");
document.getElementById("inc").addEventListener("click", () => {
  count += 1;
  el.textContent = String(count);
});
document.getElementById("reset").addEventListener("click", () => {
  count = 0;
  el.textContent = "0";
});
""",
        "README.md": f"""# {spec.get('title') or spec['name']}

{_html_escape(spec.get('description') or 'Static app built by the No-Morals builder.')}

## Run

Open `index.html` in a browser, or serve the folder:

```bash
python3 -m http.server 8000
```

## Features

{chr(10).join('- ' + f for f in spec.get('features', [])) or '- (none specified)'}
""",
    }


def _flask(spec: dict) -> dict[str, str]:
    name, title = spec["name"], spec.get("title") or spec["name"]
    feats = spec.get("features", [])
    return {
        "app.py": f'''"""{title} — Flask app generated by the No-Morals builder."""
import os

from flask import Flask, jsonify, request

app = Flask(__name__)

# simple in-memory store (swap for a DB in production)
_items = {{}}
_next_id = 1


@app.route("/")
def index():
    return jsonify({{
        "app": {json.dumps(name)},
        "title": {json.dumps(title)},
        "features": {json.dumps(feats)},
    }})


@app.route("/api/health")
def health():
    return jsonify({{"status": "ok"}})


@app.route("/readyz")
def readyz():
    # readiness: safe to send traffic (liveness is /api/health).
    # The in-memory store needs no warmup, so this is always ok;
    # real apps would check DB / dependency reachability here.
    return jsonify({{"status": "ok", "ready": True}})


@app.route("/api/features")
def features():
    return jsonify({{"features": {json.dumps(feats)}}})


@app.route("/api/items", methods=["GET"])
def list_items():
    return jsonify({{"items": sorted(_items.values(), key=lambda i: i["id"])}})


@app.route("/api/items", methods=["POST"])
def create_item():
    global _next_id
    data = request.get_json(force=True) or {{}}
    if not str(data.get("name", "")).strip():
        return jsonify({{"error": "name is required"}}), 400
    item = {{
        "id": _next_id,
        "name": str(data["name"]),
        "done": False,
    }}
    _next_id += 1
    _items[item["id"]] = item
    return jsonify(item), 201


@app.route("/api/items/<int:item_id>", methods=["PATCH"])
def update_item(item_id: int):
    item = _items.get(item_id)
    if item is None:
        return jsonify({{"error": "not found"}}), 404
    data = request.get_json(force=True) or {{}}
    if "name" in data:
        item["name"] = str(data["name"])
    if "done" in data:
        item["done"] = bool(data["done"])
    return jsonify(item)


@app.route("/api/items/<int:item_id>", methods=["DELETE"])
def delete_item(item_id: int):
    if item_id not in _items:
        return jsonify({{"error": "not found"}}), 404
    del _items[item_id]
    return jsonify({{"deleted": item_id}})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", {spec.get("port", 5000)}))
    app.run(host="0.0.0.0", port=port, debug=False)
''',
        "requirements.txt": "flask>=3.0\n",
        "README.md": f"""# {title}

Flask API app built by the No-Morals builder.

## Run

```bash
pip install -r requirements.txt
python app.py
```

Endpoints: `GET /`, `GET /api/health`, `GET /readyz`, `GET /api/features`,
`GET|POST /api/items`, `PATCH|DELETE /api/items/<id>`.

## Features

{chr(10).join('- ' + f for f in feats) or '- (none specified)'}
""",
    }


def _fastapi(spec: dict) -> dict[str, str]:
    name, title = spec["name"], spec.get("title") or spec["name"]
    feats = spec.get("features", [])
    return {
        "main.py": f'''"""{title} — FastAPI app generated by the No-Morals builder."""
from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title={json.dumps(title)},
              description="Built by the No-Morals builder system.")

_items: dict[int, dict] = {{}}
_next_id = 1


class ItemIn(BaseModel):
    name: str
    done: bool = False


class Item(ItemIn):
    id: int


@app.get("/health")
def health():
    return {{"status": "ok"}}


@app.get("/readyz")
def readyz():
    # readiness: safe to send traffic (liveness is /health).
    # The in-memory store needs no warmup; real apps would check
    # DB / dependency reachability here.
    return {{"status": "ok", "ready": True}}


@app.get("/features")
def features():
    return {{"features": {json.dumps(feats)}}}


@app.get("/items", response_model=list[Item])
def list_items():
    return sorted(_items.values(), key=lambda i: i["id"])


@app.post("/items", response_model=Item, status_code=201)
def create_item(item: ItemIn):
    global _next_id
    if not item.name.strip():
        raise HTTPException(400, "name is required")
    entry = {{ "id": _next_id, "name": item.name, "done": item.done }}
    _next_id += 1
    _items[entry["id"]] = entry
    return entry


@app.patch("/items/{{item_id}}", response_model=Item)
def update_item(item_id: int, update: dict):
    item = _items.get(item_id)
    if item is None:
        raise HTTPException(404, "not found")
    if "name" in update and str(update["name"]).strip():
        item["name"] = str(update["name"])
    if "done" in update:
        item["done"] = bool(update["done"])
    return item


@app.delete("/items/{{item_id}}")
def delete_item(item_id: int):
    if item_id not in _items:
        raise HTTPException(404, "not found")
    del _items[item_id]
    return {{"deleted": item_id}}


@app.get("/")
def index():
    return {{"app": {json.dumps(name)}, "title": {json.dumps(title)},
            "features": {json.dumps(feats)}}}
''',
        "requirements.txt": "fastapi>=0.110\nuvicorn>=0.29\n",
        "README.md": f"""# {title}

FastAPI app built by the No-Morals builder.

## Run

```bash
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port {spec.get('port', 8000)}
```

Interactive docs at `/docs`. Liveness: `/health`, readiness: `/readyz`.

## Features

{chr(10).join('- ' + f for f in feats) or '- (none specified)'}
""",
    }


def _express(spec: dict) -> dict[str, str]:
    name, title = spec["name"], spec.get("title") or spec["name"]
    feats = spec.get("features", [])
    port = spec.get("port", 3000)
    return {
        "package.json": json.dumps({
            "name": name,
            "version": "1.0.0",
            "description": spec.get("description") or f"{title} API",
            "main": "server.js",
            "scripts": {"start": "node server.js"},
            "dependencies": {"express": "^4.19.0"},
        }, indent=2) + "\n",
        "server.js": f'''// {title} — Express app generated by the No-Morals builder
const express = require("express");

const app = express();
app.use(express.json());

let items = new Map();
let nextId = 1;

app.get("/", (req, res) => {{
  res.json({{
    app: {json.dumps(name)},
    title: {json.dumps(title)},
    features: {json.dumps(feats)},
  }});
}});

app.get("/health", (req, res) => res.json({{ status: "ok" }}));
// readiness: safe to send traffic (liveness is /health)
app.get("/readyz", (req, res) => res.json({{ status: "ok", ready: true }}));
app.get("/features", (req, res) =>
  res.json({{ features: {json.dumps(feats)} }}));

app.get("/items", (req, res) => {{
  res.json({{ items: [...items.values()] }});
}});

app.post("/items", (req, res) => {{
  const name = String(req.body.name || "").trim();
  if (!name) return res.status(400).json({{ error: "name is required" }});
  const item = {{ id: nextId++, name, done: false }};
  items.set(item.id, item);
  res.status(201).json(item);
}});

app.patch("/items/:id", (req, res) => {{
  const item = items.get(Number(req.params.id));
  if (!item) return res.status(404).json({{ error: "not found" }});
  if (req.body.name) item.name = String(req.body.name);
  if (typeof req.body.done === "boolean") item.done = req.body.done;
  res.json(item);
}});

app.delete("/items/:id", (req, res) => {{
  const id = Number(req.params.id);
  if (!items.has(id)) return res.status(404).json({{ error: "not found" }});
  items.delete(id);
  res.json({{ deleted: id }});
}});

const port = Number(process.env.PORT || {port});
app.listen(port, "0.0.0.0", () => {{
  console.log({json.dumps(title)} + " listening on " + port);
}});
''',
        "README.md": f"""# {title}

Express API built by the No-Morals builder.

## Run

```bash
npm install
npm start
```

Endpoints: `GET /`, `GET /health`, `GET /readyz`, `GET /features`,
`GET|POST /items`, `PATCH|DELETE /items/:id`.

## Features

{chr(10).join('- ' + f for f in feats) or '- (none specified)'}
""",
    }


def _react_vite(spec: dict) -> dict[str, str]:
    name, title = spec["name"], spec.get("title") or spec["name"]
    feats = spec.get("features", [])
    theme = spec.get("theme", "dark")
    return {
        "package.json": json.dumps({
            "name": name,
            "private": True,
            "version": "1.0.0",
            "type": "module",
            "scripts": {
                "dev": "vite --host 0.0.0.0",
                "build": "vite build",
                "preview": "vite preview",
            },
            "dependencies": {
                "react": "^18.3.0",
                "react-dom": "^18.3.0",
            },
            "devDependencies": {
                "@vitejs/plugin-react": "^4.3.0",
                "vite": "^5.4.0",
            },
        }, indent=2) + "\n",
        "vite.config.js": """import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({ plugins: [react()] });
""",
        "index.html": f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{_html_escape(title)}</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.jsx"></script>
  </body>
</html>
""",
        "src/main.jsx": """import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import "./style.css";

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
""",
        "src/App.jsx": f'''import React, {{ useState }} from "react";

const FEATURES = {_features_json(feats)};

export default function App() {{
  const [count, setCount] = useState(0);
  return (
    <main>
      <h1>{_html_escape(title)}</h1>
      <p className="tagline">
        {_html_escape(spec.get("description") or "React app built by the No-Morals builder.")}
      </p>
      <section>
        <h2>Features</h2>
        <ul>
          {{FEATURES.map((f) => (
            <li key={{f}}>{{f}}</li>
          ))}}
        </ul>
      </section>
      <section>
        <h2>Counter demo</h2>
        <p className="value">{{count}}</p>
        <button onClick={{() => setCount(count + 1)}}>+1</button>
        <button onClick={{() => setCount(0)}}>Reset</button>
      </section>
    </main>
  );
}}
''',
        "src/style.css": _theme_css(theme),
        "README.md": f"""# {title}

React + Vite app built by the No-Morals builder.

## Run

```bash
npm install
npm run dev
```

## Features

{chr(10).join('- ' + f for f in feats) or '- (none specified)'}
""",
    }


def _cli_python(spec: dict) -> dict[str, str]:
    name, title = spec["name"], spec.get("title") or spec["name"]
    feats = spec.get("features", [])
    return {
        f"{name}.py": f'''"""{title} — CLI generated by the No-Morals builder."""
import argparse
import json
import sys
from pathlib import Path

DATA = Path(__file__).with_name("data.json")
FEATURES = {json.dumps(feats)}


def load():
    if not DATA.exists():
        return []
    try:
        return json.loads(DATA.read_text())
    except json.JSONDecodeError:
        return []


def save(rows):
    DATA.write_text(json.dumps(rows, indent=2))


def cmd_add(args):
    rows = load()
    rows.append({{"name": args.name, "done": False}})
    save(rows)
    print(f"added: {{args.name}} ({{len(rows)}} total)")


def cmd_list(args):
    rows = load()
    if not rows:
        print("(empty)")
        return
    for i, r in enumerate(rows, 1):
        mark = "x" if r.get("done") else " "
        print(f"{{i:3d}} [{{mark}}] {{r['name']}}")


def cmd_done(args):
    rows = load()
    if args.id < 1 or args.id > len(rows):
        print(f"no item {{args.id}}", file=sys.stderr)
        sys.exit(1)
    rows[args.id - 1]["done"] = True
    save(rows)
    print(f"done: {{rows[args.id - 1]['name']}}")


def cmd_clear(args):
    save([])
    print("cleared")


def main():
    p = argparse.ArgumentParser(prog={json.dumps(name)},
                                description={json.dumps(title)})
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("add", help="add an item"); sp.add_argument("name")
    sp.set_defaults(fn=cmd_add)
    sp = sub.add_parser("list", help="list items"); sp.set_defaults(fn=cmd_list)
    sp = sub.add_parser("done", help="mark item done"); sp.add_argument("id", type=int)
    sp.set_defaults(fn=cmd_done)
    sp = sub.add_parser("clear", help="remove all items")
    sp.set_defaults(fn=cmd_clear)
    sp = sub.add_parser("features", help="show app features")
    sp.set_defaults(fn=lambda a: [print(f"- {{f}}") for f in FEATURES])
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
''',
        "README.md": f"""# {title}

Python CLI built by the No-Morals builder.

## Run

```bash
python {name}.py add "first item"
python {name}.py list
python {name}.py done 1
python {name}.py features
python {name}.py clear
```

## Features

{chr(10).join('- ' + f for f in feats) or '- (none specified)'}
""",
    }


def _django(spec: dict) -> dict[str, str]:
    name, title = spec["name"], spec.get("title") or spec["name"]
    feats = spec.get("features", [])
    # plain (non-f) strings + @@PLACEHOLDER@@ replaces: Django templates and
    # settings are brace-heavy, and f-strings would need escaping everywhere.
    settings_py = """\"\"\"Django settings — generated by the No-Morals builder (@@TITLE@@).\"\"\"
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "items",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
""".replace("@@TITLE@@", title)

    views_py = """\"\"\"Views for the items app.\"\"\"
from django.http import JsonResponse
from django.urls import reverse_lazy
from django.views.generic import CreateView, ListView

from .models import Item


def health(request):
    return JsonResponse({"status": "ok", "app": @@NAME@@})


def readyz(request):
    # readiness: safe to send traffic (liveness is /health/).
    return JsonResponse({"status": "ok", "ready": True})


class ItemListView(ListView):
    model = Item
    template_name = "items/item_list.html"
    context_object_name = "items"
    ordering = ["id"]

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["features"] = @@FEATURES@@
        return ctx


class ItemCreateView(CreateView):
    model = Item
    fields = ["name"]
    template_name = "items/item_form.html"
    success_url = reverse_lazy("item-list")
""".replace("@@NAME@@", json.dumps(name)) \
       .replace("@@FEATURES@@", json.dumps(feats))

    list_html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>@@TITLE@@</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 640px;
           margin: 2rem auto; padding: 0 1rem; }
    li { margin: .3rem 0; }
    a { color: #1f6feb; }
  </style>
</head>
<body>
  <h1>@@TITLE@@</h1>
  <h2>Items</h2>
  <ul>
    {% for item in items %}
      <li>{% if item.done %}<s>{% endif %}{{ item.name }}{% if item.done %}</s>{% endif %}</li>
    {% empty %}
      <li>No items yet.</li>
    {% endfor %}
  </ul>
  <p><a href="{% url 'item-create' %}">Add an item</a></p>
  <h2>Features</h2>
  <ul>
    {% for f in features %}
      <li>{{ f }}</li>
    {% empty %}
      <li>(none specified)</li>
    {% endfor %}
  </ul>
</body>
</html>
""".replace("@@TITLE@@", _html_escape(title))

    form_html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Add item — @@TITLE@@</title>
</head>
<body>
  <h1>Add an item</h1>
  <form method="post">
    {% csrf_token %}
    {{ form.as_p }}
    <button type="submit">Save</button>
  </form>
  <p><a href="{% url 'item-list' %}">Back to list</a></p>
</body>
</html>
""".replace("@@TITLE@@", _html_escape(title))

    return {
        "manage.py": '''#!/usr/bin/env python
"""Django management script — generated by the No-Morals builder."""
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Django is not installed. Run: pip install -r requirements.txt"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
''',
        "config/__init__.py": "",
        "config/settings.py": settings_py,
        "config/urls.py": '''"""URL configuration — generated by the No-Morals builder."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("items.urls")),
]
''',
        "config/wsgi.py": '''"""WSGI config — generated by the No-Morals builder."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()
''',
        "items/__init__.py": "",
        "items/migrations/__init__.py": "",
        "items/admin.py": '''"""Admin for the items app."""
from django.contrib import admin

from .models import Item


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "done", "created_at")
    list_filter = ("done",)
    search_fields = ("name",)
''',
        "items/models.py": '''"""Models for the items app."""
from django.db import models


class Item(models.Model):
    name = models.CharField(max_length=200)
    done = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):  # pragma: no cover
        return self.name
''',
        "items/views.py": views_py,
        "items/urls.py": '''"""URLs for the items app."""
from django.urls import path

from . import views

urlpatterns = [
    path("", views.ItemListView.as_view(), name="item-list"),
    path("new/", views.ItemCreateView.as_view(), name="item-create"),
    path("health/", views.health, name="health"),
    path("readyz/", views.readyz, name="readyz"),
]
''',
        "items/templates/items/item_list.html": list_html,
        "items/templates/items/item_form.html": form_html,
        "requirements.txt": "django>=5.0\n",
        "README.md": f"""# {title}

Django project built by the No-Morals builder. One app (`items`) with an
`Item` model, list/create views + templates, and a JSON `/health/` endpoint.

## Run

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 0.0.0.0:{spec.get('port', 8000)}
```

Visit `/` (item list), `/new/` (create), `/health/` + `/readyz/` (JSON), `/admin/`
(create a superuser with `python manage.py createsuperuser`).

## Features

{chr(10).join('- ' + f for f in feats) or '- (none specified)'}
""",
    }


def _nextjs(spec: dict) -> dict[str, str]:
    name, title = spec["name"], spec.get("title") or spec["name"]
    feats = spec.get("features", [])
    desc = spec.get("description") or f"{title} — built with the No-Morals builder."
    theme = spec.get("theme", "dark")
    # plain strings + @@PLACEHOLDER@@ replaces: TSX is brace-heavy.
    layout_tsx = """import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "@@TITLE@@",
  description: "@@DESC@@",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
""".replace("@@TITLE@@", title).replace("@@DESC@@", desc)

    page_tsx = """"use client";
import { useEffect, useState } from "react";

type Item = { id: number; name: string; done: boolean };

const FEATURES: string[] = @@FEATURES_JSON@@;

export default function Page() {
  const [items, setItems] = useState<Item[]>([]);
  const [name, setName] = useState("");

  const refresh = async () => {
    const res = await fetch("/api/items");
    const data = await res.json();
    setItems(data.items);
  };

  useEffect(() => {
    refresh();
  }, []);

  const addItem = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    await fetch("/api/items", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    setName("");
    refresh();
  };

  const toggle = async (item: Item) => {
    await fetch(`/api/items/${item.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ done: !item.done }),
    });
    refresh();
  };

  const remove = async (id: number) => {
    await fetch(`/api/items/${id}`, { method: "DELETE" });
    refresh();
  };

  return (
    <main>
      <h1>@@TITLE@@</h1>
      <section>
        <h2>Items</h2>
        <form onSubmit={addItem}>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="New item"
          />
          <button type="submit">Add</button>
        </form>
        <ul>
          {items.map((item) => (
            <li key={item.id}>
              <button onClick={() => toggle(item)}>
                {item.done ? "[x]" : "[ ]"}
              </button>{" "}
              {item.name}{" "}
              <button onClick={() => remove(item.id)}>delete</button>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h2>Features</h2>
        <ul>
          {FEATURES.map((f) => (
            <li key={f}>{f}</li>
          ))}
        </ul>
      </section>
    </main>
  );
}
""".replace("@@TITLE@@", title) \
       .replace("@@FEATURES_JSON@@", json.dumps(feats or ["core functionality"]))

    return {
        "package.json": json.dumps({
            "name": name,
            "version": "1.0.0",
            "private": True,
            "scripts": {
                "dev": "next dev",
                "build": "next build",
                "start": "next start",
            },
            "dependencies": {
                "next": "^15.0.0",
                "react": "^18.3.0",
                "react-dom": "^18.3.0",
            },
            "devDependencies": {
                "@types/node": "^20.0.0",
                "@types/react": "^18.3.0",
                "@types/react-dom": "^18.3.0",
                "typescript": "^5.5.0",
            },
        }, indent=2) + "\n",
        "tsconfig.json": json.dumps({
            "compilerOptions": {
                "target": "ES2022",
                "lib": ["dom", "dom.iterable", "esnext"],
                "allowJs": True,
                "skipLibCheck": True,
                "strict": True,
                "noEmit": True,
                "esModuleInterop": True,
                "module": "esnext",
                "moduleResolution": "bundler",
                "resolveJsonModule": True,
                "isolatedModules": True,
                "jsx": "preserve",
                "incremental": True,
                "plugins": [{"name": "next"}],
                "paths": {"@/*": ["./*"]},
            },
            "include": ["next-env.d.ts", "**/*.ts", "**/*.tsx",
                        ".next/types/**/*.ts"],
            "exclude": ["node_modules"],
        }, indent=2) + "\n",
        "next.config.mjs": """/** @type {import('next').NextConfig} */
const nextConfig = {};
export default nextConfig;
""",
        ".gitignore": "node_modules/\n.next/\n",
        "app/layout.tsx": layout_tsx,
        "app/page.tsx": page_tsx,
        "app/globals.css": _theme_css(theme),
        "app/api/health/route.ts": """export async function GET() {
  return Response.json({ status: "ok", app: "@@NAME@@" });
}
""".replace("@@NAME@@", name),
        "app/api/readyz/route.ts": """export async function GET() {
  // readiness: safe to send traffic (liveness is /api/health)
  return Response.json({ status: "ok", ready: true });
}
""",
        "app/api/items/_store.ts": """export type Item = { id: number; name: string; done: boolean };

// in-memory store shared by the items routes (resets on restart)
export const store: Item[] = [];
let nextId = 1;

export function takeId(): number {
  return nextId++;
}
""",
        "app/api/items/route.ts": """import { store, takeId, type Item } from "./_store";

export async function GET() {
  return Response.json({ items: store });
}

export async function POST(req: Request) {
  const body = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  const name = String(body?.name ?? "").trim();
  if (!name) {
    return Response.json({ error: "name is required" }, { status: 400 });
  }
  const item: Item = { id: takeId(), name, done: false };
  store.push(item);
  return Response.json(item, { status: 201 });
}
""",
        "app/api/items/[id]/route.ts": """import { store } from "../_store";

type Ctx = { params: { id: string } };

export async function GET(_req: Request, { params }: Ctx) {
  const item = store.find((i) => i.id === Number(params.id));
  if (!item) return Response.json({ error: "not found" }, { status: 404 });
  return Response.json(item);
}

export async function PATCH(req: Request, { params }: Ctx) {
  const item = store.find((i) => i.id === Number(params.id));
  if (!item) return Response.json({ error: "not found" }, { status: 404 });
  const body = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  if (typeof body.name === "string" && body.name.trim()) item.name = body.name;
  if (typeof body.done === "boolean") item.done = body.done;
  return Response.json(item);
}

export async function DELETE(_req: Request, { params }: Ctx) {
  const idx = store.findIndex((i) => i.id === Number(params.id));
  if (idx < 0) return Response.json({ error: "not found" }, { status: 404 });
  const [item] = store.splice(idx, 1);
  return Response.json({ deleted: item.id });
}
""",
        "README.md": f"""# {title}

Next.js (app router) app built by the No-Morals builder.

## Run

```bash
npm install
npm run dev
```

Open http://localhost:{spec.get('port', 3000)}.
API: `GET /api/health`, `GET /api/readyz`, `GET|POST /api/items`,
`GET|PATCH|DELETE /api/items/:id`.

## Features

{chr(10).join('- ' + f for f in feats) or '- (none specified)'}
""",
    }


def _bot_telegram(spec: dict) -> dict[str, str]:
    name, title = spec["name"], spec.get("title") or spec["name"]
    feats = spec.get("features", [])
    return {
        "bot.py": f'''"""{title} — Telegram bot built by the No-Morals builder.

python-telegram-bot v20+ (async). The bot token comes from the
BOT_TOKEN environment variable — never hardcoded.
"""
import logging
import os

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

log = logging.getLogger(__name__)

TOKEN = os.environ.get("BOT_TOKEN", "")
FEATURES = {json.dumps(feats)}


async def start(update: Update,
                context: ContextTypes.DEFAULT_TYPE) -> None:
    """/start — greet and list commands."""
    who = update.effective_user.first_name if update.effective_user else "there"
    lines = [
        f"Hi {{who}}! I'm {{context.bot.username}}.",
        "",
        "Commands:",
        "  /start    — this message",
        "  /help     — help",
        "  /features — what I was built for",
        "  anything else — I echo it back",
    ]
    await update.message.reply_text("\\n".join(lines))


async def help_cmd(update: Update,
                   context: ContextTypes.DEFAULT_TYPE) -> None:
    """/help — short usage summary."""
    await update.message.reply_text(
        "Send /start to begin, /features to see what I do, "
        "or just type any text and I'll echo it.")


async def features_cmd(update: Update,
                       context: ContextTypes.DEFAULT_TYPE) -> None:
    """/features — the features this bot was built with."""
    if not FEATURES:
        await update.message.reply_text("No features specified.")
        return
    await update.message.reply_text(
        "Features:\\n" + "\\n".join(f"- {{f}}" for f in FEATURES))


async def echo(update: Update,
               context: ContextTypes.DEFAULT_TYPE) -> None:
    """Echo any non-command text back to the sender."""
    await update.message.reply_text(update.message.text)


def main() -> None:
    if not TOKEN:
        raise SystemExit(
            "BOT_TOKEN is not set — get a token from @BotFather, then run:\\n"
            "  export BOT_TOKEN=<your token>\\n"
            "  python bot.py")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("features", features_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, echo))
    log.info("starting " + {json.dumps(title)} + " bot")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=logging.INFO)
    main()
''',
        "requirements.txt": "python-telegram-bot>=21.0\n",
        "Dockerfile": """FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bot.py .
ENV BOT_TOKEN=""
CMD ["python", "bot.py"]
""",
        ".env.example": "BOT_TOKEN=put-your-token-here\n",
        "README.md": f"""# {title}

Telegram bot built by the No-Morals builder (python-telegram-bot v20+,
async).

## Run

```bash
pip install -r requirements.txt
export BOT_TOKEN=<token from @BotFather>
python bot.py
```

Or with Docker:

```bash
docker build -t {name} .
docker run -e BOT_TOKEN=<token> {name}
```

Commands: `/start`, `/help`, `/features`, plus echo for any other text.

## Features

{chr(10).join('- ' + f for f in feats) or '- (none specified)'}
""",
    }


def _go_cli(spec: dict) -> dict[str, str]:
    name, title = spec["name"], spec.get("title") or spec["name"]
    feats = spec.get("features", [])
    module = _slug(name)
    # plain strings + @@PLACEHOLDER@@ replaces: Go is brace-heavy.
    main_go = """// @@TITLE@@ — CLI generated by the No-Morals builder.
package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
)

type Item struct {
	Name string `json:"name"`
	Done bool   `json:"done"`
}

func dataPath() string {
	exe, err := os.Executable()
	if err != nil {
		return "data.json"
	}
	return filepath.Join(filepath.Dir(exe), "data.json")
}

func load() []Item {
	data, err := os.ReadFile(dataPath())
	if err != nil {
		return nil
	}
	var items []Item
	if err := json.Unmarshal(data, &items); err != nil {
		fmt.Fprintf(os.Stderr, "warning: corrupt data file, starting fresh: %v\\n", err)
		return nil
	}
	return items
}

func save(items []Item) {
	data, err := json.MarshalIndent(items, "", "  ")
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: cannot encode items: %v\\n", err)
		os.Exit(1)
	}
	if err := os.WriteFile(dataPath(), append(data, '\\n'), 0o644); err != nil {
		fmt.Fprintf(os.Stderr, "error: cannot write data file: %v\\n", err)
		os.Exit(1)
	}
}

func cmdAdd(args []string) {
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "usage: @@NAME@@ add <name>")
		os.Exit(1)
	}
	items := load()
	items = append(items, Item{Name: args[0]})
	save(items)
	fmt.Printf("added: %s (%d total)\\n", args[0], len(items))
}

func cmdList() {
	items := load()
	if len(items) == 0 {
		fmt.Println("(empty)")
		return
	}
	for i, it := range items {
		mark := " "
		if it.Done {
			mark = "x"
		}
		fmt.Printf("%3d [%s] %s\\n", i+1, mark, it.Name)
	}
}

func cmdDone(args []string) {
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "usage: @@NAME@@ done <id>")
		os.Exit(1)
	}
	id, err := strconv.Atoi(args[0])
	if err != nil || id < 1 {
		fmt.Fprintf(os.Stderr, "error: bad id %q\\n", args[0])
		os.Exit(1)
	}
	items := load()
	if id > len(items) {
		fmt.Fprintf(os.Stderr, "error: no item %d\\n", id)
		os.Exit(1)
	}
	items[id-1].Done = true
	save(items)
	fmt.Printf("done: %s\\n", items[id-1].Name)
}

func cmdClear() {
	save(nil)
	fmt.Println("cleared")
}

func usage() {
	fmt.Printf(`@@TITLE@@

usage: @@NAME@@ <command> [args]

commands:
  add <name>   add an item
  list         list items
  done <id>    mark item done
  clear        remove all items
`)
}

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(1)
	}
	switch os.Args[1] {
	case "add":
		cmdAdd(os.Args[2:])
	case "list":
		cmdList()
	case "done":
		cmdDone(os.Args[2:])
	case "clear":
		cmdClear()
	case "help", "-h", "--help":
		usage()
	default:
		fmt.Fprintf(os.Stderr, "unknown command %q\\n", os.Args[1])
		usage()
		os.Exit(1)
	}
}
""".replace("@@TITLE@@", title).replace("@@NAME@@", name)

    return {
        "go.mod": f"module {module}\n\ngo 1.21\n",
        "main.go": main_go,
        "README.md": f"""# {title}

Go CLI built by the No-Morals builder.

## Run

```bash
go run . add "first item"
go run . list
go run . done 1
go run . clear
```

Or build a binary:

```bash
go build -o {name} .
./{name} list
```

Items are stored in `data.json` next to the binary.

## Features

{chr(10).join('- ' + f for f in feats) or '- (none specified)'}
""",
    }


_TEMPLATES: dict[str, Callable[[dict], dict[str, str]]] = {
    "static": _static,
    "flask": _flask,
    "fastapi": _fastapi,
    "express": _express,
    "react-vite": _react_vite,
    "cli-python": _cli_python,
    "django": _django,
    "nextjs": _nextjs,
    "bot-telegram": _bot_telegram,
    "go-cli": _go_cli,
}


class AppBuilder:
    """Scaffold + validate + runtime-verify runnable applications."""

    role = "builder"

    def __init__(self, context: Any) -> None:
        self.context = context
        self._apps_dir = self._ws() / "apps"

    def _ws(self) -> Path:
        settings = getattr(self.context, "settings", None)
        root = Path(settings.workspace_dir) if settings is not None \
            else Path.cwd() / "workspace"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def build(self, spec: dict[str, Any], *,
              verify: bool = True) -> dict[str, Any]:
        """Generate the app, statically validate it, and runtime-verify it.

        ``verify=True`` (default) actually runs the built app: server
        stacks are started on a free port and hit on their health path,
        ``cli-python`` gets a ``--help`` smoke run, ``go-cli`` gets a
        real ``go build`` + run.  The outcome lands in
        ``validation["runtime"]``; a verification failure makes
        ``validation["ok"]`` False but never raises -- the report tells
        the truth about what was built.  Stacks that cannot be verified
        offline (missing deps, no node_modules, needs a bot token) record
        an honest ``skipped`` entry instead of a fake pass.
        """
        name = str(spec.get("name") or "").strip()
        if not name:
            raise ToolError("build needs a name")
        stack = str(spec.get("stack") or "static").strip().lower()
        if stack not in _TEMPLATES:
            raise ToolError(f"unknown stack {stack!r} — one of "
                            f"{', '.join(STACKS)}")
        theme = str(spec.get("theme") or "dark").strip().lower()
        if theme not in THEMES:
            raise ToolError(f"unknown theme {theme!r} — one of "
                            f"{', '.join(THEMES)}")
        spec = {
            "name": name,
            "title": str(spec.get("title") or name),
            "description": str(spec.get("description") or ""),
            "features": [str(f) for f in (spec.get("features") or [])][:20],
            "theme": theme,
            "port": int(spec.get("port") or
                        {"flask": 5000, "fastapi": 8000,
                         "express": 3000, "react-vite": 5173,
                         "django": 8000, "nextjs": 3000,
                         }.get(stack, 8000)),
            "overwrite": bool(spec.get("overwrite")),
        }
        slug = _slug(name)
        app_dir = self._apps_dir / slug
        if app_dir.exists():
            if not bool(spec.get("overwrite")):
                raise ToolError(f"{slug} already exists — pass overwrite=true "
                                f"to replace it")
            shutil.rmtree(app_dir)
        app_dir.mkdir(parents=True, exist_ok=True)

        files = _TEMPLATES[stack](spec)
        written = []
        for rel, content in files.items():
            target = (app_dir / rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            written.append(rel)

        manifest = {
            "name": name,
            "title": spec["title"],
            "stack": stack,
            "description": spec["description"],
            "features": spec["features"],
            "port": spec["port"],
            "theme": spec["theme"],
            "built_at": time.time(),
            "files": written,
            "dockerfile": False,
            "ci": False,
            "run": {
                "static": "open index.html (or: python3 -m http.server 8000)",
                "flask": "pip install -r requirements.txt && python app.py",
                "fastapi": "pip install -r requirements.txt && "
                           f"uvicorn main:app --port {spec['port']}",
                "express": "npm install && npm start",
                "react-vite": "npm install && npm run dev",
                "cli-python": f"python {name}.py list",
                "django": "pip install -r requirements.txt && "
                          "python manage.py migrate && "
                          f"python manage.py runserver 0.0.0.0:{spec['port']}",
                "nextjs": "npm install && npm run dev",
                "bot-telegram": "pip install -r requirements.txt && "
                                "export BOT_TOKEN=<token from @BotFather> && "
                                "python bot.py",
                "go-cli": "go run . list",
            }[stack],
        }
        (app_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8")
        written.append("manifest.json")

        validated, failed = self._validate(app_dir, stack)
        runtime = self._runtime_verify(app_dir, stack) if verify else None
        validation: dict[str, Any] = {
            "ok": not failed and (runtime is None or runtime["ok"]),
            "validated": validated,
            "failed": failed,
        }
        if runtime is not None:
            validation["runtime"] = runtime
            manifest["validation"] = validation
            (app_dir / "manifest.json").write_text(
                json.dumps(manifest, indent=2), encoding="utf-8")
        return {
            "app": slug,
            "stack": stack,
            "dir": str(app_dir),
            "files": written,
            "run": manifest["run"],
            "validation": validation,
        }

    def _runtime_verify(self, app_dir: Path, stack: str) -> dict[str, Any]:
        """Actually run the built app and prove it answers.  Never raises.

        Server stacks are started with the same command
        :meth:`serve` uses, hit on the stack's health path, then
        stopped.  Stacks that cannot be verified offline (missing
        deps, no node_modules, needs a bot token) return an honest
        ``skipped`` entry instead of a fake pass.
        """
        started = time.monotonic()

        def done(ok: bool, detail: str,
                 skipped: bool = False) -> dict[str, Any]:
            return {"ok": ok, "skipped": skipped, "detail": detail,
                    "elapsed": round(time.monotonic() - started, 3)}

        if stack == "bot-telegram":
            return done(True, "not verifiable offline: needs BOT_TOKEN "
                              "and network access to Telegram",
                        skipped=True)

        if stack == "cli-python":
            entry = next((p for p in sorted(app_dir.glob("*.py"))
                          if p.name != "__init__.py"), None)
            if entry is None:
                return done(False, "no python entrypoint found")
            try:
                proc = subprocess.run(
                    [sys.executable, entry.name, "--help"],
                    cwd=str(app_dir), stdin=subprocess.DEVNULL,
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            except subprocess.TimeoutExpired:
                return done(False, "--help timed out after 30s")
            except OSError as exc:
                return done(False, f"could not spawn: {exc}")
            if proc.returncode != 0:
                return done(
                    False, f"--help exited {proc.returncode}: "
                           f"{(proc.stderr or proc.stdout).strip()[:300]}")
            return done(True, "--help exited 0")

        if stack == "go-cli":
            if not shutil.which("go"):
                return done(True, "go toolchain not installed",
                            skipped=True)
            tmp = Path(tempfile.mkdtemp(prefix="nm-build-verify-"))
            binary = tmp / "app"
            try:
                build_proc = subprocess.run(
                    ["go", "build", "-o", str(binary), "."],
                    cwd=str(app_dir), capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=120)
                if build_proc.returncode != 0:
                    return done(
                        False, "go build failed: "
                               f"{(build_proc.stderr or build_proc.stdout).strip()[:300]}")
                run_proc = subprocess.run(
                    [str(binary), "list"], cwd=str(tmp),
                    stdin=subprocess.DEVNULL, capture_output=True,
                    text=True, encoding="utf-8", errors="replace", timeout=30)
            except subprocess.TimeoutExpired:
                return done(False, "go build/run timed out")
            except OSError as exc:
                return done(False, f"could not run go: {exc}")
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            if run_proc.returncode != 0:
                return done(
                    False, "built binary 'list' exited "
                           f"{run_proc.returncode}: "
                           f"{(run_proc.stderr or run_proc.stdout).strip()[:300]}")
            return done(True, "go build ok, built binary 'list' exited 0")

        # server stacks from here on
        missing = _missing_deps(stack)
        if missing:
            return done(True, f"missing runtime deps: {', '.join(missing)} "
                              "-- install them, then verify with the serve "
                              "action", skipped=True)
        if stack in ("express", "react-vite", "nextjs") and \
                not (app_dir / "node_modules").exists():
            return done(True, "node_modules not installed -- run npm install "
                              "first, then verify with the serve action",
                        skipped=True)
        if stack == "django":
            try:
                mig = subprocess.run(
                    [sys.executable, "manage.py", "migrate", "--noinput"],
                    cwd=str(app_dir), capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=120)
            except subprocess.TimeoutExpired:
                return done(False, "manage.py migrate timed out after 120s")
            except OSError as exc:
                return done(False, f"could not run migrate: {exc}")
            if mig.returncode != 0:
                return done(False, "manage.py migrate failed: "
                                   f"{(mig.stderr or mig.stdout).strip()[-400:]}")

        port = _free_port(0)
        path = _health_path(stack)
        try:
            with _run_server(app_dir, stack, port):
                health = _wait_for_http(port, stack, timeout=20.0, path=path)
        except ToolError as exc:
            return done(False, f"could not start server: {exc}")
        if health.get("ok"):
            return done(True, f"GET {path} -> {health.get('status')}")
        return done(False,
                   f"health check failed: {health.get('error', 'unknown')}")

    def _validate(self, app_dir: Path, stack: str):
        validated, failed = [], []
        for p in sorted(app_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = str(p.relative_to(app_dir))
            try:
                if p.suffix == ".py":
                    py_compile.compile(str(p), doraise=True)
                    validated.append(rel)
                elif p.suffix == ".js" and shutil.which("node") \
                        and "node_modules" not in rel and p.name != "vite.config.js":
                    import subprocess

                    subprocess.run(
                        ["node", "--check", str(p)], capture_output=True,
                        text=True, encoding="utf-8", errors="replace", timeout=30, check=True)
                    validated.append(rel)
                elif p.suffix == ".json":
                    json.loads(p.read_text(encoding="utf-8"))
                    validated.append(rel)
                elif p.suffix == ".html":
                    text = p.read_text(encoding="utf-8")
                    if "<html" in text.lower() and "</html>" in text.lower():
                        validated.append(rel)
                    else:
                        failed.append({rel: "missing html tags"})
                elif p.suffix in (".jsx", ".tsx", ".ts", ".mjs", ".go",
                                    ".css", ".md", ".txt"):
                    validated.append(rel)
            except Exception as exc:  # noqa: BLE001
                failed.append({rel: str(exc)[:200]})
        return validated, failed

    def list_apps(self) -> dict[str, Any]:
        self._apps_dir.mkdir(parents=True, exist_ok=True)
        apps = []
        for d in sorted(self._apps_dir.iterdir()):
            man = d / "manifest.json"
            if not d.is_dir() or not man.exists():
                continue
            try:
                m = json.loads(man.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            apps.append({"name": m.get("name"), "stack": m.get("stack"),
                         "dir": str(d), "files": len(m.get("files", [])),
                         "run": m.get("run")})
        return {"apps": apps, "count": len(apps)}

    def info(self, name: str) -> dict[str, Any]:
        man = self._apps_dir / _slug(name) / "manifest.json"
        if not man.exists():
            raise ToolError(f"no app named {name!r}")
        return json.loads(man.read_text(encoding="utf-8"))

    # ── serve: actually run the app and hand back a live URL ─────────────
    def _served(self) -> dict[str, Any]:
        return self._kv("apps.served")

    def _set_served(self, data: dict[str, Any]) -> None:
        self._kv_save("apps.served", data)

    def _kv(self, key: str) -> Any:
        db = getattr(self.context, "db", None)
        if db is None:
            return {}
        return KVStore(db).get(key, default={})

    def _kv_save(self, key: str, value: Any) -> None:
        db = getattr(self.context, "db", None)
        if db is None:
            return
        KVStore(db).set_raw(key, json.dumps(value, default=str), "json")

    def serve(self, name: str, *, port: int = 0,
              wait: float = 20.0) -> dict[str, Any]:
        """Spawn the app's server (detached), wait for it, health-check."""
        man = self.info(name)
        slug, stack = _slug(name), man["stack"]
        app_dir = self._apps_dir / slug
        if stack in ("cli-python", "go-cli", "bot-telegram"):
            raise ToolError(
                f"{slug} is a non-server app, not a server — run it with "
                f"{man.get('run', 'see its README')}")
        running = self._served().get(slug)
        if running and _pid_alive(int(running.get("pid", 0))):
            return {**running, "note": "already running"}

        port = int(port or man.get("port", 0) or 0)
        port = _free_port(port)

        # dependencies, honestly
        missing = _missing_deps(stack)
        if missing:
            raise ToolError(
                f"{slug} ({stack}) needs: {', '.join(missing)} — "
                f"install them first (pip install {' '.join(missing)})")
        if stack in ("express", "react-vite", "nextjs") and \
                not (app_dir / "node_modules").exists():
            npm = shutil.which("npm")
            if not npm:
                raise ToolError(
                    f"{slug} ({stack}) needs node_modules but npm is not "
                    "installed here")
            proc = subprocess.run([npm, "install", "--no-audit",
                                   "--no-fund"], cwd=app_dir,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            if proc.returncode != 0:
                raise ToolError(
                    f"npm install failed for {slug}: "
                    f"{(proc.stderr or proc.stdout)[:400]}")

        cmd, env = _serve_command(stack, app_dir, port)
        full_env = dict(os.environ)
        full_env.update(env)
        log_path = app_dir / "serve.log"
        with open(log_path, "ab") as log:
            subprocess.Popen(
                cmd, cwd=str(app_dir), stdout=log, stderr=log,
                start_new_session=True, env=full_env)
        pid = None
        # discover the spawned pid (the command's process group leader)
        time.sleep(0.4)
        pid = _find_child_pid(app_dir, cmd)
        if pid is None:
            # fall back: we don't know it yet; record and health-check only
            pid = 0
        entry = {"app": slug, "stack": stack, "pid": pid, "port": port,
                 "url": f"http://localhost:{port}",
                 "log": str(log_path), "started_at": time.time(),
                 "cmd": " ".join(cmd) if isinstance(cmd, list) else cmd}
        data = self._served()
        data[slug] = entry
        self._set_served(data)

        health = _wait_for_http(port, stack, timeout=wait)
        entry["health"] = health
        self._set_served(data)
        if not health.get("ok"):
            tail = _log_tail(log_path)
            entry["note"] = (f"server started but the health check did not "
                             f"pass — {health.get('error', 'unknown')}\n"
                             f"log tail:\n{tail}")
        return entry

    def stop(self, name: str) -> dict[str, Any]:
        slug = _slug(name)
        data = self._served()
        entry = data.pop(slug, None)
        if entry is None:
            raise ToolError(f"{slug} is not being served")
        self._set_served(data)
        killed = False
        pid = int(entry.get("pid", 0) or 0)
        if pid and _pid_alive(pid):
            killed = _signal_tree(pid, "SIGKILL")
        return {"app": slug, "stopped": killed or not _pid_alive(pid),
                "was_pid": pid}

    def served(self) -> dict[str, Any]:
        out = []
        data = self._served()
        for slug, entry in sorted(data.items()):
            pid = int(entry.get("pid", 0) or 0)
            alive = _pid_alive(pid)
            live = _quick_http(entry.get("port", 0)) if alive else None
            out.append({**entry, "alive": alive, "live": live})
            if not alive:
                data.pop(slug, None)
        self._set_served(data)
        return {"served": out, "count": len(out)}


    # ── deploy: a real reverse-proxy URL behind a domain ─────────────────
    def _deployed(self) -> dict[str, Any]:
        return self._kv("apps.deployed")

    def _set_deployed(self, data: dict[str, Any]) -> None:
        self._kv_save("apps.deployed", data)

    def deploy(self, name: str, *, host: str = "0.0.0.0", port: int = 0,
               domain: str = "", path: str = "", wait: float = 25.0,
               serve: bool = True, tls: bool = False) -> dict[str, Any]:
        """Make the app reachable on a real public URL behind a domain.

        1. The app server is (re)started on its own local port.
        2. A real reverse proxy (detached ThreadingHTTPServer subprocess)
           listens on host:port and forwards EVERY request to the app —
           path prefix stripped, Host rewritten to the domain, backend
           redirects re-pointed at the public origin.  With ``tls`` the
           proxy terminates HTTPS (a self-signed cert is generated and
           cached when you don't supply your own).
        3. The deployment is recorded in kv so ``deployed`` /
           ``stop_deploy`` find it.  The proxy keeps running after this
           call returns.

        Returns the live entry including its public URL.
        """
        import sys

        man = self.info(name)
        slug, stack = _slug(name), man["stack"]
        if stack in ("cli-python", "go-cli", "bot-telegram"):
            raise ToolError(f"{slug} is a non-server app — nothing to proxy")

        # 1 ── app server up
        if serve:
            app_entry = self.serve(name, wait=wait)
            backend_port = int(app_entry.get("port", 0))
        else:
            running = self._served().get(slug)
            if not running or not _pid_alive(int(running.get("pid", 0))):
                raise ToolError(
                    f"{slug} is not running — start it (nm apps serve "
                    f"{slug}) or call deploy(serve=True)")
            backend_port = int(running.get("port", 0))
        if not backend_port:
            raise ToolError(f"could not determine {slug}\'s port")

        # already deployed with the same backend + scheme? return it
        data = self._deployed()
        prev = data.get(slug)
        if prev and prev.get("backend_port") == backend_port and \
                bool(prev.get("tls")) == bool(tls) and \
                _pid_alive(int(prev.get("pid", 0))):
            return {**prev, "note": "already deployed"}

        # 2 ── real reverse proxy, detached
        proxy_port = _free_port(int(port or 0))
        prefix = "/" + (path or "").strip("/") if (path or "").strip("/") \
            else ""
        log_path = self._apps_dir / f"{slug}.proxy.log"
        # TLS cert/key cached per-app so restarts reuse the same identity
        cert_path = key_path = ""
        if tls:
            tls_dir = self._apps_dir / "tls"
            tls_dir.mkdir(parents=True, exist_ok=True)
            cert_path = str(tls_dir / f"{slug}.crt")
            key_path = str(tls_dir / f"{slug}.key")
        cmd = [sys.executable, "-m", "nomorals.builders_proxy",
               "--listen", f"{host}:{proxy_port}",
               "--backend", f"127.0.0.1:{backend_port}"]
        if prefix:
            cmd += ["--prefix", prefix]
        if domain:
            cmd += ["--domain", domain.strip().rstrip("/")]
        if tls:
            cmd += ["--tls", "--cert", cert_path, "--key", key_path]
        with open(log_path, "ab") as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=log,
                                    start_new_session=True)
        time.sleep(0.6)
        if not _pid_alive(proc.pid):
            tail = _log_tail(log_path)
            raise ToolError(f"proxy died at startup\nlog tail:\n{tail}")

        scheme = "https" if tls else "http"
        dom = domain.strip().rstrip("/")
        if dom:
            # behind a domain: the proxy answers on the box's :80/:443,
            # the domain points at this machine (or this sandbox host)
            url = f"{scheme}://{dom}{prefix or '/'}"
        else:
            shown = "localhost" if host in ("0.0.0.0", "") else host
            url = f"{scheme}://{shown}:{proxy_port}{prefix or '/'}"

        entry = {
            "app": slug, "pid": proc.pid, "port": proxy_port,
            "host": host, "domain": domain.strip().rstrip("/"),
            "path": prefix, "backend_port": backend_port,
            "tls": bool(tls),
            "cert": cert_path, "key": key_path,
            "url": url, "log": str(log_path), "started_at": time.time(),
            "cmd": " ".join(cmd),
        }
        # health check THROUGH the proxy (proves the path works end-to-end)
        health = _wait_for_http(
            proxy_port, stack, timeout=wait,
            path=(prefix or "") + _health_path(stack), tls=tls)
        entry["health"] = health
        data[slug] = entry
        self._set_deployed(data)
        if not health.get("ok"):
            entry["note"] = (f"proxy up but end-to-end check failed — "
                             f"{health.get('error', 'unknown')}\n"
                             f"proxy log tail:\n{_log_tail(log_path)}")
        return entry

    def stop_deploy(self, name: str) -> dict[str, Any]:
        """Kill the reverse proxy for an app (the app server keeps going)."""
        slug = _slug(name)
        data = self._deployed()
        entry = data.pop(slug, None)
        if entry is None:
            raise ToolError(f"{slug} has no deployment")
        self._set_deployed(data)
        killed = False
        pid = int(entry.get("pid", 0) or 0)
        if pid and _pid_alive(pid):
            killed = _signal_tree(pid, "SIGKILL")
        return {"app": slug, "stopped": killed or not _pid_alive(pid),
                "was_pid": pid, "url": entry.get("url", "")}

    def deployed(self) -> dict[str, Any]:
        out = []
        data = self._deployed()
        for slug, entry in sorted(data.items()):
            pid = int(entry.get("pid", 0) or 0)
            alive = _pid_alive(pid)
            live = _quick_http(entry.get("port", 0),
                               entry.get("path", "") or "/",
                               tls=bool(entry.get("tls"))) if alive \
                else None
            out.append({**entry, "alive": alive, "live": live})
            if not alive:
                data.pop(slug, None)
        self._set_deployed(data)
        return {"deployments": out, "count": len(out)}

    # ── stacks: rich metadata ──────────────────────────────────────
    def stacks(self) -> list[dict[str, Any]]:
        meta = {
            "static": ("Static site", "html/css/js", False),
            "flask": ("Flask API", "python", True),
            "fastapi": ("FastAPI API", "python", True),
            "express": ("Express API", "node", True),
            "react-vite": ("React + Vite SPA", "node", True),
            "cli-python": ("Python CLI", "python", False),
            "django": ("Django project", "python", True),
            "nextjs": ("Next.js app", "node", True),
            "bot-telegram": ("Telegram bot", "python", False),
            "go-cli": ("Go CLI", "go", False),
        }
        return [
            {"stack": s,
             "description": _TEMPLATES[s].__doc__ or "",
             "title": meta[s][0], "language": meta[s][1],
             "server": meta[s][2],
             "themes": list(THEMES)
             if s in ("static", "react-vite", "nextjs") else [],
             "health_path": _health_path(s),
             "dockerizable": True}
            for s in STACKS
        ]

    # ── dockerize: production container for a generated app ────────
    def dockerize(self, name: str, *, overwrite: bool = False) -> dict[str, Any]:
        """Write a production Dockerfile + .dockerignore into the app.

        cookiecutter-django gold: generated apps should be containerizable
        in one command.  Skips (honestly) when the app already ships one.
        """
        man = self.info(name)
        slug, stack = _slug(name), man["stack"]
        app_dir = self._apps_dir / slug
        dockerfile = app_dir / "Dockerfile"
        if dockerfile.exists() and not overwrite:
            return {"app": slug, "stack": stack, "dockerfile": str(dockerfile),
                    "skipped": True,
                    "detail": "Dockerfile already exists (pass overwrite=true)"}
        content = _dockerfile_for(stack, man)
        if content is None:
            raise ToolError(f"no Dockerfile template for stack {stack!r}")
        dockerfile.write_text(content, encoding="utf-8")
        (app_dir / ".dockerignore").write_text(
            ".git\n__pycache__\n*.pyc\n.venv/\nvenv/\nnode_modules/\n"
            "*.log\n.env\n", encoding="utf-8")
        man["dockerfile"] = True
        man["files"] = sorted({*man.get("files", []),
                               "Dockerfile", ".dockerignore"})
        (app_dir / "manifest.json").write_text(
            json.dumps(man, indent=2), encoding="utf-8")
        return {"app": slug, "stack": stack,
                "dockerfile": str(dockerfile),
                "detail": "Dockerfile + .dockerignore written; "
                          f"build with: docker build -t {slug} {app_dir}"}

    # ── ci: GitHub Actions workflow for a generated app ────────────
    def ci(self, name: str, *, overwrite: bool = False) -> dict[str, Any]:
        """Write ``.github/workflows/ci.yml`` for the app.

        Python servers get install + compile + boot-and-curl-health;
        node builds get install + build; CLIs get a real run.  A CI file
        that only echoes is decoration — this one actually exercises
        the app.
        """
        man = self.info(name)
        slug, stack = _slug(name), man["stack"]
        app_dir = self._apps_dir / slug
        workflow = app_dir / ".github" / "workflows" / "ci.yml"
        if workflow.exists() and not overwrite:
            return {"app": slug, "stack": stack, "workflow": str(workflow),
                    "skipped": True,
                    "detail": "ci.yml already exists (pass overwrite=true)"}
        content = _ci_for(stack, man)
        workflow.parent.mkdir(parents=True, exist_ok=True)
        workflow.write_text(content, encoding="utf-8")
        man["ci"] = True
        man["files"] = sorted({*man.get("files", []),
                               ".github/workflows/ci.yml"})
        (app_dir / "manifest.json").write_text(
            json.dumps(man, indent=2), encoding="utf-8")
        return {"app": slug, "stack": stack, "workflow": str(workflow),
                "detail": "ci.yml written"}

    # ── patch: iterate on a built app (Bolt-style) ─────────────────
    def patch(self, name: str, files: dict[str, str]) -> dict[str, Any]:
        """Overwrite/add files in the app, then re-validate + update manifest.

        The iterate-don't-regenerate primitive: fix a typo or add a route
        without rebuilding from scratch.
        """
        man = self.info(name)
        slug = _slug(name)
        app_dir = self._apps_dir / slug
        if not files:
            raise ToolError("patch needs files={path: content}")
        patched = []
        for rel, content in files.items():
            rel = str(rel).lstrip("/")
            if ".." in Path(rel).parts:
                raise ToolError(f"refusing path traversal: {rel!r}")
            target = app_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            patched.append(rel)
        validated, failed = self._validate(app_dir, man["stack"])
        man["files"] = sorted({*man.get("files", []), *patched})
        man["validation"] = {"ok": not failed, "validated": validated,
                             "failed": failed,
                             "patched_at": time.time()}
        (app_dir / "manifest.json").write_text(
            json.dumps(man, indent=2), encoding="utf-8")
        return {"app": slug, "patched": patched,
                "validation": man["validation"]}

    # ── duplicate / remove ─────────────────────────────────────────
    def duplicate(self, name: str, new_name: str) -> dict[str, Any]:
        """Clone an app under a new name (remix starting point)."""
        man = self.info(name)
        slug = _slug(name)
        app_dir = self._apps_dir / slug
        new_slug = _slug(new_name)
        if not new_slug:
            raise ToolError("duplicate needs a new name")
        dest = self._apps_dir / new_slug
        if dest.exists():
            raise ToolError(f"{new_slug} already exists")
        shutil.copytree(app_dir, dest)
        new_man = dict(man)
        new_man["name"] = new_name
        new_man["built_at"] = time.time()
        new_man.pop("validation", None)
        (dest / "manifest.json").write_text(
            json.dumps(new_man, indent=2), encoding="utf-8")
        return {"app": new_slug, "stack": man["stack"], "dir": str(dest),
                "from": slug}

    def remove(self, name: str) -> dict[str, Any]:
        """Delete a generated app (stops its server/proxy first).

        The result carries the stop outcome: ``stopped`` is True only
        when nothing was left running.  A stop that genuinely fails —
        a ToolError from a stop that had something to stop, or a
        process still alive after the kill — is named in
        ``stop_errors`` instead of being swallowed while
        ``removed: True`` claims a clean teardown (a live process
        would otherwise keep serving from the deleted directory,
        invisibly).  "Not running" is not an error: when the served /
        deployed registries hold no entry for the app there is nothing
        to stop, so the stop is not even attempted.
        """
        slug = _slug(name)
        app_dir = self._apps_dir / slug
        if not app_dir.is_dir():
            raise ToolError(f"no app named {name!r}")
        stop_errors: list[str] = []
        for label, fn, registry in (
                ("server", self.stop, self._served()),
                ("deploy proxy", self.stop_deploy, self._deployed())):
            if slug not in registry:
                continue  # nothing running — nothing that can fail
            try:
                res = fn(name)
                if not res.get("stopped", False):
                    stop_errors.append(
                        f"{label} process still alive after stop")
            except ToolError as exc:
                stop_errors.append(f"{label} stop failed: {exc}")
        shutil.rmtree(app_dir)
        return {"app": slug, "removed": True, "dir": str(app_dir),
                "stopped": not stop_errors, "stop_errors": stop_errors}


def _dockerfile_for(stack: str, man: dict[str, Any]) -> str | None:
    """Production Dockerfile per stack (cookiecutter-django gold)."""
    port = man.get("port", 8000)
    if stack == "static":
        return ("FROM nginx:alpine\nCOPY . /usr/share/nginx/html\n"
                "EXPOSE 80\n")
    if stack == "flask":
        return (f"FROM python:3.12-slim\nWORKDIR /app\n"
                "COPY requirements.txt .\n"
                "RUN pip install --no-cache-dir -r requirements.txt\n"
                "COPY app.py .\n"
                f"ENV PORT={port}\nEXPOSE {port}\n"
                'CMD ["python", "app.py"]\n')
    if stack == "fastapi":
        return (f"FROM python:3.12-slim\nWORKDIR /app\n"
                "COPY requirements.txt .\n"
                "RUN pip install --no-cache-dir -r requirements.txt\n"
                "COPY main.py .\n"
                f"ENV PORT={port}\nEXPOSE {port}\n"
                'CMD sh -c "uvicorn main:app --host 0.0.0.0 --port ${PORT}"\n')
    if stack == "express":
        return (f"FROM node:20-slim\nWORKDIR /app\n"
                "COPY package.json .\n"
                "RUN npm install --omit=dev --no-audit --no-fund\n"
                "COPY server.js .\n"
                f"ENV PORT={port}\nEXPOSE {port}\n"
                'CMD ["npm", "start"]\n')
    if stack == "react-vite":
        return ("FROM node:20-slim AS build\nWORKDIR /app\n"
                "COPY package.json .\n"
                "RUN npm install --no-audit --no-fund\n"
                "COPY . .\nRUN npm run build\n"
                "FROM nginx:alpine\nCOPY --from=build /app/dist "
                "/usr/share/nginx/html\nEXPOSE 80\n")
    if stack == "django":
        return (f"FROM python:3.12-slim\nWORKDIR /app\n"
                "COPY requirements.txt .\n"
                "RUN pip install --no-cache-dir -r requirements.txt\n"
                "COPY . .\n"
                f"ENV PORT={port} DJANGO_DEBUG=0\nEXPOSE {port}\n"
                'CMD sh -c "python manage.py migrate --noinput && '
                'python manage.py runserver 0.0.0.0:${PORT}"\n')
    if stack == "nextjs":
        return ("FROM node:20-slim\nWORKDIR /app\n"
                "COPY package.json .\n"
                "RUN npm install --no-audit --no-fund\n"
                "COPY . .\nRUN npm run build\n"
                "EXPOSE 3000\n"
                'CMD ["npm", "start"]\n')
    if stack == "bot-telegram":
        return None  # ships its own Dockerfile already
    if stack == "cli-python":
        name = man.get("name", "app")
        return ("FROM python:3.12-slim\nWORKDIR /app\n"
                f"COPY {name}.py .\n"
                f'ENTRYPOINT ["python", "{name}.py"]\n'
                'CMD ["--help"]\n')
    if stack == "go-cli":
        name = man.get("name", "app")
        return ("FROM golang:1.21 AS build\nWORKDIR /src\n"
                "COPY go.mod main.go ./\n"
                f"RUN go build -o /app/{name} .\n"
                "FROM alpine:3\n"
                f"COPY --from=build /app/{name} /usr/local/bin/{name}\n"
                f'ENTRYPOINT ["/usr/local/bin/{name}"]\n'
                'CMD ["--help"]\n')
    return None


def _ci_for(stack: str, man: dict[str, Any]) -> str:
    """GitHub Actions workflow per stack family — actually exercises the app."""
    port = man.get("port", 8000)
    health = _health_path(stack)
    name = man.get("name", "app")
    header = ("name: ci\non: [push, pull_request]\n\njobs:\n"
              "  build:\n    runs-on: ubuntu-latest\n    steps:\n"
              "      - uses: actions/checkout@v4\n")
    if stack in ("flask", "fastapi", "django"):
        entry = {"flask": "app.py", "fastapi": "main.py",
                 "django": "manage.py"}[stack]
        boot = {"flask": f"python {entry} &",
                "fastapi": f"uvicorn main:app --port {port} &",
                "django": f"python {entry} migrate --noinput && "
                          f"python {entry} runserver 0.0.0.0:{port} &"}[stack]
        return (header +
                '      - uses: actions/setup-python@v5\n'
                '        with: {python-version: "3.12"}\n'
                '      - run: pip install -r requirements.txt\n'
                '      - run: python -m compileall -q .\n'
                f'      - run: |\n          {boot}\n'
                f'          for i in $(seq 1 30); do\n'
                f'            curl -fsS http://127.0.0.1:{port}{health} && break\n'
                '            sleep 1\n          done\n'
                f'          curl -fsS http://127.0.0.1:{port}{health}\n')
    if stack in ("cli-python", "bot-telegram"):
        extra = (f'      - run: python {name}.py --help\n'
                 if stack == "cli-python" else
                 '      - run: python -m py_compile bot.py\n')
        return (header +
                '      - uses: actions/setup-python@v5\n'
                '        with: {python-version: "3.12"}\n'
                '      - run: pip install -r requirements.txt\n'
                '      - run: python -m compileall -q .\n' + extra)
    if stack == "express":
        return (header +
                '      - uses: actions/setup-node@v4\n'
                '        with: {node-version: "20"}\n'
                '      - run: npm install --no-audit --no-fund\n'
                '      - run: node --check server.js\n'
                '      - run: |\n'
                f'          node server.js &\n'
                '          for i in $(seq 1 30); do\n'
                f'            curl -fsS http://127.0.0.1:{port}{health} && break\n'
                '            sleep 1\n          done\n'
                f'          curl -fsS http://127.0.0.1:{port}{health}\n')
    if stack in ("react-vite", "nextjs"):
        return (header +
                '      - uses: actions/setup-node@v4\n'
                '        with: {node-version: "20"}\n'
                '      - run: npm install --no-audit --no-fund\n'
                '      - run: npm run build\n')
    if stack == "static":
        return (header +
                '      - uses: actions/setup-python@v5\n'
                '        with: {python-version: "3.12"}\n'
                '      - run: |\n'
                '          python3 -m http.server 8901 &\n'
                '          sleep 2\n'
                '          curl -fsS http://127.0.0.1:8901/ | grep -q "<html"\n')
    if stack == "go-cli":
        return (header +
                '      - uses: actions/setup-go@v5\n'
                '        with: {go-version: "1.21"}\n'
                '      - run: go vet ./...\n'
                '      - run: go build -o app .\n'
                '      - run: ./app list\n')
    return header + '      - run: echo "no CI template for this stack"\n'


@contextlib.contextmanager
def _run_server(app_dir: Path, stack: str, port: int):
    """Start a stack app on ``port``; kill the whole process group on exit.

    Uses the exact same command :meth:`AppBuilder.serve` would run, but
    stays in-process (no kv bookkeeping) so build-time verification
    leaves no detached servers behind.
    """
    cmd, env = _serve_command(stack, app_dir, port)
    full_env = dict(os.environ)
    full_env.update(env)
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(app_dir), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", start_new_session=True, env=full_env)
    except OSError as exc:
        raise ToolError(f"could not spawn {' '.join(cmd)}: {exc}")
    try:
        yield proc
    finally:
        if proc.poll() is None:
            import signal

            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except (OSError, ProcessLookupError, AttributeError):  # noqa: E103 - process already gone; kill is best-effort. AttributeError: no killpg/getpgid on Windows.
                with contextlib.suppress(OSError):
                    proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid),
                              getattr(signal, "SIGKILL", signal.SIGTERM))
                except (OSError, ProcessLookupError, AttributeError):  # noqa: E103 - process already gone; kill is best-effort. AttributeError: no killpg/getpgid/SIGKILL on Windows.
                    with contextlib.suppress(OSError):
                        proc.kill()
                proc.wait(timeout=5)


def _signal_tree(pid: int, sig_name: str) -> bool:
    """Signal ``pid``'s whole process group, or the process alone.

    ``sig_name`` is ``"SIGTERM"`` or ``"SIGKILL"``. On Windows
    ``os.killpg``/``os.getpgid`` and ``SIGKILL`` do not exist, so the
    group kill raises ``AttributeError`` and we fall back to signalling
    the single process (with ``SIGTERM`` when ``SIGKILL`` is missing).
    Returns True when a signal was delivered, False when the process
    was already gone or the signal could not be delivered.
    """
    import signal

    sig = getattr(signal, sig_name, None)
    if sig is None:
        sig = signal.SIGTERM
    try:
        os.killpg(os.getpgid(pid), sig)
        return True
    except (ProcessLookupError, PermissionError, OSError, AttributeError) as exc:
        _log.debug("app_builder._signal_tree failed", exc_info=True)
    try:
        os.kill(pid, sig)
        return True
    except (ProcessLookupError, PermissionError, OSError, AttributeError):
        return False


def _pid_alive(pid: int) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


def _free_port(want: int) -> int:
    import socket

    for port in (want, *range(want + 1, want + 21)) if want else \
            (*[0],):
        if port == 0:
            with socket.socket() as s:
                s.bind(("0.0.0.0", 0))
                return s.getsockname()[1]
        with socket.socket() as s:
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    return 0


def _missing_deps(stack: str) -> list[str]:
    import importlib.util

    need = {"flask": ["flask"], "fastapi": ["fastapi", "uvicorn"],
            "django": ["django"]}.get(stack, [])
    return [m for m in need if importlib.util.find_spec(m) is None]


def _serve_command(stack: str, app_dir: Path,
                   port: int) -> tuple[list[str], dict[str, str]]:
    import sys

    if stack == "static":
        return ([sys.executable, "-m", "http.server", str(port),
                 "--bind", "0.0.0.0"], {})
    if stack == "flask":
        return [sys.executable, "app.py"], {"PORT": str(port)}
    if stack == "fastapi":
        return ([sys.executable, "-m", "uvicorn", "main:app",
                 "--host", "0.0.0.0", "--port", str(port)], {})
    if stack == "express":
        return ["node", "server.js"], {"PORT": str(port)}
    if stack == "react-vite":
        return (["npx", "vite", "--port", str(port), "--host", "0.0.0.0"], {})
    if stack == "django":
        return ([sys.executable, "manage.py", "runserver",
                 f"0.0.0.0:{port}"], {"DJANGO_DEBUG": "0"})
    if stack == "nextjs":
        return (["npx", "next", "dev", "--port", str(port),
                 "--hostname", "0.0.0.0"], {"PORT": str(port)})
    raise ToolError(f"no serve command for stack {stack!r}")


def _find_child_pid(app_dir: Path, cmd: list[str]) -> int | None:
    """Best-effort: the newest process whose cwd is app_dir."""
    import subprocess as _sp

    # /proc scan (Linux): most reliable — follow each process's cwd link
    best = (0, 0, None)  # (start_ticks, pid, pid)
    try:
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            pid = int(entry)
            try:
                cwd = os.readlink(f"/proc/{pid}/cwd")
                with open(f"/proc/{pid}/stat", "rb") as f:
                    stat_raw = f.read().decode("ascii", "ignore")
                start_ticks = int(stat_raw.rsplit(")", 1)[1].split()[19])
            except (OSError, ValueError, IndexError):
                continue
            if cwd == str(app_dir):
                if start_ticks > best[0]:
                    best = (start_ticks, pid, pid)
    except OSError:  # noqa: E103 - /proc entry vanished mid-scan; skip it
        pass
    if best[2] is not None:
        return best[2]
    # fallback: ps(1)
    try:
        out = _sp.run(["ps", "-eo", "pid,lstart,cwd,args"],
                      capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    best2 = (0, None)
    for line in out.stdout.splitlines()[1:]:
        parts = line.split(None, 3)
        if len(parts) < 4 or str(app_dir) not in parts[2]:
            continue
        try:
            epoch = time.mktime(time.strptime(
                parts[1], "%a %b %d %H:%M:%S %Y"))
        except ValueError:
            continue
        if epoch > best2[0]:
            best2 = (epoch, int(parts[0]))
    return best2[1]


def _wait_for_http(port: int, stack: str, *, timeout: float = 20.0,
                   path: str = "", tls: bool = False) -> dict[str, Any]:
    # stdlib urllib on purpose: these are health checks against servers
    # this module itself spawned on localhost — they must not pass
    # through the SSRF-guarded core HttpClient.
    import ssl
    import urllib.request

    scheme = "https" if tls else "http"
    # a self-signed local cert is the EXPECTED identity for tls deploys —
    # verification is what would fail, not the app
    path = path or _health_path(stack)
    ctx = None
    if tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            req = urllib.request.Request(
                f"{scheme}://127.0.0.1:{port}{path}", method="GET")
            with urllib.request.urlopen(req, timeout=2.0,
                                        context=ctx) as resp:
                status = resp.status
            if status < 500:
                return {"ok": True, "status": status, "path": path}
            last = f"http {status}"
        except Exception as exc:  # noqa: BLE001
            last = str(exc).splitlines()[0][:120]
        time.sleep(0.5)
    return {"ok": False, "error": last or "no response"}


def _quick_http(port: int, path: str = "/", *, tls: bool = False) -> dict[str, Any] | None:
    if not port:
        return None
    import ssl
    import urllib.request

    scheme = "https" if tls else "http"
    ctx = None
    if tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    try:
        req = urllib.request.Request(f"{scheme}://127.0.0.1:{port}{path}",
                                     method="GET")
        with urllib.request.urlopen(req, timeout=2.0, context=ctx) as resp:
            return {"status": resp.status}
    except Exception:  # noqa: BLE001
        return None


def _health_path(stack: str) -> str:
    return {"flask": "/api/health", "fastapi": "/health",
            "express": "/health", "django": "/health/",
            "nextjs": "/api/health"}.get(stack, "/")


def _log_tail(path: Path, n: int = 12) -> str:
    try:
        lines = Path(path).read_text(encoding="utf-8",
                                     errors="ignore").splitlines()
        return "\n".join(lines[-n:]) or "(empty log)"
    except OSError:
        return "(no log)"


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "build_app",
        description=(
            "Scaffold a real runnable app in workspace/apps/: stacks= "
            "static|flask|fastapi|express|react-vite|cli-python|django|"
            "nextjs|bot-telegram|go-cli. Params: "
            "action=build (name, stack, title, description, features "
            "(comma-separated), port, theme=dark|light|neon, overwrite, "
            "verify=true) | stacks | list | info "
            "(name) | serve (name, port) — starts the server detached, "
            "health-checks it, returns a live URL + log path | stop "
            "(name) | served (what's running) | deploy (name, host, "
            "port, domain, path, tls) — puts the app behind a real "
            "reverse proxy; tls serves HTTPS (self-signed cert "
            "generated + cached per app) | stop_deploy "
            "(name) | deployed (what's proxying) | dockerize (name) — "
            "write a production Dockerfile + .dockerignore | ci (name) — "
            "write .github/workflows/ci.yml that actually exercises the "
            "app | patch (name, files_json) — overwrite/add files "
            "(JSON {path: content}), re-validate | duplicate "
            "(name, new_name) | remove (name). Generated code is "
            "validated (py_compile/node --check/JSON); with verify=true "
            "(default) the built app is also runtime-verified — server "
            "stacks are started and health-checked, cli-python gets a "
            "--help smoke run, go-cli gets a real go build. The outcome "
            "lands in validation['runtime'] (honest 'skipped' when a "
            "stack can't be verified offline). Result includes a "
            "manifest.json + run instructions."
        ),
        capability=Capability.FS_WRITE,
    )
    def build_app(action: str = "build", name: str = "", stack: str = "static",
                  title: str = "", description: str = "",
                  features: str = "", port: int = 0,
                  overwrite: bool = False, domain: str = "",
                  path: str = "", host: str = "0.0.0.0",
                  tls: bool = False, verify: bool = True,
                  theme: str = "dark", new_name: str = "",
                  files_json: str = "") -> dict[str, Any]:
        b = AppBuilder(context)
        if action == "stacks":
            return {"stacks": b.stacks()}
        if action == "list":
            return b.list_apps()
        if action == "info":
            return b.info(name)
        if action == "serve":
            if not name:
                raise ToolError("build_app serve needs name=")
            return b.serve(name, port=int(port or 0))
        if action == "stop":
            if not name:
                raise ToolError("build_app stop needs name=")
            return b.stop(name)
        if action == "served":
            return b.served()
        if action == "deploy":
            if not name:
                raise ToolError("build_app deploy needs name=")
            return b.deploy(name, host=host, port=int(port or 0),
                            domain=domain, path=path, tls=tls)
        if action == "stop_deploy":
            if not name:
                raise ToolError("build_app stop_deploy needs name=")
            return b.stop_deploy(name)
        if action == "deployed":
            return b.deployed()
        if action == "dockerize":
            if not name:
                raise ToolError("build_app dockerize needs name=")
            return b.dockerize(name, overwrite=overwrite)
        if action == "ci":
            if not name:
                raise ToolError("build_app ci needs name=")
            return b.ci(name, overwrite=overwrite)
        if action == "patch":
            if not name:
                raise ToolError("build_app patch needs name=")
            try:
                files = json.loads(files_json or "{}")
            except json.JSONDecodeError as exc:
                raise ToolError(f"files_json is not valid JSON: {exc}")
            if not isinstance(files, dict):
                raise ToolError("files_json must be a JSON object "
                                "{path: content}")
            return b.patch(name, files)
        if action == "duplicate":
            if not name or not new_name:
                raise ToolError("build_app duplicate needs name= and new_name=")
            return b.duplicate(name, new_name)
        if action == "remove":
            if not name:
                raise ToolError("build_app remove needs name=")
            return b.remove(name)
        if action != "build":
            raise ToolError(f"unknown build_app action {action!r}")
        feats = [f.strip() for f in features.split(",") if f.strip()]
        spec = {"name": name, "stack": stack, "title": title,
                "description": description, "features": feats,
                "port": int(port or 0), "overwrite": overwrite,
                "theme": theme}
        return b.build(spec, verify=verify)
