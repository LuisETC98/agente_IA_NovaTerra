import os
from typing import Any, Dict, List
import cohere
from dotenv import load_dotenv
from langchain_community.document_loaders import PyPDFDirectoryLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_cohere import CohereEmbeddings
from langchain_community.vectorstores import FAISS

try:
    from tools import (
        COHERE_TOOLS,
        calcular_comision_giro_internacional,
        validar_transferencia_tef,
    )
except ImportError:
    from .tools import (
        COHERE_TOOLS,
        calcular_comision_giro_internacional,
        validar_transferencia_tef,
    )

# Cargar variable de entorno (COHERE_API_KEY)
load_dotenv()

SYSTEM_PROMPT = (
    "Eres el asistente virtual oficial del Banco NovaTerra. "
    "Tu tarea es responder preguntas de clientes y colaboradores con precisión, "
    "utilizando las herramientas disponibles:\n"
    "- Usa 'buscar_normativa_bancaria' para cualquier consulta sobre políticas, "
    "ley de fraudes, privacidad ARCO, términos, tarifas o procedimientos.\n"
    "- Usa 'calcular_comision_giro_internacional' siempre que pidan calcular el costo "
    "o comisión de un giro en cajero en el extranjero en USD.\n"
    "- Usa 'validar_transferencia_tef' siempre que pidan validar un monto de transferencia "
    "en CLP, límites según tipo de cuenta o si requiere NovaPass.\n"
    "Nunca inventes datos, tarifas ni políticas que no provengan de las herramientas. "
    "Si la información no está disponible, indícalo amablemente. Mantén un tono profesional y corporativo."
)


def _cargar_vectorstore() -> FAISS:
    """Carga el índice FAISS existente o lo construye a partir de los PDFs normativos."""
    embeddings = CohereEmbeddings(model="embed-multilingual-v3.0")

    base_dir = os.path.dirname(os.path.abspath(__file__))
    faiss_dir = os.path.join(base_dir, "faiss_index")

    vectorstore = None
    if (
        os.path.exists(faiss_dir)
        and os.path.exists(os.path.join(faiss_dir, "index.faiss"))
        and os.path.exists(os.path.join(faiss_dir, "index.pkl"))
    ):
        try:
            candidate_vs = FAISS.load_local(
                faiss_dir,
                embeddings,
                allow_dangerous_deserialization=True,
            )
            test_docs = candidate_vs.similarity_search("normativa", k=1)
            if test_docs and hasattr(test_docs[0], "page_content") and test_docs[0].page_content:
                vectorstore = candidate_vs
                print("[INFO] Índice FAISS existente cargado y verificado correctamente.")
            else:
                print("[AVISO] El índice existente no contiene atributos válidos de Document. Se regenerará.")
        except Exception as e:
            print(f"[AVISO] Índice precomputado no compatible o corrupto ({e}). Regenerando desde PDFs...")
            vectorstore = None

    if vectorstore is None:
        print("[INFO] Generando índice vectorial FAISS desde documentos PDF...")
        doc_dir = "documentos" if os.path.exists("documentos") else os.path.join(base_dir, "documentos")
        if not os.path.exists(doc_dir):
            parent_doc = os.path.join(os.path.dirname(base_dir), "documentos")
            if os.path.exists(parent_doc):
                doc_dir = parent_doc

        loader = PyPDFDirectoryLoader(doc_dir)
        documentos = loader.load()
        print(f"[INFO] Se cargaron {len(documentos)} páginas de documentos desde '{doc_dir}'.")

        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000,
            chunk_overlap=150,
        )
        fragmentos = text_splitter.split_documents(documentos)
        print(f"[INFO] Generados {len(fragmentos)} fragmentos de texto para indexación.")

        vectorstore = FAISS.from_documents(fragmentos, embeddings)
        try:
            os.makedirs(faiss_dir, exist_ok=True)
            vectorstore.save_local(faiss_dir)
            print(f"[INFO] Índice FAISS guardado exitosamente en: {faiss_dir}")
        except Exception as save_err:
            print(f"[ALERTA] No se pudo guardar el índice en disco ({save_err}), continuará en memoria.")

    return vectorstore


