# Bug Assessment: el resalte del lateral tapa la sección activa

- **Slug**: resalte-del-lateral-tapa-el-activo
- **Created**: 2026-12-07
- **Source**: ticket AU-3 del panel (Auphere Internal Partner, 2026-12-04 13:08 UTC, build 075687a), con captura.
- **Verdict**: valid
- **Severity**: medium

## Report

> En el sidebar los títulos de los módulos desaparecen mientras estás navegando dentro de la consola.

En la captura, en `/clients` la fila de «Clientes» es una pastilla blanca sin nombre ni icono. Con el lateral plegado (AU-2 y AU-9) falta el icono activo.

## Symptom

Tras pasar por una pantalla que no está en el lateral (Soporte, Equipo, Facturación, Notificaciones…) y volver a una que sí está, la entrada activa sale tapada por un rectángulo blanco translúcido. Lo esperado es la entrada con su nombre y su icono, y el cristal debajo.

## Reproduction

1. Abrir la consola en Clientes: el resalte está bien.
2. Ir a Equipo, desde el menú del perfil, o a Soporte: ninguna entrada del lateral está activa.
3. Volver a Clientes: la entrada sale en blanco.

Las capturas cuadran: en la de AU-1 (13:01, primer ticket) el lateral está bien; desde AU-2 (13:05), después de abrir el primer ticket, la entrada activa sale en blanco.

## Suspected Code Paths

- `apps/console/src/components/shell/sliding-lens.tsx`, `place()`:
  - sin activo, quita `data-lens-ready` y oculta la lente;
  - con activo, solo vuelve a poner la marca si `!placed`, y `placed` se quedaba en `true`.
- `apps/console/src/app/globals.css`, regla `[data-slot="lens"]` (`position: absolute; z-index: 0`): los enlaces solo pasan por encima (`position: relative; z-index: 1`) con `[data-lens-ready]`.

## Root Cause Hypothesis

Confianza alta; la reproduce la prueba nueva. Al volver a haber activo, la lente vuelve a opacidad 1, pero el contenedor ya no lleva `data-lens-ready`. Sin esa marca, los enlaces no tienen posición, y la lente, posicionada, se pinta encima: blanco al 72 % con `backdrop-filter: blur(12px)`, que borra el texto y el icono.

El mismo componente hace de resalte en las pestañas del cliente y del agente, así que el fallo también podía salir ahí.

## Proposed Remediation

Al quedarse sin activo, reiniciar `placed`: la siguiente colocación se trata como la primera. Así se pone en su sitio sin animarse desde la posición anterior y vuelve a marcar el contenedor. La prueba de regresión va en `sliding-lens.test.tsx`.
