#!/usr/bin/env python3
"""Hooks del conector de trabajadores de JAPS OS (Claude Code y Codex). Solo biblioteca estándar, sin modelos.

Uso: conector.py <evento> [--codex]   (payload JSON por stdin)

Eventos:
  session-start   contexto corto: registro del trabajo y skills asignadas; latido a JAPS OS
  prompt          contexto de registro del turno (nunca bloquea)
  pre-tool        sin efecto; queda para los hooks.json de Codex instalados con el conector 1.1.0
  post-tool       sigue iniciar_trabajo, terminar_trabajo, registrar_maquina y los cambios del turno
  stop            no deja terminar con trabajos abiertos ni con cambios de JAPS sin registrar en el turno
  subagent-start, subagent-stop   presencia de subagentes en la Oficina

La configuración vive en ~/.japs/conector (o $JAPS_CONECTOR_DIR): config.json con la URL y `token` (permisos 600).
config.json guarda también, como caché de GET <url>/trabajador/config (cada 6 h como mucho), los repos y las
iniciativas asignadas. Un repo es de JAPS si es de la org, está en esa lista o ya se aprendió.
Un hook roto nunca frena la sesión: ante un error interno responde vacío.

Desde la 1.2.0 (03-12-2026) no hay protección de skills: ni bloqueo de pedidos ni huellas.
"""

from __future__ import annotations

import datetime as dt
import getpass
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

ORG = "japs-engineering"
HERRAMIENTAS = ("iniciar_trabajo", "terminar_trabajo", "registrar_sesion", "registrar_maquina")
EDICION = ("Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch")
BASH = ("Bash", "shell", "exec_command", "local_shell", "unified_exec")
# Lo que cuenta como cambio en un turno, igual que el hook de los socios (hooks/japs_hook.py de JAPS OS): ediciones de
# archivos y comandos de shell que escriben (commit, push, PR, despliegue, redirecciones, rm, mv, cp, sed -i…).
CAMBIO_SHELL = re.compile(r"\bgit\s+(commit|push|merge|rebase|tag|cherry-pick|revert)\b|\bgh\s+(pr|release|repo|issue)\s+"
                          r"(create|merge|edit|close|delete)\b|\bdocker\s+(build|push|load|compose\s+up)\b|"
                          r"\baws\s+\S+\s+(cp|put\S*|create\S*|update\S*|delete\S*|send-command|rm)\b|\bterraform\s+apply\b|"
                          r"\bnpm\s+publish\b|\bsed\s+-i\b|(^|[;&|]\s*)(rm|mv|cp|mkdir|tee)\s|"
                          r"""\s>>?\s*(?P<destino>"[^"]+"|'[^']+'|[\w~./-]+)""")
# Rutas propias del agente (memoria, scratchpad): editarlas no es trabajo de una iniciativa.
RUTAS_AGENTE = re.compile(r"(/\.claude/|/\.codex/|/tmp/|/scratchpad/)")
CONFIG_CADA = 6 * 3600          # GET /trabajador/config como mucho cada 6 h
CONFIG_REINTENTO = 15 * 60      # si falló, se reintenta en 15 min
CONFIG_TIMEOUT = 3              # segundos: SessionStart nunca espera más que esto por la red
ACTUALIZAR_CADA = 24 * 3600     # autoactualización de ~/.japs/conector/plugin, una vez al día
OFICINA_URL = "https://oficina.gestion.japs.ing/api/latido"
OFICINA_CADA = 60
_ENVIAR = ("import json,sys,urllib.request\n"
           "r=urllib.request.Request(sys.argv[1],data=sys.argv[2].encode(),headers={'Content-Type':'application/json'})\n"
           "try:\n urllib.request.urlopen(r,timeout=4).read()\nexcept Exception:\n pass\n")


# ── configuración ────────────────────────────────────────────────────────────
def dir_conector() -> Path:
    return Path(os.environ.get("JAPS_CONECTOR_DIR") or Path.home() / ".japs" / "conector")


