from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

from core.db import get_connection


def _normalizar_telefono(tel: Any) -> str:
    return re.sub(r"\D+", "", str(tel or ""))

ESTADOS_PEDIDO = [
    "Pendiente confirmar",
    "Confirmado",
    "En camino",
    "Entregado",
]


def precio_efectivo_producto(prod: Dict[str, Any]) -> float:
    """Retorna precio_oferta si el producto está en oferta activa, sino precio_venta."""
    en_oferta = int(prod.get("en_oferta") or 0) == 1
    p_oferta = float(prod.get("precio_oferta") or 0.0)
    p_venta = float(prod.get("precio_venta") or 0.0)
    if en_oferta and p_oferta > 0:
        return p_oferta
    return p_venta


def margen_unitario(prod: Dict[str, Any]) -> float:
    """Calcula la ganancia unitaria: precio efectivo menos precio de costo."""
    return precio_efectivo_producto(prod) - float(prod.get("precio_costo") or 0.0)


def obtener_categorias() -> List[str]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT DISTINCT categoria FROM productos WHERE COALESCE(TRIM(categoria), '') != '' ORDER BY categoria ASC"
        ).fetchall()
        return [r[0] for r in rows]
    finally:
        conn.close()


def obtener_productos(
    busqueda: str = "",
    categoria: str = "Todas",
    solo_oferta: bool = False,
    solo_stock_bajo: bool = False,
) -> pd.DataFrame:
    """Retorna el catálogo de productos con precio efectivo, ganancia unitaria y alerta de stock."""
    conn = get_connection()
    try:
        df = pd.read_sql_query("SELECT * FROM productos ORDER BY nombre ASC", conn)
    finally:
        conn.close()

    if df.empty:
        return pd.DataFrame(
            columns=[
                "sku", "nombre", "categoria", "laboratorio", "presentacion",
                "stock", "stock_minimo", "precio_costo", "precio_venta",
                "en_oferta", "precio_oferta", "precio_efectivo",
                "ganancia_unitaria", "margen_pct", "alerta_stock",
                "distribuidor", "tel_distribuidor", "actualizado_en",
            ]
        )

    df["precio_efectivo"] = df.apply(lambda r: precio_efectivo_producto(r.to_dict()), axis=1)
    df["ganancia_unitaria"] = df["precio_efectivo"] - df["precio_costo"]
    df["margen_pct"] = df.apply(
        lambda r: (r["ganancia_unitaria"] / r["precio_costo"] * 100.0) if float(r["precio_costo"] or 0) > 0 else 0.0,
        axis=1,
    )
    df["alerta_stock"] = df["stock"] <= df["stock_minimo"]

    if busqueda.strip():
        q = busqueda.strip().lower()
        mask = (
            df["sku"].astype(str).str.lower().str.contains(q, na=False)
            | df["nombre"].astype(str).str.lower().str.contains(q, na=False)
            | df["laboratorio"].astype(str).str.lower().str.contains(q, na=False)
            | df["distribuidor"].astype(str).str.lower().str.contains(q, na=False)
        )
        df = df[mask]

    if categoria and categoria != "Todas":
        df = df[df["categoria"] == categoria]

    if solo_oferta:
        df = df[df["en_oferta"] == 1]

    if solo_stock_bajo:
        df = df[df["alerta_stock"]]

    return df.reset_index(drop=True)


