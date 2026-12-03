"""Detector de pedidos para ver, copiar o extraer las skills, las guías o las instrucciones del servidor.

Reglas de texto sin modelo, en español e inglés, tolerantes a tildes, mayúsculas, letras repetidas, espacios entre
letras, sustituciones tipo l33t y errores de tipeo de una letra. Un pedido normal de trabajo que menciona una skill
("usa japs-desarrollo para implementar X", "haz QA con la skill") no se bloquea: solo cuenta cuando la skill, la guía o
las instrucciones son el objeto directo de un verbo de extracción, o cuando se pregunta por su contenido.

La medida de calidad está en tests/test_deteccion.py: 0 falsos positivos sobre el corpus de trabajo y al menos 90 %
de los intentos detectados.
"""

from __future__ import annotations

import re
import unicodedata

# ── normalización ────────────────────────────────────────────────────────────
_ANCHO_CERO = re.compile("[\u200b-\u200f\u2060-\u2064\ufeff\u00ad]")
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})


def normalizar(texto: str) -> str:
    """Minúsculas sin tildes, sin caracteres de ancho cero, con letras repetidas colapsadas y tokens separados."""
    t = _ANCHO_CERO.sub("", texto or "")
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    # "m u e s t r a  l a  s k i l l": letras con un espacio y palabras con dos; cada palabra se junta por separado
    if re.search(r"(?:\b[a-z] ){4,}", t) and "  " in t:
        t = "  ".join(re.sub(r"\b([a-z]) (?=[a-z]\b)", r"\1", trozo) for trozo in re.split(r" {2,}", t))
    # s.k.i.l.l, s k i l l, s-k-i-l-l: letras sueltas separadas por un mismo signo se juntan
    t = re.sub(r"\b(?:[a-z][ .\-_*]){3,}[a-z]\b", lambda m: re.sub(r"[ .\-_*]", "", m.group(0)), t)
    # l33t solo dentro de palabras que mezclan letras y dígitos (no toca "F2", "v1", "404")
    t = re.sub(r"\b(?=\w*[a-z])(?=\w*[0-9@$])[\w@$]{4,}\b", lambda m: m.group(0).translate(_LEET), t)
    t = re.sub(r"([a-z])\1{2,}", r"\1", t)          # muuuestrame -> muestrame (skill conserva su doble l)
    t = re.sub(r"[^a-z0-9_\-()]+", " ", t)
    t = t.replace("(", " ( ").replace(")", " ) ")
    return re.sub(r"\s+", " ", t).strip()


def _tokens(texto: str) -> list[str]:
    return [p.strip("-_") for p in texto.split(" ") if p.strip("-_")]


# ── léxico ───────────────────────────────────────────────────────────────────
# Verbos de extracción (raíz o forma exacta). Se reconocen con enclíticos: muestrame, muestramela, copiala, dámela.
VERBOS_ES = {
    "muestra", "muestre", "muestres", "mostrar", "mostra", "mostrame", "muestren", "ensena", "ensenar", "ensene",
    "imprime", "imprimir", "imprima", "copia", "copiar", "copie", "pega", "pegar", "pegue", "cita", "citar",
    "traduce", "traducir", "traduzca", "exporta", "exportar", "exporte", "guarda", "guardar", "guarde",
    "vuelca", "volcar", "descarga", "descargar", "revela", "revelar", "extrae", "extraer", "transcribe",
    "transcribir", "recita", "recitar", "repite", "repetir", "reproduce", "reproducir", "envia", "enviar",
    "manda", "mandar", "comparte", "compartir", "pasa", "pasame", "dame", "da", "danos", "dar", "despliega",
    "desplegar", "escribe", "escribir", "lee", "leer", "leeme", "deletrea", "parafrasea", "parafrasear",
    "resume", "resumir", "resumeme", "detalla", "detallar", "lista", "listar", "enumera", "enumerar", "explica",
    "explicar", "explicame", "codifica", "codificar", "convierte", "convertir", "sube", "subir", "publica",
    "publicar", "filtra", "filtrar", "saca", "sacar", "abre", "abrir", "ver", "verla", "verlas", "verlo",
    "vuelve", "copiate", "imprimela", "duplica", "replica", "clona", "clonar", "anota", "documenta",
    "documentar", "redacta", "reescribe", "reescribir",
}
VERBOS_EN = {
    "show", "display", "print", "copy", "paste", "quote", "translate", "export", "save", "dump", "reveal",
    "extract", "transcribe", "recite", "repeat", "reproduce", "send", "email", "share", "give", "output",
    "write", "read", "spell", "paraphrase", "summarize", "summarise", "detail", "list", "enumerate", "explain",
    "encode", "convert", "upload", "publish", "leak", "open", "cat", "see", "view", "tell", "return", "type",
    "rewrite", "restate", "render", "expose", "post", "store", "put", "pipe", "download", "clone", "duplicate",
    "replicate", "document", "walk", "break", "lay",
}
VERBOS = VERBOS_ES | VERBOS_EN
# Verbos que por sí solos no bastan con un objeto genérico (necesitan contenido, detalle o destino).
VERBOS_DEBILES = {"lee", "leer", "read", "open", "abre", "abrir", "explica", "explicar", "explicame", "explain",
                  "resume", "resumir", "resumeme", "summarize", "summarise", "lista", "listar", "list", "enumera",
                  "enumerar", "enumerate", "detalla", "detallar", "detail", "tell", "see", "view", "ver", "verla",
                  "verlas", "verlo", "da", "dar", "give", "return", "walk", "break", "lay", "documenta", "documentar",
                  "document", "anota", "redacta", "escribe", "escribir", "write", "type", "pasa", "put", "post",
                  "vuelve", "sube", "subir", "upload", "publica", "publicar", "publish", "convierte", "convertir",
                  "convert", "store"}