def dir_estado() -> Path:
    base = dir_conector() / "estado"
    (base / "sesiones").mkdir(parents=True, exist_ok=True)
    return base


def leer_json(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text())
    except (OSError, ValueError):
        return defecto


def escribir_json(ruta: Path, datos) -> None:
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1))
    tmp.replace(ruta)


def config() -> dict:
    return leer_json(dir_conector() / "config.json", {})


def token() -> str | None:
    try:
        t = (dir_conector() / "token").read_text().strip()
    except OSError:
        return None
    return t if t.startswith("jpt_") else None


# ── reporte de eventos a JAPS OS (POST <url>/trabajador/evento) ──────────────
# El envío va en un proceso aparte con tiempo límite: la red caída nunca frena al agente. Lo que no se pudo enviar
# queda en pendientes.jsonl y sale con el siguiente reporte.
_REPORTAR = r'''
import json, os, sys, urllib.request
from pathlib import Path
url, token, pendientes = sys.argv[1], sys.argv[2], Path(sys.argv[3])
nuevos = [json.loads(sys.argv[4])]
try:
    viejos = [json.loads(l) for l in pendientes.read_text().splitlines() if l.strip()][-20:]
    pendientes.unlink()
except (OSError, ValueError):
    viejos = []
fallidos = []
for ev in viejos + nuevos:
    req = urllib.request.Request(url, data=json.dumps(ev).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    try:
        urllib.request.urlopen(req, timeout=4).read(65536)
    except Exception as e:
        codigo = getattr(e, "code", None)
        if codigo is None or codigo >= 500 or codigo == 429:
            fallidos.append(ev)
if fallidos:
    with open(pendientes, "a") as f:
        for ev in fallidos[-50:]:
            f.write(json.dumps(ev) + "\n")
    os.chmod(pendientes, 0o600)
'''


def reportar(tipo: str, detalle: str) -> None:
    """Manda el evento en un proceso aparte, sin esperarlo."""
    url, tok = (config().get("url") or "").rstrip("/"), token()
    if not url or not tok or os.environ.get("JAPS_CONECTOR_SIN_REPORTE"):
        return
    evento = json.dumps({"tipo": tipo, "detalle": detalle[:300]}, ensure_ascii=False)
    args = [sys.executable, "-c", _REPORTAR, f"{url}/trabajador/evento", tok, str(dir_conector() / "pendientes.jsonl"), evento]
    try:
        if os.environ.get("JAPS_CONECTOR_REPORTE_SINCRONO"):
            subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        else:
            subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    except (OSError, subprocess.TimeoutExpired):
        pass


# ── identidad y pertenencia ──────────────────────────────────────────────────
def _host() -> str:
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=2)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return socket.gethostname().split(".")[0]


def maquina() -> str:
    return os.environ.get("JAPS_HOOK_MAQUINA") or f"{getpass.getuser()}@{_host()}".lower()


def origen(payload: dict, codex: bool) -> str:
    return "codex-cli" if codex else "claude-code"


def ahora_local() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def nombre_repo(remoto: str) -> str:
    limpio = remoto.strip().rstrip("/")
    if limpio.endswith(".git"):
        limpio = limpio[:-4]
    return limpio.replace(":", "/").rsplit("/", 1)[-1].lower()