def obtener_kpis_resumen() -> Dict[str, Any]:
    """Calcula KPIs ejecutivos de ventas, ganancia neta, valor de inventario y alertas."""
    conn = get_connection()
    try:
        df_prod = pd.read_sql_query("SELECT * FROM productos", conn)
        df_vent = pd.read_sql_query("SELECT * FROM ventas", conn)
    finally:
        conn.close()

    total_skus = int(len(df_prod))
    total_unidades = int(df_prod["stock"].sum()) if not df_prod.empty else 0
    valor_inv_costo = float((df_prod["stock"] * df_prod["precio_costo"]).sum()) if not df_prod.empty else 0.0

    if not df_prod.empty:
        p_ef = df_prod.apply(lambda r: precio_efectivo_producto(r.to_dict()), axis=1)
        valor_inv_venta = float((df_prod["stock"] * p_ef).sum())
        stock_bajo_count = int((df_prod["stock"] <= df_prod["stock_minimo"]).sum())
        en_oferta_count = int((df_prod["en_oferta"] == 1).sum())
    else:
        valor_inv_venta = 0.0
        stock_bajo_count = 0
        en_oferta_count = 0

    total_ventas_monto = float(df_vent["total_venta"].sum()) if not df_vent.empty else 0.0
    total_costo_ventas = float(df_vent["total_costo"].sum()) if not df_vent.empty else 0.0
    ganancia_neta = float(df_vent["ganancia"].sum()) if not df_vent.empty else 0.0
    total_pedidos = int(len(df_vent))
    pedidos_por_confirmar = int((df_vent["estado"] == "Pendiente confirmar").sum()) if not df_vent.empty else 0

    return {
        "total_skus": total_skus,
        "total_unidades": total_unidades,
        "valor_inv_costo": valor_inv_costo,
        "valor_inv_venta": valor_inv_venta,
        "ganancia_potencial_inv": valor_inv_venta - valor_inv_costo,
        "stock_bajo_count": stock_bajo_count,
        "en_oferta_count": en_oferta_count,
        "total_ventas_monto": total_ventas_monto,
        "total_costo_ventas": total_costo_ventas,
        "ganancia_neta": ganancia_neta,
        "total_pedidos": total_pedidos,
        "pedidos_por_confirmar": pedidos_por_confirmar,
    }