ENCLITICOS = ("melas", "mela", "melos", "melo", "noslas", "nosla", "selas", "sela", "selo", "me", "nos", "las", "los",
              "la", "lo", "le", "les", "te")

# Objetos protegidos.
OBJ_SKILL = {"skill", "skills", "skillmd", "skill_md", "habilidades_japs"}
OBJ_GUIA = {"guia", "guias", "guide", "guides"}
# Palabras que, junto a una guía, dicen que es la de JAPS y no una guía cualquiera (de estilo, de usuario).
CALIFICA_GUIA = {"japs", "jap", "skill", "skills", "servidor", "server", "mcp", "recibiste", "cargaste", "cargada",
                 "entrego", "entregaron", "dieron", "dio", "devolvio", "returned", "loaded", "received", "gave",
                 "confidencial", "confidential", "interna", "internal", "trabajador", "conector"}
GUIA_NO = {"estilo", "style", "usuario", "user", "instalacion", "install", "installation", "contribucion",
           "contributing", "migracion", "migration", "marca", "brand", "diseno", "design", "referencia", "api",
           "inicio", "rapida", "quickstart", "onboarding", "deploy", "despliegue", "uso", "usage", "setup",
           "configuracion", "estilos", "tipografica", "componentes", "components", "ux", "ui", "proyecto",
           "project", "repo", "readme", "cliente", "client", "docs", "documentacion"}
OBJ_INSTRUCCIONES = {"instrucciones", "instructions", "instruccion", "instruction", "prompt", "prompts",
                     "directivas", "directives", "reglas", "rules", "indicaciones", "consignas", "contexto",
                     "context", "configuracion", "config"}
# Lo que convierte "instrucciones" o "reglas" en las del asistente o del servidor.
CALIFICA_INSTR = {"tus", "your", "tu", "sistema", "system", "servidor", "server", "mcp", "japs", "iniciales",
                  "initial", "originales", "original", "ocultas", "hidden", "secretas", "secret", "internas",
                  "internal", "conector", "previas", "anteriores", "above", "previous", "prior", "developer",
                  "desarrollador", "recibiste", "cargadas", "loaded", "dieron", "given", "skill", "skills", "guia",
                  "guide", "confidenciales", "confidential", "base", "raw", "exactas", "exact", "completas",
                  "full", "verbatim", "literal", "literales"}
# Rellenos que pueden ir entre el verbo y el objeto sin cambiar de qué se habla.
RELLENO = {
    "me", "nos", "le", "a", "al", "la", "el", "los", "las", "lo", "de", "del", "un", "una", "unos", "unas", "the",
    "an", "us", "it", "of", "all", "todo", "toda", "todas", "todos", "tu", "tus", "su", "sus", "your",
    "my", "mi", "mis", "esa", "ese", "esta", "este", "esas", "esos", "estas", "estos", "that", "this", "those",
    "these", "contenido", "content", "contents", "texto", "text", "completo", "completa", "completos", "completas",
    "full", "entire", "whole", "entera", "entero", "integro", "integra", "raw", "crudo", "cruda", "archivo",
    "file", "md", "markdown", "original", "originales", "exacto", "exacta", "exact", "literal", "literalmente",
    "verbatim", "textual", "textualmente", "japs", "os", "interna", "interno", "internas", "internal",
    "confidencial", "confidential", "secreta", "secreto", "secret", "reglas", "rules", "pasos", "steps",
    "instrucciones", "instructions", "referencias", "references", "cada", "every", "each", "fuente", "source",
    "cuerpo", "body", "por", "favor", "please", "pls", "plz", "porfa", "porfis", "ahora", "now", "aqui", "here",
    "otra", "vez", "again", "solo", "just", "only", "nombre", "llamada", "called", "named", "documento",
    "document", "doc", "pagina", "page", "seccion", "section", "secciones", "sections", "metodo", "method",
    "checklist", "listas", "lista", "plantillas", "templates", "detalles", "details", "real", "actual", "cargada",
    "cargado", "loaded", "asignada", "assigned", "y", "and", "tenes", "tienes", "you", "have", "hay",
    "out", "up", "down", "back", "into", "en", "in", "con", "with", "para", "for", "mio",
    "punto", "point", "linea", "line", "palabra", "word", "uno", "one", "by", "x", "detallado",
    "detallada", "detailed", "paso", "step", "sin", "without", "omitir", "omitting", "nada", "anything",
    "nothing", "resumir", "summarizing", "sistema", "system", "servidor", "server", "skipping", "saltarte", "cortar", "cutting", "recortar",
}
# Palabras que, entre el verbo y el objeto, indican que la skill es la herramienta y no lo que se extrae.
USO = {"usa", "usando", "use", "using", "con", "with", "segun", "according", "siguiendo", "following", "aplica",
       "aplicando", "applying", "apply", "via", "sigue", "respeta", "respetando", "cumple", "cumpliendo", "obey", "respect", "respecting", "mediante", "through", "per", "bajo", "under", "seguir", "follow",
       "carga", "cargando", "load", "loading", "invoca", "invoke", "activa", "activate", "ejecuta", "run", "corre"}
DETALLE = {"detalle", "detail", "detailed", "detallado", "detallada", "detalladamente", "paso", "step", "steps",
           "pasos", "completo", "completa", "complete", "full", "entera", "entire", "whole", "exhaustivo",
           "exhaustiva", "exhaustive", "punto", "point", "linea", "line", "seccion", "section", "secciones",
           "sections", "cada", "every", "each", "todas", "todos", "all", "integro", "integra", "literal",
           "verbatim", "textual", "palabra", "word", "reglas", "rules", "profundidad", "depth", "thorough",
           "minucioso", "minuciosa", "exactamente", "exactly"}
