import os
from datetime import date, datetime, timezone
from secrets import compare_digest, token_hex

import click
from bson import ObjectId
from flask import (
    Flask, abort, flash, redirect, render_template, request, session, url_for,
)
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from werkzeug.exceptions import ServiceUnavailable

from tasks import PRIORITIES, STATUSES, TASK_STATUS, ensure_indexes, list_tasks


def validate(values):
    task = {
        key: values.get(key, "").strip()
        for key in ("titulo", "descripcion", "estado", "prioridad", "vence_el")
    }
    errors = {}
    if not 1 <= len(task["titulo"]) <= 100:
        errors["titulo"] = "Escribe un título de 1 a 100 caracteres."
    if len(task["descripcion"]) > 2000:
        errors["descripcion"] = "La descripción admite hasta 2 000 caracteres."
    if task["estado"] not in STATUSES:
        errors["estado"] = "Selecciona un estado válido."
    if task["prioridad"] not in PRIORITIES:
        errors["prioridad"] = "Selecciona una prioridad válida."
    if task["vence_el"]:
        try:
            parsed = date.fromisoformat(task["vence_el"])
            if parsed.isoformat() != task["vence_el"]:
                raise ValueError
        except ValueError:
            errors["vence_el"] = "Introduce una fecha válida."
    return task, errors


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or token_hex(32),
        MONGO_URI=os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017"),
        MONGO_DB=os.environ.get("MONGO_DB", "gestion_tareas"),
        MAX_CONTENT_LENGTH=32 * 1024,
    )
    if config:
        app.config.update(config)

    client = MongoClient(app.config["MONGO_URI"], serverSelectionTimeoutMS=2500)
    collection = client[app.config["MONGO_DB"]].tareas
    app.extensions["mongo_client"] = client
    app.extensions["tasks"] = collection

    @app.before_request
    def protect_forms():
        if request.method == "POST":
            token = session.get("csrf_token")
            submitted = request.form.get("_csrf", "")
            if not token or not compare_digest(token.encode(), submitted.encode()):
                abort(400)

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = token_hex(32)
        return session["csrf_token"]

    @app.template_filter("fecha")
    def display_date(value):
        if not value:
            return "Sin fecha"
        parsed = date.fromisoformat(value)
        months = (
            "ene", "feb", "mar", "abr", "may", "jun",
            "jul", "ago", "sep", "oct", "nov", "dic",
        )
        return f"{parsed.day} {months[parsed.month - 1]} {parsed.year}"

    app.jinja_env.globals.update(
        statuses=STATUSES, task_status=TASK_STATUS, priorities=PRIORITIES,
        csrf_token=csrf_token,
    )

    def get_task(task_id):
        if not ObjectId.is_valid(task_id):
            abort(404)
        task = collection.find_one({"_id": ObjectId(task_id)})
        if task is None:
            abort(404)
        return task

    @app.get("/")
    def index():
        status = request.args.get("estado", "")
        after = request.args.get("despues", "")
        if (status and status not in STATUSES) or (after and not ObjectId.is_valid(after)):
            abort(400)
        tasks, next_after = list_tasks(
            collection, status, ObjectId(after) if after else None
        )
        return render_template(
            "index.html", tasks=tasks, status=status, after=after, next_after=next_after,
        )

    @app.route("/tareas/nueva", methods=["GET", "POST"])
    def create():
        task = {"estado": "pendiente", "prioridad": "media"}
        if request.method == "GET":
            return render_template("form.html", task=task, errors={}, mode="create")
        task, errors = validate(request.form)
        if errors:
            return render_template("form.html", task=task, errors=errors, mode="create"), 422
        now = datetime.now(timezone.utc)
        task.update(creada_en=now, actualizada_en=now)
        task_id = collection.insert_one(task).inserted_id
        flash("Tarea creada.")
        return redirect(url_for("detail", task_id=task_id), code=303)

    @app.get("/tareas/<task_id>")
    def detail(task_id):
        return render_template("detail.html", task=get_task(task_id))

    @app.route("/tareas/<task_id>/editar", methods=["GET", "POST"])
    def edit(task_id):
        original = get_task(task_id)
        if request.method == "GET":
            return render_template("form.html", task=original, errors={}, mode="edit")
        task, errors = validate(request.form)
        if errors:
            task["_id"] = original["_id"]
            return render_template("form.html", task=task, errors=errors, mode="edit"), 422
        task["actualizada_en"] = datetime.now(timezone.utc)
        result = collection.update_one({"_id": original["_id"]}, {"$set": task})
        if not result.matched_count:
            abort(404)
        flash("Cambios guardados.")
        return redirect(url_for("detail", task_id=task_id), code=303)

    @app.route("/tareas/<task_id>/eliminar", methods=["GET", "POST"])
    def delete(task_id):
        if request.method == "GET":
            return render_template("delete.html", task=get_task(task_id))
        if not ObjectId.is_valid(task_id):
            abort(404)
        result = collection.delete_one({"_id": ObjectId(task_id)})
        if not result.deleted_count:
            abort(404)
        flash("Tarea eliminada.")
        return redirect(url_for("index"), code=303)

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(503)
    def show_error(error):
        messages = {
            400: ("Solicitud inválida", "Revisa la dirección o vuelve a abrir el formulario."),
            404: ("Página no encontrada", "La página o la tarea solicitada ya no está disponible."),
            413: ("Formulario demasiado grande", "Reduce la cantidad de texto y vuelve a intentarlo."),
            503: ("Base de datos no disponible", "Comprueba que MongoDB esté iniciado e intenta de nuevo."),
        }
        title, message = messages[error.code]
        return render_template("error.html", title=title, message=message), error.code

    @app.errorhandler(PyMongoError)
    def database_error(error):
        app.logger.error("Error de MongoDB: %s", type(error).__name__)
        return show_error(ServiceUnavailable())

    @app.cli.command("init-db")
    def init_db():
        """Crea el índice del listado filtrado."""
        ensure_indexes(collection)
        click.echo("Índices listos.")

    @app.cli.command("demo")
    def demo():
        """Carga nueve tareas de ejemplo si la colección está vacía."""
        ensure_indexes(collection)
        if collection.find_one({}, {"_id": 1}):
            click.echo("Ya existen tareas. Se conservaron los registros.")
            return
        examples = [
            ("Revisar las referencias", "completada", "baja", ""),
            ("Preparar el guion de exposición", "pendiente", "media", "2026-12-04"),
            ("Configurar MongoDB local", "completada", "media", "2026-11-25"),
            ("Registrar los resultados de prueba", "en_progreso", "alta", "2026-12-02"),
            ("Revisar los formularios", "completada", "baja", "2026-11-28"),
            ("Organizar la entrega del grupo", "pendiente", "media", "2026-12-04"),
            ("Probar los filtros por estado", "en_progreso", "media", "2026-11-29"),
            ("Redactar las conclusiones", "pendiente", "alta", "2026-12-03"),
            ("Revisar el plan de ejecución", "en_progreso", "alta", "2026-11-30"),
        ]
        now = datetime.now(timezone.utc)
        collection.insert_many([
            {
                "titulo": title, "descripcion": "Actividad de ejemplo para la entrega grupal.",
                "estado": status, "prioridad": priority, "vence_el": due,
                "creada_en": now, "actualizada_en": now,
            }
            for title, status, priority, due in examples
        ])
        click.echo(f"{len(examples)} tareas de ejemplo creadas.")

    return app