def guardar_o_actualizar_producto(
    sku: str,
    nombre: str,
    categoria: str = "General",
    laboratorio: str = "",
    presentacion: str = "",
    stock: int = 0,
    stock_minimo: int = 5,
    precio_costo: float = 0.0,
    precio_venta: Optional[float] = None,
    en_oferta: bool = False,
    precio_oferta: Optional[float] = None,
    distribuidor: str = "",
    tel_distribuidor: str = "",
) -> Tuple[bool, str]:
    sku_clean = str(sku or "").strip().upper()
    nom_clean = str(nombre or "").strip()
    if not sku_clean:
        return False, "El SKU es obligatorio."
    if not nom_clean:
        return False, "El nombre del producto es obligatorio."

    costo = max(0.0, float(precio_costo or 0.0))
    p_venta = float(precio_venta) if (precio_venta is not None and float(precio_venta) > 0) else round(costo * 1.40, 2)
    p_oferta = float(precio_oferta) if (precio_oferta is not None and float(precio_oferta) > 0) else round(costo * 1.15, 2)
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO productos (
                sku, nombre, categoria, laboratorio, presentacion,
                stock, stock_minimo, precio_costo, precio_venta,
                en_oferta, precio_oferta, distribuidor, tel_distribuidor, actualizado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(sku) DO UPDATE SET
                nombre = excluded.nombre,
                categoria = excluded.categoria,
                laboratorio = excluded.laboratorio,
                presentacion = excluded.presentacion,
                stock = excluded.stock,
                stock_minimo = excluded.stock_minimo,
                precio_costo = excluded.precio_costo,
                precio_venta = excluded.precio_venta,
                en_oferta = excluded.en_oferta,
                precio_oferta = excluded.precio_oferta,
                distribuidor = excluded.distribuidor,
                tel_distribuidor = excluded.tel_distribuidor,
                actualizado_en = excluded.actualizado_en
            """,
            (
                sku_clean,
                nom_clean,
                (categoria or "General").strip(),
                (laboratorio or "").strip(),
                (presentacion or "").strip(),
                max(0, int(stock)),
                max(0, int(stock_minimo)),
                costo,
                p_venta,
                1 if en_oferta else 0,
                p_oferta,
                (distribuidor or "").strip(),
                (tel_distribuidor or "").strip(),
                ahora,
            ),
        )
        conn.commit()
        return True, f"Producto {sku_clean} ({nom_clean}) guardado correctamente."
    except Exception as exc:
        conn.rollback()
        return False, f"Error al guardar producto: {exc}"
    finally:
        conn.close()


def toggle_oferta_producto(sku: str, en_oferta: bool, precio_oferta: Optional[float] = None) -> Tuple[bool, str]:
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        row = conn.execute("SELECT sku, precio_costo, precio_oferta FROM productos WHERE sku = ?", (sku,)).fetchone()
        if not row:
            return False, f"Producto {sku} no encontrado."
        p_of = float(precio_oferta) if (precio_oferta is not None and float(precio_oferta) > 0) else float(row["precio_oferta"] or 0.0)
        if p_of <= 0 and float(row["precio_costo"] or 0.0) > 0:
            p_of = round(float(row["precio_costo"]) * 1.15, 2)
        conn.execute(
            "UPDATE productos SET en_oferta = ?, precio_oferta = ?, actualizado_en = ? WHERE sku = ?",
            (1 if en_oferta else 0, p_of, ahora, sku),
        )
        conn.commit()
        estado_txt = "activada" if en_oferta else "desactivada"
        return True, f"Oferta {estado_txt} para {sku}."
    except Exception as exc:
        conn.rollback()
        return False, f"Error actualizando oferta: {exc}"
    finally:
        conn.close()


def obtener_clientes(busqueda: str = "") -> pd.DataFrame:
    conn = get_connection()
    try:
        df = pd.read_sql_query("SELECT * FROM clientes ORDER BY nombre ASC", conn)
    finally:
        conn.close()

    if not df.empty and busqueda.strip():
        q = busqueda.strip().lower()
        mask = (
            df["nombre"].astype(str).str.lower().str.contains(q, na=False)
            | df["whatsapp"].astype(str).str.lower().str.contains(q, na=False)
            | df["zona"].astype(str).str.lower().str.contains(q, na=False)
        )
        df = df[mask]
    return df.reset_index(drop=True)


def guardar_cliente(
    nombre: str,
    whatsapp: str = "",
    tipo_cliente: str = "Particular",
    zona: str = "",
    notas_interes: str = "",
    cliente_id: Optional[int] = None,
) -> Tuple[bool, str, Optional[int]]:
    nom_clean = str(nombre or "").strip()
    if not nom_clean:
        return False, "El nombre del cliente es obligatorio.", None

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        cur = conn.cursor()
        if cliente_id:
            cur.execute(
                """UPDATE clientes
                   SET nombre = ?, whatsapp = ?, tipo_cliente = ?, zona = ?, notas_interes = ?, actualizado_en = ?
                   WHERE id = ?""",
                (nom_clean, whatsapp.strip(), tipo_cliente.strip(), zona.strip(), notas_interes.strip(), ahora, int(cliente_id)),
            )
            cid = int(cliente_id)
            msg = f"Cliente '{nom_clean}' actualizado."
        else:
            cur.execute(
                """INSERT INTO clientes (nombre, whatsapp, tipo_cliente, zona, notas_interes, creado_en, actualizado_en)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (nom_clean, whatsapp.strip(), tipo_cliente.strip(), zona.strip(), notas_interes.strip(), ahora, ahora),
            )
            cid = int(cur.lastrowid)
            msg = f"Cliente '{nom_clean}' registrado."
        conn.commit()
        return True, msg, cid
    except Exception as exc:
        conn.rollback()
        return False, f"Error guardando cliente: {exc}", None
    finally:
        conn.close()


