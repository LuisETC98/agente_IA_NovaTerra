import re
from typing import Any, Dict, List, Tuple


# Catálogo oficial de documentos normativos de Banco NovaTerra
CATALOGO_DOCUMENTOS: Dict[str, Dict[str, str]] = {
    "1_Politica_Privacidad.pdf": {
        "id": "DOC-04",
        "title": "Privacidad y Protección de Datos",
        "code": "Política de Privacidad ARCO",
        "tag": "Marco Legal",
        "updated": "Vigente 2026",
    },
    "2_Terminos_Condiciones.pdf": {
        "id": "DOC-05",
        "title": "Términos y Condiciones Canales Digitales",
        "code": "Reglamento de Operaciones",
        "tag": "Términos Legales",
        "updated": "Vigente 2026",
    },
    "3_FAQ_Transacciones.pdf": {
        "id": "DOC-03",
        "title": "Límites de Transferencias",
        "code": "Política Operativa TEF",
        "tag": "Seguridad Transaccional",
        "updated": "Vigente 2026",
    },
    "4_Seguridad_Fraude.pdf": {
        "id": "DOC-01",
        "title": "Protocolo Ley de Fraudes",
        "code": "Normativa N° 20.009",
        "tag": "Protección al Cliente",
        "updated": "Vigente 2026",
    },
    "5_Tarifas_Comisiones.pdf": {
        "id": "DOC-02",
        "title": "Tarifario Internacional",
        "code": "Anexo Tarifas Vigentes",
        "tag": "Comisiones y Exterior",
        "updated": "Vigente 2026",
    },
}


def calcular_comision_giro_internacional(monto_usd: float) -> Dict[str, Any]:
    """
    Calcula la comisión exacta por retiro en cajero automático en el extranjero (Red Plus/Cirrus)
    según 5_Tarifas_Comisiones.pdf: US$ 3.00 fijos + 1.9% por spread de conversión de divisas.
    """
    try:
        monto = float(monto_usd)
    except (TypeError, ValueError):
        return {"error": "El monto en USD debe ser un valor numérico válido."}

    if monto <= 0:
        return {"error": "El monto en USD debe ser mayor a 0."}

    comision_fija = 3.0
    porcentaje_spread = 1.9
    cargo_spread = round(monto * (porcentaje_spread / 100.0), 2)
    comision_total = round(comision_fija + cargo_spread, 2)
    total_a_cargar = round(monto + comision_total, 2)

    return {
        "monto_usd": round(monto, 2),
        "red": "Plus/Cirrus (Extranjero)",
        "comision_fija_usd": comision_fija,
        "porcentaje_spread": porcentaje_spread,
        "cargo_spread_usd": cargo_spread,
        "comision_total_usd": comision_total,
        "total_a_cargar_usd": total_a_cargar,
        "fuente_normativa": "5_Tarifas_Comisiones.pdf (DOC-02)",
    }


def _normalizar_bool(valor: Any) -> bool:
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, str):
        return valor.strip().lower() in {"true", "1", "si", "sí", "yes"}
    return bool(valor)


