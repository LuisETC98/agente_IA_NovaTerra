import os
from typing import Any, Callable, Dict, List, Optional
from mcp.server.fastmcp import FastMCP

try:
    from mcp.server.transport_security import TransportSecuritySettings
except ImportError:
    TransportSecuritySettings = None

try:
    from tools import (
        CATALOGO_DOCUMENTOS,
        calcular_comision_giro_internacional,
        enmascarar_pii,
        validar_transferencia_tef,
    )
except ImportError:
    from .tools import (
        CATALOGO_DOCUMENTOS,
        calcular_comision_giro_internacional,
        enmascarar_pii,
        validar_transferencia_tef,
    )


def _construir_seguridad_transporte():
    """Configura hosts permitidos para evitar errores 421 detrás de Nginx."""
    if TransportSecuritySettings is None:
        return None

    raw_hosts = os.getenv(
        "MCP_ALLOWED_HOSTS",
        "localhost:*,127.0.0.1:*,backend:*,chatbot-novaterra.duckdns.org,chatbot-novaterra.duckdns.org:*",
    ).strip()

    if raw_hosts == "*":
        return TransportSecuritySettings(enable_dns_rebinding_protection=False)

    allowed_hosts = [h.strip() for h in raw_hosts.split(",") if h.strip()]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts,
    )


# Callback inyectable para compartir la instancia cacheada del agente RAG (evita cargar FAISS dos veces)
_rag_loader: Optional[Callable[[], Any]] = None


def configurar_rag_loader(loader: Callable[[], Any]) -> None:
    """Registra la función que retorna el agente RAG compartido con FastAPI."""
    global _rag_loader
    _rag_loader = loader


def _obtener_agente_rag():
    if _rag_loader is not None:
        return _rag_loader()
    try:
        from motor_rag import inicializar_agente
    except ImportError:
        from .motor_rag import inicializar_agente
    return inicializar_agente()


_mcp_kwargs: Dict[str, Any] = {
    "stateless_http": True,
    "json_response": True,
    "streamable_http_path": "/mcp",
}
_transport_security = _construir_seguridad_transporte()
if _transport_security is not None:
    _mcp_kwargs["transport_security"] = _transport_security

mcp = FastMCP("Banco NovaTerra - MCP Normativo", **_mcp_kwargs)


@mcp.tool()
def listar_normativas() -> List[Dict[str, str]]:
    """Lista el catálogo oficial de documentos normativos vigentes de Banco NovaTerra."""
    documentos = [
        {"archivo": archivo, **meta}
        for archivo, meta in CATALOGO_DOCUMENTOS.items()
    ]
    return sorted(documentos, key=lambda d: d["id"])


@mcp.tool()
def buscar_normativa(consulta: str, k: int = 3) -> Dict[str, Any]:
    """
    Busca fragmentos relevantes en los documentos normativos oficiales (FAISS)
    y retorna el texto junto con su archivo, código normativo y número de página.
    """
    texto = (consulta or "").strip()
    if not texto:
        return {"error": "La consulta no puede estar vacía."}

    texto_sanitizado, pii_detectado = enmascarar_pii(texto)
    k_valido = max(1, min(int(k), 5))
    agente = _obtener_agente_rag()
    docs = agente.buscar_normativa(texto_sanitizado, k=k_valido)

    resultados = []
    for d in docs:
        meta = getattr(d, "metadata", {}) or {}
        archivo = os.path.basename(meta.get("source", ""))
        info = CATALOGO_DOCUMENTOS.get(archivo, {})
        resultados.append(
            {
                "id": info.get("id", "DOC-OFICIAL"),
                "archivo": archivo,
                "titulo": info.get("title", archivo),
                "codigo": info.get("code", "Normativa Vigente"),
                "pagina": meta.get("page", 0) + 1,
                "contenido": (getattr(d, "page_content", "") or "").strip(),
            }
        )

    return {
        "consulta": texto_sanitizado,
        "pii_enmascarado": bool(pii_detectado),
        "total": len(resultados),
        "fragmentos": resultados,
    }


@mcp.tool()
def calcular_comision_giro(monto_usd: float) -> Dict[str, Any]:
    """
    Calcula la comisión exacta en USD por retiro en cajero automático en el extranjero
    (Red Plus/Cirrus: US$ 3.00 fijos + 1.9% spread de conversión).
    """
    return calcular_comision_giro_internacional(monto_usd=monto_usd)


@mcp.tool()
def validar_tef(
    monto_clp: float,
    tipo_cuenta: str = "persona",
    es_destinatario_nuevo: bool = False,
) -> Dict[str, Any]:
    """
    Valida una transferencia electrónica de fondos (TEF) en CLP contra los límites
    vigentes (Persona Natural o Empresa/Pyme) y el requerimiento MFA NovaPass.
    """
    return validar_transferencia_tef(
        monto_clp=monto_clp,
        tipo_cuenta=tipo_cuenta,
        es_destinatario_nuevo=es_destinatario_nuevo,
    )


if __name__ == "__main__":
    # Permite ejecutar el servidor MCP localmente vía stdio (Claude Desktop / Cursor)
    mcp.run(transport="stdio")
