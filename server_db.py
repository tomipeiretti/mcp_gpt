from __future__ import annotations
import os
from typing import List, Dict, Any, Optional

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, model_validator
from fastmcp import FastMCP
from dotenv import load_dotenv

load_dotenv()

# ---- Config PG ----
PG_HOST = os.getenv("PG_HOST")
PG_PORT = int(os.getenv("PG_PORT"))
PG_USER = os.getenv("PG_USER")
PG_PASSWORD = os.getenv("PG_PASSWORD")
PG_DATABASE = os.getenv("PG_DATABASE")

def pg_conn():
    return psycopg.connect(
        host=PG_HOST,
        port=PG_PORT,
        user=PG_USER,
        password=PG_PASSWORD,
        dbname=PG_DATABASE,
        row_factory=dict_row,
    )

# ---- MCP Server ----
mcp = FastMCP("postgres-read")

# ---- Inputs opcionales (paginación/búsqueda sencilla) ----
class ListInput(BaseModel):
    limit: int = Field(100, ge=1, le=1000)
    offset: int = Field(0, ge=0)
    search: Optional[str] = Field(
        None, description="Filtro de texto (ILIKE) sobre la columna 'name'"
    )

class WineFilter(BaseModel):
    """Filtros y opciones de ordenamiento para listar vinos"""
    name: Optional[str] = Field(None, description="Filtro por nombre parcial (ILIKE)")
    varietal: Optional[str] = Field(None, description="Nombre del varietal (coincidencia parcial)")
    wine_line: Optional[str] = Field(None, description="Nombre de la línea de vino (coincidencia parcial)")
    vintage_year: Optional[int] = Field(None, description="Año de cosecha exacto")
    bottle_size_min: Optional[int] = Field(None, description="Tamaño mínimo de botella en ml")
    bottle_size_max: Optional[int] = Field(None, description="Tamaño máximo de botella en ml")
    order_by: Optional[str] = Field(
        "name_asc",
        description="Campo y dirección de orden (name_asc, name_desc, year_asc, year_desc)"
    )
    limit: int = Field(5000, ge=1, le=10000)
    offset: int = Field(0, ge=0)

    @model_validator(mode="after")
    def validate_order(self):
        allowed = {"name_asc", "name_desc", "year_asc", "year_desc"}
        if self.order_by not in allowed:
            self.order_by = "name_asc"
        return self

class StockFilter(BaseModel):
    """Filtros opcionales para listar stock"""
    warehouse: Optional[str] = Field(None, description="Nombre parcial del depósito o bodega")
    product_type: Optional[str] = Field(None, description="'wine' o 'dry' para filtrar por tipo de producto")
    product_name: Optional[str] = Field(None, description="Nombre parcial del vino o insumo")
    varietal: Optional[str] = Field(None, description="Filtrar vinos por varietal")
    vintage_year: Optional[int] = Field(None, description="Filtrar vinos por año de cosecha")
    min_quantity: Optional[int] = Field(None, description="Cantidad mínima en stock")
    max_quantity: Optional[int] = Field(None, description="Cantidad máxima en stock")
    order_by: Optional[str] = Field("warehouse_asc", description="Campo y dirección de orden (warehouse_asc, warehouse_desc, quantity_asc, quantity_desc, name_asc, name_desc)")
    limit: int = Field(100, ge=1, le=5000)
    offset: int = Field(0, ge=0)

# ---- Tools específicas ----
@mcp.tool(description="Lista varietales (con paginación y filtro por name)")
def list_varietals(input: ListInput) -> List[Dict[str, Any]]:
    sql = "SELECT id::text AS id, name FROM varietal"
    params: list[Any] = []
    if input.search:
        sql += " WHERE name ILIKE %s"
        params.append(f"%{input.search}%")
    sql += " ORDER BY name ASC LIMIT %s OFFSET %s"
    params.extend([input.limit, input.offset])

    with pg_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())

@mcp.tool(description="Lista líneas de vino (con paginación y filtro por name)")
def list_wine_lines(input: ListInput) -> List[Dict[str, Any]]:
    sql = "SELECT id::text AS id, name FROM wine_line"
    params: list[Any] = []
    if input.search:
        sql += " WHERE name ILIKE %s"
        params.append(f"%{input.search}%")
    sql += " ORDER BY name ASC LIMIT %s OFFSET %s"
    params.extend([input.limit, input.offset])

    with pg_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())

# Tool combinada (útil para UI)
@mcp.tool(description="Devuelve varietales y líneas de vino en una sola llamada")
def get_taxonomy() -> Dict[str, List[Dict[str, Any]]]:
    with pg_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id::text AS id, name FROM varietal ORDER BY name ASC")
        varietals = list(cur.fetchall())
        cur.execute("SELECT id::text AS id, name FROM wine_line ORDER BY name ASC")
        wine_lines = list(cur.fetchall())
    return {"varietal": varietals, "wine_line": wine_lines}

