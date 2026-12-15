from __future__ import annotations

import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "outletfarma.db"


def get_connection() -> sqlite3.Connection:
    """Retorna una conexión SQLite configurada con WAL y llaves foráneas activas."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    """Inicializa todas las tablas operativas y comerciales de OutletFarma."""
    conn = get_connection()
    try:
        cur = conn.cursor()

        cur.execute("""
        CREATE TABLE IF NOT EXISTS clientes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT NOT NULL,
            whatsapp TEXT DEFAULT '',
            tipo_cliente TEXT DEFAULT 'Particular',
            zona TEXT DEFAULT '',
            notas_interes TEXT DEFAULT '',
            creado_en TEXT NOT NULL,
            actualizado_en TEXT NOT NULL
        )
        """)

        cur.execute("""
        CREATE TABLE IF NOT EXISTS productos (
            sku TEXT PRIMARY KEY,
            nombre TEXT NOT NULL,
            categoria TEXT DEFAULT 'General',
            laboratorio TEXT DEFAULT '',
            presentacion TEXT DEFAULT '',
            stock INTEGER NOT NULL DEFAULT 0,
            stock_minimo INTEGER NOT NULL DEFAULT 5,
            precio_costo REAL NOT NULL DEFAULT 0.0,
            precio_venta REAL NOT NULL DEFAULT 0.0,
            en_oferta INTEGER NOT NULL DEFAULT 0,
            precio_oferta REAL NOT NULL DEFAULT 0.0,
            distribuidor TEXT DEFAULT '',
            tel_distribuidor TEXT DEFAULT '',
            actualizado_en TEXT NOT NULL
        )
        """)

        cur.execute("""
        CREATE TABLE IF NOT EXISTS ofertas_comerciales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titulo TEXT NOT NULL,
            descripcion TEXT DEFAULT '',
            sku TEXT,
            descuento_pct REAL DEFAULT 0.0,
            precio_promocional REAL DEFAULT 0.0,
            activa INTEGER NOT NULL DEFAULT 1,
            fecha_inicio TEXT DEFAULT '',
            fecha_fin TEXT DEFAULT '',
            creado_en TEXT NOT NULL,
            FOREIGN KEY (sku) REFERENCES productos(sku) ON DELETE SET NULL
        )
        """)

        cur.execute("""
        CREATE TABLE IF NOT EXISTS ventas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo_pedido TEXT UNIQUE NOT NULL,
            cliente_id INTEGER,
            cliente_nombre TEXT NOT NULL,
            cliente_whatsapp TEXT DEFAULT '',
            estado TEXT NOT NULL DEFAULT 'Pendiente confirmar',
            total_venta REAL NOT NULL DEFAULT 0.0,
            total_costo REAL NOT NULL DEFAULT 0.0,
            ganancia REAL NOT NULL DEFAULT 0.0,
            notas TEXT DEFAULT '',
            fecha_venta TEXT NOT NULL,
            actualizado_en TEXT NOT NULL,
            FOREIGN KEY (cliente_id) REFERENCES clientes(id) ON DELETE SET NULL
        )
        """)

        cur.execute("""
        CREATE TABLE IF NOT EXISTS detalle_ventas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            venta_id INTEGER NOT NULL,
            sku TEXT NOT NULL,
            nombre_producto TEXT NOT NULL,
            cantidad INTEGER NOT NULL,
            precio_unitario REAL NOT NULL,
            costo_unitario REAL NOT NULL,
            subtotal_venta REAL NOT NULL,
            subtotal_costo REAL NOT NULL,
            ganancia_linea REAL NOT NULL,
            en_oferta_aplicada INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (venta_id) REFERENCES ventas(id) ON DELETE CASCADE,
            FOREIGN KEY (sku) REFERENCES productos(sku)
        )
        """)

        conn.commit()
    finally:
        conn.close()
