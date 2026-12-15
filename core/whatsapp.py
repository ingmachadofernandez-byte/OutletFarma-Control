from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List, Tuple
import pandas as pd

from core.negocio import precio_efectivo_producto


def limpiar_telefono_wa(telefono: str, codigo_pais: str = "57") -> str:
    """Normaliza un número telefónico para enlaces wa.me."""
    digits = re.sub(r"\D+", "", str(telefono or ""))
    if not digits:
        return ""
    if len(digits) == 10 and digits.startswith("3"):
        return f"{codigo_pais}{digits}"
    return digits


def construir_enlace_wa(telefono: str, mensaje: str) -> str:
    """Construye la URL oficial https://wa.me/<telefono>?text=<url_encoded>."""
    tel = limpiar_telefono_wa(telefono)
    encoded = urllib.parse.quote(mensaje or "")
    if tel:
        return f"https://wa.me/{tel}?text={encoded}"
    return f"https://wa.me/?text={encoded}"


def generar_mensaje_confirmacion_pedido(
    venta: Dict[str, Any],
    detalles: List[Dict[str, Any]],
) -> Tuple[str, str]:
    """Genera mensaje de confirmación de pedido para cliente y su enlace wa.me."""
    lineas_items = []
    for d in detalles:
        cant = int(d.get("cantidad") or 0)
        nom = str(d.get("nombre_producto") or d.get("sku") or "Producto")
        p_unit = float(d.get("precio_unitario") or 0.0)
        sub = float(d.get("subtotal_venta") or (p_unit * cant))
        tag = " (Oferta)" if int(d.get("en_oferta_aplicada") or 0) == 1 else ""
        lineas_items.append(f"- {cant} x {nom}{tag} | ${p_unit:,.0f} c/u = ${sub:,.0f}")

    mensaje = "\n".join([
        "*OUTLETFARMA - CONFIRMACION DE PEDIDO*",
        f"Pedido: {venta.get('codigo_pedido', '')}",
        f"Cliente: {venta.get('cliente_nombre', '')}",
        f"Estado actual: {venta.get('estado', 'Pendiente confirmar')}",
        "",
        "*Detalle del pedido:*",
        *lineas_items,
        "",
        f"*Total a pagar: ${float(venta.get('total_venta') or 0.0):,.0f}*",
        "",
        "Por favor responda *CONFIRMO* para proceder con el alistamiento y despacho de su pedido. Muchas gracias.",
    ])
    url = construir_enlace_wa(str(venta.get("cliente_whatsapp") or ""), mensaje)
    return mensaje, url


def generar_lista_precios_wa(
    df_productos: pd.DataFrame,
    titulo_campana: str = "Lista de Precios y Ofertas - OutletFarma",
    telefono_cliente: str = "",
) -> Tuple[str, str]:
    """Arma la lista de precios/ofertas para cliente usando precio_oferta si en_oferta=1."""
    if df_productos.empty:
        msg = f"*{titulo_campana}*\nNo hay productos seleccionados."
        return msg, construir_enlace_wa(telefono_cliente, msg)

    lineas = [f"*{titulo_campana}*", ""]
    for _, row in df_productos.iterrows():
        prod = row.to_dict()
        nombre = str(prod.get("nombre") or prod.get("sku") or "")
        pres = str(prod.get("presentacion") or "").strip()
        p_ef = precio_efectivo_producto(prod)
        p_reg = float(prod.get("precio_venta") or 0.0)
        en_of = int(prod.get("en_oferta") or 0) == 1

        etiqueta_pres = f" ({pres})" if pres else ""
        if en_of and p_ef > 0:
            if p_reg > p_ef:
                lineas.append(f"- {nombre}{etiqueta_pres}: *${p_ef:,.0f}* [OFERTA] (Antes ${p_reg:,.0f})")
            else:
                lineas.append(f"- {nombre}{etiqueta_pres}: *${p_ef:,.0f}* [OFERTA]")
        else:
            lineas.append(f"- {nombre}{etiqueta_pres}: ${p_ef:,.0f}")

    lineas.extend(["", "Escribanos por este medio para confirmar su pedido y disponibilidad inmediata."])
    mensaje = "\n".join(lineas)
    url = construir_enlace_wa(telefono_cliente, mensaje)
    return mensaje, url


def generar_pedido_reposicion_wa(
    items_pedido: List[Dict[str, Any]],
    distribuidor: str = "",
    tel_distribuidor: str = "",
) -> Tuple[str, str]:
    """Genera el mensaje de pedido de reposición para el distribuidor con precio_costo de referencia."""
    encabezado_dist = f"Distribuidor: {distribuidor}" if distribuidor else "Distribuidor"
    lineas = [
        "*OUTLETFARMA - SOLICITUD DE REPOSICION*",
        encabezado_dist,
        "",
        "*Productos solicitados:*",
    ]
    total_estimado = 0.0
    for it in items_pedido:
        sku = str(it.get("sku") or "")
        nom = str(it.get("nombre") or sku)
        cant = int(it.get("cantidad_pedir") or 1)
        costo = float(it.get("precio_costo") or 0.0)
        sub_costo = costo * cant
        total_estimado += sub_costo
        lineas.append(f"- [{sku}] {nom} | Cant: *{cant} und* | Ref. costo: ${costo:,.0f} c/u")

    lineas.extend([
        "",
        f"*Costo total estimado: ${total_estimado:,.0f}*",
        "Por favor confirmar disponibilidad y tiempo de entrega.",
    ])
    mensaje = "\n".join(lineas)
    url = construir_enlace_wa(tel_distribuidor, mensaje)
    return mensaje, url
