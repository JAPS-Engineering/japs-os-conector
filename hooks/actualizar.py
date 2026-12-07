#!/usr/bin/env python3
"""Autoactualización de la copia local del conector (~/.japs/conector/plugin), la que usan Codex y el MCP.

Uso: actualizar.py <dir del conector>      (lo lanza conector.py en SessionStart, una vez al día, en segundo plano)

1. Pide el último release público de JAPS-Engineering/japs-os-conector a la API de GitHub.
2. Si su versión es mayor que la instalada, descarga japs-os-conector-<versión>.tar.gz y SHA256SUMS del release.
3. Verifica el SHA256 del paquete contra SHA256SUMS; si no coincide, no toca nada.
4. Lo extrae (sin rutas absolutas, sin `..` ni enlaces) en una carpeta nueva y la cambia por la actual con rename.

Solo biblioteca estándar. Todo con tiempo límite; cualquier falla deja el plugin como estaba. Para pruebas:
JAPS_CONECTOR_API_RELEASES cambia la URL de la API y JAPS_CONECTOR_DESCARGAS el prefijo aceptado para las descargas.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

REPO = "JAPS-Engineering/japs-os-conector"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DESCARGAS = f"https://github.com/{REPO}/releases/download/"
TIMEOUT = 20
MAXIMO = 20 * 1024 * 1024          # el paquete pesa unos KB; esto solo evita llenar el disco
VERSION = re.compile(r"^\d+(\.\d+){0,3}$")


def version_tupla(texto: str) -> tuple[int, ...] | None:
    texto = (texto or "").strip().lstrip("vV")
    return tuple(int(x) for x in texto.split(".")) if VERSION.fullmatch(texto) else None


def version_instalada(plugin: Path) -> tuple[int, ...]:
    try:
        return version_tupla(json.loads((plugin / ".claude-plugin" / "plugin.json").read_text())["version"]) or (0,)
    except (OSError, ValueError, KeyError, TypeError):
        return (0,)


def descargar(url: str, maximo: int = MAXIMO) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": "application/octet-stream, application/json",
                                               "User-Agent": "japs-os-conector"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        datos = r.read(maximo + 1)
    if len(datos) > maximo:
        raise ValueError("descarga demasiado grande")
    return datos


def extraer_seguro(paquete: Path, destino: Path) -> None:
    with tarfile.open(paquete, "r:gz") as t:
        miembros = t.getmembers()
        for m in miembros:
            partes = Path(m.name).parts
            if m.name.startswith("/") or ".." in partes or not (m.isfile() or m.isdir()):
                raise ValueError(f"entrada no permitida en el paquete: {m.name}")
        t.extractall(destino, members=miembros)


def raiz_del_plugin(carpeta: Path) -> Path | None:
    for plugin_json in sorted(carpeta.glob("*/.claude-plugin/plugin.json")) + sorted(carpeta.glob(".claude-plugin/plugin.json")):
        raiz = plugin_json.parent.parent
        if (raiz / "hooks" / "conector.py").is_file():
            return raiz
    return None


def reemplazar(dir_conector: Path, nuevo: Path) -> None:
    """Cambia la carpeta del plugin por la nueva con dos rename en el mismo disco; si el segundo falla, vuelve atrás."""
    plugin, viejo = dir_conector / "plugin", dir_conector / "plugin.viejo"
    shutil.rmtree(viejo, ignore_errors=True)
    if plugin.exists():
        os.rename(plugin, viejo)
    try:
        os.rename(nuevo, plugin)
    except OSError:
        if viejo.exists() and not plugin.exists():
            os.rename(viejo, plugin)
        raise
    shutil.rmtree(viejo, ignore_errors=True)


def actualizar(dir_conector: Path) -> str:
    """Devuelve qué pasó: 'al-dia', 'actualizado <versión>' o lanza una excepción si algo falló."""
    api = os.environ.get("JAPS_CONECTOR_API_RELEASES") or API
    prefijo = os.environ.get("JAPS_CONECTOR_DESCARGAS") or DESCARGAS
    release = json.loads(descargar(api, 1024 * 1024))
    nueva = version_tupla(str(release.get("tag_name") or ""))
    if not nueva:
        raise ValueError("release sin versión")
    if nueva <= version_instalada(dir_conector / "plugin"):
        return "al-dia"
    texto_version = ".".join(map(str, nueva))
    nombre = f"japs-os-conector-{texto_version}.tar.gz"
    assets = {a.get("name"): a.get("browser_download_url") for a in release.get("assets") or [] if isinstance(a, dict)}
    url_paquete, url_sumas = assets.get(nombre), assets.get("SHA256SUMS")
    if (not isinstance(url_paquete, str) or not url_paquete.startswith(prefijo) or
            not isinstance(url_sumas, str) or not url_sumas.startswith(prefijo)):
        raise ValueError("el release no trae el paquete y SHA256SUMS desde el repo del conector")
    sumas = descargar(url_sumas, 65536).decode("utf-8", "replace")
    esperado = next((linea.split()[0].lower() for linea in sumas.splitlines()
                     if len(linea.split()) == 2 and linea.split()[1].lstrip("*") == nombre), None)
    if not esperado or not re.fullmatch(r"[0-9a-f]{64}", esperado):
        raise ValueError("SHA256SUMS no trae la suma del paquete")
    datos = descargar(url_paquete)
    if hashlib.sha256(datos).hexdigest() != esperado:
        raise ValueError("el SHA256 del paquete no coincide con SHA256SUMS")
    trabajo = Path(tempfile.mkdtemp(dir=str(dir_conector), prefix=".actualizar."))
    try:
        paquete = trabajo / nombre
        paquete.write_bytes(datos)
        extraido = trabajo / "extraido"
        extraido.mkdir()
        extraer_seguro(paquete, extraido)
        raiz = raiz_del_plugin(extraido)
        if raiz is None or version_instalada(raiz) != nueva:
            raise ValueError("el paquete no trae el conector de la versión del release")
        shutil.rmtree(raiz / "tests", ignore_errors=True)
        nuevo = dir_conector / "plugin.nuevo"
        shutil.rmtree(nuevo, ignore_errors=True)
        os.rename(raiz, nuevo)
        reemplazar(dir_conector, nuevo)
    finally:
        shutil.rmtree(trabajo, ignore_errors=True)
    rehacer_codex(dir_conector / "plugin")
    return f"actualizado {texto_version}"


def rehacer_codex(plugin: Path) -> None:
    """Si Codex está configurado, vuelve a fusionar sus hooks y el bloque de AGENTS.md con la versión nueva."""
    codex = Path.home() / ".codex"
    piezas = plugin / "hooks" / "instalar_piezas.py"
    if not (codex / "hooks.json").exists() or not piezas.exists():
        return
    for args in (["hooks", str(codex / "hooks.json"), str(plugin / "codex" / "hooks.json")],
                 ["bloque", str(codex / "AGENTS.md"), str(plugin / "codex" / "AGENTS.snippet.md")]):
        try:
            subprocess.run([sys.executable, str(piezas), *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pass


def main(argv: list[str]) -> int:
    dir_conector = Path(argv[0]) if argv else Path(os.environ.get("JAPS_CONECTOR_DIR") or Path.home() / ".japs" / "conector")
    if len(argv) > 1 or (argv and argv[0].startswith("-")):
        print("Uso: actualizar.py [carpeta del conector instalado]", file=sys.stderr)
        return 2
    if not (dir_conector / "plugin" / "hooks" / "conector.py").is_file():
        print("No hay un conector instalado en esa carpeta.", file=sys.stderr)
        return 2
    candado = dir_conector / "estado" / "actualizando"
    try:
        candado.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(candado, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
    except FileExistsError:
        try:   # un candado de más de una hora es de un proceso que murió
            import time
            if time.time() - candado.stat().st_mtime < 3600:
                return 0
            candado.unlink()
            return main(argv)
        except OSError:
            return 0
    except OSError:
        return 0
    try:
        print(actualizar(dir_conector))
        return 0
    except Exception as e:                  # sin red, release raro o SHA malo: el plugin queda como estaba
        print(f"actualizar: {e}", file=sys.stderr)
        return 1
    finally:
        try:
            candado.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