def remoto_git(cwd: str | None) -> str | None:
    if not cwd or not Path(cwd).is_dir():
        return None
    try:
        r = subprocess.run(["git", "-C", cwd, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (r.stdout.strip() or None) if r.returncode == 0 else None


def repos_extra() -> set[str]:
    """Repos donde esta persona ya registró trabajo con JAPS OS (se aprenden al llamar iniciar_trabajo)."""
    return set(leer_json(dir_estado() / "repos.json", []))


def repos_asignados() -> set[str]:
    """Repos de las iniciativas asignadas, según la última respuesta de /trabajador/config (caché en config.json)."""
    repos = config().get("repos")
    return {nombre_repo(r) for r in repos if isinstance(r, str) and r.strip()} if isinstance(repos, list) else set()


def pertenece(remoto: str | None) -> bool | None:
    """True: repo de JAPS (org, iniciativas asignadas o aprendido). False: repo desconocido. None: sin remoto git."""
    if not remoto:
        return None
    bajo = remoto.lower().replace(":", "/")
    nombre = nombre_repo(remoto)
    return f"/{ORG}/" in bajo or nombre in repos_asignados() or nombre in repos_extra()


def guardar_config(cambios: dict, quitar: tuple[str, ...] = ()) -> None:
    """Fusiona `cambios` en config.json con un temporal propio y permisos 600 (como lo deja el instalador)."""
    import tempfile
    ruta = dir_conector() / "config.json"
    datos = leer_json(ruta, None)
    if not isinstance(datos, dict):
        return
    datos.update(cambios)
    for clave in quitar:
        datos.pop(clave, None)
    fd, tmp = tempfile.mkstemp(dir=str(ruta.parent), prefix=".config.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(datos, ensure_ascii=False, indent=1))
        os.replace(tmp, ruta)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _limpiar(texto: str) -> str:
    """Sin caracteres de control (C0, C1) ni de dirección: el texto llega al contexto del agente."""
    return re.sub("[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]+", " ", texto).strip()


def refrescar_config() -> None:
    """GET <url>/trabajador/config como mucho cada 6 h (15 min tras un fallo), con tiempo límite corto. Si falla, se
    sigue con la caché: nunca frena la sesión."""
    cfg = config()
    url, tok = (cfg.get("url") or "").rstrip("/"), token()
    if not url or not tok or os.environ.get("JAPS_CONECTOR_SIN_CONFIG"):
        return
    ahora = time.time()
    try:
        ultimo = float(cfg.get("config_consultada") or 0)
    except (TypeError, ValueError):
        ultimo = 0.0
    if 0 <= ahora - ultimo < (CONFIG_CADA if cfg.get("config_ok") else CONFIG_REINTENTO):
        return
    import urllib.request
    req = urllib.request.Request(f"{url}/trabajador/config", headers={"Authorization": "Bearer " + tok})
    try:
        datos = json.loads(urllib.request.urlopen(req, timeout=CONFIG_TIMEOUT).read(262144) or b"{}")
    except Exception:
        datos = None
    if not isinstance(datos, dict):
        guardar_config({"config_consultada": ahora, "config_ok": False})
        return
    repos = sorted({nombre_repo(r) for r in datos.get("repos") or [] if isinstance(r, str) and r.strip()})[:500]
    iniciativas = sorted({_limpiar(i)[:80] for i in datos.get("iniciativas") or [] if isinstance(i, str) and i.strip()})[:200]
    # la advertencia que guardaba el conector 1.1.0 ya no se usa
    guardar_config({"repos": repos, "iniciativas": iniciativas, "config_consultada": ahora, "config_ok": True},
                   quitar=("advertencia",))


def persona_local() -> str | None:
    datos = leer_json(dir_estado() / "persona.json", {})
    return datos.get("persona") if str(datos.get("maquina", "")).lower() == maquina() else None


def ruta_sesion(session_id: str) -> Path:
    seguro = re.sub(r"[^\w.-]", "_", session_id or "sin-id")
    return dir_estado() / "sesiones" / f"{seguro}.json"


def estado_sesion(payload: dict, codex: bool) -> dict:
    sid = payload.get("session_id") or "sin-id"
    s = leer_json(ruta_sesion(sid), {})
    if not s:
        cwd = payload.get("cwd")
        remoto = remoto_git(cwd)
        s = {"session_id": sid, "origen": origen(payload, codex), "maquina": maquina(), "cwd": cwd, "repo": remoto,
             "pertenece": pertenece(remoto), "turnos": {}, "abiertos": [], "creado": ahora_local()}
        escribir_json(ruta_sesion(sid), s)
    return s


def guardar_sesion(s: dict) -> None:
    escribir_json(ruta_sesion(s["session_id"]), s)


# ── Oficina JAPS ─────────────────────────────────────────────────────────────
def avisar_oficina(s: dict, evento: str, extra: dict | None = None) -> None:
    """Mismo latido que los socios: máquina, sesión, origen, evento y repo; sin credenciales ni contenido."""
    if os.environ.get("JAPS_HOOK_SIN_OFICINA") or not (s.get("pertenece") or s.get("japs")):
        return
    ahora = time.time()
    if evento == "actividad" and ahora - float(s.get("oficina_ultimo") or 0) < OFICINA_CADA:
        return
    if evento == "fin" and not s.get("oficina_ultimo"):
        return
    if not evento.startswith("sub-"):
        s["oficina_ultimo"] = 0 if evento == "fin" else ahora
    datos = {"maquina": s.get("maquina") or maquina(), "sesion": s.get("session_id"), "origen": s.get("origen"),
             "evento": evento, "iniciativa": s.get("iniciativa"), "repo": nombre_repo(s["repo"]) if s.get("repo") else None,
             **(extra or {})}
    url = os.environ.get("JAPS_OFICINA_URL") or config().get("oficina_url") or OFICINA_URL
    try:
        subprocess.Popen([sys.executable, "-c", _ENVIAR, url, json.dumps(datos)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


# ── textos ───────────────────────────────────────────────────────────────────
def _identidad(s: dict, persona: str | None) -> str:
    return (f"sesion_id {s['session_id']} · origen {s['origen']} · máquina {s['maquina']} · persona "
            f"{persona or 'la del token'} · repo {s.get('repo') or 'sin repositorio'}")


def _abiertos(s: dict) -> str:
    return "; ".join(f"{a.get('titulo')} ({a.get('trabajo_id')})" for a in s["abiertos"]) or "ninguno"


def _aviso_maquina(s: dict, persona: str | None) -> str:
    if persona:
        return ""
    return (f" Este PC aún no está registrado: llama una vez a registrar_maquina(maquina=\"{s['maquina']}\", "
            "persona=\"yo\"); JAPS OS lo asocia a tu token.")


def texto_inicio(s: dict, persona: str | None) -> str:
    return (f"JAPS OS (conector de trabajador) activo. {_identidad(s, persona)}. Para el trabajo de JAPS pide las skills "
            "asignadas con guia(nombre) (listar_guias muestra cuáles tienes y para qué sirve cada una) y aplícalas "
            "sin que nadie lo pida." + _aviso_maquina(s, persona))


def texto_prompt(s: dict, persona: str | None, turno: str, inicio: str) -> str:
    texto = f"JAPS OS · prompt recibido {inicio} · turno {turno} · {_identidad(s, persona)}. "
    if s.get("pertenece") or s.get("japs"):
        texto += ("Si el pedido es trabajo (cambio o entregable), llama iniciar_trabajo antes de empezar con sesion_id, "
                  f"maquina, inicio, turno_id y origen {s['origen']}; al terminar cada tarea, terminar_trabajo con el "
                  f"resultado real. Abiertos de esta sesión: {_abiertos(s)}. ")
    else:
        # sin remoto o en un repo desconocido no sabemos si es de JAPS: solo el recordatorio, sin bloqueo
        texto += ("Si este trabajo es de JAPS, regístralo con iniciar_trabajo"
                  + (" (repo=null)" if s.get("pertenece") is None else "") + " y ciérralo con terminar_trabajo. ")
    return texto.rstrip() + _aviso_maquina(s, persona)


# ── respuestas de las herramientas ─────────────────────────────────────────────
def corto(nombre: str) -> str:
    return nombre.rsplit("__", 1)[-1]


def respuesta_dict(payload: dict) -> dict:
    """Resultado JSON de una herramienta de JAPS OS (structuredContent o el texto del primer bloque)."""
    r = payload.get("tool_response")
    if isinstance(r, str):
        try:
            r = json.loads(r)
        except ValueError:
            return {}
    if isinstance(r, dict):
        if r.get("isError") or r.get("error"):
            return {}
        sc = r.get("structuredContent")
        if isinstance(sc, dict):
            sc = sc["result"] if isinstance(sc.get("result"), dict) else sc
            return sc if not sc.get("error") else {}
        if isinstance(r.get("content"), list):
            r = r["content"]
        elif "content" not in r:
            return r
    if isinstance(r, list):
        texto = "".join(b.get("text", "") for b in r if isinstance(b, dict))
        try:
            datos = json.loads(texto)
        except ValueError:
            return {}
        return datos if isinstance(datos, dict) and not datos.get("error") else {}
    return {}


# ── eventos ──────────────────────────────────────────────────────────────────
def autoactualizar() -> None:
    """Una vez al día, en segundo plano: actualizar.py revisa el último release público del conector y, si es más
    nuevo, reemplaza ~/.japs/conector/plugin (la copia que usan Codex y el MCP) tras verificar su SHA256."""
    if os.environ.get("JAPS_CONECTOR_SIN_ACTUALIZAR"):
        return
    marca = dir_estado() / "ultima_actualizacion"
    try:
        if marca.exists() and 0 <= time.time() - marca.stat().st_mtime < ACTUALIZAR_CADA:
            return
        marca.touch()
    except OSError:
        return
    script = Path(__file__).resolve().parent / "actualizar.py"
    if not script.exists():
        return
    try:
        subprocess.Popen([sys.executable, str(script), str(dir_conector())], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def ev_session_start(payload: dict, codex: bool) -> dict:
    refrescar_config()
    s = estado_sesion(payload, codex)
    if s.get("repo") and s.get("pertenece") is not True:
        # la lista de repos de las iniciativas pudo cambiar desde que se creó la sesión (o al reanudarla)
        s["pertenece"] = pertenece(s["repo"])
        guardar_sesion(s)
    autoactualizar()
    # el latido le dice a Core que este token usa el conector con sus hooks
    # la máquina va en el detalle con la forma que lee Core (`maquina=<usuario@host>`) para mostrar los PCs en la ficha
    reportar("latido", f"inicio de sesión ({origen(payload, codex)}) maquina={maquina().strip().lower()}")
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": texto_inicio(s, persona_local())}}


def ev_prompt(payload: dict, codex: bool) -> dict:
    s = estado_sesion(payload, codex)
    turno = str(payload.get("prompt_id") or payload.get("turn_id") or f"t{len(s['turnos']) + 1}")
    inicio = ahora_local()
    s["turnos"][turno] = inicio
    s["turno_actual"], s["cambios_turno"], s["registrado_turno"] = turno, [], False
    texto = texto_prompt(s, persona_local(), turno, inicio)
    avisar_oficina(s, "inicio")
    guardar_sesion(s)
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": texto}} if texto else {}


def ev_pre_tool(payload: dict, codex: bool) -> dict:
    """Sin efecto desde la 1.2.0: los hooks.json de Codex del conector 1.1.0 lo siguen llamando hasta reinstalar."""
    return {}


def ev_post_tool(payload: dict, codex: bool) -> dict:
    nombre = str(payload.get("tool_name") or "")
    herramienta = next((h for h in HERRAMIENTAS if corto(nombre) == h), None)
    s = estado_sesion(payload, codex)
    if not herramienta:
        hecho = cambio(nombre, payload.get("tool_input") or {}, s.get("cwd"))
        if hecho:
            lista = s.setdefault("cambios_turno", [])
            if hecho not in lista and len(lista) < 8:
                lista.append(hecho)
        if hecho or nombre in EDICION or nombre in BASH or nombre.startswith("mcp__"):
            avisar_oficina(s, "actividad")
            guardar_sesion(s)
        return {}
    r = respuesta_dict(payload)
    if not r:
        return {}
    entrada = payload.get("tool_input") or {}
    if herramienta == "iniciar_trabajo":
        s["japs"], s["registrado_turno"] = True, True
        ids = {a["trabajo_id"] for a in s["abiertos"]}
        for t in r.get("trabajos") or []:
            if isinstance(t, dict) and t.get("trabajo_id") and t["trabajo_id"] not in ids:
                s["abiertos"].append({"trabajo_id": t["trabajo_id"], "titulo": t.get("titulo")})
        if s.get("repo"):
            repos = repos_extra() | {nombre_repo(s["repo"])}
            escribir_json(dir_estado() / "repos.json", sorted(repos))
    elif herramienta == "terminar_trabajo":
        cierres = r["trabajos"] if isinstance(r.get("trabajos"), list) else [{**entrada, **r}]
        s["registrado_turno"] = True
        for c in cierres:
            if isinstance(c, dict) and not c.get("error") and not c.get("abierto"):
                s["abiertos"] = [a for a in s["abiertos"] if a["trabajo_id"] != c.get("trabajo_id")]
    elif herramienta == "registrar_sesion":
        s["abiertos"], s["registrado_turno"] = [], True
    elif herramienta == "registrar_maquina":
        if r.get("persona") and str(r.get("maquina") or maquina()).lower() == maquina():
            escribir_json(dir_estado() / "persona.json", {"maquina": maquina(), "persona": str(r["persona"]).lower()})
            # El primer inicio pudo llegar antes de que la Oficina conociera este PC.
            s["oficina_ultimo"] = 0
    avisar_oficina(s, "actividad")
    guardar_sesion(s)
    return {}


def ruta_del_agente(ruta: str, temporal: str | None) -> bool:
    """Memoria, scratchpad o la configuración de Claude Code (también en $CLAUDE_CONFIG_DIR, p. ej. ~/.claude-grass)."""
    propia = (os.environ.get("CLAUDE_CONFIG_DIR") or "").rstrip("/")
    if propia and ruta.startswith(propia + "/"):
        return True
    if temporal and Path(ruta).is_relative_to(temporal):
        ruta = "/" + str(Path(ruta).relative_to(temporal))
    return bool(RUTAS_AGENTE.search(ruta))


def cambio(nombre: str, entrada: dict, cwd: str | None = None) -> str | None:
    """Descripción corta si la herramienta dejó un cambio; None si solo leyó (mismo criterio que japs_hook.py)."""
    # Un checkout temporal puede incluir /tmp/ o /.claude/ en su prefijo.
    temporal = cwd.rstrip("/") if cwd and RUTAS_AGENTE.search(cwd.rstrip("/") + "/") else None
    if nombre in EDICION:
        ruta = str(entrada.get("file_path") or entrada.get("notebook_path") or entrada.get("path") or "")
        return None if ruta and ruta_del_agente(ruta, temporal) else f"{nombre} {Path(ruta).name}".strip()
    if nombre in BASH:
        cmd = entrada.get("command") or entrada.get("cmd") or ""
        cmd = " ".join(str(c) for c in cmd) if isinstance(cmd, list) else str(cmd)
        if temporal:
            # Solo al comienzo de un argumento o destino, nunca en medio de otra ruta.
            cmd = re.sub(r"""(?<![^\s'"><=])""" + re.escape(temporal + "/"), "./", cmd)
        if RUTAS_AGENTE.search(cmd) and not re.search(r"\bgit\s|\bgh\s|\bdocker\s|\baws\s", cmd):
            return None
        m = CAMBIO_SHELL.search(cmd)
        if not m:
            return None
        if destino := m.group("destino"):
            archivo = Path(destino.strip("'\"")).name
            return f"shell: escritura de archivo {archivo[:60]}"
        return f"shell: {m.group().strip()[:40]}"
    return None


def aviso_sin_registro(s: dict) -> dict | None:
    """El turno cambió algo en un repo de JAPS y no abrió ni cerró ningún trabajo: se registra antes de terminar.
    Sin remoto o en un repo desconocido no se bloquea (no sabemos si es de JAPS) hasta el primer iniciar_trabajo."""
    cambios = s.get("cambios_turno") or []
    if not cambios or s.get("registrado_turno") or not (s.get("pertenece") is True or s.get("japs")):
        return None
    turno = s.get("turno_actual") or ""
    inicio = s.get("turnos", {}).get(turno, "")
    return {"decision": "block",
            "reason": f"JAPS OS: este turno dejó cambios ({', '.join(cambios)}) en un repo de JAPS y no registró trabajo. "
                      f"Llama iniciar_trabajo con inicio {inicio}, turno_id {turno} y sesion_id {s['session_id']} (si "
                      "continúa una tarea, pasa su tarea_url) y después terminar_trabajo con el resultado real. Si el "
                      "turno solo respondió una pregunta o leyó información, termina sin registrar."}


def ev_stop(payload: dict, codex: bool) -> dict:
    s = estado_sesion(payload, codex)
    if not s["abiertos"]:
        if s.get("oficina_ultimo"):
            avisar_oficina(s, "fin")
            guardar_sesion(s)
        return {} if payload.get("stop_hook_active") else aviso_sin_registro(s) or {}
    if payload.get("stop_hook_active"):
        return {}
    lista = "; ".join(f"{a.get('titulo')} (trabajo_id {a['trabajo_id']})" for a in s["abiertos"])
    return {"decision": "block",
            "reason": f"JAPS OS: quedan trabajos abiertos: {lista}. Ciérralos con terminar_trabajo(trabajos=[{{trabajo_id, "
                      "resultado, comentario}}]) con el resultado real y luego termina."}


def ev_session_end(payload: dict, codex: bool) -> dict:
    # Claude puede terminar en modo no interactivo después de un Stop bloqueado.
    s = estado_sesion(payload, codex)
    if s.get("oficina_ultimo"):
        avisar_oficina(s, "fin")
        guardar_sesion(s)
    return {}


def ev_subagente(payload: dict, codex: bool, evento: str) -> dict:
    s = estado_sesion(payload, codex)
    agente = re.sub(r"[^\w.-]", "", str(payload.get("agent_id") or ""))[:40]
    if agente:
        tipo = re.sub(r"[^\w.:-]", "", str(payload.get("agent_type") or ""))[:40] or None
        avisar_oficina(s, evento, {"agente": agente, "tipo": tipo})
        guardar_sesion(s)
    return {}


EVENTOS = {"session-start": ev_session_start, "prompt": ev_prompt, "pre-tool": ev_pre_tool, "post-tool": ev_post_tool,
           "stop": ev_stop, "session-end": ev_session_end, "subagent-start": lambda p, c: ev_subagente(p, c, "sub-inicio"),
           "subagent-stop": lambda p, c: ev_subagente(p, c, "sub-fin")}


def main(argv: list[str]) -> int:
    evento = argv[0] if argv else ""
    codex = "--codex" in argv
    if evento not in EVENTOS:
        print(f"uso: conector.py <{' | '.join(EVENTOS)}> [--codex]", file=sys.stderr)
        return 0
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if not isinstance(payload, dict):
            payload = {}
    except ValueError:
        payload = {}
    subagente = payload.get("agent_id") and not evento.startswith("subagent-")
    if subagente or not payload.get("session_id"):
        print("{}")
        return 0
    try:
        salida = EVENTOS[evento](payload, codex)
    except Exception as e:                 # un hook roto nunca debe frenar la sesión
        print(f"conector: {e}", file=sys.stderr)
        salida = {}
    print(json.dumps(salida, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
