#!/usr/bin/env bash
# Conector de trabajadores a JAPS OS para Claude Code y Codex. Idempotente: se puede correr las veces que haga falta.
#
#   bash instalar.sh --url <url de JAPS OS>
#
# El token jpt_… nunca va en el comando (quedaría en el historial de la shell y en `ps`): se lee de la variable
# JAPS_OS_TOKEN o, si no está, se pide con un prompt oculto en la terminal. Funciona también con
#   curl -fsSL <url del instalador> | bash -s -- --url <url de JAPS OS>
# Por compatibilidad se aceptan `--token <token>` y la forma vieja `instalar.sh <url> <token>` (desaconsejadas), y el
# token por stdin con "-" (echo jpt_… | bash instalar.sh --url <url> --token -).
#
# Con `curl … | bash` no hay archivos al lado del script: descarga el paquete del conector desde --paquete <url>,
# JAPS_CONECTOR_PAQUETE o PAQUETE_POR_DEFECTO (lo fija `empaquetar.sh --url-paquete` en la copia que se publica).
#
#  1. guarda el token en ~/.japs/conector/token (permisos 600) y la URL en ~/.japs/conector/config.json
#  2. copia el plugin a ~/.japs/conector/plugin (hooks sin modelos, en Python estándar)
#  3. verifica la conexión con el token y registra este PC a tu nombre (registrar_maquina)
#  4. Claude Code: marketplace japs-os-conector desde GitHub con autoUpdate (o el local si no hay red), el plugin y el MCP
#     japs-os (la cabecera sale del token, no se copia). Respeta CLAUDE_CONFIG_DIR (por defecto ~/.claude).
#  5. Codex: MCP japs-os con la cabecera Bearer en ~/.codex/config.toml (600), hooks y el bloque de AGENTS.md
set -euo pipefail
umask 077

# URL pública del paquete del conector (.tar.gz). Vacía en el repo: empaquetar.sh la escribe en la copia publicada.
PAQUETE_POR_DEFECTO="https://github.com/JAPS-Engineering/japs-os-conector/releases/download/v1.2.1/japs-os-conector-1.2.1.tar.gz"

uso() {
  echo "uso: bash instalar.sh --url <url de JAPS OS>   (copia el comando desde JAPS Core › Mi cuenta; el token se pide aparte)" >&2
}

URL=""; TOKEN_ARG=""; TOKEN_EN_COMANDO=""; PAQUETE_ARG=""; POSICIONALES=()
while [ $# -gt 0 ]; do
  case "$1" in
    --url) [ $# -ge 2 ] || { uso; exit 1; }; URL="$2"; shift 2 ;;
    --url=*) URL="${1#--url=}"; shift ;;
    --paquete) [ $# -ge 2 ] || { uso; exit 1; }; PAQUETE_ARG="$2"; shift 2 ;;
    --paquete=*) PAQUETE_ARG="${1#--paquete=}"; shift ;;
    --token) [ $# -ge 2 ] || { uso; exit 1; }; TOKEN_ARG="$2"; TOKEN_EN_COMANDO=1; shift 2 ;;
    --token=*) TOKEN_ARG="${1#--token=}"; TOKEN_EN_COMANDO=1; shift ;;
    -h|--help) uso; exit 0 ;;
    -*) [ "$1" = "-" ] || { echo "Opción desconocida: $1" >&2; uso; exit 1; }; POSICIONALES+=("$1"); shift ;;
    *) POSICIONALES+=("$1"); shift ;;
  esac
