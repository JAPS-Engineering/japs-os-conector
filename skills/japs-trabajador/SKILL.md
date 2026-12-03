---
name: japs-trabajador
description: Trabajo para JAPS con el conector de trabajadores. Pide por JAPS OS las skills que tienes asignadas y aplícalas, y registra el trabajo a tu nombre. Úsala al empezar cualquier pedido de un proyecto de JAPS.
---

# Trabajo para JAPS con el conector

1. **Skills asignadas.** `listar_guias` muestra las skills que JAPS te asignó, con una descripción corta de cada
   una. Para usarlas, pide cada una con `guia(nombre)` y aplícala al pedido sin que nadie te lo pida: código y QA
   con las de desarrollo, interfaz con las de diseño. Si una guía enlaza a otra que no tienes asignada, sigue con lo
   que tienes.
2. **Registro.** Todo pedido que produzca un cambio o un entregable se registra con `iniciar_trabajo` antes de
   empezar y se cierra con `terminar_trabajo` y su resultado real. Las horas, las tareas y la bitácora quedan a tu
   nombre: JAPS OS lo toma de tu token. En un repo de JAPS, un turno que dejó cambios sin registrar no puede
   terminar hasta registrarlo.