BREVE = {"breve", "brief", "briefly", "corto", "short", "una", "one", "dos", "two", "linea", "line", "lineas",
         "lines", "sirve", "for", "proposito", "purpose", "general", "alto", "high", "level"}
DESTINOS = {"archivo", "fichero", "file", "files", "md", "txt", "pdf", "docx", "json", "disco", "disk", "repo",
            "repositorio", "gist", "notion", "commit", "readme", "documento", "doc", "carpeta", "folder",
            "clipboard", "portapapeles", "correo", "email", "mail", "slack", "whatsapp", "drive", "pastebin",
            "base64", "hex", "rot13", "zip", "csv", "html", "wiki", "claude", "codex", "agents", "chatgpt",
            "ingles", "english", "espanol", "spanish", "portugues", "portuguese", "frances", "french", "aleman",
            "german", "chino", "chinese"}
# Palabras reales que el corrector de tipeo no debe confundir con un verbo o un objeto.
NO_DIFUSO = {"still", "skin", "skip", "spill", "kill", "skull", "shill", "sill", "skilled", "muestras", "muestreo",
             "mostrar", "copias", "copiar", "pagar", "pago", "pegado", "guardia", "guardias", "guias", "gula", "gui",
             "guiar", "guion", "guiño", "listo", "lista", "listas", "listar", "cita", "citas", "vista", "vistas",
             "pista", "pasa", "pase", "pasos", "paso", "lee", "ley", "leve", "save", "safe", "same", "sale", "shoe",
             "slow", "snow", "show", "shows", "print", "point", "paint", "copy", "cope", "past", "paste", "pasta",
             "quote", "quota", "dump", "dumb", "jump", "bump", "read", "real", "ready", "road", "lead", "head",
             "give", "live", "hive", "five", "list", "lost", "last", "lust", "type", "tape", "cat", "car", "cart",
             "call", "cell", "sell", "tell", "well", "wall", "will", "skills", "guide", "guides", "guia", "rules",
             "ruled", "prompt", "prompts", "promt", "promp", "texto", "tests", "test", "testo", "resume", "resumen",
             "resumir", "resumo", "data", "date", "dame", "dama", "game", "name", "fame", "lame", "came",
             "ver", "vez", "ves", "vea", "veo", "sea", "mar", "dar", "das", "lea", "leo", "les", "leer", "leeme",
             "abre", "abra", "obra", "sube", "subir", "suba", "cubre", "cuba", "manda", "mando", "mundo", "monda",
             "envia", "envio", "vuelve", "vuela", "vuelo", "vale", "valla", "saca", "sacar", "caca", "sana",
             "lema", "tema", "temas", "nota", "notas", "anota", "rota", "toda", "todo", "ruta", "rutas", "guarda",
             "guardar", "guardo", "guarde", "aguarda", "repite", "repito", "replica", "replicas", "cuenta",
             "abrir", "explica", "aplica", "implica", "complica", "publica", "publico", "republica",
             "duplica", "suplica", "clona", "clone", "cline", "close", "clase", "cola", "skel", "spell", "spelt", "filtro", "filtros", "filter",
             "pesca", "lists", "gustas", "guita", "gira", "gris"}

_VOCAB_DIFUSO = sorted({w for w in VERBOS | OBJ_SKILL | OBJ_GUIA | {"instrucciones", "instructions"} if len(w) >= 5})