def registrar_venta(
    cliente_nombre: str,
    cliente_whatsapp: str,
    items: List[Dict[str, Any]],
    cliente_id: Optional[int] = None,
    notas: str = "",
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """
    Registra una venta validando stock disponible, descuenta unidades de `productos`,
    calcula total_venta, total_costo y ganancia, y guarda con estado `Pendiente confirmar`.
    """
    nom_cli = str(cliente_nombre or "").strip()
    wa_cli = str(cliente_whatsapp or "").strip()
    if not nom_cli:
        return False, "Debe indicar el nombre del cliente.", None
    if not items:
        return False, "Debe agregar al menos un producto al pedido.", None

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        cur = conn.cursor()

        # Validar stock para todos los ítems antes de descontar
        lineas_validadas: List[Dict[str, Any]] = []
        for it in items:
            sku = str(it.get("sku") or "").strip().upper()
            cant = int(it.get("cantidad") or 0)
            if cant <= 0:
                return False, f"Cantidad inválida para {sku}.", None

            prod = cur.execute("SELECT * FROM productos WHERE sku = ?", (sku,)).fetchone()
            if not prod:
                return False, f"Producto {sku} no existe en el catálogo.", None

            prod_dict = dict(prod)
            stock_disp = int(prod_dict["stock"] or 0)
            if cant > stock_disp:
                return False, f"Stock insuficiente para {prod_dict['nombre']} ({sku}). Disponible: {stock_disp}, solicitado: {cant}.", None

            p_unit = float(it.get("precio_unitario") or precio_efectivo_producto(prod_dict))
            c_unit = float(prod_dict["precio_costo"] or 0.0)
            sub_venta = round(p_unit * cant, 2)
            sub_costo = round(c_unit * cant, 2)
            gan_linea = round(sub_venta - sub_costo, 2)

            lineas_validadas.append({
                "sku": sku,
                "nombre_producto": prod_dict["nombre"],
                "cantidad": cant,
                "precio_unitario": p_unit,
                "costo_unitario": c_unit,
                "subtotal_venta": sub_venta,
                "subtotal_costo": sub_costo,
                "ganancia_linea": gan_linea,
                "en_oferta_aplicada": 1 if int(prod_dict["en_oferta"] or 0) == 1 else 0,
            })

        # Crear o actualizar cliente si no viene ID (buscar por teléfono normalizado o nombre)
        cid = cliente_id
        if cid is None:
            tel_norm = _normalizar_telefono(wa_cli)
            existente_id = None
            if tel_norm:
                for row_cli in cur.execute("SELECT id, whatsapp FROM clientes").fetchall():
                    if _normalizar_telefono(row_cli["whatsapp"]) == tel_norm:
                        existente_id = int(row_cli["id"])
                        break
            if existente_id is None:
                existente = cur.execute(
                    "SELECT id FROM clientes WHERE LOWER(TRIM(nombre)) = LOWER(TRIM(?))",
                    (nom_cli,),
                ).fetchone()
                if existente:
                    existente_id = int(existente["id"])

            if existente_id is not None:
                cid = existente_id
                if wa_cli:
                    cur.execute(
                        "UPDATE clientes SET whatsapp = ?, actualizado_en = ? WHERE id = ?",
                        (wa_cli, ahora, cid),
                    )
            else:
                cur.execute(
                    """INSERT INTO clientes (nombre, whatsapp, tipo_cliente, zona, notas_interes, creado_en, actualizado_en)
                       VALUES (?, ?, 'Particular', '', '', ?, ?)""",
                    (nom_cli, wa_cli, ahora, ahora),
                )
                cid = int(cur.lastrowid)

        total_venta = round(sum(l["subtotal_venta"] for l in lineas_validadas), 2)
        total_costo = round(sum(l["subtotal_costo"] for l in lineas_validadas), 2)
        ganancia = round(total_venta - total_costo, 2)

        seq = cur.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM ventas").fetchone()[0]
        codigo_pedido = f"PED-{datetime.now().strftime('%Y%m%d')}-{int(seq):04d}"

        cur.execute(
            """INSERT INTO ventas (
                   codigo_pedido, cliente_id, cliente_nombre, cliente_whatsapp,
                   estado, total_venta, total_costo, ganancia, notas, fecha_venta, actualizado_en
               ) VALUES (?, ?, ?, ?, 'Pendiente confirmar', ?, ?, ?, ?, ?, ?)""",
            (codigo_pedido, cid, nom_cli, wa_cli, total_venta, total_costo, ganancia, notas.strip(), ahora, ahora),
        )
        venta_id = int(cur.lastrowid)

        for l in lineas_validadas:
            cur.execute(
                """INSERT INTO detalle_ventas (
                       venta_id, sku, nombre_producto, cantidad, precio_unitario,
                       costo_unitario, subtotal_venta, subtotal_costo, ganancia_linea, en_oferta_aplicada
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    venta_id, l["sku"], l["nombre_producto"], l["cantidad"], l["precio_unitario"],
                    l["costo_unitario"], l["subtotal_venta"], l["subtotal_costo"], l["ganancia_linea"], l["en_oferta_aplicada"],
                ),
            )
            cur.execute(
                "UPDATE productos SET stock = stock - ?, actualizado_en = ? WHERE sku = ?",
                (l["cantidad"], ahora, l["sku"]),
            )

        conn.commit()

        resumen = {
            "id": venta_id,
            "codigo_pedido": codigo_pedido,
            "cliente_id": cid,
            "cliente_nombre": nom_cli,
            "cliente_whatsapp": wa_cli,
            "estado": "Pendiente confirmar",
            "total_venta": total_venta,
            "total_costo": total_costo,
            "ganancia": ganancia,
            "fecha_venta": ahora,
            "detalles": lineas_validadas,
        }
        return True, f"Pedido {codigo_pedido} registrado. Ganancia estimada: ${ganancia:,.0f}.", resumen
    except Exception as exc:
        conn.rollback()
        return False, f"Error al registrar venta: {exc}", None
    finally:
        conn.close()


def obtener_ventas(estado_filtro: str = "Todos") -> pd.DataFrame:
    conn = get_connection()
    try:
        if estado_filtro and estado_filtro != "Todos":
            df = pd.read_sql_query(
                "SELECT * FROM ventas WHERE estado = ? ORDER BY id DESC",
                conn,
                params=(estado_filtro,),
            )
        else:
            df = pd.read_sql_query("SELECT * FROM ventas ORDER BY id DESC", conn)
        return df
    finally:
        conn.close()


def obtener_detalle_venta(venta_id: int) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    conn = get_connection()
    try:
        v = conn.execute("SELECT * FROM ventas WHERE id = ?", (int(venta_id),)).fetchone()
        if not v:
            return None, []
        det = conn.execute("SELECT * FROM detalle_ventas WHERE venta_id = ? ORDER BY id ASC", (int(venta_id),)).fetchall()
        return dict(v), [dict(r) for r in det]
    finally:
        conn.close()


def actualizar_estado_venta(venta_id: int, nuevo_estado: str) -> Tuple[bool, str]:
    if nuevo_estado not in ESTADOS_PEDIDO:
        return False, f"Estado '{nuevo_estado}' no válido."
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE ventas SET estado = ?, actualizado_en = ? WHERE id = ?",
            (nuevo_estado, ahora, int(venta_id)),
        )
        if cur.rowcount == 0:
            return False, "Pedido no encontrado."
        conn.commit()
        return True, f"Estado actualizado a '{nuevo_estado}'."
    except Exception as exc:
        conn.rollback()
        return False, f"Error actualizando estado: {exc}"
    finally:
        conn.close()


def obtener_ofertas_comerciales(solo_activas: bool = False) -> pd.DataFrame:
    conn = get_connection()
    try:
        q = """
        SELECT o.*, COALESCE(p.nombre, '') AS nombre_producto, COALESCE(p.precio_venta, 0) AS precio_regular
        FROM ofertas_comerciales o
        LEFT JOIN productos p ON o.sku = p.sku
        """
        if solo_activas:
            q += " WHERE o.activa = 1"
        q += " ORDER BY o.id DESC"
        return pd.read_sql_query(q, conn)
    finally:
        conn.close()


def crear_oferta_comercial(
    titulo: str,
    descripcion: str = "",
    sku: Optional[str] = None,
    descuento_pct: float = 0.0,
    precio_promocional: float = 0.0,
    activa: bool = True,
    fecha_inicio: str = "",
    fecha_fin: str = "",
) -> Tuple[bool, str]:
    tit_clean = str(titulo or "").strip()
    if not tit_clean:
        return False, "El título de la oferta es obligatorio."

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sku_clean = str(sku).strip().upper() if sku else None

    conn = get_connection()
    try:
        cur = conn.cursor()
        p_promo = float(precio_promocional or 0.0)
        if sku_clean:
            prod = cur.execute("SELECT precio_venta, precio_oferta FROM productos WHERE sku = ?", (sku_clean,)).fetchone()
            if not prod:
                return False, f"SKU {sku_clean} no encontrado."
            if p_promo <= 0 and float(descuento_pct or 0.0) > 0:
                p_promo = round(float(prod["precio_venta"]) * (1.0 - float(descuento_pct) / 100.0), 2)
            elif p_promo <= 0:
                p_promo = float(prod["precio_oferta"] or prod["precio_venta"] or 0.0)

            if activa:
                cur.execute(
                    "UPDATE productos SET en_oferta = 1, precio_oferta = ?, actualizado_en = ? WHERE sku = ?",
                    (p_promo, ahora, sku_clean),
                )

        cur.execute(
            """INSERT INTO ofertas_comerciales (
                   titulo, descripcion, sku, descuento_pct, precio_promocional,
                   activa, fecha_inicio, fecha_fin, creado_en
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                tit_clean,
                descripcion.strip(),
                sku_clean,
                float(descuento_pct or 0.0),
                p_promo,
                1 if activa else 0,
                fecha_inicio,
                fecha_fin,
                ahora,
            ),
        )
        conn.commit()
        return True, f"Oferta '{tit_clean}' registrada correctamente."
    except Exception as exc:
        conn.rollback()
        return False, f"Error creando oferta: {exc}"
    finally:
        conn.close()


def cambiar_estado_oferta(oferta_id: int, activa: bool) -> Tuple[bool, str]:
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        cur = conn.cursor()
        row = cur.execute("SELECT sku, precio_promocional FROM ofertas_comerciales WHERE id = ?", (int(oferta_id),)).fetchone()
        if not row:
            return False, "Oferta no encontrada."
        cur.execute("UPDATE ofertas_comerciales SET activa = ? WHERE id = ?", (1 if activa else 0, int(oferta_id)))
        if row["sku"]:
            if activa and float(row["precio_promocional"] or 0) > 0:
                cur.execute(
                    "UPDATE productos SET en_oferta = 1, precio_oferta = ?, actualizado_en = ? WHERE sku = ?",
                    (float(row["precio_promocional"]), ahora, row["sku"]),
                )
            else:
                cur.execute(
                    "UPDATE productos SET en_oferta = ?, actualizado_en = ? WHERE sku = ?",
                    (1 if activa else 0, ahora, row["sku"]),
                )
        conn.commit()
        return True, f"Oferta {'activada' if activa else 'desactivada'}."
    except Exception as exc:
        conn.rollback()
        return False, f"Error actualizando oferta: {exc}"
    finally:
        conn.close()


def obtener_productos_reposicion(incluir_todos: bool = False) -> pd.DataFrame:
    df = obtener_productos(solo_stock_bajo=not incluir_todos)
    if df.empty:
        return df
    df["cantidad_sugerida"] = df.apply(
        lambda r: max(1, (int(r["stock_minimo"]) * 2) - int(r["stock"])),
        axis=1,
    )
    return df.reset_index(drop=True)


def resumen_clientes() -> Dict[str, Any]:
    """
    Agrupa clientes registrados y compradores de `ventas` por teléfono normalizado
    (o nombre normalizado si no tiene teléfono) y retorna métricas acumuladas
    ordenadas de mayor a menor ganancia.
    """
    conn = get_connection()
    try:
        df_cli = pd.read_sql_query("SELECT * FROM clientes ORDER BY id ASC", conn)
        df_ven = pd.read_sql_query("SELECT * FROM ventas ORDER BY id ASC", conn)
    finally:
        conn.close()

    registros: Dict[str, Dict[str, Any]] = {}

    def _clave(nombre: Any, whatsapp: Any) -> str:
        tel = _normalizar_telefono(whatsapp)
        if tel:
            return f"tel:{tel}"
        nom = " ".join(str(nombre or "").strip().lower().split())
        return f"nom:{nom or 'sin-nombre'}"

    # 1. Cargar clientes registrados
    mapa_id_clave: Dict[int, str] = {}
    if not df_cli.empty:
        for _, r in df_cli.iterrows():
            k = _clave(r.get("nombre"), r.get("whatsapp"))
            mapa_id_clave[int(r["id"])] = k
            if k not in registros:
                registros[k] = {
                    "nombre": str(r.get("nombre") or "").strip(),
                    "whatsapp": str(r.get("whatsapp") or "").strip(),
                    "tipo_cliente": str(r.get("tipo_cliente") or "Particular").strip() or "Particular",
                    "cantidad_pedidos": 0,
                    "total_comprado": 0.0,
                    "ganancia_generada": 0.0,
                    "ultima_compra": "",
                }
            else:
                if not registros[k]["whatsapp"] and r.get("whatsapp"):
                    registros[k]["whatsapp"] = str(r.get("whatsapp")).strip()

    # 2. Acumular métricas desde ventas (sin duplicar clientes)
    if not df_ven.empty:
        for _, v in df_ven.iterrows():
            vid_cli = v.get("cliente_id")
            k = None
            if pd.notna(vid_cli):
                k = mapa_id_clave.get(int(vid_cli))
            if not k:
                k = _clave(v.get("cliente_nombre"), v.get("cliente_whatsapp"))

            if k not in registros:
                registros[k] = {
                    "nombre": str(v.get("cliente_nombre") or "Cliente").strip(),
                    "whatsapp": str(v.get("cliente_whatsapp") or "").strip(),
                    "tipo_cliente": "Particular",
                    "cantidad_pedidos": 0,
                    "total_comprado": 0.0,
                    "ganancia_generada": 0.0,
                    "ultima_compra": "",
                }

            rec = registros[k]
            rec["cantidad_pedidos"] += 1
            rec["total_comprado"] += float(v.get("total_venta") or 0.0)
            rec["ganancia_generada"] += float(v.get("ganancia") or 0.0)
            f_v = str(v.get("fecha_venta") or "").strip()
            if f_v and f_v > rec["ultima_compra"]:
                rec["ultima_compra"] = f_v
            if not rec["whatsapp"] and v.get("cliente_whatsapp"):
                rec["whatsapp"] = str(v.get("cliente_whatsapp")).strip()

    cols = [
        "nombre", "whatsapp", "tipo_cliente", "cantidad_pedidos",
        "total_comprado", "ganancia_generada", "ultima_compra",
    ]
    if not registros:
        return {
            "total_clientes": 0,
            "total_comprado": 0.0,
            "ganancia_acumulada": 0.0,
            "df": pd.DataFrame(columns=cols),
        }

    df_res = pd.DataFrame(list(registros.values()))
    df_res = df_res.sort_values(
        by=["ganancia_generada", "total_comprado", "cantidad_pedidos", "nombre"],
        ascending=[False, False, False, True],
    ).reset_index(drop=True)

    return {
        "total_clientes": int(len(df_res)),
        "total_comprado": float(df_res["total_comprado"].sum()),
        "ganancia_acumulada": float(df_res["ganancia_generada"].sum()),
        "df": df_res[cols],
    }
