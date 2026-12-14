import os
import sys
from typing import List, Optional, Any, Dict
from contextlib import AsyncExitStack, asynccontextmanager
from fastapi import Body, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Asegurar importación de módulos locales desde el directorio actual
try:
    from motor_rag import inicializar_agente
    from tools import CATALOGO_DOCUMENTOS, enmascarar_pii
    from mcp_server import configurar_rag_loader, mcp
except ImportError:
    from .motor_rag import inicializar_agente
    from .tools import CATALOGO_DOCUMENTOS, enmascarar_pii
    from .mcp_server import configurar_rag_loader, mcp

# Variable global para almacenar el agente RAG instanciado
agente_rag = None

def cargar_motor_rag():
    """Inicializa y almacena en caché el agente RAG."""
    global agente_rag
    if agente_rag is None:
        print("[INFO] Inicializando motor de inteligencia artificial RAG de Banco NovaTerra...")
        agente_rag = inicializar_agente()
        print("[INFO] Motor RAG cargado exitosamente.")
    return agente_rag

# Registrar loader compartido para que MCP reutilice el índice FAISS ya cargado
configurar_rag_loader(cargar_motor_rag)

# Instanciar sub-aplicación Streamable HTTP de MCP antes del lifespan
mcp_app = mcp.streamable_http_app()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Pre-cargar el agente al iniciar el servidor para respuestas inmediatas
    try:
        cargar_motor_rag()
    except Exception as e:
        print(f"[ALERTA] No se pudo precargar el motor RAG al inicio: {e}")

    async with AsyncExitStack() as stack:
        await stack.enter_async_context(mcp.session_manager.run())
        yield

ENABLE_DOCS = os.getenv("ENABLE_DOCS", "false").lower() == "true"

app = FastAPI(
    title="Portal NovaTerra - API Asistente Digital",
    description="Backend oficial para consultas de normativa y asistencia bancaria de Banco NovaTerra",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs" if ENABLE_DOCS else None,
    redoc_url="/api/redoc" if ENABLE_DOCS else None,
    openapi_url="/api/openapi.json" if ENABLE_DOCS else None,
)

# Configuración de CORS controlada por entorno (evita wildcard '*' con credenciales)
_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,https://chatbot-novaterra.duckdns.org",
)
ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials="*" not in ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Modelos Pydantic para Request / Response
class ChatRequest(BaseModel):
    pregunta: str = Field(
        ...,
        min_length=3,
        max_length=500,
        description="Consulta del cliente o colaborador bancario sobre normativa vigente",
        examples=["¿Cuál es el límite de transferencia para un destinatario nuevo?"],
    )

class DocumentoCatalogo(BaseModel):
    id: str
    archivo: str
    title: str
    code: str
    tag: str
    updated: str

class FuenteDocumento(BaseModel):
    archivo: str
    titulo: str
    codigo: str
    pagina: int
    extracto: str

class DocumentoReferencia(BaseModel):
    id: str
    title: str
    code: str
    tag: str
    updated: str
    snippet: str

class ChatResponse(BaseModel):
    respuesta: str
    fuentes: List[FuenteDocumento]
    herramientas_usadas: List[str] = Field(
        default_factory=list,
        description="Herramientas invocadas dinámicamente por el agente mediante Tool Calling",
    )
    pii_enmascarado: bool = Field(
        default=False,
        description="Indica si se detectó y enmascaró información personal sensible antes de consultar al LLM",
    )
    documento: Optional[DocumentoReferencia] = None
    kpis: Optional[List[Dict[str, str]]] = None
    steps: Optional[List[str]] = None

@app.get("/", tags=["Operación"], summary="Estado general de la API")
def estado_api():
    """Endpoint raíz para verificar el estado de la API."""
    return {
        "institucion": "Banco NovaTerra",
        "servicio": "Asistente Digital Corporativo",
        "estado": "Operativo",
        "version": "1.0.0"
    }

@app.get("/api/health", tags=["Operación"], summary="Healthcheck del servicio")
def health_check():
    """Endpoint de salud del servicio."""
    return {
        "status": "ok",
        "agente_inicializado": agente_rag is not None
    }

@app.get(
    "/api/documentos",
    response_model=List[DocumentoCatalogo],
    tags=["Normativa"],
    summary="Listar documentos normativos vigentes",
)
def listar_documentos():
    """Retorna el catálogo oficial de documentos normativos indexados."""
    documentos = [
        DocumentoCatalogo(archivo=archivo, **meta)
        for archivo, meta in CATALOGO_DOCUMENTOS.items()
    ]
    return sorted(documentos, key=lambda d: d.id)

@app.get(
    "/api/documentos/{doc_id}",
    response_model=DocumentoCatalogo,
    tags=["Normativa"],
    summary="Obtener detalle de un documento normativo por ID",
    responses={404: {"description": "Documento normativo no encontrado"}},
)
def obtener_documento(doc_id: str):
    """Retorna los metadatos oficiales de un documento normativo específico (ej. DOC-01)."""
    objetivo = doc_id.strip().upper()
    for archivo, meta in CATALOGO_DOCUMENTOS.items():
        if meta["id"].upper() == objetivo:
            return DocumentoCatalogo(archivo=archivo, **meta)
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"No se encontró el documento normativo '{doc_id}'.",
    )

