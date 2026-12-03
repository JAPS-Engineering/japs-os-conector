#!/usr/bin/env python3
"""Piezas del instalador del conector, sin dependencias (corren con el Python del PC).

  instalar_piezas.py config      <dir> <url>                 escribe config.json (url base y url del MCP)
  instalar_piezas.py token       <dir>                       guarda el token leído por stdin con permisos 600
  instalar_piezas.py codex-mcp   <config.toml> <mcp_url> <dir>   registra el MCP japs-os con la cabecera Bearer
  instalar_piezas.py hooks       <hooks.json> <nuevo.json>   fusiona los hooks del conector conservando los ajenos
  instalar_piezas.py bloque      <archivo.md> <snippet.md>   reemplaza el bloque japs-os-conector
  instalar_piezas.py claude-mcp  <dir>                       imprime el JSON del servidor para `claude mcp add-json`
  instalar_piezas.py marketplace-origen <known_marketplaces.json>   imprime github, local o ninguno (japs-os-conector)
  instalar_piezas.py marketplace <known_marketplaces.json>   activa autoUpdate del marketplace japs-os-conector
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

MARCA = "conector.py"
MARKETPLACE = "japs-os-conector"
REPO_PUBLICO = "JAPS-Engineering/japs-os-conector"
INICIO, FIN = "<!-- japs-os-conector:inicio -->", "<!-- japs-os-conector:fin -->"
TOKEN = re.compile(r"^jpt_[A-Za-z0-9_-]{43,}$")


def url_base(url: str) -> str:
    base = url.strip().rstrip("/")
    return base[:-4] if base.endswith("/mcp") else base


def escribir_privado(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(texto)
    os.chmod(tmp, 0o600)
    tmp.replace(ruta)


def fusionar(existente: dict, nuevo: dict) -> dict:
    """Los grupos que llaman a conector.py se reemplazan por los nuevos; el resto se conserva tal cual."""
    salida = {k: v for k, v in (existente or {}).items() if k != "hooks"}
    hooks: dict = {}
    for evento, grupos in ((existente or {}).get("hooks") or {}).items():
        propios = [g for g in grupos if not any(MARCA in (h.get("command") or "") for h in g.get("hooks") or [])]
        if propios:
            hooks[evento] = propios
    for evento, grupos in (nuevo.get("hooks") or {}).items():
        hooks[evento] = hooks.get(evento, []) + grupos
    salida["hooks"] = hooks
    return salida


def reemplazar_bloque(texto: str, bloque: str) -> str:
    bloque = bloque.strip() + "\n"
    patron = re.compile(re.escape(INICIO) + r".*?" + re.escape(FIN) + r"\n?", re.S)
    if patron.search(texto or ""):
        return patron.sub(lambda _: bloque, texto, count=1)
    base = (texto or "").rstrip()
    return (base + "\n\n" + bloque) if base else bloque


def codex_mcp(texto: str, mcp_url: str, token: str) -> str:
    """Bloque [mcp_servers.japs-os] con la cabecera Bearer (Codex no lee el token de otro archivo)."""
    texto = re.sub(r'(?ms)^\[mcp_servers\.japs-os\]\n.*?(?=^\[|\Z)', "", texto or "").rstrip()
    bloque = (f'[mcp_servers.japs-os]\nurl = "{mcp_url}"\n'
              f'http_headers = {{ "Authorization" = "Bearer {token}" }}\n')
    return (texto + "\n\n" + bloque) if texto else bloque


def origen_marketplace(marketplaces: dict) -> str:
    """github si japs-os-conector ya viene del repo público; local si es otro origen (la copia en ~/.japs); ninguno."""
    entrada = (marketplaces or {}).get(MARKETPLACE)
    if not isinstance(entrada, dict):
        return "ninguno"
    fuente = entrada.get("source") if isinstance(entrada.get("source"), dict) else {}
    if fuente.get("source") == "github" and str(fuente.get("repo") or "").lower() == REPO_PUBLICO.lower():
        return "github"
    return "local"


def activar_autoactualizacion(marketplaces: dict) -> dict:
    """Lo mismo que hace fusionar_hooks.py para japs-os en los socios: Claude Code actualiza el marketplace solo."""
    salida = dict(marketplaces or {})
    if isinstance(salida.get(MARKETPLACE), dict):
        salida[MARKETPLACE] = {**salida[MARKETPLACE], "autoUpdate": True}
    return salida


def _leer(ruta: Path) -> dict:
    try:
        datos = json.loads(ruta.read_text()) if ruta.exists() else {}
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def main(argv: list[str]) -> int:
    accion = argv[0] if argv else ""
    if accion == "config":
        base = url_base(argv[2])
        destino = Path(argv[1]) / "config.json"
        actual = {}
        if destino.exists():
            try:
                actual = json.loads(destino.read_text())
            except ValueError:
                actual = {}
        actual.update({"url": base, "mcp_url": base + "/mcp"})
        escribir_privado(destino, json.dumps(actual, ensure_ascii=False, indent=1) + "\n")
    elif accion == "token":
        token = sys.stdin.read().strip()
        if not TOKEN.match(token):
            print("El token no tiene el formato jpt_… de JAPS Core; cópialo completo desde Core.", file=sys.stderr)
            return 2
        escribir_privado(Path(argv[1]) / "token", token + "\n")
    elif accion == "codex-mcp":
        ruta, mcp_url = Path(argv[1]), argv[2]
        token = (Path(argv[3]) / "token").read_text().strip()
        texto = ruta.read_text() if ruta.exists() else ""
        escribir_privado(ruta, codex_mcp(texto, mcp_url, token))
    elif accion == "hooks":
        ruta = Path(argv[1])
        try:
            existente = json.loads(ruta.read_text()) if ruta.exists() else {}
        except ValueError:
            existente = {}
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(fusionar(existente, json.loads(Path(argv[2]).read_text())), ensure_ascii=False, indent=2) + "\n")
    elif accion == "bloque":
        ruta = Path(argv[1])
        texto = ruta.read_text() if ruta.exists() else ""
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(reemplazar_bloque(texto, Path(argv[2]).read_text()))
    elif accion == "claude-mcp":
        base = Path(argv[1])
        cfg = json.loads((base / "config.json").read_text())
        ayudante = base / "plugin" / "hooks" / "cliente_mcp.py"
        print(json.dumps({"type": "http", "url": cfg["mcp_url"], "headersHelper": f'python3 "{ayudante}" cabeceras'}))
    elif accion == "marketplace-origen":
        print(origen_marketplace(_leer(Path(argv[1]))))
    elif accion == "marketplace":
        ruta = Path(argv[1])
        actual = _leer(ruta)
        if isinstance(actual.get(MARKETPLACE), dict):
            ruta.write_text(json.dumps(activar_autoactualizacion(actual), ensure_ascii=False, indent=2) + "\n")
    else:
        print(__doc__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