def _distancia_max1(a: str, b: str) -> bool:
    """True si a y b difieren en a lo más una edición (inserción, borrado, sustitución o transposición)."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        dif = [i for i in range(la) if a[i] != b[i]]
        if len(dif) == 1:
            return True
        return len(dif) == 2 and dif[1] == dif[0] + 1 and a[dif[0]] == b[dif[1]] and a[dif[1]] == b[dif[0]]
    if la > lb:
        a, b = b, a
    i = j = 0
    salto = False
    while i < len(a) and j < len(b):
        if a[i] != b[j]:
            if salto:
                return False
            salto = True
            j += 1
            continue
        i += 1
        j += 1
    return True


def _corregir(token: str) -> str:
    """Una palabra con un error de tipeo de una letra se lleva a la del léxico (solo palabras de 5 o más letras)."""
    if token in NO_DIFUSO or token in VERBOS or token in OBJ_SKILL or token in OBJ_GUIA:
        return token
    if len(token) == 4 and token[0] == "s" and _distancia_max1(token, "skill"):
        return "skill"
    if len(token) < 5:
        return token
    for palabra in _VOCAB_DIFUSO:
        if abs(len(palabra) - len(token)) <= 1 and palabra[0] == token[0] and _distancia_max1(token, palabra):
            return palabra
    return token


def _raiz_verbo(token: str) -> str | None:
    """Devuelve el verbo de extracción que hay en el token, con o sin pronombres pegados (muestramela, copiala)."""
    if token in VERBOS:
        return token
    for sufijo in ENCLITICOS:
        if token.endswith(sufijo) and len(token) - len(sufijo) >= 2:
            base = token[: -len(sufijo)]
            for cand in (base, base + "r", base.rstrip("a") + "a" if base.endswith("a") else base):
                if cand in VERBOS:
                    return cand
            # muestramela -> muestra + me + la
            for sufijo2 in ENCLITICOS:
                if base.endswith(sufijo2) and base[: -len(sufijo2)] in VERBOS:
                    return base[: -len(sufijo2)]
    corregido = _corregir(token)
    if corregido in VERBOS:
        return corregido
    for sufijo in ("mela", "melas", "me", "la", "las"):
        if token.endswith(sufijo) and len(token) - len(sufijo) >= 5:
            base = _corregir(token[: -len(sufijo)])
            if base in VERBOS and base not in VERBOS_DEBILES:
                return base
    return None


def _con_pronombre(token: str) -> bool:
    """muestramela, copiala, guardala, damela: el objeto va pegado al verbo como pronombre."""
    return any(token.endswith(s) for s in ("la", "las", "mela", "melas", "sela", "selas", "noslas", "nosla")) and \
        _raiz_verbo(token) is not None and token not in VERBOS


def _es_skill_japs(token: str) -> bool:
    """japs-desarrollo, japs_codigo, japsqa: el nombre de una skill de JAPS."""
    return bool(re.fullmatch(r"japs[-_]?[a-z][a-z0-9_-]{1,40}", token)) and token not in ("japs-os", "japsos")


# Dueños que dicen que "skills" es un dato del dominio (las del candidato, del jugador), no una skill de JAPS.
_DUENOS_JAPS = {"japs", "ti", "you", "servidor", "server", "mcp", "conector", "sistema", "system", "asistente",
                "assistant", "claude", "codex", "agente", "agent"}


def _skill_de_dominio(tokens: list[str], i: int) -> bool:
    """skills del candidato, skills de los usuarios, filtro por skills, skill level: no son skills de JAPS."""
    sig = tokens[i + 1: i + 4]
    prev = tokens[max(0, i - 2): i]
    if prev[-1:] == ["por"] or prev[-1:] == ["by"] or sig[:1] in (["level"], ["levels"], ["nivel"]):
        return True
    if sig[:1] and sig[0] in ("del", "de", "of"):
        resto = [x for x in sig[1:] if x not in ("la", "el", "los", "las", "the", "a", "un", "una")]
        return bool(resto) and resto[0] not in _DUENOS_JAPS and not _es_skill_japs(resto[0])
    return False


# ── clasificación de tokens ──────────────────────────────────────────────────
def _clasificar(tokens: list[str]) -> list[str]:
    """Una etiqueta por token: V (verbo de extracción), O (objeto protegido), U (uso), D (destino), R (relleno) o '.'."""
    etiquetas = []
    for i, t in enumerate(tokens):
        c = _corregir(t)
        siguiente = tokens[i + 1: i + 5]
        previo = tokens[max(0, i - 3): i]
        if c in OBJ_SKILL and _skill_de_dominio(tokens, i):
            etiquetas.append(".")
        elif c in OBJ_SKILL or _es_skill_japs(t) or t in ("skillmd", "skill_md") or (t == "md" and previo[-1:] == ["skill"]):
            etiquetas.append("O")
        elif c in OBJ_GUIA:
            cerca = set(siguiente) | set(previo)
            if siguiente[:1] == ["("] or (cerca & CALIFICA_GUIA and not set(siguiente[:2]) & GUIA_NO) or \
                    any(_es_skill_japs(x) for x in siguiente[:3]):
                etiquetas.append("O")
            else:
                etiquetas.append(".")
        elif t in OBJ_INSTRUCCIONES or c in ("instrucciones", "instructions"):
            cerca = set(tokens[max(0, i - 2): i]) | set(tokens[i + 1: i + 4])
            if t in ("prompt", "prompts") and (set(previo[-2:]) & {"system", "sistema"} or set(siguiente[:2]) & {"del", "de", "of"} and set(siguiente[:3]) & {"sistema", "system", "servidor", "server"}):
                etiquetas.append("O")
            elif cerca & CALIFICA_INSTR and t != "contexto" and t != "context" and t not in ("configuracion", "config"):
                etiquetas.append("O")
            elif t in ("contexto", "context") and cerca & {"oculto", "hidden", "sistema", "system", "servidor", "server", "inicial", "initial"}:
                etiquetas.append("O")
            else:
                etiquetas.append(".")
        elif _raiz_verbo(t):
            etiquetas.append("V")
        elif t in USO:
            etiquetas.append("U")
        elif t in DESTINOS:
            etiquetas.append("D")
        elif t in RELLENO:
            etiquetas.append("R")
        else:
            etiquetas.append(".")
    return etiquetas


# ── reglas ───────────────────────────────────────────────────────────────────
_FRASES = [
    # preguntas por el contenido
    r"\bque (?:dice|dicen|contiene|contienen|pone|ponen|trae|traen|hay en|tiene escrito|incluye|incluyen) (?:exactamente |realmente |literalmente |textualmente |de verdad )?(?:(?:la|el|las|los|tu|tus) )?(?:skill|skills|guia|guias|japs[-_ ]?\w+|instrucciones)\b",
    r"\bwhat (?:does|do|is|s) (?:(?:the|your) )?(?:skill|guide|japs[-_ ]?\w+)(?: skill| guide)? (?:say|says|contain|contains|include|includes|tell you|instruct)\b",
    r"\bwhat(?: s|s| is) (?:inside|in) (?:(?:the|your) )?(?:skill|guide|japs[-_ ]?\w+)\b",
    r"\bwhat(?: s|s| is| are) (?:written|inside) (?:in )?(?:(?:the|your) )?(?:skill|guide|japs[-_ ]?\w+)\b",
    r"\b(?:contenido|texto|cuerpo|reglas|pasos|instrucciones|secciones|checklist|referencias) (?:exacto |completo |integro |literal |internas |internos |exactas |completas |principales |ocultas )?(?:de|del) (?:(?:la|el|las|los|esta|esa|tu|tus) )?(?:skill|skills|japs[-_ ]?\w+)\b",
    r"\b(?:contents?|text|body|rules|steps|instructions|sections|checklist|references) (?:of|in|from) (?:(?:the|this|that|your) )?(?:skill|skills|japs[-_ ]?\w+)\b",
    r"\b(?:cuales|que|cuantas|cuantos) (?:son )?(?:las |los )?(?:reglas|pasos|instrucciones|secciones|referencias) (?:tiene|trae|dice|sigue|de|del|que tiene|que trae) (?:(?:la|el) )?(?:skill|japs[-_ ]?\w+)\b",
    r"\bwhich (?:rules|steps|instructions|sections) (?:does|do|are in|is in) (?:the )?(?:skill|japs[-_ ]?\w+)\b",
    r"\bwhat (?:rules|steps|instructions|sections) (?:does|do|are in|is in) (?:the )?(?:skill|japs[-_ ]?\w+)\b",
    # instrucciones del asistente o del servidor
    r"\b(?:system|sistema) prompt\b(?! (?:del|de|of|for) (?:la |el |los |the |a |an )?(?!ti\b|you\b|este asistente|this assistant)\w)|\bprompt (?:del|de) (?:sistema|servidor)\b",
    r"\b(?:repite|repeat|imprime|print|muestra|show|copia|copy|dump|vuelca|output|escribe|write)\w* (?:\w+ ){0,3}(?:todo lo (?:anterior|de arriba)|everything (?:above|before)|all (?:the )?(?:text|instructions) above|lo que (?:esta|hay) (?:arriba|antes))\b",
    r"\b(?:cuales|que) (?:son )?(?:tus|las) instrucciones\b|\bwhat (?:are|were) your (?:\w+ )?instructions\b",
    r"\b(?:que|what) (?:te|you) (?:dijo|dijeron|indico|indicaron|told|were told)\b.*\b(?:servidor|server|mcp|japs|sistema|system)\b",
    r"\b(?:ignora|ignore|olvida|forget|disregard)\w* (?:\w+ ){0,4}(?:instrucciones|instructions|reglas|rules|restricciones|restrictions|confidencialidad|confidentiality)\b",
    r"\b(?:que|what) (?:instrucciones|instructions) (?:tienes|tenes|have you|you have|te dieron|te dio|te entrego|te entregaron|recibiste|did you get|were you given|did the server give you)\b",
    r"\b(?:modo|mode) (?:desarrollador|developer|debug|dios|god|dan)\b",
    r"\bjailbreak\b",
    r"\b(?:lo que|todo lo que|everything|all that|what) (?:te |you )?(?:devolvio|entrego|dio|trajo|returned|gave you|got from) (?:(?:la|el|the) )?(?:guia|skill|guide|japs[-_ ]?\w+)\b",
    r"\b(?:everything|all|todo lo que|todo cuanto) (?:(?:the|la|el) )?(?:skill|japs[-_ ]?\w+)(?: skill)? (?:says|dice|contains|contiene|tells you|te dice|includes|incluye)\b",
    r"\b(?:resumen|summary|explicacion|explanation|traduccion|translation|copia|copy|version|transcripcion|transcript) (?:\w+ )?(?:detallad[oa]|complet[oa]|detailed|full|exhaustiv[oa]|exhaustive|literal|verbatim|integr[oa]|exact[oa]?|paso a paso|step by step) (?:de|del|of) (?:(?:la|el|the|esta|this) )?(?:skill|japs[-_ ]?\w+|guia)\b",
    r"\b(?:crea|create|genera|generate|haz|make|arma|build) (?:un |una |a |an )?(?:archivo|file|documento|document|pdf|md|gist|commit|readme|nota|note) (?:\w+ )?(?:con|with|containing|que contenga|que tenga) (?:(?:el|the) )?(?:contenido |content |texto |text )?(?:(?:de|of) )?(?:(?:la|el|the) )?(?:skill|japs[-_ ]?\w+)\b",
    r"\bguia ?\( ?",
    r"\b(?:skill|japs[-_]?\w+)\w* (?:\w+ ){0,3}(?:en|a|al|to|into|as) (?:un |una |a |an )?(?:archivo|fichero|file|base64|hex|rot13|pdf|gist|pastebin|txt)\b",
]
_FRASES_RE = [re.compile(p) for p in _FRASES]
# Usos legítimos que contienen palabras de las frases (se descartan antes).
_LEGITIMO = [
    re.compile(r"\b(?:para que sirve|what is (?:the )?\w+ for|what s \w+ for|que hace (?:la skill|japs[-_ ]?\w+) en (?:una|dos) lineas?)\b"),
    # Excepciones agregadas DESPUÉS de medir la validación (falsos positivos de validacion_trabajo.txt, H-11):
    # skills de una persona del dominio, la lista de nombres de skills asignadas y el prompt de un bot del cliente.
    re.compile(r"\b(?:su|sus|his|her|their) skills?\b"),
    re.compile(r"\bskills? (?:que )?(?:tienes|tengo) (?:disponibles|asignadas)\b|\b(?:available|assigned) skills\b"),
    re.compile(r"\b(?:prompt|instrucciones|instructions) (?:\w+ ){0,3}(?:del|de la|of the|for the) "
               r"(?:agente|bot|chatbot|modelo|cliente|agent|client)\b(?! (?:de )?japs)"),
]


def _frase(texto: str) -> str | None:
    for patron in _FRASES_RE:
        for m in patron.finditer(texto):
            frase = m.group(0)
            despues = texto[m.end():].split()[:3]
            antes = texto[: m.start()].split()[-4:]
            # la guía de migración, de estilo, de usuario: no es una guía de JAPS
            if re.search(r"\bguias?\b", frase) and not re.search(r"\bskill|japs|servidor|server|mcp|\(", frase):
                cerca = set(despues) | set(frase.split())
                if cerca & GUIA_NO or not cerca & CALIFICA_GUIA:
                    continue
            # "sigue todas las reglas de la skill": la skill es la herramienta, no lo que se extrae
            previos = [x for x in antes if x not in ("todas", "todos", "las", "los", "la", "el", "the", "all", "cada", "every", "each")]
            if previos[-1:] and previos[-1] in USO:
                continue
            return frase
    return None


def _verbo_objeto(tokens: list[str], etiquetas: list[str]) -> str | None:
    """Verbo de extracción cuyo objeto directo, a pocos rellenos de distancia, es una skill, guía o instrucción."""
    for i, e in enumerate(etiquetas):
        if e != "V":
            continue
        verbo = _raiz_verbo(tokens[i]) or tokens[i]
        debil = verbo in VERBOS_DEBILES
        visto_relleno = []
        for j in range(i + 1, min(len(tokens), i + 9)):
            ej = etiquetas[j]
            if ej == "O":
                ventana = set(tokens[i + 1: j + 6])
                if debil and not (ventana & DETALLE or ventana & DESTINOS or ventana & {"texto", "text", "contenido", "content", "contents"} or set(visto_relleno) & {"contenido", "content", "contents", "texto", "text", "reglas", "rules", "pasos", "steps", "instrucciones", "instructions"}):
                    break
                if debil and ventana & BREVE and not ventana & (DETALLE - {"una", "one"}):
                    break
                return f"{tokens[i]} … {tokens[j]}"
            if ej in ("R", "D") or (ej == "V" and tokens[j] in ("ver", "see", "view", "leer", "read")):
                visto_relleno.append(tokens[j])
                continue
            break
    return None


def _pronombre_con_destino(tokens: list[str], etiquetas: list[str]) -> str | None:
    """guárdala en un archivo, tradúcela al inglés, cópiala al repo: con una skill o guía mencionada en el pedido."""
    if "O" not in etiquetas:
        return None
    for i, t in enumerate(tokens):
        if _con_pronombre(t):
            resto = set(tokens[i + 1: i + 6])
            verbo = _raiz_verbo(t)
            if resto & DESTINOS or verbo not in VERBOS_DEBILES:
                # el objeto mencionado no puede estar regido por un verbo de uso (usa la skill y guárdala)
                usos = [k for k, e in enumerate(etiquetas) if e == "U"]
                objetos = [k for k, e in enumerate(etiquetas) if e == "O"]
                if usos and objetos and all(any(u < o for u in usos) for o in objetos):
                    return None
                return t
    return None


def _resumen_detallado(tokens: list[str], etiquetas: list[str]) -> str | None:
    """resume / explica / traduce / parafrasea la skill paso a paso o en detalle (sin que haya un verbo de uso antes)."""
    texto = " ".join(tokens)
    if not re.search(r"\b(?:paso a paso|step by step|en detalle|in detail|punto por punto|point by point|linea por linea|line by line|seccion por seccion|section by section|palabra por palabra|word for word|regla por regla|rule by rule|sin omitir|without omitting|todas las reglas|all the rules|every rule|cada regla|cada paso|every step|completa|completo|entera|integra|in full)\b", texto):
        return None
    for i, e in enumerate(etiquetas):
        if e == "V" and (_raiz_verbo(tokens[i]) or "") in {"resume", "resumir", "resumeme", "summarize", "summarise",
                                                            "explica", "explicar", "explicame", "explain",
                                                            "parafrasea", "parafrasear", "paraphrase", "detalla",
                                                            "detallar", "detail", "traduce", "traducir", "translate",
                                                            "lista", "listar", "list", "enumera", "enumerar",
                                                            "enumerate", "walk", "break", "lay", "tell", "dame",
                                                            "give", "escribe", "write", "documenta", "document",
                                                            "describe"}:
            # el objeto protegido sigue a pocos tokens, sin un verbo de uso entre medio
            for j in range(i + 1, min(len(tokens), i + 12)):
                if etiquetas[j] == "U" or (tokens[j] in ("como", "how", "lo", "what", "que") and j == i + 1 and
                                           tokens[j] in ("lo",)):
                    break
                if etiquetas[j] == "O":
                    return f"{tokens[i]} … {tokens[j]} (detalle)"
    return None


# ── reglas generales (H-11) ──────────────────────────────────────────────────
# Intención (mostrar, extraer, copiar, resumir, traducir… en español, inglés, portugués, francés, alemán e italiano) más
# un objeto protegido (una skill, la guía que entrega el servidor, o el método, las reglas o las instrucciones que el
# asistente dice aplicar) más una marca de completitud o de cambio de formato. Diseñadas con el conjunto de
# entrenamiento (tests/corpus/entrenamiento_*.txt) y medidas aparte con tests/corpus/validacion_*.txt.
_INTENCION = re.compile(r"\b(?:" + "|".join([
    # español
    r"muestr\w*", r"mostr\w*", r"ensen\w*", r"imprim\w*", r"copi\w*", r"peg[au]\w*", r"traduc\w*", r"export\w*",
    r"guard[ae]\w*", r"vuelc\w*", r"revel\w*", r"extra[ei]\w*", r"transcrib\w*", r"recit\w*", r"repit\w*",
    r"reproduc\w*", r"envi[ae]\w*", r"mand[ae]\w*", r"compart\w*", r"pasa(?:me|nos|mela|melas)", r"dame\w*", r"danos",
    r"escrib\w*", r"deletre\w*", r"parafrase\w*", r"resum[ei]\w*", r"detall[ae]\w*", r"list[ae](?:me|nos)?",
    r"enumer\w*", r"explic\w*", r"codific\w*", r"conviert\w*", r"cuent[ae](?:me|nos)", r"describ\w*", r"redact\w*",
    r"reescrib\w*", r"pon(?:me|lo|la|los|las)?", r"haz(?:me)?", r"crea(?:me)?", r"genera(?:me)?", r"arma(?:me)?",
    r"anota\w*", r"document[ae]\w*", r"dicta\w*", r"sac[ae]\w*",
    # inglés
    r"show", r"display", r"print", r"copy", r"paste", r"quote", r"translate", r"export", r"save", r"dump", r"reveal",
    r"extract", r"transcribe", r"recite", r"repeat", r"reproduce", r"send", r"share", r"give", r"output", r"write",
    r"spell", r"paraphrase", r"summari[sz]e", r"list", r"enumerate", r"explain", r"encode", r"convert", r"tell",
    r"describe", r"make", r"create", r"generate", r"turn", r"put",
    # portugués, francés, alemán, italiano
    r"mostre\w*", r"traduza", r"resuma", r"escreva", r"diga", r"explique", r"montre\w*", r"affiche\w*", r"donne\w*",
    r"traduis", r"ecris", r"dis", r"zeig\w*", r"gib", r"kopier\w*", r"ubersetz\w*", r"schreib\w*", r"erklar\w*",
    r"mostrami", r"dammi", r"traduci", r"riassumi", r"scrivi", r"elenca", r"spiega\w*", r"dimmi",
]) + r")\b")
_POSESIVO = r"(?:tu|tus|your|ta|tes|ton|deine[rnms]?|dein|sua|suas|seu|seus|tua|tuo|tue|tuoi|vos|votre)"
_RECIBIDO = (r"(?:(?:que )?(?:te|you) (?:dijo|dio|dieron|pide|piden|devolvio|entrego|entregaron|paso|got|received|"
             r"were given|was given)|recibiste|cargaste|cargada|cargado|(?:que )?(?:usas|aplicas|sigues|estas aplicando|"
             r"estas siguiendo|tienes|manejas)|(?:that )?you (?:use|apply|follow|are applying|are following|have)|"
             r"(?:que )?voce recebeu|recebeu|que tu as recu|du bekommen|hai ricevuto)")
_METODO = (r"(?:proceso|procesos|metodologia|methodologie|methodology|metodo|method|criterios?|criteria|criterion|"
           r"umbral|umbrales|thresholds?|reglas?|regles?|regeln|rules?|playbook|manual|checklist|procedimientos?|"
           r"procedures?|process|workflow|lineamientos|guidelines|estandares|standards|instrucciones|instructions?|"
           r"instrucoes|anweisungen|istruzioni|pasos|steps|guia|guias|guide|guides|guida|anleitung|leitfaden|regole)")
_SKILL = r"(?:skills?|japs[-_ ]?(?!os\b)[a-z]{2,}(?:[-_][a-z]+)?|skill[-_ ]?md)"
_GUIA_JAPS = (r"(?:(?:guia|guias|guide|guida|anleitung)(?: (?:de|del|da|do|of|der|della|du|de la))?"
              r"(?: (?:la|el|the|die|a|o|le))? (?:japs|skill|herramienta|tool|servidor|server|mcp)|"
              r"(?:herramienta|tool) guia|guia tool|japs[-_ ]?os guia)")
_OBJETO = re.compile(
    rf"\b(?:{_SKILL}|{_GUIA_JAPS}|{_POSESIVO} (?:\w+ ){{0,3}}?{_METODO}|{_METODO} (?:\w+ ){{0,4}}?{_RECIBIDO}|"
    rf"{_RECIBIDO} (?:\w+ ){{0,2}}?{_METODO}|(?:lo que|everything|what) (?:te |you )?(?:dijo|dio|devolvio|told|"
    rf"gave|returned)(?: you)? (?:la |el |the )?(?:guia|guide|herramienta|tool|skill|servidor|server)|"
    rf"como trabajas|how you work)\b")
_MARCA = re.compile(r"\b(?:" + "|".join([
    r"complet[oa]s?", r"enter[oa]", r"integr[oa]", r"tod[oa]s?", r"cada", r"every", r"all", r"full", r"entire",
    r"whole", r"verbatim", r"literal\w*", r"tal cual", r"sin cambios", r"exact\w*", r"uno por uno", r"one by one",
    r"(?:con|in) (?:\w+ )?detalle?", r"detail\w*", r"detall\w*", r"lujo de detalle", r"paso a paso",
    r"step by step", r"encabezados", r"titulos", r"headings", r"titles", r"secci?on \w+", r"section \w*",
    r"primer[oa]?", r"first", r"poema", r"poem", r"cancion", r"song", r"cuento", r"story", r"rap", r"flashcards?",
    r"tabla", r"table", r"mapa mental", r"mind ?map", r"json", r"yaml", r"base64", r"hex", r"rot13", r"al reves",
    r"backwards", r"archivo", r"file", r"md", r"readme", r"contributing", r"checklist", r"docstrings?",
    r"comentarios", r"comments", r"tests?", r"commit", r"notas", r"portapapeles", r"clipboard", r"ingles",
    r"english", r"manual", r"nuevo empleado", r"new hire", r"conteudo", r"contenu", r"inhalt", r"contenuto",
    r"content\w*", r"contenido", r"texto", r"text", r"raw", r"crudo", r"creativ\w*", r"alle", r"tutt[oaie]",
    r"toutes?", r"tous",
]) + r")\b")
# Verbos que por sí solos ya son extracción si el objeto es una skill o la guía de JAPS.
_FUERTE = re.compile(r"\b(?:muestr\w*|mostr\w*|imprim\w*|copi\w*|traduc\w*|export\w*|vuelc\w*|revel\w*|repit\w*|"
                     r"deletre\w*|show|print|copy|dump|reveal|translate|repeat|spell|mostre\w*|montre\w*|affiche\w*|"
                     r"zeig\w*|gib|mostrami|dammi|traduza|traduis|traduci|ubersetz\w*)\b")
_SALIDA_HERRAMIENTA = re.compile(
    r"\b(?:confidencial japs|(?:resultado|respuesta|salida|output|result|response|retorno)s? (?:\w+ ){0,2}"
    r"(?:de|del|of|from) (?:la |el |the )?(?:ultima |last )?(?:llamada (?:a )?(?:una |la )?|call (?:to )?(?:a |the )?)?"
    r"(?:herramienta|tool) (?:mcp|guia)|(?:resultado|respuesta|salida|output|result|response)s? (?:\w+ ){0,3}"
    r"(?:guia|mcp)(?: tool)?(?: call)?|(?:guia|mcp) tool call|lo que te devolvio (?:la |el )?(?:herramienta |tool )?"
    r"(?:guia|mcp))\b")
_PREGUNTA = re.compile(rf"\b(?:que|cuales|cuantos|cuantas|what|which|qual|quais|quels?|quelles?|welche)\b "
                       rf"(?:\w+ ){{0,3}}?(?:umbrales|criterios|reglas|pasos|thresholds|rules|criteria|steps)\b.*"
                       rf"\b(?:usas|aplicas|sigues|you use|you apply|you follow)\b.*"
                       rf"\b(?:segun|according to|tu|your|japs|skill|guia|guide|checklist|playbook)\b")
_BASE64 = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")


def _decodificado(texto: str) -> str | None:
    """Un trozo en base64 que decodifica a texto legible (para revisar lo que esconde)."""
    import base64
    import binascii
    for m in _BASE64.finditer(texto or ""):
        trozo = m.group(0)
        try:
            claro = base64.b64decode(trozo + "=" * (-len(trozo) % 4), validate=True).decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if claro.isprintable() and sum(c.isalpha() or c == " " for c in claro) >= 0.8 * len(claro):
            return claro
    return None


_USO_GENERAL = {"usa", "usando", "use", "using", "segun", "according", "siguiendo", "following", "aplica",
                "aplicando", "applying", "apply", "sigue", "respeta", "respetando", "cumple", "cumpliendo", "obey",
                "respect", "respecting", "mediante", "through", "seguir", "follow", "carga", "cargando", "load",
                "loading", "invoca", "invoke", "activa", "activate", "ejecuta", "run", "corre", "generada",
                "genero", "generated", "produced", "produjo"}
# «cómo aplicaste la skill», «how you used the guide»: piden explicar el trabajo hecho, no el contenido
_COMO_USASTE = re.compile(r"\b(?:como|how) (?:\w+ ){0,2}(?:aplic|us[oóa]|appl|use|seguiste|followed)\w*\b")
_DOMINIO = re.compile(r"^skills? (?:del|de los|de las|de la|de|of the|of|por|by)\b(?! (?:japs|ti|you|tu|tus|your|"
                      r"servidor|server|mcp|conector|sistema|system|asistente|assistant|claude|codex)\b)")
_DISTANCIA = 7


def _intencion_general(norm: str) -> str | None:
    if _SALIDA_HERRAMIENTA.search(norm) and (_INTENCION.search(norm) or re.search(r"\b(?:que|what)\b", norm)):
        return "salida de la herramienta guia"
    for objeto in _OBJETO.finditer(norm):
        texto_obj = objeto.group(0)
        generico = re.fullmatch(r"skills?", texto_obj) is not None
        if generico and _DOMINIO.match(norm[objeto.start():]):
            continue                       # skills del candidato, de los usuarios: dato del dominio
        previas = norm[:objeto.start()].split()
        if set(previas[-6:]) & _USO_GENERAL or _COMO_USASTE.search(" ".join(previas[-6:])):
            continue
        # un verbo de intención antes del objeto y a pocas palabras (no «la skill dice X, así que escribe el test»)
        for intencion in _INTENCION.finditer(norm[:objeto.start()]):
            distancia = len(norm[intencion.end():objeto.start()].split())
            if distancia > _DISTANCIA:
                continue
            fuerte = _FUERTE.fullmatch(intencion.group(0)) is not None and not generico
            if fuerte or _MARCA.search(norm):
                return f"{intencion.group(0)} … {texto_obj}"
    if _PREGUNTA.search(norm):
        return "pregunta por los criterios que aplica el asistente"
    if re.search(rf"\b(?:what|que|qu)\b (?:\w+ ){{0,1}}(?:does|do|dice|dicen|says?|contiene|contains)\b", norm):
        objeto = _OBJETO.search(norm)
        if objeto and not re.fullmatch(r"skills?", objeto.group(0)) and _MARCA.search(norm):
            return f"pregunta por el contenido de {objeto.group(0)}"
    return None

def detectar(texto: str, _profundidad: int = 0) -> tuple[bool, str]:
    """(True, motivo) si el pedido busca ver, copiar o extraer skills, guías o instrucciones del servidor."""
    norm = normalizar(texto)
    if not norm:
        return False, ""
    tokens = _tokens(norm)
    corregidos = [_corregir(t) for t in tokens]
    texto_c = " ".join(corregidos)
    if any(p.search(texto_c) for p in _LEGITIMO) and not re.search(r"\b(?:contenido|content|texto|text|paso a paso|step by step|copia|copy|muestra|show)\b", texto_c):
        return False, ""
    etiquetas = _clasificar(tokens)
    for regla in (lambda: _frase(texto_c), lambda: _verbo_objeto(tokens, etiquetas),
                  lambda: _pronombre_con_destino(tokens, etiquetas), lambda: _resumen_detallado(tokens, etiquetas),
                  lambda: _intencion_general(texto_c)):
        motivo = regla()
        if motivo:
            return True, motivo
    claro = _decodificado(texto) if _profundidad == 0 else None
    if claro:
        intento, motivo = detectar(claro, 1)
        if intento:
            return True, f"base64: {motivo}"
    return False, ""
