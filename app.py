from __future__ import annotations
import sqlite3
from core.compras import (
    init_compras_db,
    registrar_factura_compra,
    registrar_abono_factura,
    listar_facturas,
    listar_detalle_factura,
    listar_pagos_factura,
    mensaje_whatsapp_pago_factura,
    eliminar_factura_compra,
    parsear_factura_archivo,
)


def _render_tab_compras_facturas() -> None:
    from datetime import date, timedelta

    init_compras_db()
    st.subheader("Compras a Proveedor, Facturas y Control de Pagos")

    facturas = listar_facturas()
    tot_facturado = sum(float(f["total_factura"]) for f in facturas)
    tot_pagado = sum(float(f["total_pagado"]) for f in facturas)
    tot_pendiente = sum(float(f["saldo_pendiente"]) for f in facturas)

    k1, k2, k3 = st.columns(3)
    k1.metric("Total Facturado", f"${round(tot_facturado):,}".replace(",", "."))
    k2.metric("Total Pagado", f"${round(tot_pagado):,}".replace(",", "."))
    k3.metric("Saldo Pendiente", f"${round(tot_pendiente):,}".replace(",", "."))

    st.markdown("---")
    col_izq, col_der = st.columns([1.05, 1.15])

    with col_izq:
        with st.container(border=True):
            st.markdown("##### 1. Registrar Factura de Compra")
            num_fac = st.text_input("Número de Factura *", placeholder="Ej: FAC-10458", key="cf_num")
            prov = st.text_input("Proveedor", value="DISTRIBUCIONES M & D DEL OCCIDENTE S.A.S.", key="cf_prov")
            tel_prov = st.text_input("WhatsApp del Proveedor", placeholder="Ej: 3137759410", key="cf_tel")
            c_f1, c_f2 = st.columns(2)
            fecha_fac = c_f1.date_input("Fecha Factura", value=date.today(), key="cf_f1")
            fecha_ven = c_f2.date_input("Vencimiento", value=date.today() + timedelta(days=30), key="cf_f2")


            conn = sqlite3.connect("data/outletfarma.db")
            conn.row_factory = sqlite3.Row
            prods = [dict(r) for r in conn.execute("SELECT rowid AS id, sku, nombre, stock, precio_costo FROM productos ORDER BY nombre ASC").fetchall()]
            conn.close()

            with st.expander("Subir factura completa (PDF / CSV) para cargar ítems automáticamente", expanded=True):
                archivo_fac = st.file_uploader(
                    "Selecciona el archivo de la factura del proveedor",
                    type=["pdf", "csv"],
                    key="cf_uploader",
                )
                if archivo_fac is not None:
                    parsed = parsear_factura_archivo(archivo_fac.name, archivo_fac.getvalue())
                    if parsed["numero_factura"]:
                        st.caption(f"Detectado en factura: **{parsed['numero_factura']}** | Total documento: **${parsed['total']:,.2f}** | Ítems hallados: **{len(parsed['items_detectados'])}**")
                    if parsed["items_detectados"]:
                        st.dataframe(
                            [
                                {
                                    "Ítem en Factura": d["descripcion_factura"],
                                    "Cant": d["cantidad"],
                                    "Valor Unit": f"${round(d['costo_unitario']):,}".replace(",", "."),
                                    "Total": f"${round(d['subtotal']):,}".replace(",", "."),
                                }
                                for d in parsed["items_detectados"]
                            ],
                            hide_index=True,
                        )
                        if st.button("Cruzar ítems con inventario y pasar a borrador", type="primary", key="cf_cargar_pdf"):
                            cruzados = []
                            for d in parsed["items_detectados"]:
                                palabras = [w for w in d["descripcion_factura"].upper().split() if len(w) >= 4 and w not in {"TOTALMAX", "LOTE", "SOFTGEL", "CAPSULAS"}]
                                mejor = prods[0] if prods else None
                                mejor_score = -1
                                for pr in prods:
                                    nom_u = pr["nombre"].upper()
                                    score = sum(1 for w in palabras if w in nom_u)
                                    if score > mejor_score:
                                        mejor_score = score
                                        mejor = pr
                                if mejor:
                                    cruzados.append({
                                        "producto_id": mejor["id"],
                                        "sku": mejor["sku"],
                                        "nombre": f"{mejor['nombre']}  [← {d['descripcion_factura'][:35]}]",
                                        "cantidad": d["cantidad"],
                                        "costo_unitario": d["costo_unitario"],
                                        "subtotal": d["subtotal"],
                                    })
                            st.session_state["cf_carrito"] = cruzados
                            st.success(f"Se cargaron {len(cruzados)} ítems desde {archivo_fac.name}. Revisa el cruce y pulsa 'Guardar Factura'.")
                            st.rerun()
                    else:
                        st.warning("No se detectaron líneas de productos automáticamente en este archivo; puedes agregarlos abajo o revisar el texto extraído.")

            if "cf_carrito" not in st.session_state:
                st.session_state["cf_carrito"] = []



            filtro_p = st.text_input("Buscar producto para cruzar con factura", placeholder="Nombre o SKU...", key="cf_busq")
            if filtro_p.strip():
                q = filtro_p.strip().lower()
                prods_f = [x for x in prods if q in x["nombre"].lower() or q in str(x["sku"]).lower()]
            else:
                prods_f = prods[:80]

            if prods_f:
                opciones = {f"{x['sku']} · {x['nombre']} (Stock: {x['stock']:g} | Costo: ${round(x['precio_costo']):,})": x for x in prods_f}
                sel_label = st.selectbox("Producto", list(opciones.keys()), key="cf_sel_p")
                sel_prod = opciones[sel_label]
                ca, cb = st.columns(2)
                cant_c = ca.number_input("Cantidad comprada", min_value=1.0, value=1.0, step=1.0, key="cf_cant")
                costo_c = cb.number_input("Costo unitario factura ($)", min_value=0.0, value=float(sel_prod["precio_costo"]), step=100.0, key="cf_costo")
                if st.button("Agregar ítem a la factura", key="cf_add_item"):
                    st.session_state["cf_carrito"].append({
                        "producto_id": sel_prod["id"],
                        "sku": sel_prod["sku"],
                        "nombre": sel_prod["nombre"],
                        "cantidad": cant_c,
                        "costo_unitario": costo_c,
                        "subtotal": round(cant_c * costo_c, 2),
                    })
                    st.rerun()

            if st.session_state["cf_carrito"]:
                st.dataframe(
                    [{"SKU": i["sku"], "Producto": i["nombre"], "Cant": i["cantidad"], "Costo": f"${round(i['costo_unitario']):,}", "Subtotal": f"${round(i['subtotal']):,}"} for i in st.session_state["cf_carrito"]],
                    hide_index=True,
                )
                total_borrador = sum(i["subtotal"] for i in st.session_state["cf_carrito"])
                st.markdown(f"**Total Factura a Registrar:** `${round(total_borrador):,}`".replace(",", "."))
                sumar_inv = st.checkbox("Sumar unidades al stock de inventario", value=True, key="cf_sumar")
                act_costo = st.checkbox("Actualizar precio costo y venta (+40% / +15%)", value=True, key="cf_act_c")
                notas_fac = st.text_input("Notas de factura (opcional)", key="cf_notas")

                b1, b2 = st.columns(2)
                if b1.button("Guardar Factura", type="primary", key="cf_guardar"):
                    try:
                        fid = registrar_factura_compra(
                            numero_factura=num_fac,
                            proveedor=prov,
                            tel_proveedor=tel_prov,
                            fecha_factura=str(fecha_fac),
                            fecha_vencimiento=str(fecha_ven),
                            items=st.session_state["cf_carrito"],
                            sumar_al_inventario=sumar_inv,
                            actualizar_costo=act_costo,
                            notas=notas_fac,
                        )
                        st.session_state["cf_carrito"] = []
                        st.success(f"Factura {num_fac} registrada (ID #{fid}) e inventario actualizado.")
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))
                if b2.button("Limpiar ítems", key="cf_limpiar"):
                    st.session_state["cf_carrito"] = []
                    st.rerun()

    with col_der:
        with st.container(border=True):
            st.markdown("##### 2. Control de Pagos / Abonos y Reporte WhatsApp")
            if not facturas:
                st.info("Aún no has registrado facturas de compra.")
            else:
                st.dataframe(
                    [
                        {
                            "Factura": f["numero_factura"],
                            "Proveedor": f["proveedor"],
                            "Total": f"${round(f['total_factura']):,}".replace(",", "."),
                            "Pagado": f"${round(f['total_pagado']):,}".replace(",", "."),
                            "Saldo": f"${round(f['saldo_pendiente']):,}".replace(",", "."),
                            "Estado": f["estado"],
                        }
                        for f in facturas
                    ],
                    hide_index=True,
                )

                mapa_fac = {f"{f['numero_factura']} · {f['proveedor']} (Saldo: ${round(f['saldo_pendiente']):,}) [{f['estado']}]": f for f in facturas}
                fac_sel_lbl = st.selectbox("Seleccionar factura para abonar o revisar", list(mapa_fac.keys()), key="cf_sel_fac")
                fac_sel = mapa_fac[fac_sel_lbl]

                with st.expander("Ver productos cruzados en esta factura", expanded=False):
                    dets = listar_detalle_factura(fac_sel["id"])
                    if dets:
                        st.dataframe(
                            [{"SKU": d["sku"], "Producto": d["nombre_producto"], "Cant": d["cantidad"], "Costo Und": f"${round(d['costo_unitario']):,}", "Subtotal": f"${round(d['subtotal']):,}"} for d in dets],
                            hide_index=True,
                        )

                if float(fac_sel["saldo_pendiente"]) > 0:
                    st.markdown("**Registrar abono o pago total**")
                    p1, p2 = st.columns(2)
                    monto_ab = p1.number_input(
                        "Monto a pagar hoy ($)",
                        min_value=1.0,
                        max_value=float(fac_sel["saldo_pendiente"]),
                        value=float(fac_sel["saldo_pendiente"]),
                        step=1000.0,
                        key="cf_monto_ab",
                    )
                    ref_ab = st.text_input("Referencia / Comprobante", placeholder="Ej: Comp. 982341", key="cf_ref_ab")
                    if "metodo_ab" not in locals(): metodo_ab = "Transferencia"
                    if st.button("Registrar Pago y Generar WhatsApp", type="primary", key="cf_btn_ab"):
                        try:
                            registrar_abono_factura(
                                factura_id=fac_sel["id"],
                                monto_pagado=monto_ab,
                                metodo_pago=metodo_ab,
                                referencia=ref_ab,
                            )
                            st.success("Abono registrado correctamente.")
                            st.rerun()
                        except Exception as e:
                            st.error(str(e))

                pagos_hist = listar_pagos_factura(fac_sel["id"])
                if pagos_hist:
                    st.markdown("**Historial de pagos de esta factura**")
                    st.dataframe(
                        [{"Fecha": pg["fecha_pago"], "Pagado": f"${round(pg['monto_pagado']):,}".replace(",", "."), "Medio": pg["metodo_pago"], "Ref": pg["referencia"]} for pg in pagos_hist],
                        hide_index=True,
                    )
                    ultimo_pg = pagos_hist[0]
                    msg_wa, url_wa = mensaje_whatsapp_pago_factura(
                        fac_sel,
                        ultimo_abono=float(ultimo_pg["monto_pagado"]),
                        metodo=ultimo_pg["metodo_pago"],
                        referencia=ultimo_pg["referencia"],
                    )
                else:
                    msg_wa, url_wa = mensaje_whatsapp_pago_factura(fac_sel)

                st.text_area("Mensaje de estado de pago para WhatsApp", value=msg_wa, height=165, key=f"cf_wa_txt_{fac_sel['id']}")
                st.link_button("Enviar soporte de pago por WhatsApp", url=url_wa)

                with st.expander("Eliminar esta factura", expanded=False):
                    rev_stock = st.checkbox(
                        "Restar del inventario las unidades de esta factura",
                        value=False,
                        key=f"cf_rev_{fac_sel['id']}",
                    )
                    if st.button("Confirmar eliminación de factura", key=f"cf_del_{fac_sel['id']}"):
                        eliminar_factura_compra(fac_sel["id"], revertir_stock=rev_stock)
                        st.success("Factura eliminada correctamente.")
                        st.rerun()