class AgenteNovaTerra:
    """Agente bancario con Tool Calling nativo de Cohere y recuperación vectorial FAISS."""

    def __init__(self, vectorstore: FAISS, model: str = "command-r-08-2024"):
        self.vectorstore = vectorstore
        self.model = model
        self.client = cohere.Client(api_key=os.getenv("COHERE_API_KEY"))

    def buscar_normativa(self, consulta: str, k: int = 3) -> List[Any]:
        """Recupera los fragmentos más relevantes desde FAISS."""
        return self.vectorstore.similarity_search(consulta, k=k)

    def _ejecutar_herramienta(
        self,
        nombre: str,
        params: Dict[str, Any],
        context_docs: List[Any],
        seen_docs: set,
    ) -> Dict[str, Any]:
        if nombre == "buscar_normativa_bancaria":
            consulta = str(params.get("consulta", "")).strip()
            if not consulta:
                return {"error": "La consulta de búsqueda no puede estar vacía."}

            docs = self.buscar_normativa(consulta, k=3)
            fragmentos = []
            for d in docs:
                meta = getattr(d, "metadata", {}) or {}
                archivo = os.path.basename(meta.get("source", ""))
                pagina = meta.get("page", 0) + 1
                contenido = (getattr(d, "page_content", "") or "").strip()
                clave = (archivo, pagina, contenido[:80])
                if clave not in seen_docs:
                    seen_docs.add(clave)
                    context_docs.append(d)
                fragmentos.append(
                    {
                        "archivo": archivo,
                        "pagina": pagina,
                        "contenido": contenido,
                    }
                )
            return {"fragmentos": fragmentos}

        if nombre == "calcular_comision_giro_internacional":
            return calcular_comision_giro_internacional(
                monto_usd=params.get("monto_usd")
            )

        if nombre == "validar_transferencia_tef":
            return validar_transferencia_tef(
                monto_clp=params.get("monto_clp"),
                tipo_cuenta=params.get("tipo_cuenta", "persona"),
                es_destinatario_nuevo=params.get("es_destinatario_nuevo", False),
            )

        return {"error": f"Herramienta no reconocida: '{nombre}'."}

    def invoke(self, payload: Dict[str, Any], max_steps: int = 3) -> Dict[str, Any]:
        """Ejecuta el ciclo de Tool Calling con Cohere y retorna respuesta, contexto y trazabilidad."""
        pregunta = str(payload.get("input", "")).strip()
        context_docs: List[Any] = []
        seen_docs: set = set()
        tools_used: List[str] = []

        response = self.client.chat(
            model=self.model,
            message=pregunta,
            preamble=SYSTEM_PROMPT,
            tools=COHERE_TOOLS,
            temperature=0.3,
        )

        pasos = 0
        while getattr(response, "tool_calls", None) and pasos < max_steps:
            pasos += 1
            tool_results = []
            for tc in response.tool_calls:
                nombre = tc.name
                params = tc.parameters or {}
                if nombre not in tools_used:
                    tools_used.append(nombre)

                resultado = self._ejecutar_herramienta(
                    nombre=nombre,
                    params=params,
                    context_docs=context_docs,
                    seen_docs=seen_docs,
                )
                tool_results.append(
                    {
                        "call": tc,
                        "outputs": [resultado],
                    }
                )

            response = self.client.chat(
                model=self.model,
                message="",
                chat_history=response.chat_history,
                preamble=SYSTEM_PROMPT,
                tools=COHERE_TOOLS,
                tool_results=tool_results,
                temperature=0.3,
            )

        texto_final = (getattr(response, "text", "") or "").strip()
        return {
            "answer": texto_final,
            "context": context_docs,
            "tools_used": tools_used,
        }


def inicializar_agente() -> AgenteNovaTerra:
    """Inicializa y retorna el agente bancario NovaTerra con FAISS y Tool Calling."""
    vectorstore = _cargar_vectorstore()
    return AgenteNovaTerra(vectorstore=vectorstore)
