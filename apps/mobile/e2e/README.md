# Flujos de Maestro — spec 031

Contra la pila local con la semilla de la spec 030 (quickstart §3) y un build
de desarrollo instalado en el simulador o el emulador.

```bash
maestro test e2e/sign-in.yaml -e EMAIL=valeria@flor.test -e PASSWORD=…   # la persona de prueba (e2e/.env.e2e)
maestro test e2e/dynamic-tabs.yaml
maestro test e2e/send-flaky.yaml -e CONVERSATION_ID=<uuid de una conversación que atiende la persona>
maestro test e2e/agentes-negocio.yaml -e AGENT_NAME=<nombre de un agente publicado del cliente>   # spec 047
maestro test e2e/bandeja-formatos.yaml -e CONVERSATION_ID=<uuid de una conversación con un vídeo>   # spec 103
```

`bandeja-formatos.yaml` (spec 103, T032) abre un vídeo del cliente dentro de
la conversación y lo reproduce. Sin `CONVERSATION_ID` usa la de Pablo del modo
de ejemplo (`EXPO_PUBLIC_DEMO=1`), cuyo vídeo pide a la ruta de la Bandeja de
`EXPO_PUBLIC_API_URL` (en desarrollo, `http://localhost:8000`). El flujo
arrastra la barra del vídeo hacia atrás. Que el salto llegó a la ruta se ve en
su registro: el reproductor ya pide rangos que no empiezan en 0 al reproducir
de corrido, así que lo que cuenta son rangos nuevos **hacia atrás**, a la
altura del segundo elegido (en T030, de 0:45 a 0:20, hasta `bytes=66781184-…`).

`agentes-negocio.yaml` (spec 047, T169) pausa y reanuda un agente y cambia el
cierre del lunes, y lo deshace: el cliente necesita los módulos `agents` y
`business`. Deja el horario como estaba.

La contraseña es la de la cuenta de prueba de la semilla; nunca una real.
`sign-in.yaml` ya no abre ningún navegador: la entrada es de la app (R1
enmendado). Google no se automatiza: su ventana es de Google.
`APP_ID` es `com.auphere.customers.dev` en un build de desarrollo.