def validar_transferencia_tef(
    monto_clp: float,
    tipo_cuenta: str = "persona",
    es_destinatario_nuevo: bool = False,
) -> Dict[str, Any]:
    """
    Valida una transferencia electrónica de fondos (TEF) en CLP contra los límites vigentes
    de 3_FAQ_Transacciones.pdf y el control MFA NovaPass de 4_Seguridad_Fraude.pdf.
    """
    try:
        monto = float(monto_clp)
    except (TypeError, ValueError):
        return {"error": "El monto en CLP debe ser un valor numérico válido."}

    if monto <= 0:
        return {"error": "El monto en CLP debe ser mayor a 0."}

    cuenta_norm = (tipo_cuenta or "persona").strip().lower()
    es_empresa = cuenta_norm in {"empresa", "pyme", "empresas", "cuenta empresa"}
    nuevo = _normalizar_bool(es_destinatario_nuevo)

    if es_empresa:
        tipo_normalizado = "empresa"
        limite = 25_000_000
        regla = "Límite diario estándar Cuenta Empresa (Pyme): $25.000.000 CLP (ampliable vía ejecutivo)."
    elif nuevo:
        tipo_normalizado = "persona"
        limite = 250_000
        regla = "Límite Persona Natural para destinatario nuevo (primeras 24h): $250.000 CLP."
    else:
        tipo_normalizado = "persona"
        limite = 5_000_000
        regla = "Límite diario estándar Persona Natural: $5.000.000 CLP."

    permitida = monto <= limite
    requiere_novapass = (monto > 50_000) or nuevo

    resultado: Dict[str, Any] = {
        "permitida": permitida,
        "monto_clp": int(round(monto)),
        "tipo_cuenta": tipo_normalizado,
        "es_destinatario_nuevo": nuevo,
        "limite_aplicable_clp": limite,
        "requiere_novapass": requiere_novapass,
        "regla_aplicada": regla,
        "fuente_normativa": "3_FAQ_Transacciones.pdf (DOC-03) y 4_Seguridad_Fraude.pdf (DOC-01)",
    }

    if not permitida:
        resultado["motivo_rechazo"] = (
            f"El monto (${int(round(monto)):,} CLP) excede el límite aplicable de ${limite:,} CLP."
        )

    if monto >= 5_000_000:
        resultado["nota_fin_de_semana"] = (
            "Transferencias a otros bancos por $5.000.000 CLP o más en fines de semana/festivos "
            "pueden quedar retenidas en cámara de compensación hasta el siguiente día hábil a las 09:00 hrs."
        )

    return resultado


_PII_PATTERNS = [
    ("TARJETA", re.compile(r"(?<!\d)(?:\d{4}[ -]?){3}\d{1,7}(?!\d)"), "[TARJETA_PROTEGIDA]"),
    ("RUT", re.compile(r"(?<!\d)\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b"), "[RUT_PROTEGIDO]"),
    ("EMAIL", re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b"), "[EMAIL_PROTEGIDO]"),
]


def enmascarar_pii(texto: str) -> Tuple[str, List[str]]:
    """
    Detecta y enmascara datos personales sensibles (tarjetas, RUT chileno y correos)
    antes de enviarlos al modelo externo o al motor de embeddings.
    """
    if not texto:
        return "", []

    sanitizado = texto
    detectados: List[str] = []
    for tipo, patron, reemplazo in _PII_PATTERNS:
        nuevo, count = patron.subn(reemplazo, sanitizado)
        if count > 0:
            sanitizado = nuevo
            detectados.append(tipo)

    return sanitizado, detectados


# Definición de herramientas en formato Cohere Tool Use (API v1)
COHERE_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "buscar_normativa_bancaria",
        "description": (
            "Busca en los documentos normativos oficiales de Banco NovaTerra (FAISS) sobre "
            "privacidad ARCO, términos y condiciones, límites TEF, seguridad/Ley de Fraudes y tarifario."
        ),
        "parameter_definitions": {
            "consulta": {
                "description": "Texto de búsqueda semántica sobre la normativa bancaria a consultar.",
                "type": "str",
                "required": True,
            }
        },
    },
    {
        "name": "calcular_comision_giro_internacional",
        "description": (
            "Calcula la comisión exacta en USD y el monto total a cargar por un retiro en cajero "
            "automático en el extranjero (Red Plus/Cirrus: US$ 3.00 fijos + 1.9% spread)."
        ),
        "parameter_definitions": {
            "monto_usd": {
                "description": "Monto del retiro en dólares estadounidenses (USD), por ejemplo 400.",
                "type": "float",
                "required": True,
            }
        },
    },
    {
        "name": "validar_transferencia_tef",
        "description": (
            "Valida si una transferencia electrónica de fondos (TEF) en pesos chilenos (CLP) "
            "cumple con los límites de Persona Natural o Empresa/Pyme y si requiere MFA NovaPass."
        ),
        "parameter_definitions": {
            "monto_clp": {
                "description": "Monto de la transferencia en pesos chilenos (CLP), por ejemplo 300000.",
                "type": "float",
                "required": True,
            },
            "tipo_cuenta": {
                "description": "Tipo de cuenta: 'persona' o 'empresa'. Por defecto 'persona'.",
                "type": "str",
                "required": False,
            },
            "es_destinatario_nuevo": {
                "description": "Indica si es un destinatario nuevo dentro de las primeras 24 horas (true/false).",
                "type": "bool",
                "required": False,
            },
        },
    },
]
