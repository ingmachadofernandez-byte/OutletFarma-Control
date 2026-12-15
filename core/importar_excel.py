from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union
import re
import pandas as pd

from core.db import BASE_DIR, DATA_DIR, get_connection, init_db

DEFAULT_EXCEL_FILENAME = "Precios_por_producto_calculados_IVA_15_40.xlsx"


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    txt = str(val).strip()
    if not txt or txt.lower() in ("nan", "none", "null", "-"):
        return default
    cleaned = re.sub(r"[^\d,.\-]", "", txt)
    if not cleaned:
        return default
    # Manejar formatos con miles/decimales
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 2:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return default


def _to_int(val: Any, default: int = 0) -> int:
    return max(0, int(round(_to_float(val, float(default)))))


def _norm_col(col_name: Any) -> str:
    txt = str(col_name or "").strip().lower()
    reemplazos = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n",
    }
    for k, v in reemplazos.items():
        txt = txt.replace(k, v)
    return " ".join(txt.split())


def _encontrar_columna(cols_norm: Dict[str, str], candidatos: Tuple[str, ...]) -> Optional[str]:
    for cand in candidatos:
        cand_norm = _norm_col(cand)
        if cand_norm in cols_norm:
            return cols_norm[cand_norm]
    for cand in candidatos:
        cand_norm = _norm_col(cand)
        for k, orig in cols_norm.items():
            if cand_norm in k:
                return orig
    return None


def _leer_hoja_con_encabezado(fuente: Union[str, Path, Any], sheet_name: str = "Consolidados") -> pd.DataFrame:
    xl = pd.ExcelFile(fuente, engine="openpyxl")
    hoja = sheet_name if sheet_name in xl.sheet_names else xl.sheet_names[0]
    df_raw = pd.read_excel(xl, sheet_name=hoja, header=None)
    if df_raw.empty:
        return pd.DataFrame()

    # Detectar fila de encabezados en las primeras 15 filas
    header_idx = 0
    palabras_clave = ("precio 1", "precio + 40", "precio + 15", "existencias", "producto", "sku")
    for idx in range(min(15, len(df_raw))):
        fila_txt = " | ".join(_norm_col(v) for v in df_raw.iloc[idx].tolist() if pd.notna(v))
        coincidencias = sum(1 for pk in palabras_clave if pk in fila_txt)
        if coincidencias >= 2:
            header_idx = idx
            break

    headers = []
    seen = {}
    for i, val in enumerate(df_raw.iloc[header_idx].tolist()):
        base = str(val).strip() if pd.notna(val) and str(val).strip() else f"Col_{i}"
        if base in seen:
            seen[base] += 1
            base = f"{base}_{seen[base]}"
        else:
            seen[base] = 0
        headers.append(base)

    df = df_raw.iloc[header_idx + 1:].copy()
    df.columns = headers
    df = df.dropna(how="all").reset_index(drop=True)
    return df


def localizar_excel_por_defecto() -> Optional[Path]:
    candidatos = [
        DATA_DIR / DEFAULT_EXCEL_FILENAME,
        BASE_DIR / DEFAULT_EXCEL_FILENAME,
        BASE_DIR.parent / DEFAULT_EXCEL_FILENAME,
        Path.home() / "Downloads" / DEFAULT_EXCEL_FILENAME,
        Path.home() / "Desktop" / DEFAULT_EXCEL_FILENAME,
    ]
    return next((p for p in candidatos if p.exists()), None)


