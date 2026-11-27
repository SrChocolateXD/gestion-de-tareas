# Gestión de tareas

Aplicación académica en Flask y MongoDB para registrar, consultar, editar y eliminar tareas. El listado permite filtrar por estado y avanzar por cursor. Cada tarea tiene un título, una descripción opcional, un estado, una prioridad y un vencimiento opcional.

## 1. Iniciar MongoDB

Instala Docker con Compose y Python 3.10 o posterior. En la carpeta que contiene este README, ejecuta:

```bash
docker compose up -d --wait
```

Si ya tienes MongoDB ejecutándose en `127.0.0.1:27017`, puedes usar esa instancia. El nombre predeterminado de la base de la aplicación es `gestion_tareas`.

## 2. Instalar y ejecutar la aplicación

**Windows PowerShell**

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app init-db
.\.venv\Scripts\python.exe -m flask --app app demo
.\.venv\Scripts\python.exe -m flask --app app run
```

**Linux o macOS**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m flask --app app init-db
.venv/bin/python -m flask --app app demo
.venv/bin/python -m flask --app app run
```

Abre **http://127.0.0.1:5000**. El comando `demo` es opcional y carga nueve tareas en una colección vacía. `init-db` crea el índice del filtro y se puede volver a ejecutar. Las variables de entorno `MONGO_URI` y `MONGO_DB` permiten usar otra instancia o base. `SECRET_KEY` puede configurarse para conservar la sesión al reiniciar el servidor. Esta configuración está pensada para una demostración local de un solo equipo.

## 3. Demostrar el CRUD

1. Abre **Nueva tarea**, escribe un título y guarda.
2. Abre la tarea desde el listado para ver su descripción.
3. Pulsa **Editar tarea**, cambia el estado a **Completada** y guarda.
4. Abre el filtro **Completadas** y comprueba que aparezca.
5. En el detalle, pulsa **Eliminar tarea** y confirma. Comprueba que desaparezca del listado.
6. Cuando un filtro tenga más de 12 tareas, usa **Siguiente** para avanzar y **Primera página** para volver al comienzo.

## 4. Repetir la medición

Con MongoDB encendido, usa el Python del entorno virtual:

```powershell
.\.venv\Scripts\python.exe benchmark.py --salida evidencia/repeticion_local.json
```

En Linux o macOS:

```bash
.venv/bin/python benchmark.py --salida evidencia/repeticion_local.json
```

Se generan 60 000 documentos sintéticos en una base temporal con nombre único. La prueba elimina su propia base al terminar. Si utilizas un MongoDB con autenticación, la cuenta de pruebas necesita permiso para crear y eliminar esa base. La base de la aplicación se conserva. Los resultados originales están en `evidencia/resultados_mongodb.json`.

La prueba compara cuatro consultas para la misma página filtrada: A (sin índice compuesto y con `skip`), B (con índice compuesto), C (con índice y proyección) y D (con índice, proyección y cursor). Ejecuta `explain("executionStats")`, hace cinco consultas de calentamiento y toma 21 mediciones por variante. Comprueba que las cuatro consultas devuelvan los mismos identificadores en el mismo orden. Los tiempos cambiarán según el equipo.

## Archivos

| Archivo o carpeta | Función |
| --- | --- |
| `app.py` | Rutas, validación, formularios y comandos de inicialización |
| `tasks.py` | Índice, filtros, proyección y paginación |
| `templates/` y `static/` | Interfaz web |
| `benchmark.py` | Carga temporal y comparación antes y después |
| `evidencia/resultados_mongodb.json` | Consultas, planes, muestras y métricas de la prueba original |
| `compose.yaml` y `requirements.txt` | Configuración local de MongoDB y dependencias de Python |

Las acciones de escritura se envían mediante formularios POST protegidos por un token CSRF. En la edición se conserva la fecha de creación y se actualizan solamente los campos del formulario y la fecha de modificación.