done
if [ -z "$URL" ] && [ ${#POSICIONALES[@]} -ge 1 ]; then URL="${POSICIONALES[0]}"; POSICIONALES=("${POSICIONALES[@]:1}"); fi
if [ -z "$TOKEN_ARG" ] && [ ${#POSICIONALES[@]} -ge 1 ]; then TOKEN_ARG="${POSICIONALES[0]}"; TOKEN_EN_COMANDO=1; fi
if [ -z "$URL" ]; then uso; exit 1; fi
if [ -n "$TOKEN_EN_COMANDO" ] && [ "$TOKEN_ARG" != "-" ]; then
  echo "Aviso: el token en el comando queda en el historial de la shell. Mejor usa JAPS_OS_TOKEN o el prompt oculto." >&2
fi
if [ -z "$TOKEN_ARG" ] && [ -n "${JAPS_OS_TOKEN:-}" ]; then TOKEN_ARG="$JAPS_OS_TOKEN"; fi
unset JAPS_OS_TOKEN   # que no llegue a claude, codex ni a los hooks
if [ -z "$TOKEN_ARG" ]; then
  # con `curl … | bash` la entrada estándar es el script: el token se lee de la terminal
  if { exec 3</dev/tty; } 2>/dev/null; then
    read -rs -p "Pega tu token de JAPS OS (jpt_…; no se mostrará): " TOKEN_ARG <&3 || true
    exec 3<&-
    echo >&2
  fi
  if [ -z "$TOKEN_ARG" ]; then
    echo "Falta el token: define JAPS_OS_TOKEN o corre el instalador en una terminal para que te lo pida." >&2
    exit 1
  fi
fi
case "$URL" in
  https://*|http://localhost:*|http://127.0.0.1:*) ;;
  *) echo "La URL de JAPS OS debe empezar con https://" >&2; exit 1 ;;   # sin repetirla: podría ser un token
esac

# macOS no trae `timeout`: sin él los comandos corren sin límite
if ! command -v timeout >/dev/null 2>&1; then timeout() { shift; "$@"; }; fi

# Con `curl … | bash` el script llega por stdin y no hay archivos al lado: se descarga el paquete del conector
# (un .tar.gz con el conector en cualquier nivel hasta el tercero; lo arma conector/empaquetar.sh).
ORIGEN=""
FUENTE="${BASH_SOURCE[0]:-}"
if [ -n "$FUENTE" ] && [ -f "$(dirname "$FUENTE")/hooks/instalar_piezas.py" ]; then
  ORIGEN="$(cd "$(dirname "$FUENTE")" && pwd)"
else
  PAQUETE="${PAQUETE_ARG:-${JAPS_CONECTOR_PAQUETE:-$PAQUETE_POR_DEFECTO}}"
  case "$PAQUETE" in
    https://*|file://*) ;;
    "") echo "Falta la URL del paquete del conector: pide el comando actualizado en JAPS Core." >&2; exit 1 ;;
    *) echo "La URL del paquete del conector debe empezar con https://" >&2; exit 1 ;;
  esac
  DESCARGA="$(mktemp -d "${TMPDIR:-/tmp}/japs-conector.XXXXXX")"
  trap 'rm -rf "$DESCARGA"' EXIT
  echo "── Descargando el conector"
  if ! curl -fsSL --max-time 180 "$PAQUETE" | tar -xzf - -C "$DESCARGA"; then
    echo "No pude descargar el conector desde $PAQUETE (red o URL). Pide el comando actualizado en JAPS Core." >&2
    exit 1
  fi
  PIEZA="$(find "$DESCARGA" -maxdepth 4 -type f -path '*/hooks/instalar_piezas.py' | head -n 1)"
  if [ -z "$PIEZA" ]; then
    echo "El paquete descargado no trae el conector ($PAQUETE)." >&2
    exit 1
  fi
  ORIGEN="$(cd "$(dirname "$PIEZA")/.." && pwd)"
fi
DIR="$HOME/.japs/conector"
PLUGIN="$DIR/plugin"
PIEZAS="$ORIGEN/hooks/instalar_piezas.py"
mkdir -p "$DIR"; chmod 700 "$DIR" "$HOME/.japs" 2>/dev/null || true

echo "── 1/5 Token y URL"
if [ "$TOKEN_ARG" = "-" ]; then TOKEN_ARG="$(cat)"; fi   # compatibilidad: token por stdin
printf '%s' "$TOKEN_ARG" | python3 "$PIEZAS" token "$DIR"
unset TOKEN_ARG
python3 "$PIEZAS" config "$DIR" "$URL"
echo "✓ token guardado en $DIR/token (solo tú puedes leerlo)"

echo "── 2/5 Plugin"
if [ "$ORIGEN" != "$PLUGIN" ]; then
  NUEVO="$DIR/plugin.nuevo"
  rm -rf "$NUEVO"; mkdir -p "$NUEVO"
  (cd "$ORIGEN" && tar --exclude=./tests --exclude='__pycache__' -cf - .) | (cd "$NUEVO" && tar -xf -)
  if [ -d "$PLUGIN" ]; then rm -rf "$DIR/plugin.viejo"; mv "$PLUGIN" "$DIR/plugin.viejo"; fi
  mv "$NUEVO" "$PLUGIN"; rm -rf "$DIR/plugin.viejo"
fi
echo "✓ plugin en $PLUGIN"

echo "── 3/5 Conexión"
set +e
timeout 40 python3 "$PLUGIN/hooks/cliente_mcp.py" verificar; ESTADO=$?
set -e
if [ "$ESTADO" = 2 ]; then
  echo "El token no funciona: pide uno nuevo en JAPS Core y vuelve a correr este comando." >&2
  exit 2
fi
pendiente=()
if [ "$ESTADO" = 0 ]; then
  timeout 40 python3 "$PLUGIN/hooks/cliente_mcp.py" registrar-maquina \
    || pendiente+=("Registro del PC: tu primera sesión lo hará sola (registrar_maquina)")
else
  pendiente+=("Conexión: no pude verificarla ahora (red o servidor); repite este comando cuando tengas red")
fi

echo "── 4/5 Claude Code"
if command -v claude >/dev/null 2>&1; then
  # Marketplace desde el repo público de GitHub, con autoUpdate (como el plugin de los socios). Si GitHub no responde,
  # el local en ~/.japs/conector/plugin; una instalación posterior con red lo cambia por el de GitHub.
  # Claude Code guarda su configuración en $CLAUDE_CONFIG_DIR si está definida (p. ej. ~/.claude-grass), o en ~/.claude
  MARKETPLACES="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/known_marketplaces.json"
  MARKET_ORIGEN="$(python3 "$PIEZAS" marketplace-origen "$MARKETPLACES" 2>/dev/null || echo ninguno)"
  MARKET=""
  if [ "$MARKET_ORIGEN" = "github" ] && timeout 120 claude plugin marketplace update japs-os-conector >/dev/null 2>&1; then
    MARKET="github"
  else
    if [ "$MARKET_ORIGEN" = "local" ]; then
      timeout 60 claude plugin marketplace remove japs-os-conector >/dev/null 2>&1 || true
    fi
    if timeout 120 claude plugin marketplace add JAPS-Engineering/japs-os-conector >/dev/null 2>&1; then
      MARKET="github"
    elif [ "$MARKET_ORIGEN" = "github" ]; then
      MARKET="github"   # ya estaba el de GitHub y solo falló la actualización: se conserva
    else
      timeout 120 claude plugin marketplace add "$PLUGIN" >/dev/null 2>&1 \
        || timeout 120 claude plugin marketplace update japs-os-conector >/dev/null 2>&1 || true
      MARKET="local"
      pendiente+=("Claude Code: GitHub no respondió; quedó el plugin local (repite este comando con red para la actualización automática)")
    fi
  fi
  timeout 120 claude plugin install japs-os-conector@japs-os-conector >/dev/null 2>&1 || true
  if [ "$MARKET" = "github" ]; then python3 "$PIEZAS" marketplace "$MARKETPLACES" || true; fi
  timeout 120 claude plugin update japs-os-conector@japs-os-conector >/dev/null 2>&1 || true
  timeout 60 claude mcp remove --scope user japs-os >/dev/null 2>&1 || true
  if timeout 60 claude mcp add-json --scope user japs-os "$(python3 "$PIEZAS" claude-mcp "$DIR")" >/dev/null; then
    echo "✓ plugin japs-os-conector y MCP japs-os en Claude Code"
  else
    pendiente+=("Claude Code: no pude registrar el MCP japs-os (actualiza Claude Code y repite)")
  fi
else
  echo "Claude Code no está instalado: lo omito"
fi

echo "── 5/5 Codex"
if command -v codex >/dev/null 2>&1 || [ -d "$HOME/.codex" ]; then
  mkdir -p "$HOME/.codex"
  python3 "$PIEZAS" codex-mcp "$HOME/.codex/config.toml" "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["mcp_url"])' "$DIR/config.json")" "$DIR"
  python3 "$PIEZAS" hooks "$HOME/.codex/hooks.json" "$PLUGIN/codex/hooks.json"
  python3 "$PIEZAS" bloque "$HOME/.codex/AGENTS.md" "$PLUGIN/codex/AGENTS.snippet.md"
  echo "✓ MCP, hooks y AGENTS.md de Codex"
  pendiente+=("Codex: ábrelo, escribe /hooks y aprueba los hooks de JAPS OS (una sola vez)")
else
  echo "Codex no está instalado: lo omito"
fi

echo
echo "════ Listo."
if [ ${#pendiente[@]} -gt 0 ]; then for p in "${pendiente[@]}"; do echo "  • $p"; done; fi
echo "  • Abre una sesión nueva de Claude Code o Codex: tu trabajo de JAPS queda registrado a tu nombre y aparece en la Oficina."