def importar_productos_desde_excel(
    fuente: Union[str, Path, Any],
    sheet_name: str = "Consolidados",
    stock_minimo_default: int = 5,
) -> Tuple[bool, str, Dict[str, int]]:
    """
    Importa o actualiza productos desde el archivo Excel (`Consolidados`):
    - `Precio 1` -> `precio_costo`
    - `Precio + 40% utilidad` -> `precio_venta`
    - `Precio + 15% utilidad` -> `precio_oferta`
    - `Existencias` -> `stock`
    """
    init_db()
    stats = {"procesados": 0, "insertados": 0, "actualizados": 0, "omitidos": 0}

    try:
        df = _leer_hoja_con_encabezado(fuente, sheet_name=sheet_name)
    except Exception as exc:
        return False, f"No se pudo leer el archivo Excel: {exc}", stats

    if df.empty:
        return False, "La hoja seleccionada no contiene filas para importar.", stats

    cols_norm = {_norm_col(c): c for c in df.columns}
    col_sku = _encontrar_columna(cols_norm, ("sku", "codigo", "cod", "referencia", "codigo barras"))
    col_nombre = _encontrar_columna(cols_norm, ("producto", "nombre", "descripcion", "articulo"))
    col_cat = _encontrar_columna(cols_norm, ("categoria", "grupo", "linea"))
    col_lab = _encontrar_columna(cols_norm, ("laboratorio", "marca", "fabricante"))
    col_pres = _encontrar_columna(cols_norm, ("presentacion", "unidad", "empaque"))
    col_costo = _encontrar_columna(cols_norm, ("precio 1", "precio_costo", "costo"))
    col_venta = _encontrar_columna(cols_norm, ("precio + 40% utilidad", "precio + 40%", "precio_venta", "precio 40"))
    col_oferta = _encontrar_columna(cols_norm, ("precio + 15% utilidad", "precio + 15%", "precio_oferta", "precio 15"))
    col_stock = _encontrar_columna(cols_norm, ("existencias", "stock", "cantidad", "saldo"))
    col_stock_min = _encontrar_columna(cols_norm, ("stock minimo", "stock_minimo", "minimo"))
    col_dist = _encontrar_columna(cols_norm, ("distribuidor", "proveedor"))
    col_tel_dist = _encontrar_columna(cols_norm, ("tel distribuidor", "tel_distribuidor", "telefono distribuidor", "whatsapp distribuidor"))

    if not col_nombre and not col_sku:
        return False, "No se encontraron columnas identificables de Producto o SKU en el Excel.", stats

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        cur = conn.cursor()
        existentes = {
            r[0] for r in cur.execute("SELECT sku FROM productos").fetchall()
        }

        for idx, row in df.iterrows():
            raw_nom = str(row[col_nombre]).strip() if col_nombre and pd.notna(row[col_nombre]) else ""
            raw_sku = str(row[col_sku]).strip() if col_sku and pd.notna(row[col_sku]) else ""

            if not raw_nom and not raw_sku:
                stats["omitidos"] += 1
                continue

            nom_up = raw_nom.upper()
            if nom_up.startswith("TOTAL ") or nom_up in ("PRODUCTO", "DESCRIPCION", "SUBTOTAL"):
                stats["omitidos"] += 1
                continue

            # Si el nombre trae prefijo numérico tipo "100245 ACETAMINOFEN" y no hay columna SKU separada
            if not raw_sku and raw_nom:
                partes = raw_nom.split(" ", 1)
                if len(partes) == 2 and partes[0].isalnum() and any(ch.isdigit() for ch in partes[0]):
                    raw_sku, raw_nom = partes[0].strip(), partes[1].strip()
                else:
                    slug = re.sub(r"[^A-Z0-9]+", "", nom_up)[:8] or "PROD"
                    raw_sku = f"OF-{slug}-{idx + 1}"

            sku = re.sub(r"\s+", "-", raw_sku.strip().upper())
            nombre = raw_nom or f"Producto {sku}"

            precio_costo = round(_to_float(row[col_costo], 0.0), 2) if col_costo else 0.0
            precio_venta = round(_to_float(row[col_venta], 0.0), 2) if col_venta else 0.0
            precio_oferta = round(_to_float(row[col_oferta], 0.0), 2) if col_oferta else 0.0

            if precio_venta <= 0 and precio_costo > 0:
                precio_venta = round(precio_costo * 1.40, 2)
            if precio_oferta <= 0 and precio_costo > 0:
                precio_oferta = round(precio_costo * 1.15, 2)

            stock = _to_int(row[col_stock], 0) if col_stock else 0
            stock_min = _to_int(row[col_stock_min], stock_minimo_default) if col_stock_min else stock_minimo_default
            categoria = str(row[col_cat]).strip() if col_cat and pd.notna(row[col_cat]) and str(row[col_cat]).strip() else "General"
            laboratorio = str(row[col_lab]).strip() if col_lab and pd.notna(row[col_lab]) else ""
            presentacion = str(row[col_pres]).strip() if col_pres and pd.notna(row[col_pres]) else ""
            distribuidor = str(row[col_dist]).strip() if col_dist and pd.notna(row[col_dist]) else ""
            tel_dist = str(row[col_tel_dist]).strip() if col_tel_dist and pd.notna(row[col_tel_dist]) else ""

            cur.execute(
                """
                INSERT INTO productos (
                    sku, nombre, categoria, laboratorio, presentacion,
                    stock, stock_minimo, precio_costo, precio_venta,
                    en_oferta, precio_oferta, distribuidor, tel_distribuidor, actualizado_en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                ON CONFLICT(sku) DO UPDATE SET
                    nombre = excluded.nombre,
                    categoria = CASE WHEN excluded.categoria != 'General' THEN excluded.categoria ELSE productos.categoria END,
                    laboratorio = CASE WHEN excluded.laboratorio != '' THEN excluded.laboratorio ELSE productos.laboratorio END,
                    presentacion = CASE WHEN excluded.presentacion != '' THEN excluded.presentacion ELSE productos.presentacion END,
                    stock = excluded.stock,
                    precio_costo = excluded.precio_costo,
                    precio_venta = excluded.precio_venta,
                    precio_oferta = excluded.precio_oferta,
                    distribuidor = CASE WHEN excluded.distribuidor != '' THEN excluded.distribuidor ELSE productos.distribuidor END,
                    tel_distribuidor = CASE WHEN excluded.tel_distribuidor != '' THEN excluded.tel_distribuidor ELSE productos.tel_distribuidor END,
                    actualizado_en = excluded.actualizado_en
                """,
                (
                    sku, nombre, categoria, laboratorio, presentacion,
                    stock, stock_min, precio_costo, precio_venta,
                    precio_oferta, distribuidor, tel_dist, ahora,
                ),
            )

            stats["procesados"] += 1
            if sku in existentes:
                stats["actualizados"] += 1
            else:
                stats["insertados"] += 1
                existentes.add(sku)

        conn.commit()
        return (
            True,
            f"Importación completada: {stats['procesados']} productos procesados "
            f"({stats['insertados']} nuevos, {stats['actualizados']} actualizados, {stats['omitidos']} omitidos).",
            stats,
        )
    except Exception as exc:
        conn.rollback()
        return False, f"Error importando productos: {exc}", stats
    finally:
        conn.close()
