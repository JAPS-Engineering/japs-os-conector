#!/usr/bin/env python3
"""Cliente MCP mínimo (HTTP transmitible, sin dependencias) para el instalador del conector.

  cliente_mcp.py verificar              lista las herramientas con el token: confirma que la conexión funciona
  cliente_mcp.py registrar-maquina      registra este PC a nombre del dueño del token (registrar_maquina)
  cliente_mcp.py cabeceras              imprime {"Authorization": "Bearer <token>"} (headersHelper de Claude Code)

Lee la URL y el token de ~/.japs/conector (o $JAPS_CONECTOR_DIR). Sale con 0 si todo bien, 2 si el token no sirve
(401 o 403), 3 si no hay red o el servidor falla. Nunca imprime el token salvo en `cabeceras`, que es su propósito.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conector  # noqa: E402

TIEMPO = 15


class ErrorMCP(Exception):
    def __init__(self, mensaje: str, codigo: int):
        super().__init__(mensaje)
        self.codigo = codigo


def _mcp_url() -> str:
    cfg = conector.config()
    return cfg.get("mcp_url") or (cfg.get("url") or "").rstrip("/") + "/mcp"


def _leer_respuesta(cuerpo: str, tipo: str) -> dict:
    """La respuesta llega como JSON o como flujo SSE ("data: {...}"); devuelve el primer mensaje JSON-RPC con id."""
    if "text/event-stream" in tipo or cuerpo.lstrip().startswith(("event:", "data:")):
        for linea in cuerpo.splitlines():
            if linea.startswith("data:"):
                try:
                    msg = json.loads(linea[5:].strip())
                except ValueError:
                    continue
                if isinstance(msg, dict) and "id" in msg:
                    return msg
        return {}
    try:
        msg = json.loads(cuerpo or "{}")
    except ValueError:
        return {}
    return msg if isinstance(msg, dict) else {}


def llamar(metodo: str, params: dict, sesion: str | None = None, ident: int = 1) -> tuple[dict, str | None]:
    tok = conector.token()
    if not tok:
        raise ErrorMCP("no hay token en ~/.japs/conector/token", 2)
    cabeceras = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                 "Authorization": f"Bearer {tok}", "MCP-Protocol-Version": "2025-06-18"}
    if sesion:
        cabeceras["Mcp-Session-Id"] = sesion
    datos = {"jsonrpc": "2.0", "method": metodo, "params": params}
    if ident:
        datos["id"] = ident
    req = urllib.request.Request(_mcp_url(), data=json.dumps(datos).encode(), headers=cabeceras, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIEMPO) as r:
            cuerpo = r.read().decode("utf-8", "replace")
            return _leer_respuesta(cuerpo, r.headers.get("Content-Type", "")), r.headers.get("Mcp-Session-Id") or sesion
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ErrorMCP("JAPS OS rechazó el token (revocado, mal copiado o sin acceso habilitado en Core)", 2) from e
        raise ErrorMCP(f"JAPS OS respondió {e.code}", 3) from e
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise ErrorMCP(f"no pude conectar con {_mcp_url()}: {getattr(e, 'reason', e)}", 3) from e


def sesion_iniciada() -> str | None:
    msg, sesion = llamar("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "japs-os-conector", "version": "1.0.0"}})
    if "error" in msg:
        raise ErrorMCP(f"initialize falló: {msg['error'].get('message')}", 3)
    llamar("notifications/initialized", {}, sesion, ident=0)
    return sesion


def herramientas() -> list[str]:
    sesion = sesion_iniciada()
    msg, _ = llamar("tools/list", {}, sesion, ident=2)
    return [t.get("name") for t in (msg.get("result") or {}).get("tools") or [] if isinstance(t, dict)]


def registrar_maquina() -> dict:
    sesion = sesion_iniciada()
    # JAPS OS fija la persona a la del token: el valor que se manda aquí no decide nada.
    msg, _ = llamar("tools/call", {"name": "registrar_maquina",
                                   "arguments": {"maquina": conector.maquina(), "persona": "yo"}}, sesion, ident=3)
    resultado = msg.get("result") or {}
    if "error" in msg or resultado.get("isError"):
        detalle = (msg.get("error") or {}).get("message") or conector.texto_respuesta(resultado)
        raise ErrorMCP(f"registrar_maquina falló: {detalle[:200]}", 3)
    datos = resultado.get("structuredContent")
    if not isinstance(datos, dict) or "persona" not in datos:
        try:
            datos = json.loads(conector.texto_respuesta(resultado))
        except ValueError:
            datos = {}
    if isinstance(datos, dict) and datos.get("result") and isinstance(datos["result"], dict):
        datos = datos["result"]
    if isinstance(datos, dict) and datos.get("persona"):
        conector.escribir_json(conector.dir_estado() / "persona.json",
                               {"maquina": conector.maquina(), "persona": str(datos["persona"]).lower()})
    return datos if isinstance(datos, dict) else {}


def main(argv: list[str]) -> int:
    accion = argv[0] if argv else ""
    try:
        if accion == "cabeceras":
            tok = conector.token()
            print(json.dumps({"Authorization": f"Bearer {tok}"} if tok else {}))
            return 0
        if accion == "verificar":
            nombres = herramientas()
            print(f"conexión con JAPS OS lista: {len(nombres)} herramientas disponibles para ti")
            return 0
        if accion == "registrar-maquina":
            datos = registrar_maquina()
            print(f"PC {conector.maquina()} registrado a nombre de {datos.get('persona') or 'tu persona'}")
            return 0
    except ErrorMCP as e:
        print(f"conector: {e}", file=sys.stderr)
        return e.codigo
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