@app.post(
    "/api/chat",
    response_model=ChatResponse,
    tags=["Asistente RAG"],
    summary="Consultar normativa bancaria mediante RAG",
    responses={
        400: {"description": "La pregunta está vacía o es inválida"},
        429: {"description": "Límite de consultas excedido (Rate Limit)"},
        500: {"description": "Error interno al procesar la consulta"},
    },
)
async def chat(
    request: ChatRequest = Body(
        ...,
        openapi_examples={
            "limites_tef": {
                "summary": "Límites de transferencias (TEF)",
                "value": {
                    "pregunta": "¿Cuál es el límite de transferencia para un destinatario nuevo?"
                },
            },
            "ley_fraudes": {
                "summary": "Protocolo Ley de Fraudes (20.009)",
                "value": {
                    "pregunta": "¿Cuál es el plazo de restitución por fraude según la Ley 20.009?"
                },
            },
            "tarifas_exterior": {
                "summary": "Cálculo de comisión giro extranjero (Tool Calling)",
                "value": {
                    "pregunta": "Si giro 400 dólares en un cajero del extranjero, ¿cuánto me cobran de comisión?"
                },
            },
            "validar_tef": {
                "summary": "Validación de transferencia TEF (Tool Calling)",
                "value": {
                    "pregunta": "¿Puedo transferir $300.000 a un destinatario nuevo desde mi cuenta persona? ¿Necesito NovaPass?"
                },
            },
        },
    )
):
    """
    Endpoint principal de inferencia RAG.
    Recibe la pregunta, consulta la base documental y retorna la respuesta con metadatos oficiales.
    """
    pregunta = request.pregunta.strip()
    if not pregunta:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La pregunta no puede estar vacía."
        )

    pregunta_sanitizada, pii_detectado = enmascarar_pii(pregunta)
    if pii_detectado:
        print(f"[SEGURIDAD] PII enmascarado antes de inferencia LLM: {', '.join(pii_detectado)}")

    try:
        agente = cargar_motor_rag()
        if agente is None:
            raise RuntimeError("El agente no se encuentra disponible.")

        # Invocación del agente con Tool Calling y RAG sobre texto sanitizado
        resultado = agente.invoke({"input": pregunta_sanitizada})
        texto_respuesta = resultado.get("answer", "")
        context_docs = resultado.get("context", [])
        herramientas_usadas = resultado.get("tools_used", [])

        # Procesar fuentes y metadatos
        fuentes: List[FuenteDocumento] = []
        doc_referencia: Optional[DocumentoReferencia] = None

        for d in context_docs:
            metadata = getattr(d, "metadata", {}) if hasattr(d, "metadata") and isinstance(d.metadata, dict) else {}
            src = metadata.get("source", "")
            filename = os.path.basename(src)
            page_num = metadata.get("page", 0) + 1
            meta = CATALOGO_DOCUMENTOS.get(filename, {
                "id": "DOC-OFICIAL",
                "title": filename.replace(".pdf", "").replace("_", " ") if filename else "Normativa NovaTerra",
                "code": "Normativa Vigente",
                "tag": "Documento Oficial",
                "updated": "Vigente 2026"
            })
            
            raw_content = getattr(d, "page_content", "") or ""
            clean_content = str(raw_content).strip().replace("\n", " ")
            snippet = clean_content[:260] + ("..." if len(clean_content) > 260 else "")

            fuentes.append(FuenteDocumento(
                archivo=filename,
                titulo=meta["title"],
                codigo=meta["code"],
                pagina=page_num,
                extracto=snippet
            ))

        # Construir documento de referencia principal para el Drawer
        if context_docs:
            primary_chunk = context_docs[0]
            p_metadata = getattr(primary_chunk, "metadata", {}) if hasattr(primary_chunk, "metadata") and isinstance(primary_chunk.metadata, dict) else {}
            p_src = p_metadata.get("source", "")
            p_filename = os.path.basename(p_src)
            p_meta = CATALOGO_DOCUMENTOS.get(p_filename, {
                "id": "DOC-OFICIAL",
                "title": p_filename.replace(".pdf", "").replace("_", " ") if p_filename else "Normativa NovaTerra",
                "code": "Normativa Vigente",
                "tag": "Documento Oficial",
                "updated": "Vigente 2026"
            })
            p_page = p_metadata.get("page", 0) + 1
            p_raw = getattr(primary_chunk, "page_content", "") or ""
            p_clean = str(p_raw).strip()
            p_snippet = p_clean[:320] + ("..." if len(p_clean) > 320 else "")

            doc_referencia = DocumentoReferencia(
                id=p_meta["id"],
                title=p_meta["title"],
                code=f"{p_meta['code']} (Pág. {p_page})",
                tag=p_meta["tag"],
                updated=p_meta["updated"],
                snippet=p_snippet
            )

        return ChatResponse(
            respuesta=texto_respuesta,
            fuentes=fuentes,
            herramientas_usadas=herramientas_usadas,
            pii_enmascarado=bool(pii_detectado),
            documento=doc_referencia,
            kpis=[],
            steps=[]
        )

    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[ERROR] Error procesando consulta en /api/chat: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Ocurrió un error al procesar la consulta en la normativa bancaria."
        )

# Montar servidor MCP Streamable HTTP bajo /api/mcp (después de las rutas REST /api/*)
app.mount("/api", mcp_app)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)