@mcp.tool(description="Lista los vinos con filtros opcionales y orden configurable")
def list_wines(input: WineFilter) -> List[Dict[str, Any]]:
    sql = """
        SELECT
            w.id::text AS id,
            w.name,
            v.name AS varietal,
            l.name AS wine_line,
            w.vintage_year,
            w.bottle_size,
            w.last_updated
        FROM wines w
        JOIN varietal v ON w.varietal_id = v.id
        JOIN wine_line l ON w.wine_line_id = l.id
        WHERE 1=1
    """
    params: list[Any] = []

    # --- Filtros dinámicos ---
    if input.name:
        sql += " AND w.name ILIKE %s"
        params.append(f"%{input.name}%")
    if input.varietal:
        sql += " AND v.name ILIKE %s"
        params.append(f"%{input.varietal}%")
    if input.wine_line:
        sql += " AND l.name ILIKE %s"
        params.append(f"%{input.wine_line}%")
    if input.vintage_year:
        sql += " AND w.vintage_year = %s"
        params.append(input.vintage_year)
    if input.bottle_size_min:
        sql += " AND w.bottle_size >= %s"
        params.append(input.bottle_size_min)
    if input.bottle_size_max:
        sql += " AND w.bottle_size <= %s"
        params.append(input.bottle_size_max)

    # --- Orden dinámico ---
    order_sql = " ORDER BY "
    if input.order_by == "name_asc":
        order_sql += "w.name ASC"
    elif input.order_by == "name_desc":
        order_sql += "w.name DESC"
    elif input.order_by == "year_asc":
        order_sql += "w.vintage_year ASC"
    elif input.order_by == "year_desc":
        order_sql += "w.vintage_year DESC"
    else:
        order_sql += "w.name ASC"

    # --- Límite y desplazamiento ---
    sql += order_sql + " LIMIT %s OFFSET %s"
    params.extend([input.limit, input.offset])

    # --- Ejecución ---
    with pg_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())

@mcp.tool(description="Lista el stock actual, con filtros opcionales por depósito, tipo, nombre, varietal o cantidad.")
def list_stock(input: StockFilter) -> List[Dict[str, Any]]:
    sql = """
        SELECT
            s.id::text AS id,
            COALESCE(wi.name, ds.name) AS product_name,
            CASE
                WHEN s.wine_id IS NOT NULL THEN 'wine'
                WHEN s.dry_supply_id IS NOT NULL THEN 'dry_supply'
            END AS product_type,
            v.name AS varietal,
            wl.name AS wine_line,
            wi.vintage_year,
            wi.bottle_size,
            wh.name AS warehouse,
            s.quantity,
            s.last_updated
        FROM stock s
        JOIN warehouses wh ON s.warehouse_id = wh.id
        LEFT JOIN wines wi ON s.wine_id = wi.id
        LEFT JOIN varietal v ON wi.varietal_id = v.id
        LEFT JOIN wine_line wl ON wi.wine_line_id = wl.id
        LEFT JOIN dry_supplies ds ON s.dry_supply_id = ds.id
        WHERE 1=1
    """
    params: list[Any] = []

    # --- Filtros dinámicos ---
    if input.warehouse:
        sql += " AND wh.name ILIKE %s"
        params.append(f"%{input.warehouse}%")

    if input.product_type:
        if input.product_type.lower() == "wine":
            sql += " AND s.wine_id IS NOT NULL"
        elif input.product_type.lower() in ("dry", "dry_supply"):
            sql += " AND s.dry_supply_id IS NOT NULL"

    if input.product_name:
        sql += " AND COALESCE(wi.name, ds.name) ILIKE %s"
        params.append(f"%{input.product_name}%")

    if input.varietal:
        sql += " AND v.name ILIKE %s"
        params.append(f"%{input.varietal}%")

    if input.vintage_year:
        sql += " AND wi.vintage_year = %s"
        params.append(input.vintage_year)

    if input.min_quantity:
        sql += " AND s.quantity >= %s"
        params.append(input.min_quantity)

    if input.max_quantity:
        sql += " AND s.quantity <= %s"
        params.append(input.max_quantity)

    # --- Orden dinámico ---
    order_sql = " ORDER BY "
    match input.order_by:
        case "warehouse_asc": order_sql += "wh.name ASC"
        case "warehouse_desc": order_sql += "wh.name DESC"
        case "quantity_asc": order_sql += "s.quantity ASC"
        case "quantity_desc": order_sql += "s.quantity DESC"
        case "name_desc": order_sql += "product_name DESC"
        case "name_asc" | _: order_sql += "product_name ASC"

    sql += order_sql + " LIMIT %s OFFSET %s"
    params.extend([input.limit, input.offset])

    # --- Ejecución segura ---
    with pg_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())

class SchemaFilter(BaseModel):
    """Filtro opcional para listar tablas y columnas."""
    table_name: Optional[str] = Field(None, description="Nombre parcial de la tabla a buscar")
    include_columns: bool = Field(False, description="Si es True, también muestra las columnas de cada tabla")

# -------------------------------
# Tool MCP
# -------------------------------
@mcp.tool(description="Lista las tablas disponibles en la base de datos actual, con opción de incluir columnas.")
def list_tables(input: SchemaFilter) -> List[Dict[str, Any]]:
    params: list[Any] = []
    sql = """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
    """
    if input.table_name:
        sql += " AND table_name ILIKE %s"
        params.append(f"%{input.table_name}%")

    sql += " ORDER BY table_name"

    with pg_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        tables = [row["table_name"] for row in cur.fetchall()]

        # Si no se piden columnas, devolver lista simple
        if not input.include_columns:
            return [{"table": t} for t in tables]

        # Si se piden columnas, obtener detalle por tabla
        results: list[Dict[str, Any]] = []
        for t in tables:
            cur.execute(
                """
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = %s
                ORDER BY ordinal_position
                """,
                [t],
            )
            cols = [f"{r['column_name']} ({r['data_type']})" for r in cur.fetchall()]
            results.append({"table": t, "columns": cols})
        return results

if __name__ == "__main__":
    # HTTP para convivir con tus otros servers (filesystem/excel/mysql)
    mcp.run(transport="http", host="127.0.0.1", port=8012)