"""Compara cuatro estrategias de listado en una base aislada y temporal."""

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from uuid import uuid4

from bson import BSON, ObjectId, json_util
from pymongo import MongoClient

from tasks import LIST_FIELDS, PAGE_SIZE, SORT, ensure_indexes, task_filter

STATUS = "completada"
LIMIT = PAGE_SIZE + 1
STATUS_CYCLE = ("pendiente", "en_progreso", "pendiente", "completada")


def seed(collection, total):
    base_description = ("Revisar los avances del equipo y registrar los pendientes. " * 18).strip()
    recorded = datetime(2026, 11, 26, tzinfo=timezone.utc)
    for start in range(0, total, 1000):
        collection.insert_many([
            {
                "_id": ObjectId(f"{number + 1:024x}"),
                "titulo": f"Tarea de prueba {number + 1:05d}",
                "estado": STATUS_CYCLE[number % len(STATUS_CYCLE)],
                "prioridad": ("alta", "media", "baja")[number % 3],
                "descripcion": f"{number + 1:05d} · {base_description}",
                "vence_el": "2026-12-04",
                "creada_en": recorded,
                "actualizada_en": recorded,
            }
            for number in range(start, min(start + 1000, total))
        ])


def measure(collection, query, projection, offset, repetitions):
    find = {
        "find": collection.name, "filter": query, "sort": dict(SORT), "limit": LIMIT,
    }
    if projection is not None:
        find["projection"] = projection
    if offset:
        find["skip"] = offset
    explanation = collection.database.command("explain", find, verbosity="executionStats")

    def run_query():
        return list(
            collection.find(query, projection).sort(SORT).skip(offset).limit(LIMIT)
        )

    for _ in range(5):
        run_query()
    times = []
    for _ in range(repetitions):
        started = perf_counter_ns()
        documents = run_query()
        times.append(round((perf_counter_ns() - started) / 1_000_000, 4))

    stats = explanation["executionStats"]
    return {
        "devueltos": stats["nReturned"],
        "documentos_examinados": stats["totalDocsExamined"],
        "claves_examinadas": stats["totalKeysExamined"],
        "tiempo_servidor_explain_ms": stats["executionTimeMillis"],
        "mediana_cliente_ms": round(median(times), 4),
        "muestras_cliente_ms": times,
        "bson_resultado_bytes": sum(len(BSON.encode(document)) for document in documents),
        "consulta": find,
        "plan_ganador": explanation["queryPlanner"]["winningPlan"],
        "etapas_de_ejecucion": stats["executionStages"],
    }, [document["_id"] for document in documents]


def benchmark(client, total, offset, repetitions):
    database = client[f"prueba_tareas_{uuid4().hex}"]
    collection = database.tareas
    try:
        seed(collection, total)
        index_sizes_before = database.command("collStats", collection.name)["indexSizes"]
        query = task_filter(STATUS)
        baseline, baseline_ids = measure(collection, query, None, offset, repetitions)

        ensure_indexes(collection)
        index_sizes_after = database.command("collStats", collection.name)["indexSizes"]
        indexed, indexed_ids = measure(collection, query, None, offset, repetitions)
        projected, projected_ids = measure(collection, query, LIST_FIELDS, offset, repetitions)
        anchor = next(
            collection.find(query, {"_id": 1}).sort(SORT).skip(offset - 1).limit(1)
        )["_id"]
        final, final_ids = measure(
            collection, task_filter(STATUS, anchor), LIST_FIELDS, 0, repetitions,
        )

        if len(baseline_ids) != LIMIT or not baseline_ids == indexed_ids == projected_ids == final_ids:
            raise RuntimeError("Las cuatro consultas deben devolver los mismos identificadores.")
        return {
            "mongo_version": client.server_info()["version"],
            "documentos": total,
            "documentos_del_estado": collection.count_documents(query),
            "estado": STATUS,
            "offset_previo": offset,
            "tareas_visibles_por_pagina": PAGE_SIZE,
            "limite_incluyendo_fila_adicional": LIMIT,
            "repeticiones_por_variante": repetitions,
            "calentamientos_por_variante": 5,
            "ids_coinciden_en_mismo_orden": True,
            "indice_antes_bytes": index_sizes_before,
            "indices_despues_bytes": index_sizes_after,
            "variantes": {
                "A_sin_indice_compuesto": baseline,
                "B_indice_compuesto": indexed,
                "C_indice_y_proyeccion": projected,
                "D_indice_proyeccion_cursor": final,
            },
        }
    finally:
        client.drop_database(database.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documentos", type=int, default=60_000)
    parser.add_argument("--offset", type=int, default=9_600)
    parser.add_argument("--repeticiones", type=int, default=21)
    parser.add_argument("--salida", type=Path)
    args = parser.parse_args()
    if args.offset < 1 or args.offset + LIMIT > args.documentos // len(STATUS_CYCLE):
        parser.error("El desplazamiento debe dejar al menos una página completa del estado medido.")
    if args.repeticiones < 3:
        parser.error("Se requieren al menos tres repeticiones.")

    uri = os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017")
    with MongoClient(uri, serverSelectionTimeoutMS=5000) as client:
        evidence = benchmark(client, args.documentos, args.offset, args.repeticiones)
    if args.salida:
        args.salida.parent.mkdir(parents=True, exist_ok=True)
        args.salida.write_text(json_util.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = {
        variant: {
            key: result[key] for key in (
                "devueltos", "documentos_examinados", "claves_examinadas",
                "tiempo_servidor_explain_ms", "mediana_cliente_ms", "bson_resultado_bytes",
            )
        }
        for variant, result in evidence["variantes"].items()
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
