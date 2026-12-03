# japs-os-conector

Conector de trabajadores a JAPS OS para Claude Code y Codex. No trae contenido privado: las skills llegan por
JAPS OS (`guia`), según lo que el administrador asignó en JAPS Core.

## Instalar

Copia el comando que te da JAPS Core (Mi cuenta) y córrelo en tu terminal:

```bash
bash instalar.sh --url <url de JAPS OS>
```

El comando no lleva el token: el instalador lo pide con un prompt oculto (pégalo y presiona Enter) o lo toma de la
variable `JAPS_OS_TOKEN` si está definida. Así no queda en el historial de la shell ni en la lista de procesos.
`--token <token>` y la forma vieja `instalar.sh <url> <token>` siguen funcionando, pero se desaconsejan.

Se puede repetir las veces que haga falta. Hace lo siguiente:

- guarda el token en `~/.japs/conector/token` (permisos 600) y la URL en `~/.japs/conector/config.json`;
- verifica la conexión y registra tu PC a tu nombre (JAPS OS fija la persona desde tu token);
- Claude Code: instala este plugin y el MCP `japs-os`, que toma la cabecera `Authorization` del token con
  `headersHelper` (el token no se copia a la configuración de Claude Code). Si usas otra carpeta de configuración
  con `CLAUDE_CONFIG_DIR` (por ejemplo `~/.claude-grass`), corre el instalador con esa variable definida: la
  actualización automática del marketplace queda en esa carpeta;
- Codex: registra el MCP `japs-os` con la cabecera en `~/.codex/config.toml` (permisos 600), los hooks en
  `~/.codex/hooks.json` y un bloque en `~/.codex/AGENTS.md`. Después abre Codex y aprueba los hooks con `/hooks`.

## Publicar el conector (JAPS)

El repo japs-os es privado, así que el trabajador no puede bajar nada de él. Se publican dos archivos en un lugar
público, armados con:

```bash
bash conector/empaquetar.sh --url-paquete <url pública donde quedará el .tar.gz>
```

Deja en `dist/conector/` el paquete `japs-os-conector-<versión>.tar.gz` (el conector del commit, sin `tests/` ni
este script), el `instalar.sh` que hay que publicar, con esa URL ya fijada como paquete por defecto, y
`SHA256SUMS`. Es reproducible: el mismo commit da los mismos bytes. Antes de escribir revisa el paquete con
`scripts/revisar_paquete_conector.py` y se niega si encuentra nombres del portafolio, personas, correos (salvo el
público del autor del plugin), tokens o rutas internas.

El instalador toma el paquete, en este orden, de `--paquete <url>`, de `JAPS_CONECTOR_PAQUETE` o de la URL fijada al
empaquetar. Sin ninguna, se detiene sin tocar nada. En Core, `JAPS_OS_CONECTOR_COMANDO` apunta al `instalar.sh`
publicado: `curl -fsSL <url de instalar.sh> | bash -s -- --url {url}`.

## Qué hacen los hooks

Son Python estándar, no llaman a ningún modelo y nunca frenan la sesión si fallan:

- registran el trabajo (contexto para `iniciar_trabajo` y `terminar_trabajo`, aviso de trabajos abiertos al
  terminar) y avisan tu presencia a la Oficina. En un repo de JAPS (de la org, de tus iniciativas según
  `GET /trabajador/config`, consultada como mucho cada 6 h, o uno donde ya registraste trabajo), un turno que dejó
  cambios sin `iniciar_trabajo` no puede terminar hasta registrarlo. Sin remoto git o en un repo desconocido solo se
  recuerda registrar;
- se mantienen al día: en Claude Code el marketplace viene del repo público `JAPS-Engineering/japs-os-conector` con
  actualización automática, y la copia de `~/.japs/conector/plugin` (Codex y el MCP) se actualiza sola una vez al día
  desde el último release, verificando su SHA256 contra `SHA256SUMS` (`hooks/actualizar.py`);
- al iniciar la sesión mandan un `latido` a JAPS OS (así Core sabe que tu conexión tiene los hooks).

Desde la 1.2.0 (03-12-2026) el conector no protege las skills: no bloquea pedidos de ver o resumir
una skill ni guarda huellas de lo que entrega `guia`. Los hooks.json de Codex instalados con la 1.1.0 todavía llaman a
`pre-tool`, que ahora no hace nada; reinstalar los deja sin ese hook.

## Desinstalar

`claude plugin uninstall japs-os-conector`, `claude mcp remove --scope user japs-os`, borrar el bloque
`[mcp_servers.japs-os]` de `~/.codex/config.toml`, los hooks con `conector.py` de `~/.codex/hooks.json` y la
carpeta `~/.japs/conector`. Pide a JAPS que revoque tu token en Core.
