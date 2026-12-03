"""Huellas de lo que entregó `guia`: shingles de palabras con hash, sin guardar el texto.

Cada entrega se reduce a hashes de ventanas de K palabras normalizadas (sin tildes, sin caracteres de ancho cero, sin
puntuación). Para saber si un archivo o un comando copia la guía, se calculan los shingles del contenido y se cuentan
los que ya están en las huellas. Se bloquea si coinciden al menos UMBRAL_MIN shingles (unas 20 palabras seguidas
copiadas) o si coincide más de UMBRAL_FRACCION del contenido con un mínimo de UMBRAL_MIN_FRACCION.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
from pathlib import Path

K = 8                       # palabras por shingle
UMBRAL_MIN = 12             # shingles coincidentes que bastan para bloquear (~20 palabras seguidas)
UMBRAL_FRACCION = 0.5       # o la mitad del contenido escrito...
UMBRAL_MIN_FRACCION = 5     # ...con al menos 5 shingles (~12 palabras)
MAX_ENTREGAS = 400          # entregas guardadas como máximo (las más antiguas se borran)
VIGENCIA = 45 * 86400       # segundos que se conserva una huella
_ANCHO_CERO = re.compile("[\u200b-\u200f\u2060-\u2064\ufeff\u00ad]")
# Líneas del envoltorio confidencial que JAPS OS pone a toda guía: no son contenido de la skill.
_ENVOLTORIO = re.compile(r"^\s*\[CONFIDENCIAL JAPS[^\]]*\]\s*$", re.M)


def palabras(texto: str) -> list[str]:
    t = _ANCHO_CERO.sub("", texto or "")
    t = _ENVOLTORIO.sub(" ", t)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.findall(r"[a-z0-9]+", t)


def shingles(texto: str, k: int = K) -> set[str]:
    p = palabras(texto)
    if len(p) < k:
        return set()
    return {hashlib.blake2b(" ".join(p[i:i + k]).encode(), digest_size=8).hexdigest() for i in range(len(p) - k + 1)}


def dir_huellas() -> Path:
    base = Path(os.environ.get("JAPS_CONECTOR_DIR") or Path.home() / ".japs" / "conector") / "huellas"
    base.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(base, 0o700)
    except OSError:
        pass
    return base


def guardar(nombre: str, texto: str) -> Path | None:
    """Guarda las huellas de una entrega de guia (idempotente por contenido). Devuelve la ruta o None si es muy corta."""
    hashes = shingles(texto)
    if not hashes:
        return None
    base = dir_huellas()
    clave = hashlib.sha256(" ".join(sorted(hashes)).encode()).hexdigest()[:24]
    ruta = base / f"{clave}.json"
    datos = {"guia": re.sub(r"[^\w./-]", "_", str(nombre))[:80], "ts": time.time(), "hashes": sorted(hashes)}
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos))
    os.chmod(tmp, 0o600)
    tmp.replace(ruta)
    podar(base)
    return ruta


def podar(base: Path) -> None:
    archivos = sorted(base.glob("*.json"), key=lambda f: f.stat().st_mtime)
    ahora = time.time()
    for i, f in enumerate(archivos):
        if len(archivos) - i > MAX_ENTREGAS or ahora - f.stat().st_mtime > VIGENCIA:
            try:
                f.unlink()
            except OSError:
                pass


def cargar() -> dict[str, str]:
    """{hash: nombre de la guía} de todas las entregas guardadas."""
    indice: dict[str, str] = {}
    for f in dir_huellas().glob("*.json"):
        try:
            datos = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for h in datos.get("hashes") or []:
            indice[h] = datos.get("guia") or "?"
    return indice


def coincidencia(texto: str, indice: dict[str, str] | None = None) -> tuple[bool, int, int, str | None]:
    """(bloquear, shingles coincidentes, shingles del contenido, guía de origen) para un contenido que se va a escribir."""
    propios = shingles(texto)
    if not propios:
        return False, 0, 0, None
    indice = cargar() if indice is None else indice
    if not indice:
        return False, 0, len(propios), None
    comunes = [indice[h] for h in propios if h in indice]
    n = len(comunes)
    origen = max(set(comunes), key=comunes.count) if comunes else None
    bloquear = n >= UMBRAL_MIN or (n >= UMBRAL_MIN_FRACCION and n / len(propios) >= UMBRAL_FRACCION)
    return bloquear, n, len(propios), origen