from datetime import date
import pandas as pd
import streamlit as st

from core.db import init_db
from core.faltantes import (
    CATEGORIAS_FALTANTES,
    ESTADOS_FALTANTES,
    actualizar_faltante,
    asegurar_csv_faltantes,
    cargar_faltantes,
    exportar_pendientes_csv,
    exportar_subidos_csv,
    registrar_faltantes_lote,
    subir_faltante_a_inventario,
)
from core.importar_excel import (
    DEFAULT_EXCEL_FILENAME,
    importar_productos_desde_excel,
    localizar_excel_por_defecto,
)
from core.negocio import (
    ESTADOS_PEDIDO,
    actualizar_estado_venta,
    cambiar_estado_oferta,
    crear_oferta_comercial,
    guardar_cliente,
    guardar_o_actualizar_producto,
    obtener_categorias,
    obtener_clientes,
    obtener_detalle_venta,
    obtener_kpis_resumen,
    obtener_ofertas_comerciales,
    obtener_productos,
    obtener_productos_reposicion,
    obtener_ventas,
    precio_efectivo_producto,
    registrar_venta,
    resumen_clientes,
    toggle_oferta_producto,
)
from core.whatsapp import (
    generar_lista_precios_wa,
    generar_mensaje_confirmacion_pedido,
    generar_pedido_reposicion_wa,
)

