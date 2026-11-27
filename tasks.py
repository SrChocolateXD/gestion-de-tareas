from bson import ObjectId
from pymongo import DESCENDING

STATUSES = {
    "pendiente": "Pendientes",
    "en_progreso": "En progreso",
    "completada": "Completadas",
}
TASK_STATUS = {
    "pendiente": "Pendiente",
    "en_progreso": "En progreso",
    "completada": "Completada",
}
PRIORITIES = {"alta": "Alta", "media": "Media", "baja": "Baja"}
PAGE_SIZE = 12
SORT = [("_id", DESCENDING)]
LIST_FIELDS = {"_id": 1, "titulo": 1, "estado": 1, "prioridad": 1, "vence_el": 1}
STATUS_INDEX = "estado_id_desc"


def ensure_indexes(collection):
    collection.create_index([("estado", 1), ("_id", DESCENDING)], name=STATUS_INDEX)


def task_filter(status="", after=None):
    query = {}
    if status:
        query["estado"] = status
    if after is not None:
        query["_id"] = {"$lt": after}
    return query


def list_tasks(collection, status="", after: ObjectId | None = None):
    # Una fila adicional indica si existe la página siguiente.
    documents = list(
        collection.find(task_filter(status, after), LIST_FIELDS)
        .sort(SORT)
        .limit(PAGE_SIZE + 1)
    )
    page = documents[:PAGE_SIZE]
    next_after = str(page[-1]["_id"]) if len(documents) > PAGE_SIZE else None
    return page, next_after
