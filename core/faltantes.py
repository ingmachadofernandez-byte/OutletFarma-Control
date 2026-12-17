from __future__ import annotations

from datetime import date
from pathlib import Path
import re
from typing import Any, Dict, List, Tuple
import pandas as pd

from core.db import DATA_DIR
from core.negocio import guardar_o_actualizar_producto

FALTANTES_CSV_PATH = DATA_DIR / "faltantes.csv"

FALTANTES_COLUMNS = [
    "id",
    "fecha",
    "producto",
    "categoria",
    "cliente",
    "cantidad",
    "proveedor_nota",
    "estado",
    "precio_costo",
    "existencias",
    "fecha_subida",
]

ESTADOS_FALTANTES = [
    "Pendiente de cotizar",
    "En gestión con proveedor",
    "Subido",
]

CATEGORIAS_FALTANTES = [
    "Medicamentos",
    "Vitaminas y Suplementos",
    "Cuidado Personal",
    "Productos para Bebés",
    "Salud y Bienestar",
    "Consultorios Odontológicos",
]

_HEADER_KEYWORDS = (
    "productos que no se encuentran",
    "faltantes",
    "no disponibles",
    "cotizar",
)


def asegurar_csv_faltantes() -> Path:
    """Crea data/faltantes.csv en UTF-8 con sus columnas si no existe."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not FALTANTES_CSV_PATH.exists():
        df_vacio = pd.DataFrame(columns=FALTANTES_COLUMNS)
        df_vacio.to_csv(FALTANTES_CSV_PATH, index=False, encoding="utf-8")
    return FALTANTES_CSV_PATH


def cargar_faltantes() -> pd.DataFrame:
    """Carga el archivo data/faltantes.csv garantizando columnas y tipos consistentes."""
    asegurar_csv_faltantes()
    df = pd.read_csv(FALTANTES_CSV_PATH, dtype=str, encoding="utf-8")
    for col in FALTANTES_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df = df[FALTANTES_COLUMNS].copy()

    if df.empty:
        return df

    df["id"] = pd.to_numeric(df["id"], errors="coerce").fillna(0).astype(int)
    df["precio_costo"] = pd.to_numeric(df["precio_costo"], errors="coerce").fillna(0.0).astype(float)
    df["existencias"] = pd.to_numeric(df["existencias"], errors="coerce").fillna(0).astype(int)
    for col in ("fecha", "producto", "categoria", "cliente", "cantidad", "proveedor_nota", "estado", "fecha_subida"):
        df[col] = df[col].fillna("").astype(str).str.strip()
    df.loc[df["estado"] == "", "estado"] = "Pendiente de cotizar"
    return df


def guardar_faltantes(df: pd.DataFrame) -> None:
    """Guarda el DataFrame de faltantes en UTF-8 respetando el orden de columnas."""
    asegurar_csv_faltantes()
    out = df.copy()
    for col in FALTANTES_COLUMNS:
        if col not in out.columns:
            out[col] = ""
    out = out[FALTANTES_COLUMNS]
    out.to_csv(FALTANTES_CSV_PATH, index=False, encoding="utf-8")


def parsear_listado_whatsapp(texto: str) -> List[str]:
    """Extrae ítems limpios desde un mensaje pegado de WhatsApp."""
    items: List[str] = []
    for raw_line in (texto or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        low = line.lower()
        if line.endswith(":") or any(kw in low for kw in _HEADER_KEYWORDS):
            continue
        cleaned = re.sub(r"^\s*(?:[-•*▪◦]+\s*|\d+[.)\-]\s*)+", "", line).strip()
        if not cleaned:
            continue
        items.append(cleaned)
    return items


def registrar_faltantes_lote(
    texto: str,
    cliente: str = "",
    categoria: str = "Consultorios Odontológicos",
) -> Dict[str, Any]:
    """Registra ítems nuevos desde un texto pegado, omitiendo duplicados en 'Pendiente de cotizar'."""
    items = parsear_listado_whatsapp(texto)
    df = cargar_faltantes()

    pendientes_norm = set(
        df.loc[df["estado"] == "Pendiente de cotizar", "producto"]
        .astype(str)
        .str.strip()
        .str.lower()
        .tolist()
    )

    next_id = int(df["id"].max()) + 1 if not df.empty else 1
    hoy = date.today().isoformat()
    cli_clean = str(cliente or "").strip()
    cat_clean = str(categoria or "Consultorios Odontológicos").strip()

    agregados: List[str] = []
    omitidos: List[str] = []
    nuevas_filas: List[Dict[str, Any]] = []

    for item in items:
        norm = item.strip().lower()
        if norm in pendientes_norm:
            omitidos.append(item)
            continue
        pendientes_norm.add(norm)
        nuevas_filas.append(
            {
                "id": next_id,
                "fecha": hoy,
                "producto": item,
                "categoria": cat_clean,
                "cliente": cli_clean,
                "cantidad": "1",
                "proveedor_nota": "",
                "estado": "Pendiente de cotizar",
                "precio_costo": 0.0,
                "existencias": 0,
                "fecha_subida": "",
            }
        )
        agregados.append(item)
        next_id += 1

    if nuevas_filas:
        df_nuevo = pd.DataFrame(nuevas_filas, columns=FALTANTES_COLUMNS)
        df_out = df_nuevo if df.empty else pd.concat([df, df_nuevo], ignore_index=True)
        guardar_faltantes(df_out)

    return {
        "agregados": agregados,
        "omitidos": omitidos,
        "total_detectados": len(items),
    }


def actualizar_faltante(
    item_id: int,
    estado: str,
    proveedor_nota: str = "",
    cantidad: str = "1",
) -> Tuple[bool, str]:
    """Actualiza estado, nota de proveedor y cantidad de un faltante."""
    df = cargar_faltantes()
    mask = df["id"] == int(item_id)
    if not mask.any():
        return False, f"No se encontró el faltante #{item_id}."
    df.loc[mask, "estado"] = estado
    df.loc[mask, "proveedor_nota"] = str(proveedor_nota or "").strip()
    df.loc[mask, "cantidad"] = str(cantidad or "1").strip() or "1"
    guardar_faltantes(df)
    return True, f"Faltante #{item_id} actualizado a '{estado}'."


def subir_faltante_a_inventario(
    item_id: int,
    nombre_final: str,
    categoria: str,
    precio_costo: float,
    existencias: int,
    proveedor_nota: str = "",
) -> Tuple[bool, str]:
    """Sube un faltante al inventario activo (SQLite) y lo marca como 'Subido' en faltantes.csv."""
    nom_clean = str(nombre_final or "").strip()
    if not nom_clean:
        return False, "El nombre final del producto es obligatorio."

    costo = max(0.0, float(precio_costo or 0.0))
    stock = max(0, int(existencias or 0))
    sku = f"FAL-{int(item_id):04d}"

    ok, msg = guardar_o_actualizar_producto(
        sku=sku,
        nombre=nom_clean,
        categoria=categoria,
        stock=stock,
        precio_costo=costo,
        distribuidor=str(proveedor_nota or "").strip(),
    )
    if not ok:
        return False, msg

    df = cargar_faltantes()
    mask = df["id"] == int(item_id)
    if mask.any():
        df.loc[mask, "producto"] = nom_clean
        df.loc[mask, "categoria"] = categoria
        df.loc[mask, "precio_costo"] = costo
        df.loc[mask, "existencias"] = stock
        df.loc[mask, "proveedor_nota"] = str(proveedor_nota or "").strip()
        df.loc[mask, "estado"] = "Subido"
        df.loc[mask, "fecha_subida"] = date.today().isoformat()
        guardar_faltantes(df)

    return True, f"'{nom_clean}' subido al inventario (SKU {sku}) y marcado como Subido."


def exportar_pendientes_csv(df: pd.DataFrame) -> bytes:
    """Genera CSV UTF-8 con las filas pendientes para enviar a proveedor."""
    pend = df[df["estado"].isin(["Pendiente de cotizar", "En gestión con proveedor"])].copy()
    return pend.to_csv(index=False, encoding="utf-8").encode("utf-8")


def exportar_subidos_csv(df: pd.DataFrame) -> bytes:
    """Genera CSV UTF-8 con las filas subidas en formato tienda."""
    sub = df[df["estado"] == "Subido"].copy()
    filas: List[Dict[str, Any]] = []
    for _, r in sub.iterrows():
        costo = float(r.get("precio_costo", 0.0) or 0.0)
        existencias = int(r.get("existencias", 0) or 0)
        precio_reg = round(costo * 1.40, 2)
        precio_promo = round(costo * 1.15, 2)
        filas.append(
            {
                "id": int(r["id"]),
                "nombre": r["producto"],
                "presentacion": "",
                "categoria": r["categoria"],
                "precio_antes": precio_reg,
                "precio": precio_reg,
                "promo": precio_promo,
                "disponible": 1 if existencias > 0 else 0,
            }
        )
    cols = ["id", "nombre", "presentacion", "categoria", "precio_antes", "precio", "promo", "disponible"]
    out = pd.DataFrame(filas, columns=cols)
    return out.to_csv(index=False, encoding="utf-8").encode("utf-8")