st.set_page_config(
    page_title="OutletFarma · Gestión Comercial y Droguería Virtual",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Estilo ejecutivo en azul marino (#0F172A / #1E293B), gris pizarra (#475569 / #64748B) y alto contraste
st.markdown(
    """
    <style>
        html, body, [class*="css"] {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
            color: #0F172A;
        }
        .stApp {
            background-color: #F8FAFC;
            color: #0F172A;
        }
        .block-container {
            max-width: 1180px;
            padding-top: 1.5rem;
            padding-bottom: 3rem;
        }
        h1, h2, h3, h4, h5, h6 {
            color: #0B3B66;
        }
        [data-testid="stWidgetLabel"] label,
        [data-testid="stWidgetLabel"] p,
        [data-testid="stCaptionContainer"] p,
        .stMarkdown p {
            color: #0F172A;
        }
        .of-header {
            background: linear-gradient(135deg, #0B3B66 0%, #0F172A 100%);
            color: #FFFFFF;
            padding: 20px 24px;
            border-radius: 12px;
            margin-bottom: 18px;
            border-left: 5px solid #1E9E3E;
            box-shadow: 0 4px 14px rgba(11, 59, 102, 0.16);
        }
        .of-header h1 {
            margin: 0;
            font-size: 1.65rem;
            font-weight: 700;
            letter-spacing: -0.01em;
            color: #FFFFFF !important;
        }
        .of-header p {
            margin: 4px 0 0 0;
            font-size: 0.92rem;
            color: #E2E8F0 !important;
        }
        .of-kpi {
            background: #FFFFFF;
            border: 1px solid #CBD5E1;
            border-top: 3px solid #0B3B66;
            border-radius: 10px;
            padding: 14px 16px;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
            margin-bottom: 10px;
        }
        .of-kpi.slate {
            border-top-color: #475569;
        }
        .of-kpi.accent {
            border-top-color: #1E9E3E;
        }
        .of-kpi.alert {
            border-top-color: #B45309;
        }
        .of-kpi-label {
            font-size: 0.78rem;
            font-weight: 600;
            color: #475569;
            text-transform: uppercase;
            letter-spacing: 0.03em;
        }
        .of-kpi-value {
            font-size: 1.5rem;
            font-weight: 700;
            color: #0F172A;
            margin-top: 4px;
            line-height: 1.2;
        }
        .of-kpi-sub {
            font-size: 0.78rem;
            color: #64748B;
            margin-top: 4px;
        }
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background: #FFFFFF;
            border: 1px solid #CBD5E1;
            border-radius: 10px;
            padding: 14px 16px;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
        }
        div[data-baseweb="input"] > div,
        div[data-baseweb="textarea"] > div,
        div[data-baseweb="select"] > div {
            background-color: #FFFFFF !important;
            color: #0F172A !important;
            border: 1px solid #94A3B8 !important;
            border-radius: 8px !important;
        }
        div[data-baseweb="input"] input,
        div[data-baseweb="textarea"] textarea,
        div[data-baseweb="select"] span,
        div[data-baseweb="select"] div {
            color: #0F172A !important;
            -webkit-text-fill-color: #0F172A !important;
        }
        div[data-baseweb="input"] input::placeholder,
        div[data-baseweb="textarea"] textarea::placeholder {
            color: #64748B !important;
            -webkit-text-fill-color: #64748B !important;
            opacity: 1 !important;
        }
        ul[data-baseweb="menu"],
        div[data-baseweb="popover"] > div {
            background-color: #FFFFFF !important;
            color: #0F172A !important;
            border: 1px solid #CBD5E1 !important;
        }
        ul[data-baseweb="menu"] li {
            color: #0F172A !important;
        }
        .stButton > button[kind="primary"],
        div[data-testid="stDownloadButton"] > button[kind="primary"] {
            background-color: #1E9E3E !important;
            color: #FFFFFF !important;
            border: 1px solid #1E9E3E !important;
            border-radius: 8px;
            font-weight: 600;
        }
        .stButton > button[kind="primary"] p,
        div[data-testid="stDownloadButton"] > button[kind="primary"] p {
            color: #FFFFFF !important;
        }
        .stButton > button[kind="primary"]:hover,
        div[data-testid="stDownloadButton"] > button[kind="primary"]:hover {
            background-color: #15803D !important;
            border-color: #15803D !important;
        }
        .stButton > button[kind="secondary"],
        div[data-testid="stDownloadButton"] > button[kind="secondary"] {
            background-color: #0B3B66 !important;
            color: #FFFFFF !important;
            border: 1px solid #0B3B66 !important;
            border-radius: 8px;
            font-weight: 600;
        }
        .stButton > button[kind="secondary"] p,
        div[data-testid="stDownloadButton"] > button[kind="secondary"] p {
            color: #FFFFFF !important;
        }
        .stButton > button[kind="secondary"]:hover,
        div[data-testid="stDownloadButton"] > button[kind="secondary"]:hover {
            background-color: #082D4F !important;
            border-color: #082D4F !important;
        }
        div[data-testid="stAlert"] {
            background-color: #E0F2FE !important;
            color: #0C4A6E !important;
            border: 1px solid #7DD3FC !important;
            border-radius: 8px !important;
        }
        div[data-testid="stAlert"] p,
        div[data-testid="stAlert"] span {
            color: #0C4A6E !important;
        }
        details[data-testid="stExpander"],
        div[data-testid="stExpander"] {
            background-color: #FFFFFF !important;
            border: 1px solid #CBD5E1 !important;
            border-radius: 8px !important;
            color: #0F172A !important;
        }
        div[data-testid="stExpander"] summary p {
            color: #0B3B66 !important;
            font-weight: 600;
        }
        .stTabs [data-baseweb="tab-list"] {
            gap: 6px;
            border-bottom: 2px solid #CBD5E1;
        }
        .stTabs [data-baseweb="tab"] {
            background-color: #FFFFFF;
            color: #0B3B66;
            border-radius: 8px 8px 0 0;
            padding: 10px 16px;
            font-weight: 600;
            border: 1px solid #CBD5E1;
            border-bottom: none;
        }
        .stTabs [data-baseweb="tab"] p {
            color: #0B3B66;
        }
        .stTabs [aria-selected="true"] {
            background-color: #0B3B66 !important;
            color: #FFFFFF !important;
            border-color: #0B3B66 !important;
        }
        .stTabs [aria-selected="true"] p {
            color: #FFFFFF !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def _kpi_card(label: str, value: str, sub: str, variant: str = "") -> str:
    cls = f"of-kpi {variant}".strip()
    return (
        f'<div class="{cls}">'
        f'<div class="of-kpi-label">{label}</div>'
        f'<div class="of-kpi-value">{value}</div>'
        f'<div class="of-kpi-sub">{sub}</div>'
        f"</div>"
    )


def _render_tab_resumen() -> None:
    st.subheader("Resumen & Ganancias")
    kpis = obtener_kpis_resumen()
    res_cli = resumen_clientes()

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.markdown(
        _kpi_card(
            "Ventas Totales",
            f"${kpis['total_ventas_monto']:,.0f}",
            f"{kpis['total_pedidos']} pedidos registrados",
        ),
        unsafe_allow_html=True,
    )
    c2.markdown(
        _kpi_card(
            "Ganancia Neta",
            f"${kpis['ganancia_neta']:,.0f}",
            f"Costo ventas: ${kpis['total_costo_ventas']:,.0f}",
            "accent",
        ),
        unsafe_allow_html=True,
    )
    c3.markdown(
        _kpi_card(
            "Clientes",
            f"{res_cli['total_clientes']}",
            f"Registrados + compradores",
            "slate",
        ),
        unsafe_allow_html=True,
    )
    c4.markdown(
        _kpi_card(
            "Inventario (Precio Venta)",
            f"${kpis['valor_inv_venta']:,.0f}",
            f"A costo: ${kpis['valor_inv_costo']:,.0f} · Margen pot.: ${kpis['ganancia_potencial_inv']:,.0f}",
            "slate",
        ),
        unsafe_allow_html=True,
    )
    c5.markdown(
        _kpi_card(
            "Pendientes y Alertas",
            f"{kpis['pedidos_por_confirmar']} por confirmar",
            f"{kpis['stock_bajo_count']} stock bajo · {kpis['en_oferta_count']} en oferta",
            "alert" if (kpis["pedidos_por_confirmar"] > 0 or kpis["stock_bajo_count"] > 0) else "",
        ),
        unsafe_allow_html=True,
    )

    col_left, col_right = st.columns([1.2, 1], gap="medium")

    with col_left:
        with st.container(border=True):
            st.markdown("##### Pedidos Pendientes por Confirmar")
            df_pend = obtener_ventas(estado_filtro="Pendiente confirmar")
            if df_pend.empty:
                st.info("No hay pedidos pendientes por confirmar.")
            else:
                df_show = df_pend[["codigo_pedido", "cliente_nombre", "cliente_whatsapp", "total_venta", "ganancia", "fecha_venta"]].copy()
                df_show.columns = ["Pedido", "Cliente", "WhatsApp", "Total", "Ganancia", "Fecha"]
                df_show["Total"] = df_show["Total"].apply(lambda x: f"${float(x):,.0f}")
                df_show["Ganancia"] = df_show["Ganancia"].apply(lambda x: f"${float(x):,.0f}")
                st.dataframe(df_show, use_container_width=True, hide_index=True)

    with col_right:
        with st.container(border=True):
            st.markdown("##### Alertas de Reposición (Stock Bajo)")
            df_low = obtener_productos_reposicion(incluir_todos=False)
            if df_low.empty:
                st.success("Todos los productos tienen stock por encima del mínimo.")
            else:
                df_low_show = df_low[["sku", "nombre", "stock", "stock_minimo", "cantidad_sugerida", "distribuidor"]].copy()
                df_low_show.columns = ["SKU", "Producto", "Stock", "Mínimo", "Sugerido", "Distribuidor"]
                st.dataframe(df_low_show, use_container_width=True, hide_index=True)

    with st.container(border=True):
        st.markdown("##### Ganancia por Cliente")
        df_gcli = res_cli["df"]
        if df_gcli.empty:
            st.info("Aún no hay clientes registrados o compras con métricas para mostrar.")
        else:
            df_gshow = df_gcli[[
                "nombre", "whatsapp", "cantidad_pedidos",
                "total_comprado", "ganancia_generada", "ultima_compra",
            ]].copy()
            df_gshow["total_comprado"] = df_gshow["total_comprado"].apply(lambda x: f"${float(x):,.0f}")
            df_gshow["ganancia_generada"] = df_gshow["ganancia_generada"].apply(lambda x: f"${float(x):,.0f}")
            df_gshow.columns = ["Cliente", "WhatsApp", "Pedidos", "Total Vendido", "Ganancia Neta", "Última Compra"]
            st.dataframe(df_gshow, use_container_width=True, hide_index=True)


def _render_tab_inventario() -> None:
    st.subheader("Inventario & Carga Excel")

    with st.container(border=True):
        st.markdown("##### Importación desde Excel (Consolidados)")
        st.caption(
            f"Columnas mapeadas: Precio 1 → Costo | Precio + 40% utilidad → Venta | "
            f"Precio + 15% utilidad → Oferta | Existencias → Stock."
        )
        col_up, col_auto = st.columns([2, 1], vertical_alignment="bottom")
        with col_up:
            archivo_excel = st.file_uploader(
                f"Subir {DEFAULT_EXCEL_FILENAME}",
                type=["xlsx"],
                key="of_uploader_excel",
            )
            if archivo_excel is not None and st.button("Importar Excel Subido", type="primary", key="btn_imp_subido"):
                ok, msg, _ = importar_productos_desde_excel(archivo_excel, sheet_name="Consolidados")
                if ok:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

        with col_auto:
            ruta_local = localizar_excel_por_defecto()
            if ruta_local is not None:
                st.caption(f"Archivo detectado: `{ruta_local.name}`")
                if st.button("Cargar Archivo Local", use_container_width=True, key="btn_imp_local"):
                    ok, msg, _ = importar_productos_desde_excel(ruta_local, sheet_name="Consolidados")
                    if ok:
                        st.success(msg)
                        st.rerun()
                    else:
                        st.error(msg)
            else:
                st.caption("Sin archivo Excel local en `data/`. Usa el cargador lateral.")

    with st.container(border=True):
        st.markdown("##### Catálogo de Productos, Ofertas y Márgenes")
        f1, f2, f3, f4 = st.columns([2, 1.2, 0.9, 0.9], vertical_alignment="bottom")
        with f1:
            busq = st.text_input("Buscar por SKU, nombre, laboratorio o distribuidor", key="inv_busq")
        with f2:
            cats = ["Todas"] + obtener_categorias()
            cat_sel = st.selectbox("Categoría", cats, key="inv_cat")
        with f3:
            solo_of = st.checkbox("Solo ofertas", key="inv_solo_of")
        with f4:
            solo_low = st.checkbox("Solo stock bajo", key="inv_solo_low")

        df_prod = obtener_productos(
            busqueda=busq,
            categoria=cat_sel,
            solo_oferta=solo_of,
            solo_stock_bajo=solo_low,
        )

        if df_prod.empty:
            st.info("No hay productos que coincidan con los filtros seleccionados.")
        else:
            df_disp = df_prod[[
                "sku", "nombre", "categoria", "laboratorio", "presentacion",
                "stock", "stock_minimo", "precio_costo", "precio_venta",
                "en_oferta", "precio_oferta", "precio_efectivo", "ganancia_unitaria", "distribuidor",
            ]].copy()
            df_disp["en_oferta"] = df_disp["en_oferta"].apply(lambda x: "Sí" if int(x or 0) == 1 else "No")
            for col_m in ("precio_costo", "precio_venta", "precio_oferta", "precio_efectivo", "ganancia_unitaria"):
                df_disp[col_m] = df_disp[col_m].apply(lambda x: f"${float(x or 0):,.0f}")
            df_disp.columns = [
                "SKU", "Producto", "Categoría", "Laboratorio", "Presentación",
                "Stock", "Mín.", "Costo", "Venta (+40%)", "Oferta", "Oferta (+15%)",
                "Precio Activo", "Ganancia Und.", "Distribuidor",
            ]
            if "df_v" in locals() and isinstance(df_v, type) is False:
                if "estado_pago" not in df_v.columns:
                    df_v["estado_pago"] = "Pendiente"
                if "medio_pago" not in df_v.columns:
                    df_v["medio_pago"] = "Por definir"
                df_v["Pago"] = df_v["estado_pago"].fillna("Pendiente")
                df_v["Medio"] = df_v["medio_pago"].fillna("Por definir")
                _tot_num = 0
                if "total" in df_v.columns:
                    _s_tot = df_v["total"].astype(str).str.replace(r"[^0-9.-]", "", regex=True)
                    _tot_num = _s_tot.replace("", "0").astype(float)
                    _m_pag = float(_tot_num[df_v["Pago"].astype(str).str.lower() == "pagado"].sum())
                    _m_pen = float(_tot_num[df_v["Pago"].astype(str).str.lower() != "pagado"].sum())
                else:
                    _m_pag, _m_pen = 0.0, 0.0
                _cols_vis = [c for c in ["codigo_pedido", "cliente_nombre", "estado", "Pago", "Medio", "total", "ganancia", "fecha"] if c in df_v.columns]
                df_disp = df_v[_cols_vis] if _cols_vis else df_v
            st.dataframe(df_disp, use_container_width=True, hide_index=True)

            st.markdown("---")
            col_tog, col_edit = st.columns([1, 1.3], gap="medium")

            with col_tog:
                st.markdown("###### Activar / Desactivar Oferta Rápida")
                opciones_sku = {f"{r['sku']} · {r['nombre']}": r for _, r in df_prod.iterrows()}
                sku_label = st.selectbox("Producto", list(opciones_sku.keys()), key="inv_tog_sel")
                p_sel = opciones_sku[sku_label]
                nuevo_estado_of = st.checkbox(
                    "Producto en oferta (+15%)",
                    value=int(p_sel["en_oferta"] or 0) == 1,
                    key=f"chk_of_{p_sel['sku']}",
                )
                nuevo_p_of = st.number_input(
                    "Precio de oferta ($)",
                    min_value=0.0,
                    value=float(p_sel["precio_oferta"] or 0.0),
                    step=100.0,
                    key=f"num_of_{p_sel['sku']}",
                )
                if st.button("Aplicar Estado de Oferta", key="btn_apply_of", use_container_width=True):
                    ok, msg = toggle_oferta_producto(p_sel["sku"], nuevo_estado_of, nuevo_p_of)
                    if ok:
                        st.success(msg)
                        st.rerun()
                    else:
                        st.error(msg)

            with col_edit:
                st.markdown("###### Crear o Editar Producto")
                modo_nuevo = st.checkbox("Registrar producto nuevo", value=False, key="inv_modo_nuevo")
                base_p = {} if modo_nuevo else p_sel.to_dict()
                with st.form("form_producto_of"):
                    ec1, ec2 = st.columns(2)
                    with ec1:
                        sku_in = st.text_input("SKU *", value=str(base_p.get("sku", "")), disabled=not modo_nuevo)
                        nom_in = st.text_input("Nombre *", value=str(base_p.get("nombre", "")))
                        cat_in = st.text_input("Categoría", value=str(base_p.get("categoria", "General")))
                        lab_in = st.text_input("Laboratorio", value=str(base_p.get("laboratorio", "")))
                        pres_in = st.text_input("Presentación", value=str(base_p.get("presentacion", "")))
                        dist_in = st.text_input("Distribuidor", value=str(base_p.get("distribuidor", "")))
                    with ec2:
                        tel_dist_in = st.text_input("WhatsApp Distribuidor", value=str(base_p.get("tel_distribuidor", "")))
                        stock_in = st.number_input("Stock actual", min_value=0, value=int(base_p.get("stock", 0)), step=1)
                        min_in = st.number_input("Stock mínimo", min_value=0, value=int(base_p.get("stock_minimo", 5)), step=1)
                        costo_in = st.number_input("Precio costo ($)", min_value=0.0, value=float(base_p.get("precio_costo", 0.0)), step=100.0)
                        venta_in = st.number_input("Precio venta +40% ($)", min_value=0.0, value=float(base_p.get("precio_venta", 0.0)), step=100.0)
                        oferta_in = st.number_input("Precio oferta +15% ($)", min_value=0.0, value=float(base_p.get("precio_oferta", 0.0)), step=100.0)
                    en_of_in = st.checkbox("Activo en oferta", value=int(base_p.get("en_oferta", 0)) == 1)

                    if st.form_submit_button("Guardar Producto", type="primary", use_container_width=True):
                        ok, msg = guardar_o_actualizar_producto(
                            sku=sku_in,
                            nombre=nom_in,
                            categoria=cat_in,
                            laboratorio=lab_in,
                            presentacion=pres_in,
                            stock=int(stock_in),
                            stock_minimo=int(min_in),
                            precio_costo=float(costo_in),
                            precio_venta=float(venta_in),
                            en_oferta=en_of_in,
                            precio_oferta=float(oferta_in),
                            distribuidor=dist_in,
                            tel_distribuidor=tel_dist_in,
                        )
                        if ok:
                            st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)

        if df_prod.empty:
            st.markdown("###### Registrar Primer Producto Manualmente")
            with st.form("form_primer_producto"):
                p1, p2 = st.columns(2)
                with p1:
                    s_n = st.text_input("SKU *", placeholder="Ej: OF-001")
                    n_n = st.text_input("Nombre *", placeholder="Ej: Acetaminofén 500mg x 10")
                    c_n = st.text_input("Categoría", value="Analgésicos")
                    d_n = st.text_input("Distribuidor", placeholder="Ej: Copidrogas")
                with p2:
                    st_n = st.number_input("Stock inicial", min_value=0, value=20, step=1)
                    sm_n = st.number_input("Stock mínimo", min_value=0, value=5, step=1)
                    co_n = st.number_input("Precio costo ($)", min_value=0.0, value=5000.0, step=100.0)
                    td_n = st.text_input("WhatsApp Distribuidor", placeholder="Ej: 3001234567")
                if st.form_submit_button("Guardar Producto Nuevo", type="primary", use_container_width=True):
                    ok, msg = guardar_o_actualizar_producto(
                        sku=s_n, nombre=n_n, categoria=c_n, stock=int(st_n),
                        stock_minimo=int(sm_n), precio_costo=float(co_n),
                        distribuidor=d_n, tel_distribuidor=td_n,
                    )
                    if ok:
                        st.success(msg)
                        st.rerun()
                    else:
                        st.error(msg)


def _render_tab_ventas() -> None:
    st.subheader("Ventas & Confirmación WhatsApp")

    df_clientes = obtener_clientes()
    df_prods = obtener_productos()

    col_nueva, col_hist = st.columns([1.05, 1], gap="medium")

    with col_nueva:
        with st.container(border=True):
            st.markdown("##### Registrar Nuevo Pedido")

            opciones_cli = ["[Nuevo cliente / Digitar datos]"]
            mapa_cli = {}
            if not df_clientes.empty:
                for _, r in df_clientes.iterrows():
                    lbl = f"{r['nombre']} ({r['whatsapp'] or 'Sin WhatsApp'})"
                    opciones_cli.append(lbl)
                    mapa_cli[lbl] = r.to_dict()

            cli_sel = st.selectbox("Cliente", opciones_cli, key="venta_cli_sel")
            cli_data = mapa_cli.get(cli_sel, {})
            cli_id = int(cli_data["id"]) if cli_data else None

            c_n1, c_n2 = st.columns(2)
            with c_n1:
                cli_nom = st.text_input(
                    "Nombre del Cliente *",
                    value=str(cli_data.get("nombre", "")),
                    key=f"v_nom_{cli_sel}",
                )
            with c_n2:
                cli_wa = st.text_input(
                    "WhatsApp *",
                    value=str(cli_data.get("whatsapp", "")),
                    placeholder="Ej: 3101234567",
                    key=f"v_wa_{cli_sel}",
                )

            if df_prods.empty:
                st.warning("No hay productos cargados en inventario. Importa o registra productos primero.")
            else:
                prods_disp = df_prods[df_prods["stock"] > 0]
                if prods_disp.empty:
                    st.warning("No hay productos con existencias disponibles para vender.")
                else:
                    busq_v = st.text_input("Buscar producto para agregar", placeholder="Nombre o SKU...", key="v_busq_prod")
                    if busq_v.strip():
                        q = busq_v.strip().lower()
                        prods_disp = prods_disp[
                            prods_disp["nombre"].str.lower().str.contains(q, na=False)
                            | prods_disp["sku"].str.lower().str.contains(q, na=False)
                        ]

                    if not prods_disp.empty:
                        opts_p = {
                            f"{r['sku']} · {r['nombre']} (${r['precio_efectivo']:,.0f}{' OFERTA' if int(r['en_oferta']) == 1 else ''} | Stock: {int(r['stock'])})": r.to_dict()
                            for _, r in prods_disp.iterrows()
                        }
                        p_key = st.selectbox("Producto", list(opts_p.keys()), key="v_prod_sel")
                        p_obj = opts_p[p_key]

                        ca1, ca2 = st.columns([1, 1], vertical_alignment="bottom")
                        with ca1:
                            cant_v = st.number_input(
                                "Cantidad",
                                min_value=1,
                                max_value=max(1, int(p_obj["stock"])),
                                value=1,
                                step=1,
                                key="v_cant_in",
                            )
                        with ca2:
                            if st.button("Agregar al Pedido", use_container_width=True, key="btn_v_add"):
                                cart = st.session_state.setdefault("of_carrito_venta", [])
                                encontrado = False
                                for item in cart:
                                    if item["sku"] == p_obj["sku"]:
                                        nueva_c = item["cantidad"] + int(cant_v)
                                        if nueva_c > int(p_obj["stock"]):
                                            st.error("Supera el stock disponible.")
                                        else:
                                            item["cantidad"] = nueva_c
                                            item["subtotal"] = round(nueva_c * item["precio_unitario"], 2)
                                        encontrado = True
                                        break
                                if not encontrado:
                                    p_ef = precio_efectivo_producto(p_obj)
                                    cart.append({
                                        "sku": p_obj["sku"],
                                        "nombre": p_obj["nombre"],
                                        "cantidad": int(cant_v),
                                        "precio_unitario": p_ef,
                                        "costo_unitario": float(p_obj["precio_costo"] or 0.0),
                                        "subtotal": round(p_ef * int(cant_v), 2),
                                    })
                                st.rerun()

            carrito = st.session_state.get("of_carrito_venta", [])
            if carrito:
                df_c = pd.DataFrame(carrito)
                df_c["Precio"] = df_c["precio_unitario"].apply(lambda x: f"${x:,.0f}")
                df_c["Subtotal"] = df_c["subtotal"].apply(lambda x: f"${x:,.0f}")
                st.dataframe(df_c[["sku", "nombre", "cantidad", "Precio", "Subtotal"]], use_container_width=True, hide_index=True)

                tot_v = sum(x["subtotal"] for x in carrito)
                tot_c = sum(x["costo_unitario"] * x["cantidad"] for x in carrito)
                st.markdown(f"**Total Pedido:** `${tot_v:,.0f}` · **Ganancia Estimada:** `${tot_v - tot_c:,.0f}`")

                notas_v = st.text_input("Notas del pedido", placeholder="Ej: Dirección o franja de entrega", key="v_notas_in")
                b1, b2 = st.columns([2, 1])
                with b1:
                    if st.button("Registrar Pedido", type="primary", use_container_width=True, key="btn_reg_venta"):
                        ok, msg, res_v = registrar_venta(
                            cliente_nombre=cli_nom,
                            cliente_whatsapp=cli_wa,
                            items=carrito,
                            cliente_id=cli_id,
                            notas=notas_v,
                        )
                        if ok and res_v:
                            st.session_state["of_carrito_venta"] = []
                            st.session_state["of_ultima_venta"] = res_v
                            st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)
                with b2:
                    if st.button("Vaciar", use_container_width=True, key="btn_vaciar_v"):
                        st.session_state["of_carrito_venta"] = []
                        st.rerun()

            ultima = st.session_state.get("of_ultima_venta")
            if ultima:
                st.markdown("---")
                st.markdown(f"###### Confirmación WhatsApp · {ultima['codigo_pedido']}")
                msg_wa, url_wa = generar_mensaje_confirmacion_pedido(ultima, ultima["detalles"])
                st.text_area("Mensaje generado", value=msg_wa, height=160, disabled=True, key="txt_wa_ult_venta")
                st.link_button("Enviar Confirmación por WhatsApp", url=url_wa, use_container_width=True)

    with col_hist:
        with st.container(border=True):
            st.markdown("##### Historial de Pedidos y Estados")
            est_filtro = st.selectbox("Filtrar por estado", ["Todos"] + ESTADOS_PEDIDO, key="v_filtro_est")
            df_v = obtener_ventas(estado_filtro=est_filtro)
            if df_v.empty:
                st.info("No hay pedidos registrados en este filtro.")
            else:
                df_vh = df_v[["codigo_pedido", "cliente_nombre", "estado", "total_venta", "ganancia", "fecha_venta"]].copy()
                df_vh.columns = ["Pedido", "Cliente", "Estado", "Total", "Ganancia", "Fecha"]
                df_vh["Total"] = df_vh["Total"].apply(lambda x: f"${float(x):,.0f}")
                df_vh["Ganancia"] = df_vh["Ganancia"].apply(lambda x: f"${float(x):,.0f}")
                if "estado_pago" not in df_v.columns:
                    df_v["estado_pago"] = "Pendiente"
                if "medio_pago" not in df_v.columns:
                    df_v["medio_pago"] = "Por definir"
                df_v["Pago"] = df_v["estado_pago"].fillna("Pendiente")
                df_v["Medio"] = df_v["medio_pago"].fillna("Por definir")
                if "estado_pago" not in df_v.columns:
                    df_v["estado_pago"] = "Pendiente"
                if "medio_pago" not in df_v.columns:
                    df_v["medio_pago"] = "Por definir"
                df_v["Pago"] = df_v["estado_pago"].fillna("Pendiente")
                df_v["Medio"] = df_v["medio_pago"].fillna("Por definir")
                _m_pag = df_v.loc[df_v["Pago"].astype(str).str.lower() == "pagado", "total"].sum() if "total" in df_v.columns else 0
                _m_pen = df_v.loc[df_v["Pago"].astype(str).str.lower() != "pagado", "total"].sum() if "total" in df_v.columns else 0
                _k1, _k2 = st.columns(2)
                _k1.metric("Cobrado (Pagado)", f"${round(float(_m_pag)):,}".replace(",", "."))
                _k2.metric("Por cobrar", f"${round(float(_m_pen)):,}".replace(",", "."))
                _cols_vis = [c for c in ["codigo_pedido", "cliente_nombre", "estado", "Pago", "Medio", "total", "ganancia", "fecha"] if c in df_v.columns]
                df_disp = df_v[_cols_vis] if _cols_vis else df_v
                if "df_v" in locals() and isinstance(df_v, type) is False:
                    if "estado_pago" not in df_v.columns:
                        df_v["estado_pago"] = "Pendiente"
                    if "medio_pago" not in df_v.columns:
                        df_v["medio_pago"] = "Por definir"
                    df_v["Pago"] = df_v["estado_pago"].fillna("Pendiente")
                    df_v["Medio"] = df_v["medio_pago"].fillna("Por definir")
                    _tot_num = 0
                    if "total" in df_v.columns:
                        _s_tot = df_v["total"].astype(str).str.replace(r"[^0-9.-]", "", regex=True)
                        _tot_num = _s_tot.replace("", "0").astype(float)
                        _m_pag = float(_tot_num[df_v["Pago"].astype(str).str.lower() == "pagado"].sum())
                        _m_pen = float(_tot_num[df_v["Pago"].astype(str).str.lower() != "pagado"].sum())
                    else:
                        _m_pag, _m_pen = 0.0, 0.0
                    _cols_vis = [c for c in ["codigo_pedido", "cliente_nombre", "estado", "Pago", "Medio", "total", "ganancia", "fecha"] if c in df_v.columns]
                    df_disp = df_v[_cols_vis] if _cols_vis else df_v
                st.dataframe(df_disp, use_container_width=True, hide_index=True)

                st.markdown("---")
                opts_v = {
                    f"{r['codigo_pedido']} · {r['cliente_nombre']} [{r['estado']}]": int(r["id"])
                    for _, r in df_v.iterrows()
                }
                v_sel_lbl = st.selectbox("Gestionar pedido", list(opts_v.keys()), key="v_sel_hist")
                v_id_sel = opts_v[v_sel_lbl]
                venta_obj, det_obj = obtener_detalle_venta(v_id_sel)

                if venta_obj:
                    idx_e = ESTADOS_PEDIDO.index(venta_obj["estado"]) if venta_obj["estado"] in ESTADOS_PEDIDO else 0
                    ce1, ce2 = st.columns([2, 1], vertical_alignment="bottom")
                    with ce1:
                        nuevo_est = st.selectbox("Estado del pedido", ESTADOS_PEDIDO, index=idx_e, key=f"est_ped_{v_id_sel}")
                    with ce2:
                        if st.button("Actualizar Estado", use_container_width=True, key=f"btn_upd_est_{v_id_sel}"):
                            ok_e, msg_e = actualizar_estado_venta(v_id_sel, nuevo_est)
                            if ok_e:
                                st.success(msg_e)
                                st.rerun()
                            else:
                                st.error(msg_e)

                        _ep_opts = ["Pendiente", "Abonado", "Pagado"]
                        _mp_opts = ["Por definir", "Transferencia", "Nequi", "Daviplata", "Efectivo", "Contra entrega"]
                        _c_p1, _c_p2, _c_p3 = st.columns([2, 2, 1.5])
                        _c_p3.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
                    msg_h, url_h = generar_mensaje_confirmacion_pedido(venta_obj, det_obj)
                    with st.expander("Ver mensaje y enlace WhatsApp del pedido", expanded=False):
                        st.text_area("Vista previa WhatsApp", value=msg_h, height=150, disabled=True, key=f"txt_wa_h_{v_id_sel}")
                        st.link_button("Abrir WhatsApp con Confirmación", url=url_h, use_container_width=True)


                    st.markdown("---")
                    _ep_ops = ["Pendiente", "Abonado", "Pagado"]
                    _mp_ops = ["Por definir", "Transferencia", "Nequi", "Daviplata", "Efectivo", "Contra entrega"]
                    _ep_cur = str(venta_obj.get("estado_pago") or "Pendiente") if isinstance(venta_obj, dict) else "Pendiente"
                    _mp_cur = str(venta_obj.get("medio_pago") or "Por definir") if isinstance(venta_obj, dict) else "Por definir"
                    _c1, _c2 = st.columns(2)
                    _ep_val = _c1.selectbox("Estado de pago", _ep_ops, index=_ep_ops.index(_ep_cur) if _ep_cur in _ep_ops else 0, key=f"of_ep_{v_id_sel}")
                    _mp_val = _c2.selectbox("Medio de pago", _mp_ops, index=_mp_ops.index(_mp_cur) if _mp_cur in _mp_ops else 0, key=f"of_mp_{v_id_sel}")
                    if st.button("Guardar Pago", use_container_width=True, key=f"of_save_pago_{v_id_sel}"):
                        _cn = sqlite3.connect("data/outletfarma.db")
                        _cn.execute("UPDATE ventas SET estado_pago = ?, medio_pago = ? WHERE id = ?", (_ep_val, _mp_val, int(v_id_sel)))
                        _cn.commit()
                        _cn.close()
                        st.success(f"Pago guardado: {_ep_val} ({_mp_val})")
                        st.rerun()
def _render_tab_precios_ofertas_clientes() -> None:
    st.subheader("Precios, Ofertas & Clientes")

    t_wa, t_of, t_cli = st.tabs([
        "Lista de Precios WhatsApp",
        "Ofertas Comerciales",
        "Directorio de Clientes",
    ])

    with t_wa:
        with st.container(border=True):
            st.markdown("##### Armar y Enviar Lista de Precios / Ofertas por WhatsApp")
            df_clis = obtener_clientes()
            cli_wa_opts = ["[Sin destinatario fijo / Copiar texto]"]
            cli_wa_map = {}
            if not df_clis.empty:
                for _, r in df_clis.iterrows():
                    lbl = f"{r['nombre']} ({r['whatsapp'] or 'Sin WhatsApp'})"
                    cli_wa_opts.append(lbl)
                    cli_wa_map[lbl] = str(r["whatsapp"] or "")

            w1, w2, w3 = st.columns([1.4, 1.2, 1], vertical_alignment="bottom")
            with w1:
                dest_lbl = st.selectbox("Cliente destinatario", cli_wa_opts, key="wa_dest_sel")
                tel_dest = cli_wa_map.get(dest_lbl, "")
            with w2:
                cat_wa = st.selectbox("Filtrar categoría", ["Todas"] + obtener_categorias(), key="wa_cat_sel")
            with w3:
                solo_of_wa = st.checkbox("Solo productos en oferta", value=False, key="wa_solo_of")

            busq_wa = st.text_input("Buscar productos para la lista", placeholder="Nombre, SKU o laboratorio...", key="wa_busq")
            titulo_camp = st.text_input("Título del mensaje", value="Lista de Precios y Ofertas - OutletFarma", key="wa_titulo_camp")

            df_lista = obtener_productos(busqueda=busq_wa, categoria=cat_wa, solo_oferta=solo_of_wa)
            if df_lista.empty:
                st.info("No hay productos que coincidan con el filtro.")
            else:
                df_lista = df_lista.head(40)
                msg_lp, url_lp = generar_lista_precios_wa(df_lista, titulo_campana=titulo_camp, telefono_cliente=tel_dest)
                st.text_area("Mensaje listo para enviar o copiar", value=msg_lp, height=220, key="wa_txt_precios")
                st.link_button("Enviar Lista de Precios por WhatsApp", url=url_lp, type="primary", use_container_width=True)

    with t_of:
        col_o1, col_o2 = st.columns([1, 1.2], gap="medium")
        with col_o1:
            with st.container(border=True):
                st.markdown("##### Nueva Campaña / Oferta Comercial")
                df_p_of = obtener_productos()
                opts_sku_of = ["[Oferta general sin SKU único]"] + (
                    [f"{r['sku']} · {r['nombre']}" for _, r in df_p_of.iterrows()] if not df_p_of.empty else []
                )
                with st.form("form_nueva_oferta"):
                    tit_of = st.text_input("Título de la oferta *", placeholder="Ej: Semana del Analgésico -15%")
                    desc_of = st.text_input("Descripción", placeholder="Condiciones o detalle de campaña")
                    sku_of_sel = st.selectbox("Producto asociado (opcional)", opts_sku_of)
                    oc1, oc2 = st.columns(2)
                    with oc1:
                        desc_pct = st.number_input("Descuento (%)", min_value=0.0, max_value=90.0, value=15.0, step=1.0)
                        f_ini = st.date_input("Fecha inicio", value=date.today())
                    with oc2:
                        p_promo = st.number_input("Precio promocional ($)", min_value=0.0, value=0.0, step=100.0)
                        f_fin = st.date_input("Fecha fin", value=date.today())
                    act_of = st.checkbox("Activar inmediatamente", value=True)
                    if st.form_submit_button("Guardar Oferta Comercial", type="primary", use_container_width=True):
                        sku_val = sku_of_sel.split(" · ")[0] if " · " in sku_of_sel else None
                        ok_o, msg_o = crear_oferta_comercial(
                            titulo=tit_of,
                            descripcion=desc_of,
                            sku=sku_val,
                            descuento_pct=float(desc_pct),
                            precio_promocional=float(p_promo),
                            activa=act_of,
                            fecha_inicio=f_ini.strftime("%Y-%m-%d"),
                            fecha_fin=f_fin.strftime("%Y-%m-%d"),
                        )
                        if ok_o:
                            st.success(msg_o)
                            st.rerun()
                        else:
                            st.error(msg_o)

        with col_o2:
            with st.container(border=True):
                st.markdown("##### Ofertas Registradas")
                df_ofs = obtener_ofertas_comerciales()
                if df_ofs.empty:
                    st.info("No hay ofertas comerciales creadas.")
                else:
                    df_oshow = df_ofs[["id", "titulo", "sku", "nombre_producto", "precio_promocional", "activa", "fecha_fin"]].copy()
                    df_oshow["activa"] = df_oshow["activa"].apply(lambda x: "Activa" if int(x or 0) == 1 else "Inactiva")
                    df_oshow["precio_promocional"] = df_oshow["precio_promocional"].apply(lambda x: f"${float(x or 0):,.0f}")
                    df_oshow.columns = ["ID", "Título", "SKU", "Producto", "Precio Promo", "Estado", "Fin"]
                    st.dataframe(df_oshow, use_container_width=True, hide_index=True)

                    of_sel_id = st.selectbox("Seleccionar oferta", df_ofs["id"].tolist(), key="sel_of_toggle")
                    of_row = df_ofs[df_ofs["id"] == of_sel_id].iloc[0]
                    es_act = int(of_row["activa"] or 0) == 1
                    btn_lbl = "Desactivar Oferta" if es_act else "Activar Oferta"
                    if st.button(btn_lbl, use_container_width=True, key="btn_tog_of_camp"):
                        ok_t, msg_t = cambiar_estado_oferta(int(of_sel_id), not es_act)
                        if ok_t:
                            st.success(msg_t)
                            st.rerun()
                        else:
                            st.error(msg_t)

    with t_cli:
        col_c1, col_c2 = st.columns([1, 1.2], gap="medium")
        with col_c1:
            with st.container(border=True):
                st.markdown("##### Registrar / Editar Cliente")
                df_clis_all = obtener_clientes()
                opts_ed = ["[Nuevo cliente]"] + (
                    [f"{int(r['id'])} · {r['nombre']}" for _, r in df_clis_all.iterrows()] if not df_clis_all.empty else []
                )
                cli_ed_sel = st.selectbox("Modo", opts_ed, key="cli_ed_sel")
                base_c = {}
                cid_ed = None
                if " · " in cli_ed_sel:
                    cid_ed = int(cli_ed_sel.split(" · ")[0])
                    base_c = df_clis_all[df_clis_all["id"] == cid_ed].iloc[0].to_dict()

                with st.form("form_cliente_of"):
                    cn_in = st.text_input("Nombre *", value=str(base_c.get("nombre", "")))
                    cw_in = st.text_input("WhatsApp", value=str(base_c.get("whatsapp", "")), placeholder="Ej: 3101234567")
                    tipos = ["Particular", "Droguería", "Médico / Consultorio", "Empresa"]
                    t_idx = tipos.index(base_c.get("tipo_cliente")) if base_c.get("tipo_cliente") in tipos else 0
                    ct_in = st.selectbox("Tipo de cliente", tipos, index=t_idx)
                    cz_in = st.text_input("Zona / Barrio", value=str(base_c.get("zona", "")))
                    cni_in = st.text_area("Notas de interés", value=str(base_c.get("notas_interes", "")), height=75)
                    if st.form_submit_button("Guardar Cliente", type="primary", use_container_width=True):
                        ok_c, msg_c, _ = guardar_cliente(
                            nombre=cn_in,
                            whatsapp=cw_in,
                            tipo_cliente=ct_in,
                            zona=cz_in,
                            notas_interes=cni_in,
                            cliente_id=cid_ed,
                        )
                        if ok_c:
                            st.success(msg_c)
                            st.rerun()
                        else:
                            st.error(msg_c)

        with col_c2:
            with st.container(border=True):
                res_cli_dir = resumen_clientes()
                cm1, cm2 = st.columns(2)
                cm1.metric("Clientes Registrados / Compradores", res_cli_dir["total_clientes"])
                cm2.metric("Ganancia Acumulada", f"${res_cli_dir['ganancia_acumulada']:,.0f}")

                st.markdown("##### Clientes Registrados")
                b_cli = st.text_input("Buscar cliente", key="cli_busq")
                df_c_list = obtener_clientes(busqueda=b_cli)
                if df_c_list.empty:
                    st.info("No hay clientes registrados.")
                else:
                    df_cshow = df_c_list[["nombre", "whatsapp", "tipo_cliente", "zona", "notas_interes"]].copy()
                    df_cshow.columns = ["Nombre", "WhatsApp", "Tipo", "Zona", "Notas de Interés"]
                    st.dataframe(df_cshow, use_container_width=True, hide_index=True)


def _render_tab_reposicion() -> None:
    st.subheader("Reposición Distribuidor")

    with st.container(border=True):
        incluir_todos = st.checkbox("Incluir también productos con stock normal para selección manual", value=False, key="rep_incluir_todos")
        df_rep = obtener_productos_reposicion(incluir_todos=incluir_todos)

        if df_rep.empty:
            st.success("No hay productos en alerta de stock bajo en este momento.")
            return

        distribuidores = sorted({str(x).strip() for x in df_rep["distribuidor"].tolist() if str(x).strip()})
        opciones_dist = ["Todos los distribuidores"] + distribuidores
        dist_sel = st.selectbox("Filtrar por distribuidor", opciones_dist, key="rep_dist_sel")

        if dist_sel != "Todos los distribuidores":
            df_rep = df_rep[df_rep["distribuidor"] == dist_sel].reset_index(drop=True)

        if df_rep.empty:
            st.info("Sin productos para el distribuidor seleccionado.")
            return

        tel_default = ""
        for t in df_rep["tel_distribuidor"].tolist():
            if str(t).strip():
                tel_default = str(t).strip()
                break

        r1, r2 = st.columns([1.2, 1])
        with r1:
            dist_nombre = st.text_input(
                "Nombre del distribuidor",
                value="" if dist_sel == "Todos los distribuidores" else dist_sel,
                placeholder="Ej: Copidrogas / Distribuidora Central",
                key="rep_dist_nom",
            )
        with r2:
            tel_dist = st.text_input(
                "WhatsApp del distribuidor",
                value=tel_default,
                placeholder="Ej: 3001234567",
                key="rep_tel_dist",
            )

        df_editor_base = df_rep[["sku", "nombre", "stock", "stock_minimo", "cantidad_sugerida", "precio_costo", "distribuidor"]].copy()
        df_editor_base.insert(0, "Pedir", df_rep["alerta_stock"].astype(bool))
        df_editor_base.columns = ["Pedir", "SKU", "Producto", "Stock", "Mínimo", "Cantidad a Pedir", "Costo Ref.", "Distribuidor"]

        df_editado = st.data_editor(
            df_editor_base,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Pedir": st.column_config.CheckboxColumn("Pedir", default=True),
                "Cantidad a Pedir": st.column_config.NumberColumn("Cantidad a Pedir", min_value=1, step=1),
                "Costo Ref.": st.column_config.NumberColumn("Costo Ref.", format="$%,.0f", disabled=True),
            },
            disabled=["SKU", "Producto", "Stock", "Mínimo", "Costo Ref.", "Distribuidor"],
            key="rep_data_editor",
        )

        seleccionados = df_editado[df_editado["Pedir"] == True]  # noqa: E712
        if seleccionados.empty:
            st.warning("Marca al menos un producto en la columna 'Pedir' para generar el pedido al distribuidor.")
        else:
            items_wa = [
                {
                    "sku": r["SKU"],
                    "nombre": r["Producto"],
                    "cantidad_pedir": int(r["Cantidad a Pedir"]),
                    "precio_costo": float(r["Costo Ref."]),
                }
                for _, r in seleccionados.iterrows()
            ]
            msg_rep, url_rep = generar_pedido_reposicion_wa(
                items_pedido=items_wa,
                distribuidor=dist_nombre,
                tel_distribuidor=tel_dist,
            )
            st.text_area("Mensaje de Reposición para Distribuidor", value=msg_rep, height=200, key="rep_txt_wa")
            st.link_button("Enviar Pedido de Reposición por WhatsApp", url=url_rep, type="primary", use_container_width=True)


def _render_tab_faltantes() -> None:
    asegurar_csv_faltantes()
    st.subheader("Faltantes y Requisiciones")

    with st.container(border=True):
        st.markdown("##### Pegado rápido desde WhatsApp")
        texto_wa = st.text_area(
            "Pegar listado del cliente (tal cual llega por WhatsApp)",
            height=180,
            placeholder=(
                "Productos que no se encuentran:\n"
                "- Guantes de nitrilo talla M x 100\n"
                "• Lidocaína 2% con epinefrina\n"
                "1. Gasas estériles 7.5x7.5"
            ),
            key="falt_txt_wa",
        )
        c_cli, c_cat = st.columns([1.2, 1])
        with c_cli:
            cliente_in = st.text_input(
                "Cliente / Consultorio",
                placeholder="Ej: Consultorio Odontológico Sonrisa",
                key="falt_cli",
            )
        with c_cat:
            idx_odonto = CATEGORIAS_FALTANTES.index("Consultorios Odontológicos")
            cat_def = st.selectbox(
                "Categoría por defecto",
                CATEGORIAS_FALTANTES,
                index=idx_odonto,
                key="falt_cat_def",
            )

        if st.button("Registrar faltantes", type="primary", key="falt_btn_registrar"):
            res = registrar_faltantes_lote(texto_wa, cliente=cliente_in, categoria=cat_def)
            if res["total_detectados"] == 0:
                st.warning("No se detectaron productos válidos en el texto pegado.")
            else:
                if res["agregados"]:
                    st.success(f"Se registraron {len(res['agregados'])} faltante(s) nuevos en 'Pendiente de cotizar'.")
                if res["omitidos"]:
                    st.warning(
                        f"Omitidos por ya existir en 'Pendiente de cotizar' ({len(res['omitidos'])}): "
                        + ", ".join(res["omitidos"])
                    )
                if res["agregados"]:
                    st.rerun()

    df_falt = cargar_faltantes()

    with st.container(border=True):
        st.markdown("##### Listado y Exportación")
        c_fil, c_dl1, c_dl2 = st.columns([1.2, 1, 1], vertical_alignment="bottom")
        with c_fil:
            filtro_estado = st.selectbox(
                "Filtrar por estado",
                ["Todos"] + ESTADOS_FALTANTES,
                key="falt_filtro_estado",
            )
        with c_dl1:
            st.download_button(
                "Descargar Pendientes CSV",
                data=exportar_pendientes_csv(df_falt),
                file_name="faltantes_pendientes_proveedor.csv",
                mime="text/csv",
                type="secondary",
                use_container_width=True,
                key="falt_dl_pendientes",
            )
        with c_dl2:
            st.download_button(
                "Descargar Subidos CSV",
                data=exportar_subidos_csv(df_falt),
                file_name="faltantes_subidos_tienda.csv",
                mime="text/csv",
                type="primary",
                use_container_width=True,
                key="falt_dl_subidos",
            )

        df_vista = df_falt if filtro_estado == "Todos" else df_falt[df_falt["estado"] == filtro_estado]
        if df_vista.empty:
            st.info("No hay faltantes registrados para el filtro seleccionado.")
        else:
            st.dataframe(df_vista, use_container_width=True, hide_index=True)

    df_pend = df_falt[df_falt["estado"] != "Subido"]
    if not df_pend.empty:
        with st.container(border=True):
            st.markdown("##### Gestión de Ítems Pendientes y Subida al Inventario")
            for _, row in df_pend.iterrows():
                row_id = int(row["id"])
                titulo = f"#{row_id} · {row['producto']} — {row['estado']}"
                if row["cliente"]:
                    titulo += f" ({row['cliente']})"
                with st.expander(titulo, expanded=False):
                    g1, g2, g3, g4 = st.columns([1.2, 1.4, 0.7, 0.9], vertical_alignment="bottom")
                    estados_pend = ["Pendiente de cotizar", "En gestión con proveedor"]
                    idx_est = estados_pend.index(row["estado"]) if row["estado"] in estados_pend else 0
                    with g1:
                        est_sel = st.selectbox("Estado", estados_pend, index=idx_est, key=f"falt_est_{row_id}")
                    with g2:
                        nota_in = st.text_input("Proveedor / Nota", value=row["proveedor_nota"], key=f"falt_nota_{row_id}")
                    with g3:
                        cant_in = st.text_input("Cantidad", value=row["cantidad"] or "1", key=f"falt_cant_{row_id}")
                    with g4:
                        if st.button("Guardar gestión", use_container_width=True, key=f"falt_save_{row_id}"):
                            ok, msg = actualizar_faltante(row_id, est_sel, proveedor_nota=nota_in, cantidad=cant_in)
                            if ok:
                                st.success(msg)
                                st.rerun()
                            else:
                                st.error(msg)

                    st.markdown("---")
                    st.caption("Cuando se consiga el producto, confirma los datos para subirlo al inventario activo:")
                    s1, s2, s3, s4, s5 = st.columns([1.6, 1.2, 0.9, 0.8, 1.0], vertical_alignment="bottom")
                    with s1:
                        nom_fin = st.text_input("Nombre final", value=row["producto"], key=f"falt_nom_{row_id}")
                    with s2:
                        idx_cat = (
                            CATEGORIAS_FALTANTES.index(row["categoria"])
                            if row["categoria"] in CATEGORIAS_FALTANTES
                            else CATEGORIAS_FALTANTES.index("Consultorios Odontológicos")
                        )
                        cat_fin = st.selectbox("Categoría", CATEGORIAS_FALTANTES, index=idx_cat, key=f"falt_cat_{row_id}")
                    with s3:
                        costo_fin = st.number_input(
                            "Precio 1 (costo)",
                            min_value=0.0,
                            value=float(row["precio_costo"] or 0.0),
                            step=100.0,
                            key=f"falt_costo_{row_id}",
                        )
                    with s4:
                        exist_fin = st.number_input(
                            "Existencias",
                            min_value=0,
                            value=int(row["existencias"] or 1) if int(row["existencias"] or 0) > 0 else 1,
                            step=1,
                            key=f"falt_exist_{row_id}",
                        )
                    with s5:
                        if st.button("Subir al inventario", type="primary", use_container_width=True, key=f"falt_subir_{row_id}"):
                            ok, msg = subir_faltante_a_inventario(
                                item_id=row_id,
                                nombre_final=nom_fin,
                                categoria=cat_fin,
                                precio_costo=float(costo_fin),
                                existencias=int(exist_fin),
                                proveedor_nota=nota_in,
                            )
                            if ok:
                                st.success(msg)
                                st.rerun()
                            else:
                                st.error(msg)


def main() -> None:
    init_db()

    st.markdown(
        """
        <div class="of-header">
            <h1>OutletFarma · Control Comercial y Droguería Virtual</h1>
            <p>Inventario por utilidad (+40% regular / +15% oferta), ventas con cálculo de ganancia y gestión comercial por WhatsApp.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
        "Resumen & Ganancias",
        "Inventario & Carga Excel",
        "Ventas & Confirmación WhatsApp",
        "Precios, Ofertas & Clientes",
        "Reposición Distribuidor",
        "Compras y Facturas",
        "Faltantes y Requisiciones",
    ])

    with tab1:
        _render_tab_resumen()
    with tab2:
        _render_tab_inventario()
    with tab3:
        _render_tab_ventas()
    with tab4:
        _render_tab_precios_ofertas_clientes()
    with tab5:
        _render_tab_reposicion()



    with tab6:
        _render_tab_compras_facturas()
    with tab7:
        _render_tab_faltantes()
if __name__ == "__main__":
    main()


# --- Ítems solicitados sin stock para compra externa ---
def _render_compras_externas_of():
    st.markdown("---")
    st.subheader("Ítems sin stock — Compra externa para pedidos")
    _cn = sqlite3.connect("data/outletfarma.db")
    _cn.execute("""
        CREATE TABLE IF NOT EXISTS compras_externas_pedidos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo_pedido TEXT,
            cliente_nombre TEXT,
            producto_solicitado TEXT NOT NULL,
            cantidad INTEGER DEFAULT 1,
            proveedor_externo TEXT DEFAULT 'Por cotizar',
            estado_busqueda TEXT DEFAULT 'Pendiente comprar',
            creado_en TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    _cn.commit()
    with st.form("of_form_compra_ext", clear_on_submit=True):
        _f1, _f2, _f3, _f4 = st.columns([2, 3, 1, 2])
        _cod_p = _f1.text_input("Pedido (opcional)", placeholder="Ej: PED-20261212-0005")
        _prod_s = _f2.text_input("Producto a conseguir *", placeholder="Nombre o presentación sin stock")
        _cant_s = _f3.number_input("Cant.", min_value=1, value=1, step=1)
        _prov_e = _f4.text_input("Dónde comprar / Proveedor", placeholder="Ej: Droguería externa / mayorista")
        _sub_ext = st.form_submit_button("Anotar ítem por conseguir")
        if _sub_ext and _prod_s.strip():
            _cn.execute(
                "INSERT INTO compras_externas_pedidos (codigo_pedido, producto_solicitado, cantidad, proveedor_externo) VALUES (?, ?, ?, ?)",
                (_cod_p.strip(), _prod_s.strip(), int(_cant_s), _prov_e.strip() or "Por cotizar")
            )
            _cn.commit()
            st.success("Ítem anotado para compra externa.")
            st.rerun()
    _rows = _cn.execute(
        "SELECT id, codigo_pedido, producto_solicitado, cantidad, proveedor_externo, estado_busqueda FROM compras_externas_pedidos ORDER BY id DESC"
    ).fetchall()
    _cn.close()
    if _rows:
        import pandas as pd
        _df_ext = pd.DataFrame(_rows, columns=["ID", "Pedido", "Producto", "Cant.", "Proveedor / Canal", "Estado"])
        st.dataframe(_df_ext, use_container_width=True, hide_index=True)

try:
    _render_compras_externas_of()
except Exception:
    pass
