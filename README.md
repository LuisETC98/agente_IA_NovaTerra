# 🏦 Portal Asistente Digital - Banco NovaTerra

[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?logo=fastapi&logoColor=white)](#)
[![OpenAPI](https://img.shields.io/badge/OpenAPI-3.1-6BA539?logo=openapiinitiative&logoColor=white)](#)
[![MCP](https://img.shields.io/badge/MCP-Streamable_HTTP-111827)](#)
[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white)](#)
[![React](https://img.shields.io/badge/React-18.3-61DAFB?logo=react&logoColor=black)](#)
[![Docker](https://img.shields.io/badge/Docker-Enabled-2496ED?logo=docker&logoColor=white)](#)
[![SSL](https://img.shields.io/badge/SSL%2FTLS-Let's_Encrypt-003A70?logo=letsencrypt&logoColor=white)](#)

---

## 🌐 Acceso a la Aplicación en Producción

La plataforma se encuentra desplegada y asegurada con certificado SSL/TLS en **Oracle Cloud Infrastructure (OCI)**:

* **Portal Web:** [https://chatbot-novaterra.duckdns.org](https://chatbot-novaterra.duckdns.org)
* **Documentación OpenAPI (Swagger UI):** [https://chatbot-novaterra.duckdns.org/api/docs](https://chatbot-novaterra.duckdns.org/api/docs) *(controlada por `ENABLE_DOCS`)*
* **API de Lectura (Catálogo Normativo):** `https://chatbot-novaterra.duckdns.org/api/documentos`
* **Servidor MCP (Streamable HTTP):** `https://chatbot-novaterra.duckdns.org/api/mcp`
* **Backend Healthcheck:** `https://chatbot-novaterra.duckdns.org/api/health`

---

## 📖 Descripción General

Portal oficial del **Banco NovaTerra**, diseñado con arquitectura **Full-Stack** para responder consultas sobre normativa bancaria, tarifas, límites transaccionales, seguridad y protección de datos, además de exponer sus capacidades mediante **APIs REST documentadas en OpenAPI** y un **servidor MCP** listo para ser consumido por agentes de IA externos.

- **Backend (API REST + Agente IA + MCP):** Python con **FastAPI**, **Tool Calling nativo con Cohere**, recuperación vectorial **FAISS** y servidor **Model Context Protocol (`FastMCP`)**.
- **Frontend (SPA + Reverse Proxy):** **React 18 + Vite + Tailwind CSS** servido con **Nginx** (proxy inverso bajo `/api/` con rate limiting).

---

## 🧠 Capacidades de API, Agentes IA y Seguridad

### 1. API REST y Documentación OpenAPI
- Documentación interactiva bajo `/api/docs`, `/api/redoc` y `/api/openapi.json`, habilitable por entorno mediante `ENABLE_DOCS` (`false` por defecto en producción privada).
- Endpoints de lectura del catálogo normativo (`GET /api/documentos` y `GET /api/documentos/{doc_id}`), healthcheck (`GET /api/health`) e inferencia (`POST /api/chat`) con esquemas Pydantic y ejemplos listos para probar en Swagger.

### 2. Agente con Tool Calling + RAG
`AgenteNovaTerra` ([backend/motor_rag.py](backend/motor_rag.py)) utiliza Tool Calling nativo con `command-r-08-2024` para decidir dinámicamente qué herramienta invocar:
- **`buscar_normativa_bancaria`**: búsqueda semántica sobre los PDFs oficiales indexados en FAISS con trazabilidad de archivo y página.
- **`calcular_comision_giro_internacional`**: cálculo determinista de retiros en cajeros en el extranjero (Red Plus/Cirrus: `US$ 3.00 + 1.9%` spread).
- **`validar_transferencia_tef`**: validación determinista de límites TEF (Persona Natural y Empresa/Pyme) y requerimiento de MFA **NovaPass**.

Cada respuesta de `POST /api/chat` devuelve `herramientas_usadas` y `fuentes` para trazabilidad y linaje documental.

### 3. Servidor MCP (Model Context Protocol)
Implementado con `FastMCP` en [backend/mcp_server.py](backend/mcp_server.py), reutilizando la misma lógica de negocio y el índice FAISS compartido en memoria:
- **Remoto (Streamable HTTP):** montado en `/api/mcp` (`stateless_http=True`, `json_response=True`) y compatible con clientes MCP o *MCP Inspector*.
- **Local (`stdio`):** ejecutable directamente con `python backend/mcp_server.py` para integrarlo con Claude Desktop, Cursor o VS Code.
- **Herramientas expuestas:** `listar_normativas`, `buscar_normativa`, `calcular_comision_giro` y `validar_tef`.

### 4. Seguridad y Gobernanza
- **Enmascaramiento de PII:** detecta y enmascara RUT chileno (`[RUT_PROTEGIDO]`), números de tarjeta (`[TARJETA_PROTEGIDA]`) y correos (`[EMAIL_PROTEGIDO]`) antes de enviar texto a Cohere o al motor de embeddings.
- **Rate Limiting en Nginx:** limita `/api/chat` y `/api/mcp` a `10 req/min` por IP real (`X-Forwarded-For`), devolviendo `429 Too Many Requests` ante abusos.
- **CORS por entorno:** controlado por `ALLOWED_ORIGINS` (sin wildcard `*` junto a credenciales).
- **Aislamiento de red:** el puerto del backend se expone únicamente en `127.0.0.1` para obligar a que todo el tráfico externo pase por Nginx + HTTPS.

---

## 🏗️ Estructura del Proyecto

```text
agente_IA_NovaTerra/
├── backend/
│   ├── api.py                    # Servidor FastAPI, OpenAPI (/api/docs) y montaje MCP (/api/mcp)
│   ├── motor_rag.py              # Agente con Tool Calling (Cohere) y búsqueda vectorial FAISS
│   ├── tools.py                  # Reglas bancarias deterministas, catálogo normativo y filtro PII
│   ├── mcp_server.py             # Servidor MCP (Streamable HTTP y stdio)
│   ├── Dockerfile                # Imagen Docker del backend (Python 3.11)
│   └── requirements_backend.txt  # Dependencias Python
├── frontend/
│   ├── src/
│   │   ├── App.jsx               # Interfaz React y comunicación con la API
│   │   ├── main.jsx              # Punto de entrada de la SPA
│   │   └── index.css             # Estilos Tailwind CSS
│   ├── nginx.conf                # Proxy inverso /api/, rate limiting y soporte SPA
│   ├── Dockerfile                # Build multi-stage Vite + Nginx
│   └── package.json              # Dependencias Node.js
├── documentos/                   # Documentos normativos oficiales en PDF
├── faiss_index/                  # Índice vectorial persistente FAISS
├── api.py                        # Punto de entrada raíz (delega a backend/api.py)
├── motor_rag.py                  # Punto de entrada raíz (delega a backend/motor_rag.py)
├── docker-compose.yml            # Orquestación de servicios backend + frontend
├── .env.example                  # Plantilla de variables de entorno
└── requirements_backend.txt      # Dependencias backend en la raíz
```

---

## 🛠️ Tecnologías Utilizadas

### Backend e IA
* **Lenguaje:** Python 3.11 / 3.12
* **API y Contratos:** FastAPI, Uvicorn, Pydantic v2, OpenAPI 3.1
* **Agentes y Protocolos:** Cohere SDK (`command-r-08-2024` Tool Calling, `embed-multilingual-v3.0`), **MCP (`mcp` / `FastMCP`)**, LangChain Community + FAISS
* **Gestión de Entorno:** `python-dotenv`

### Frontend e Infraestructura
* **Frontend:** React 18, Vite 5, Tailwind CSS 3, Lucide React
* **Despliegue:** Docker, Docker Compose, Nginx, Let's Encrypt SSL/TLS en Oracle Cloud (OCI)

---

## 🚀 Instrucciones para Levantar el Proyecto Localmente

### 1. Backend (FastAPI + Tool Calling + MCP)

1. Crear y activar el entorno virtual de Python:
   ```bash
   python3 -m venv venv
   source venv/bin/activate    # En Linux/Mac
   # venv\Scripts\activate     # En Windows
   ```

2. Instalar las dependencias del backend:
   ```bash
   pip install -r requirements_backend.txt
   ```

3. Configurar variables de entorno en `.env` (puedes copiar `.env.example`):
   ```env
   COHERE_API_KEY=tu_clave_de_cohere_aqui
   ENABLE_DOCS=true
   ```

4. Iniciar el servidor backend:
   ```bash
   uvicorn api:app --reload
   ```
   * **API base:** `http://localhost:8000`
   * **Swagger UI:** `http://localhost:8000/api/docs`
   * **MCP Streamable HTTP:** `http://localhost:8000/api/mcp`

### 2. Frontend (React + Vite)

```bash
cd frontend
npm install
npm run dev
```
*La aplicación web quedará disponible en:* `http://localhost:5173`

---

## 🐳 Despliegue con Docker Compose (Producción en OCI)

```bash
# 1. Clonar el repositorio en la instancia
git clone https://github.com/LuisETC98/agente_IA_NovaTerra.git
cd agente_IA_NovaTerra

# 2. Configurar variables de entorno
cp .env.example .env
nano .env   # Configurar COHERE_API_KEY, ENABLE_DOCS, ALLOWED_ORIGINS y MCP_ALLOWED_HOSTS

# 3. Construir y levantar los contenedores
docker compose up -d --build

# 4. Verificar estado de los contenedores
docker compose ps
```

---

## 💡 Consultas Soportadas por el Asistente

El asistente está respaldado por la documentación oficial vigente del banco y herramientas deterministas:
* **Protocolo Ley de Fraudes (`4_Seguridad_Fraude.pdf`):** denuncia de cargos no reconocidos, investigación en máximo 5 días hábiles y MFA obligatorio **NovaPass** sobre `$50.000 CLP` o nuevos destinatarios.
* **Tarifario Internacional (`5_Tarifas_Comisiones.pdf`):** cálculo exacto de giros en el extranjero (Red Plus/Cirrus: `US$ 3.00 + 1.9%`), comisiones de cuentas, tarjetas y cajeros nacionales.
* **Límites de Transferencias (`3_FAQ_Transacciones.pdf`):** validación de topes de `$250.000 CLP` para nuevos destinatarios en las primeras 24h, `$5.000.000 CLP` diarios Persona Natural y `$25.000.000 CLP` diarios Cuenta Empresa (Pyme).
* **Privacidad y Derechos ARCO (`1_Politica_Privacidad.pdf`):** resguardo de datos y ejercicio de derechos de acceso y rectificación.
* **Términos de Canales Digitales (`2_Terminos_Condiciones.pdf`):** condiciones operativas y responsabilidades del titular.
