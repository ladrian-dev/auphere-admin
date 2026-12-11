# Auphere Customers — spec viva

> Qué existe hoy de la app del teléfono para las personas de cliente: el código
> en `apps/mobile`, lo que la API añade para ella en `apps/api` y el reparto de
> avisos en `apps/worker`. Nace con la spec
> [031](../specs/031-auphere-customers-movil/spec.md); su porqué está en
> `kb/Auphere/nexus/decisions/ADR-042-la-consola-lite-en-el-telefono.md`. Se
> actualiza en el mismo commit que cambia lo que describe (constitución §IX).

## Qué es

La Consola Lite ([consola-lite.md](consola-lite.md)) en iOS y Android, para la
misma persona y con la misma cuenta. Cuatro módulos —Inicio (el Panel),
Bandeja, Reservas (spec [044](../specs/044-la-app-con-reservas/spec.md)) y
Consumo—, las pestañas que el cliente tenga y en el orden de la web, y avisos
normales de lo que necesita a una persona. Desde la 1.2.0 (spec
[047](../specs/047-la-fabrica-de-agentes/spec.md), requisito 50), además
«Corregir esta respuesta» en la conversación. La 1.2.0 trajo también
**Agentes** y **Negocio**, que la spec
[056](../specs/056-correcciones-levantamiento-qa/spec.md) (requisito 2) quitó:
son solo del partner; ver [más abajo](#agentes-negocio-y-correcciones-spec-047). Convive con la consola web, que no
cambia: la app no tiene ninguna regla de negocio propia, lee las mismas rutas
`/console/lite/*`.

Lo que **no** hace: comprar o recargar saldo (decisión del owner, 2026-10-22),
mover o editar una reserva (044), responder desde el aviso, plantillas de WhatsApp fuera de la ventana de 24 h, deslizar
para actuar sobre una conversación (todo está en su menú) y el enlace universal
para entrar (solo esquema propio). Tampoco crear, archivar o publicar agentes,
cambiar sus instrucciones o su calidad, conectar canales o integraciones ni
tocar la bolsa (047, 50.3): la app lo dice, no lo ofrece.

## Arquitectura

- **Expo SDK 58** (React Native 0.88, React 19.3), sin código nativo propio:
  todo son módulos de Expo y de Software Mansion. Licencias en
  [research.md §Licencias](../specs/031-auphere-customers-movil/research.md#licencias-de-lo-que-entra-constitución-viii)
  y, para `expo-glass-effect` (~58.0.4, MIT, el vidrio de iOS 26), en la
  [research de la spec 042](../specs/042-liquid-glass-en-la-app/research.md#licencias-de-lo-que-entra-constitución-viii).
- **Su propio workspace de pnpm** (`apps/mobile/pnpm-workspace.yaml`, su
  lockfile y `pnpm@10.15.0`): Expo fija React 19.3 y la consola 19.2, y dos
  Reacts en un árbol rompen en ejecución. Nunca se añade `apps/mobile` al
  workspace raíz ni se usa `workspace:*` desde la app.
  Los parches a dependencias publicadas viven en `apps/mobile/patches/` y se
  declaran, con su porqué, en `pnpm-workspace.yaml`. Hoy hay uno:
  `expo-symbols`, que en Android dejaba al texto del sistema agrandar el icono
  hasta recortarlo. Se retira cuando una versión publicada lo arregle.
- **Rutas** (`src/app`, expo-router):
  - `_layout.tsx` monta los proveedores y decide qué pantallas existen según la
    sesión con `Stack.Protected`: la de actualizar (R13), la app, o la entrada.
    Cambiar de estado lleva a `index.tsx`, que manda a cada uno a su sitio.
  - `(app)/_layout.tsx` son las **pestañas nativas** (`expo-router/native-tabs`)
    construidas con `GET /console/lite/me` → `nav`. Se declaran los tres
    módulos que la app sabe pintar y los que el cliente no tiene van `hidden`
    (las pestañas nativas no se pueden añadir en caliente). Si `nav` cambia, la
    barra se vuelve a montar a propósito (`key`) y la persona cae en el primer
    módulo. Con un módulo no hay barra. Un módulo desconocido se ignora.
    Las etiquetas de la barra van a 10 pt en iOS, como las de Apple
    (`tabLabelStyle`, spec 044 D13): dejadas al tamaño del texto del teléfono
    crecían y se recortaban (042 H25).
    La barra **no se encoge** al desplazar (`TAB_BAR_MINIMIZE = "never"`,
    spec 042, H22): encogida, iOS 26 esconde la insignia de la Bandeja.
    **En Android** (spec 087, owner 2026-11-30: «tal cual el diseño de la
    Demo») las pestañas son las de JS de expo-router (`expo-router/js-tabs`)
    con la barra propia `CapsuleTabs` (`ui/capsule-tabs.tsx`): la cápsula
    flotante de la demo, cada pestaña con su icono y su nombre, la lente (`lens`)
    que se desliza en 240 ms (quieta con «Reducir movimiento») y la insignia de
    la Bandeja. Sin botón de búsqueda: está en la cabecera de la Bandeja
    (owner, 2026-12-01). Opaca, con filo y sombra: sin desenfoque
    (069, R4.3). Así la barra deja de tomar los colores dinámicos del sistema.
  - Cada pestaña es una pila nativa (título grande en iOS, cabecera propia en
    Android) con Ajustes a la derecha. En iOS 26 la cabecera es la del sistema,
    **sin fondo propio**: pintarle uno apaga el vidrio y deja el título grande
    invisible (spec 042, D1 y H14); antes de iOS 26 y en Android lleva el fondo
    de siempre (`useHeaderOptions`, decidido con `isLiquidGlassAvailable()`).
    El botón de Ajustes es un elemento de barra nativo en iOS
    (`SettingsToolbar`, `Stack.Toolbar`) y un `headerRight` en Android, dentro
    de `HeaderGroup` (`ui/header-group.tsx`): un círculo con un botón o una
    cápsula con varios, como en la demo (spec 087, R6). En Reservas, Android
    lleva en esa cápsula «Nueva reserva», «⋯» y Ajustes, como iOS; el único
    botón flotante que queda es el pequeño de la llegada sin reserva (R2). La
    Bandeja lleva la búsqueda nativa en la cabecera, con la colocación que
    elija el sistema; en Android, el icono, el texto y la pista de la búsqueda
    salen del tema (`headerIconColor`, `textColor`, `hintTextColor`): sin eso
    Android los pinta con sus grises y en oscuro la lupa no se ve (H23). En iOS el tamaño del título grande sale de la tabla de
    Dynamic Type de Apple (`headerSize`, en `type.ts`): en cuanto se le pone
    un color, react-native-screens lo pinta con una fuente fija y dejaría de
    crecer con el texto del teléfono (H8). El título normal de la barra se
    queda fijo, como el de Apple: la barra no crece. En Android sí crece
    (los títulos de barra van en sp); el de la conversación (`ConversationTitle`)
    tiene un tope de 1,3, lo que cabe en la barra de 64 dp con sus dos líneas
    (H24). Con «Aumentar contraste» iOS 26
    vuelve opacos los botones de vidrio de la barra siguiendo el esquema
    (disco claro en claro, oscuro en oscuro) y el tinte `primaryText` sigue
    leyéndose en los dos (spec 042, `evidence/a11y.md`).
  - **Los ajustes de apariencia se leen en vivo** (`useSystemAppearance`):
    «Reducir transparencia», «Aumentar contraste» (o el contraste alto de
    Android) y «Reducir movimiento». `FloatingSurface` es la única superficie
    de vidrio propia (`expo-glass-effect`, MIT): flota en iOS 26 y, sin vidrio
    o con «Reducir transparencia», se presenta anclada y opaca, como el pie de
    la 031. Nunca lleva `opacity`; nunca va vidrio dentro de vidrio.
  - La **conversación** (`conversacion/[id]`) y su contacto (una hoja,
    `formSheet`) se abren **por encima de las pestañas**, en la pila raíz,
    como en cualquier app de mensajes: el cuadro de escribir es dueño del
    borde de abajo. El menú de la conversación es el de la barra del sistema
    en iOS (`ConversationToolbar`, `Stack.Toolbar.Menu`, con «Devolver al
    agente» la primera) y la hoja de acciones de siempre en Android; la lista
    de acciones es una sola (`conversationMenu`). El hilo es un `FlatList`
    invertido envuelto en el `ScrollViewMarker` de react-native-screens
    (`ContentScroll`; en Android, una vista normal) con los efectos de borde
    de iOS 26 ocultos y, con la cabecera de vidrio, empieza bajo ella: con la
    lista invertida, el efecto del sistema atenuaba el hilo entero (spec 042,
    H20, research D4). El relleno que deja sitio al pie es un separador en
    estado de React animado con `LayoutAnimation`, nunca una propiedad de
    layout animada por Reanimated dentro de la lista. No ocultar la barra desde
    dentro de una pestaña: con expo-router 58 eso entra en un bucle de foco
    («Maximum update depth»). La pila raíz ancla `index`, así que un enlace
    abierto con la app cerrada deja algo debajo y «atrás» no saca de la app.
  - **Las dos hojas** salen de `useSheetOptions` (spec 042, R1.7): el contacto
    y, en iOS, también Ajustes son `formSheet` con paradas en `[0.6, 1]` y
    asa; en Android el contacto es una hoja inferior con las esquinas de la
    app y Ajustes, una pantalla. Con Liquid Glass el contenedor de la hoja no
    pinta fondo (se ve el material del sistema y su cabecera es transparente,
    así que el `ScrollView` lleva `contentInsetAdjustmentBehavior="automatic"`);
    sin vidrio, el fondo de siempre. `glassAvailable()` (`src/theme/glass.ts`)
    es la única pregunta de «¿hay vidrio?»; lo que la persona pidió en
    accesibilidad se lee aparte, en vivo.
  - **Formas y tacto** (spec 042, R7, D12): botones y chips en cápsula
    (`radius.full`); tarjetas y grupos con `CARD_RADIUS` y lo que va dentro
    con esquinas concéntricas (`concentric`). La pulsación es la de cada
    plataforma: en iOS el control se encoge a 0,97 en `durations.fast` y su
    fondo pasa al tono de pulsación; en Android, la ondulación de Material.
    Nunca una bajada de opacidad: sobre vidrio un control translúcido deja de
    leerse como control. `disabled` baja el contraste del contenido y apaga el
    relleno; `busy` conserva tamaño y tonos. La tipografía (`src/theme/type.ts`)
    son los estilos de texto del sistema en iOS (cuerpo 17/22, título 22,
    título grande 34, cifras 28 tabulares) y los tokens de la consola en
    Android; sin `letterSpacing`. En iOS cada estilo deja de crecer donde lo
    hace la tabla de Apple (`maxScale`, como `maxFontSizeMultiplier`): con el
    texto al máximo un título de 22 pt escalado linealmente pasaría de los 60
    pt del título grande.
- **Datos**: `openapi-fetch` tipado con `src/api/schema.gen.ts` y React Query
  en memoria (nada de los clientes finales en disco). Al volver al primer plano
  se relee lo visible; sin red se lee lo último marcado como no actualizado y
  no se ofrece nada que escriba. Lo que cambia la Bandeja se invalida junto
  (`invalidateInbox`: listas, recuentos e Inicio), porque «Necesita tu
  atención» es el mismo número que la insignia. Consumo lee primero la serie
  de 90 días, que contiene a las de 7 y 30, y solo ofrece elegir periodo
  cuando hay algo que pintar (spec 042, R9.2).
- **Tiempo real**: SSE propia sobre `expo/fetch` y `eventsource-parser`, solo
  en primer plano. Los eventos dicen qué cambió y la app lo relee. «Reconectando…»
  aparece tras 3 s sin línea; al recuperarla se relee la Bandeja entera (la API
  no numera eventos, así que no hay `Last-Event-ID`). La API corta la línea de
  un teléfono cada 5 minutos para que la reconexión vuelva a pasar por la
  puerta (R7.2); la app reconecta en 1 s, sin que se vea. Un 403 en la línea
  cierra la sesión con su motivo, como en cualquier otra ruta, y no se
  reintenta.
- **Movimiento** (D24): duraciones de los tokens, ninguna por encima de 300 ms,
  sin rebotes y una sola coreografía: «Tomar el control» (sale la tarjeta,
  entra el cuadro, vibración de éxito y el cursor en el cuadro). Con
  «Reducir movimiento» todo pasa a fundidos, y el ajuste se sigue en vivo, no
  solo al arrancar: a Reanimated se le dice `ReduceMotion.Never` siempre,
  porque el fundido *es* la alternativa y `Always` lo saltaría (spec 042,
  D5). Lo único que va en bucle es el punto de «Reconectando», que se queda
  quieto con movimiento reducido.

## Entrar y quedarse dentro

Contrato completo en
[phone-auth.md](../specs/031-auphere-customers-movil/contracts/phone-auth.md).

**La app tiene su propia entrada** (R1 enmendado el 2026-10-20, research D2b):
correo y contraseña, o Google. **Nada pasa por la consola de partners**; los
partners tendrán su propia app. Todo vive en `api/app_public.py`.

1. **Con contraseña:** la pantalla «Entrar» (`src/app/sign-in.tsx`) manda correo
   y contraseña a `POST /app/sign-in/password`. La API los comprueba con
   `console_identity.authenticate` (el hash, el bloqueo tras diez fallos y la
   regla de la web) y un límite por correo. La contraseña no se guarda; los
   campos llevan el autocompletado del sistema. Errores en la raíz:
   `invalid_credentials` (igual para correo desconocido, contraseña mala o
   cuenta bloqueada), `not_a_client`, `no_access`, `rate_limited`.
2. **Con Google:** la app genera PKCE S256 y un `state`, y abre en la **ventana
   segura del sistema** `https://<api>/app/sign-in/google?state&code_challenge`.
   La API hace el flujo web de Google (su propio PKCE, `select_account`), y a
   la vuelta (`/app/sign-in/google/callback`) exige que el correo verificado de
   Google sea **el de la membresía** de la persona en el cliente, aunque el
   `sub` ya esté vinculado. Si vale, emite un código de un uso
   (`session_codes`, `purpose=client_phone`) atado al reto de la app y vuelve a
   `auphere-customers://auth/callback?code&state`; si no, vuelve con `error`
   (`google_account_mismatch`, `email_not_verified`, `not_a_client`,
   `no_access`, `cancelled`, `failed`). La app canjea en
   `POST /app/sign-in/google`. Sin Google configurado en la API,
   `GET /app/config` dice `sign_in.google: false` y la app no enseña el botón.
3. «¿Olvidaste tu contraseña?» llama a `POST /app/password-reset`, el mismo
   servicio que la web (misma respuesta exista o no la cuenta). El enlace del
   correo abre la página de la web para crear la contraseña.
4. Las dos puertas acaban igual: la API crea el teléfono y la app guarda **dos credenciales**
   en el almacén seguro (`keychainService: "auphere-customers"`,
   `WHEN_UNLOCKED_THIS_DEVICE_ONLY`): el acceso (JWT HS256 de 1 h con
   `svc: "customers_phone"`, firmado con `customers_app_token_secret`) y la
   renovación (opaca, rota en cada uso, vale 60 s la anterior, caduca a los 90
   días sin uso).
5. Cada petición lleva `Authorization`, `X-App-Platform` y `X-App-Version`. La
   API la resuelve con `require_client_principal`, que por el algoritmo del
   token distingue la rama del teléfono y acaba en **el mismo**
   `ClientPrincipal` que la web: ninguna ruta lite cambió su autorización.
   Cada petición vuelve a leer la fila del teléfono, así que un teléfono
   cerrado deja de leer en la siguiente.
6. Un 401 renueva **una sola vez** aunque haya varias peticiones a la vez
   (`src/api/client.ts`). Un `phone_closed` en cualquier respuesta vacía el
   almacén y vuelve a «Entrar» diciendo por qué; un `app_update_required`
   lleva a la pantalla de actualizar.

Una reinstalación no despierta con la sesión de antes: el primer arranque, sin
el marcador de `Paths.document`, vacía el almacén y crea un `install_id` nuevo.

**Cerrar un teléfono**: la persona desde la app (`DELETE /phones/current`) o
desde la consola web («Tus teléfonos», `/account/phones`); Auphere desde el
admin (Acceso → persona → Teléfonos). Además, cierran todos los teléfonos de
una persona o un cliente: quitar a la persona, apagar el acceso del cliente y
restablecer la contraseña. Barrido en
`tests/isolation/test_phone_revocation.py`.

**Versión mínima**: `customers_app_min_version_{ios,android}` y su razón en la
configuración de la API, servidas en `GET /app/config`. La app la consulta al
arrancar y al volver al primer plano; subirla no exige publicar nada.

## El camino de los avisos

Contrato en [push.md](../specs/031-auphere-customers-movil/contracts/push.md).

1. **El hecho escribe un evento** en `client_push_events`, en su misma
   transacción: un escalado (`inbox_lifecycle.mark_waiting`), un mensaje en
   una conversación que atiende una persona (despachador del worker) o un aviso
   de saldo (`wallet_alerts`). Si el hecho se deshace, no hay aviso.
2. **El worker** (`push-dispatcher`, familia egress) despierta con
   `pg_notify('nexus_push')` y barre cada 30 s. `push_fanout.claim` calcula los
   destinatarios **al repartir** (teléfono activo, persona con acceso, tipo
   encendido, destino registrado), comprueba que el hecho sigue siendo verdad y
   compone el título y el texto en el idioma del teléfono. «Persona con
   acceso» es **la misma regla** que cada petición del teléfono
   (`open_client` en `core/client_auth.py`): un cliente archivado, un partner
   suspendido o un acceso apagado no reciben ni lo que estaba pendiente.
3. **Lo mínimo viaja**: el nombre del contacto (o «Un contacto» si su nombre
   es un número), el motivo del agente o el principio del mensaje recortado a
   100 caracteres con los teléfonos tapados, y el estado del saldo. Nunca
   números, mensajes completos, archivos ni notas
   (`tests/isolation/test_push_payload_no_customer_content.py`).
4. **Se envía** a APNs (HTTP/2, token ES256) o FCM (HTTP v1, aserción RS256),
   sin relevo de terceros. Lo transitorio se reintenta (15 s·2^(n-1), cinco
   veces); un destino dado de baja se quita del teléfono.
5. **En el teléfono**: canales de Android `waiting_v1`, `messages_v1`,
   `balance_v1` (y `reservations_v1` y `agents_v1`, de las specs 044 y 047), todos privados en la pantalla bloqueada; categorías de iOS sin
   acciones y con texto neutro para las previsualizaciones ocultas; «espera a
   una persona» va como `time-sensitive`. El aviso de la conversación abierta no
   se muestra. Tocarlo abre la conversación, Consumo, una reserva o un agente
   (spec 047), con la app abierta o cerrada. La placa del icono es lo que espera a una persona.

El permiso se pide después de una pantalla propia que explica los tres tipos y
deja decir «Ahora no»; Ajustes tiene un interruptor por tipo para ese teléfono
y, con el permiso negado, lo dice y lleva a los ajustes del teléfono.

## Lo compartido entra generado

| Generador | De | A | `--check` |
|---|---|---|---|
| `apps/api/scripts/export_openapi.py` | la API (solo `/console/lite` y `/app`) | `apps/mobile/src/api/openapi.json` | tubería `test-api` |
| `scripts/gen-schema.mts` | `openapi.json` | `src/api/schema.gen.ts` | `pnpm gen:check` |
| `scripts/gen-tokens.mts` | `packages/ui/src/styles/tokens.css` (OKLCH) | `src/theme/tokens.gen.ts` (hex sRGB, claro y oscuro) | `pnpm gen:check` |
| `scripts/gen-i18n.mts` | `apps/console/src/i18n` (prefijos `inbox.`, `lite.`, `ui.`, los del Panel y, desde la 047, los estados del agente y del canal, la pausa y las secciones de Negocio: `clients.v2.agent.`, `clients.v2.pause.`, `builder.channel.state.`, `builder.life.pause.`, `business.{hours,special,services,locations,history,prov,section}.`, `panel.bag.*`) | `src/i18n/lite.gen.ts` | `pnpm gen:check` |

Las palabras propias de la app (pestañas, entrar, Ajustes, avisos) están en
`src/i18n/app.{es,en}.ts`. Una regla de ESLint prohíbe escribir un hex en la
app: el color sale de `useTheme().colors`. Los iconos son de cada plataforma
(SF Symbols en iOS, Material Symbols en Android) y sus nombres se comprueban al
compilar. El icono y la marca salen del `BrandMark` de `@nexus/ui`.

## Verificar

```bash
./scripts/verify.sh mobile   # instalación con lockfile, tsc, eslint, jest, generados y contrato OpenAPI
```

La tubería tiene el trabajo `test-mobile` (lo mismo con `pnpm verify`) y el
paso del contrato OpenAPI en `test-api`. Lo que solo se ve en un teléfono —el
aviso real, la pantalla bloqueada, VoiceOver y TalkBack— tiene su lista en
`specs/031-auphere-customers-movil/evidence/`.

## Builds, tiendas y actualizaciones

- **Perfiles** (`apps/mobile/eas.json`): `development` (cliente de desarrollo,
  `com.auphere.customers.dev`, contra la pila local), `preview` (instalación
  interna contra staging), `staging` (build de tienda contra staging, para
  TestFlight y las pruebas internas de Play) y `production`. Solo
  `development` cambia el identificador; los demás son la misma app. Cada uno
  tiene su canal de `expo-updates` y sus `EXPO_PUBLIC_API_URL` y
  `EXPO_PUBLIC_CONSOLE_URL`. Fuera de producción, Ajustes enseña el entorno
  junto a la versión («Versión 1.0.0 · staging»).
- **En local**: `pnpm --dir apps/mobile android` o `ios` (necesita Xcode 26.4
  o posterior para el SDK 58). Sin variables, un build de desarrollo habla con
  la máquina donde se compiló (`10.0.2.2` en el emulador de Android).
- **El simulador de iOS sin compilar en local** (spec 042, D16): el perfil
  `development-simulator` es el de desarrollo con `ios.simulator: true`. Se
  compila en la nube con la imagen del SDK 58 (Xcode 27, que trae Liquid
  Glass) y el `.app` se instala en el simulador local con
  `xcrun simctl install booted <ruta>`. Es la forma de ver iOS 26 cuando la
  máquina no puede compilar para iOS. El simulador de referencia es «13 26»
  (iPhone 13, iOS 26.0.1); en Android, la imagen del Pixel 9 (API 36) con
  8 GB de datos (el build de desarrollo no cabe en los 6 GB por defecto). En
  un build de desarrollo, apagar el botón
  flotante del dev client (menú → «Tools button») antes de capturar, porque
  tapa el botón de Ajustes.
- **En la nube**: el proyecto de EAS `@lmatos/auphere-customers` (creado con
  `eas init` el 2026-10-20). Su ID y su dueño están fijados en
  `app.config.ts` porque no son secretos; `EAS_PROJECT_ID` y `EAS_OWNER` los
  sustituyen si el proyecto cambia de cuenta. Firebase entra como variable de
  archivo de EAS (`GOOGLE_SERVICES_JSON`). La firma de iOS es del equipo de
  Apple que se elija en el primer build, no de la cuenta de Expo.
- **Actualizaciones por aire** (D19): **solo arreglos**. `runtimeVersion`
  sigue la versión de la app, así que algo que cambie lo nativo exige versión
  nueva en las tiendas. Nunca se publica por aire algo que cambie qué datos se
  piden o se muestran.
  - **Excepción: la 091 (2026-12-04), por decisión de Luis.**
    - **Qué llevó:** las horas en el reloj del negocio, más los dos avisos y
      «Sin avisos de noche» en los ajustes de Reservas.
    - **Dónde:** rama `production`, runtime 1.3.1, grupo
      `60672f68-c6da-4f9a-9a6e-fc41ef7a61fa`, desde main `1d99e985`. Es la
      primera OTA del proyecto.
    - **Por qué cabía por aire:** entre el build de la 1.3.1 (`c0afb692`) y main
      solo cambia JavaScript. En `package.json` solo cambia el script `gen`.
      No hay dependencias, plugins, parches, assets ni permisos nuevos.
    - **Cómo se publicó:**
      - Primero `expo export` desde un worktree sin `.env*`, con
        `APP_VARIANT=production` y las dos `EXPO_PUBLIC_*` de producción
        explícitas.
      - Se revisó el bundle: apunta a `api.auphere.com` y lleva los textos de
        la 091.
      - Después `eas update --skip-bundler --input-dir` con ese mismo
        directorio.
    - **A quién llega:** solo a la 1.3.1. La 1.3.0 se queda como está. El
      teléfono descarga la OTA al abrir la app y la aplica al volver a abrirla.
    - **Marcha atrás:**
      `eas update:roll-back-to-embedded --branch production --runtime-version 1.3.1 -p all`.

## Probar en staging con TestFlight y Play

Lo que hace falta, en orden, para que alguien pruebe la app contra staging.
Ningún valor secreto va en este repositorio: los secretos se crean en AWS con
`./infra/scripts/add_app_secret_keys.sh`, que no imprime valores.

**1. Antes de fusionar la spec 031 en `develop`** (dueño):

- Crear `NEXUS_CUSTOMERS_APP_TOKEN_SECRET` (por ejemplo `openssl rand -base64 48`)
  en el secreto de **staging y de prod**:
  `AWS_PROFILE=nexus ./infra/scripts/add_app_secret_keys.sh staging NEXUS_CUSTOMERS_APP_TOKEN_SECRET`
  (y lo mismo con `prod`). Luego `terraform apply` del workspace `staging`
  (`infra/terraform/20-services`, con `-var-file=staging.tfvars`). La tubería
  **no aplica Terraform**: solo reinicia los servicios con la imagen nueva.
- En el cliente OAuth de Google de staging (el de la consola), añadir el URI de
  redirección autorizado `https://api.staging.auphere.com/app/sign-in/google/callback`.
  Sin él, «Continuar con Google» vuelve con error; correo y contraseña
  funcionan igual.
- En Cloudflare, una regla de ritmo por IP para `/app/sign-in/*` y
  `/app/password-reset` de `api.staging.auphere.com`, y la misma en
  `api.auphere.com` **antes de abrir la app a más personas**. La API limita
  por correo y bloquea la cuenta tras diez fallos; el límite por IP es del
  borde.

**2. Fusionar en `develop`.** Con `ci` en verde, `deploy-staging` corre las
migraciones 0165–0169 y reinicia los servicios (el worker ya lleva
`push-dispatcher`). Comprobación: `GET https://api.staging.auphere.com/app/config`
devuelve `sign_in`.

**3. Una persona de prueba** (dueño, en el admin de staging): un cliente con
WhatsApp conectado a un número de prueba → Acceso → encender la Consola lite
con sus módulos → invitar a la persona con un correo que controles. Acepta la
invitación desde el correo (`console.staging.auphere.com`) y crea su
contraseña. Con esa cuenta se entra en la app.

**4. La app** (dueño):

- El proyecto de EAS ya existe (`@lmatos/auphere-customers`) y está en
  `app.config.ts`: no hay variables que definir.
- **iOS:** la ficha de App Store Connect con `com.auphere.customers` (equipo de
  FACELAD; EAS crea el App ID y los certificados en el primer build; su id en
  App Store Connect, `6825002452`, está en el `submit` de `eas.json`). Después
  `eas build -p ios --profile staging --auto-submit`, que lo sube a TestFlight
  al terminar. Los probadores internos de TestFlight la tienen en cuanto Apple
  procesa el build; los externos pasan antes la revisión beta.
- **Android:** la app en Play Console (`com.auphere.customers`) y, en Firebase,
  una app Android con ese paquete: su `google-services.json` va como variable
  de archivo de EAS `GOOGLE_SERVICES_JSON`. Después
  `eas build -p android --profile staging`. **El primer AAB se sube a mano** a
  la pista de pruebas internas en Play Console; los siguientes, con
  `eas submit -p android --profile staging` y la cuenta de servicio de Play en
  EAS.

**5. Avisos push** (opcional para la primera prueba; sin ellos la app funciona
y el worker lo registra):

- Una clave APNs (`.p8`) del equipo de FACELAD y la cuenta de servicio de
  Firebase. Crear en el secreto de staging `NEXUS_APNS_KEY_ID`,
  `NEXUS_APNS_TEAM_ID`, `NEXUS_APNS_KEY_PEM`, `NEXUS_FCM_PROJECT_ID` y
  `NEXUS_FCM_SERVICE_ACCOUNT_JSON`; descomentar `push_secret_keys` en
  `staging.tfvars` y `terraform apply` de staging. Los builds de TestFlight y
  de tienda usan APNs de producción; la app se lo dice a la API sola.

**6. Qué probar:** el recorrido de
[quickstart.md](../specs/031-auphere-customers-movil/quickstart.md):

- entrar con contraseña y con Google (también con otra cuenta de Google, que
  tiene que rechazarse);
- «¿Olvidaste tu contraseña?» (llega el correo y el enlace abre la web);
- Inicio y Consumo contra la consola web;
- tomar el control y contestar por WhatsApp al número de prueba;
- un aviso con la app cerrada;
- cerrar el teléfono desde «Tus teléfonos» y desde el admin;
- oscuro y texto grande.

**Antes de producción:** lo mismo con `prod` (el secreto, el
`terraform apply` y el URI de Google) **antes** de fusionar en `main`. Sin
`NEXUS_CUSTOMERS_APP_TOKEN_SECRET`, la API de producción **no arranca**. Y
decidir lo de «Iniciar sesión con Apple» (guía 4.8, en la spec).

## Migrar de FACELAD a Auphere

Cuando la app pase a la cuenta de desarrollador de Auphere:

- cambian el Team ID, el App ID y la clave de APNs (`apns_key_id`,
  `apns_team_id`, `apns_key_pem` en la API) y la cuenta de Expo
  (`EAS_OWNER`, `EAS_PROJECT_ID`);
- el llavero de iOS queda ligado al Team anterior: **todas las personas vuelven
  a entrar una vez**. Al entrar, el teléfono conserva su `install_id` y su fila
  anterior se cierra (`signed_out`); la de quien no vuelva a abrir la app se
  cierra con `abandoned` en su primer intento tras 90 días;
- si para entonces existe el enlace universal (T041), el AASA de la consola
  cambia de Team ID.

## Dónde está cada cosa

- API: `core/phone_credential.py`, `core/client_auth.py` (rama del teléfono),
  `services/client_phones.py`, `services/session_codes.py` (propósito
  `client_phone`), `services/push_{events,texts,payloads,fanout}.py`,
  `api/app_public.py`, `api/console/lite/phones.py`, migraciones 0165–0169.
- Worker: `push/{apns,fcm,dispatcher}.py`, `push-dispatcher` en `bootstrap.py`.
- Consola: `app/(console)/account/phones` («Tus teléfonos»). La entrada de la
  app no pasa por ella.
- Admin: `tenants/[id]/access/phones-list.tsx`.
- App: `apps/mobile/src/{app,api,auth,features,push,motion,theme,ui,i18n}`.

## Reservas (spec 044)

La pestaña del módulo `reservas`, en el modo que diga la API (`/me.reservas.mode`:
Servicios o Aforo; lo elige el admin y el teléfono no lo cambia). Contrato:
[`specs/043-reservas/contracts/lite-api.md`](../specs/043-reservas/contracts/lite-api.md)
(rutas `/console/lite/reservas/*`, congelado el 2026-10-22).

- **Un adaptador** (`src/api/reservas.ts`) entre el contrato y el modelo de las
  pantallas ([data-model.md](../specs/044-la-app-con-reservas/data-model.md)).
  Las rutas van por `authedFetch` (la misma credencial y la misma renovación),
  y en un build de desarrollo con `EXPO_PUBLIC_DEMO=1` las sirve el negocio de
  ejemplo (`src/api/demo/`, spec 069). Cada acción manda la `version` de la reserva
  en `If-Match`; un 412 `stale` se dice en una frase y se relee.
- **La hora es la del negocio** (D3): fechas y horas de pared de su zona
  (`settings.timezone`); «ahora» es el reloj del teléfono en esa zona.
  Las horas se dicen en el formato del negocio (`clock.gen.ts`, copia de `packages/ui`, spec 091). Si
  Reservas aún no conoce la zona, usa la del teléfono y lo dice.
- **Pantallas**: `src/app/(app)/reservas/` (Día, Semana y Mes; Lista de espera
  y Ajustes de reservas apiladas) y cuatro hojas en la pila raíz,
  `src/app/reserva/{[id],nueva,llegada,bloquear}` (`useSheetOptions().reserva` y
  `.reservaForm`). En Servicios, el día en lista o cuadrícula por profesional;
  en Aforo, cifras, tira de franjas y grupos por hora con «Llegó» y «No vino».
  Los botones son los que la API deja (`allowed`).
- **Los dos «+»** (D6): «Nueva reserva» es un botón de barra con un calendario
  en iOS y el flotante extendido en Android; el «+» redondo es solo «Llegada sin
  reserva» (Aforo, Día, hoy), en vidrio en iOS 26 (`src/ui/fab.tsx`).
- **El aviso breve** (`src/ui/toast.tsx`, D7): una frase para lo que no queda a
  la vista, anunciada al lector de pantalla, con «Deshacer» tras «Llegó» o «No
  vino». Desde la 069, cancelar pregunta si se avisa al cliente y si se ofrece el
  hueco a la lista de espera (`cancel-preview`). Cancelar y «Quitar» de la lista
  esperan 6 s antes de enviarse: la API no tiene inverso, y «Deshacer» los
  descarta (si la app pasa a segundo plano, se envían al momento).
- **Lo que añade la 069** (Requisitos 13 a 17):
  - mover una reserva (solo huecos libres) y pedir confirmación;
  - teléfono obligatorio al reservar y al apuntar en la lista (salvo la llegada en persona, 064 R3);
  - la antelación mínima del agente, que también filtra las horas de la app, y los recordatorios en los ajustes (con la 091, los dos avisos y la franja sin avisos del cliente, como en la consola);
  - ofertas de la lista en curso con «Parar»;
  - los estados reales del calendario de Google de cada profesional;
  - precios en la moneda del negocio, con sus decimales;
  - tocar un hueco libre de la cuadrícula abre «Nueva reserva» a esa hora.
  - Nueva ruta: `src/app/(app)/reservas/apuntar.tsx`.
- **Inicio** cuenta las reservas de hoy sin confirmar y «Hoy en Reservas» con
  la misma lectura que la pestaña (D4), no con `/summary`.
- **Datos de ejemplo** (D2): un build de desarrollo con
  `EXPO_PUBLIC_RESERVAS_DEMO=services|capacity` (y, para ver estados,
  `EXPO_PUBLIC_RESERVAS_DEMO_STATE=empty|error|slow`) enseña Barbería Norte o
  Casa Lucía desde `src/api/reservas-demo.ts`, con «Datos de ejemplo» en cada
  pantalla. Fuera de `__DEV__` ese archivo no se carga.
- Nada de Reservas va a disco (`__tests__/reservas-no-disk.test.ts`).

Lo que dejó la primera pasada en el simulador (hallazgos R1–R16 en
`specs/044-la-app-con-reservas/evidence/hallazgos.md`), como reglas:

- **Un reloj que avanza es estado** (`useNowMs` en `src/lib/use-now.ts`), y la
  hora se pasa a la cuenta. Un `useMemo` con un tic que la cuenta no lee lo
  congela React Compiler: «Ahora» se quedaba en la hora de la lectura.
- **Tirar para recargar gira solo con el gesto** (`usePullRefresh`), nunca con
  `isRefetching`: cada relectura en segundo plano lo encendía y en la Bandeja
  dejaba el título grande bajo la búsqueda.
- **iOS 26 desordena las etiquetas de la barra** si la pestaña cambia con una
  pantalla de la pila raíz encima (el enlace del contacto a su reserva): las
  pestañas reenvían su estilo al volver a verse (`useTabRelayout` en
  `src/app/(app)/_layout.tsx`).
- **Una renovación rechazada cierra el teléfono**, venga con el código que
  venga (`phone_closed`, `invalid_grant`…), salvo `app_update_required`: si no,
  la app se quedaba en «No se pudo cargar» sin volver a Entrar (R17).
- **Una hoja dice sus errores dentro**: el aviso breve vive en la raíz y en iOS
  queda debajo de un `formSheet`. Al acertar, la hoja se cierra y el aviso se
  ve; al fallar, la frase va en la hoja (`useActOn(t)` con `onError`).

La revisión con los gates de UI (G1–G5 en `evidence/revision.md`) dejó dos más:
un periodo que se está leyendo nunca enseña el anterior como si fuera él
(`showsOtherPeriod`), y los controles de Ajustes no se desmontan al guardar.

## Mejoras de la spec 044 en lo que ya había

- **Bandeja**: con «Todas» y sin búsqueda, las que esperan a una persona van
  arriba con el motivo y «hace N min» (`waiting` de la 045 §2); al pie, qué
  conversaciones enseña.
- **Conversación**: la tarjeta de espera dice desde cuándo y quién lo pidió, y
  solo ofrece «Atender a {nombre}» (spec 087, C5: como la demo; devolverla al
  agente se hace después de atender); con el control, «Devolver» a un toque y
  las respuestas guardadas como chips.
- **Contacto**: su próxima reserva (`contact.next_booking`), que lleva a ella.
- **Consumo**: empieza por «Te alcanza hasta el …» (`balance.runs_out_on`).
- **Avisos**: tres de Reservas (`reservas.agent_change`,
  `reservas.cancelled_today`, `reservas.waitlist_accepted`, este apagado de
  partida), agrupados por módulo en Ajustes; «Silenciar fuera del horario del
  negocio» si la API lo trae (045 §5), con el horario de `/me.business`. Canal
  de Android `reservations_v1` y categoría de iOS `reservations`. Un aviso de
  Reservas (`auphere-customers://reservas/{id}`) abre la reserva.

## Agentes, Negocio y correcciones (spec 047)

Contrato: [`specs/047-la-fabrica-de-agentes/contracts/lite-app-api.md`](../specs/047-la-fabrica-de-agentes/contracts/lite-app-api.md)
(rutas `/console/lite/{agents,channels,business,corrections}/*`, ya en
`openapi.json`) y [`events.md`](../specs/047-la-fabrica-de-agentes/contracts/events.md)
(estados, motivos y avisos). Tareas T169, T170, T171 y la parte de la app de T176.

> **Enmendado por la spec 056 (requisitos 2.6 y 2.7, T026).** Agentes y Negocio
> salieron de la app, como de la consola del cliente
> ([consola-lite.md](consola-lite.md#lo-que-la-spec-047-cambió-aquí-ola-8-agentes-y-negocio-ola-9-corregir-respuestas)):
>
> - **Se borraron** `src/app/agente/[id].tsx`, `src/app/negocio/*`,
>   `src/features/agents/*`, `src/features/business/*`, `src/lib/agents-model.ts`
>   y `src/lib/business-model.ts`, sus pantallas en la pila de `_layout.tsx`, el
>   grupo de Agentes de Inicio, la fila de Negocio de Ajustes y
>   `__tests__/{agentes,negocio}.test.tsx`. `partnerOf` vive ahora en
>   `features/inbox/correction.tsx`, y corregir ya no invalida `keys.business`.
> - **Los enlaces de antes abren Inicio**: `+native-intent.tsx` manda
>   `agents/*`, con la forma que traiga, y `home` a `"/"`.
> - **El aviso `agents.state` sigue saliendo** (2.7) para todos los clientes, con
>   `auphere-customers://home` (`push_payloads.home_url`), que `routeFor` abre en
>   Inicio. Uno entregado antes, con `auphere-customers://agents/<id>`, también
>   abre Inicio. Su interruptor en Ajustes ya no pide un módulo (`needs: null` en
>   `features/notices.ts`), porque Agentes ya no lo es.
> - **Las pestañas** ya solo conocían Panel, Bandeja, Reservas y Consumo, e
>   Inicio y Ajustes filtran por módulo: la versión publicada deja de enseñarlos
>   sola en cuanto la API deja de mandar `agents` y `business`. Lo borrado sale en
>   la próxima versión por las tiendas.
>
> Lo de abajo es lo que hizo la 1.2.0 y ya no está en el código.

- **Agentes** (módulo `agents` en `/me.nav`): un grupo en Inicio, una fila por
  agente con su estado en palabras y tono de la consola (`visible_state`, que la
  app nunca recalcula; 25.5), y `src/app/agente/[id].tsx` en la pila raíz, por
  encima de las pestañas. La API no lee un agente suelto: la pantalla sale de la
  misma lista que Inicio (`useAgents`). Enseña qué significa el estado, quién lo
  pausó, desde dónde y desde cuándo («Lo pausó Marta desde la app. En pausa desde
  hace 5 min»: `paused_by_name`, `paused_origin`, `paused_at`; sin nombre ni hora
  si fue el sistema), sus números con su
  estado y su propia pausa, y **solo** «Pausar» o «Reanudar» si están en
  `allowed`. Pausar con conversaciones en curso pregunta y dice cuántas (409
  `confirm_required`, 27.8); una pausa del sistema o del partner no tiene botón:
  dice por qué y a quién pedírselo (`whyNoResume`, 409 `system_pause`). Lo que
  la persona no puede hacer va en una frase al pie, nunca como botón.
- **Negocio** (módulo `business`): `src/app/negocio/{index,horario,servicios,sedes}.tsx`
  en la pila raíz, desde Inicio y desde Ajustes. En iOS Ajustes es una hoja y una
  pantalla apilada debajo se abriría detrás: la hoja cede su sitio
  (`router.replace`); en Android se apila. Índice con lo que guarda cada sección
  y su procedencia («Editado por Marta desde la app», 13.1) y el último cambio
  con «Deshacer». Horario: «Así lo dirá el agente» primero (el `label` de la API),
  la semana día a día con su interruptor y sus turnos (hasta seis), y las fechas
  especiales con un calendario propio (sin dependencias nuevas). Con sedes,
  «Horario de» elige el negocio o una sede (`features/business/week-pane.tsx`,
  `GET /business/hours?location_id=`): la sede usa el del negocio hasta tener el
  suyo («Usar el horario del negocio») y se guarda con la revisión de Sedes, en
  su propio borrador. Servicios:
  precio (sin precio, gratis o importe en la moneda y los decimales del negocio,
  `exponent`), duración solo si se reserva (la API rechaza
  `duration_not_allowed`), descripción; el nombre, quién lo hace y qué agentes lo
  ofrecen son del partner y solo se leen. Sedes: nombre, dirección y teléfono
  E.164; archivar pregunta y el aviso breve la restaura (`/restore`), porque la
  lista no trae las archivadas.
- **Cada escritura** pasa por `useSectionWrite` (`src/features/business/`):
  `If-Match` con la revisión de la sección e `Idempotency-Key`. Un 412
  `revision_conflict` mete en la caché la sección como está (`current`), conserva
  lo escrito y da a elegir: «Guardar lo mío» (con la revisión nueva) o «Ver lo
  nuevo» (13.4). Al guardar, el aviso breve ofrece «Deshacer» del cambio recién
  hecho (`POST /business/history/{id}/undo`); 412 y 409 del deshacer se dicen
  con las frases de la consola.
- **Sin conexión no se guarda ni se encola nada** (50.5): la barra lo dice, los
  botones de escribir se apagan y lo escrito vive en un borrador **en memoria**
  (`src/lib/drafts.ts`, `useDraft`), que sobrevive a salir y volver a la
  pantalla y se borra al guardar o al cerrar sesión. Nunca va a disco: una
  corrección puede llevar palabras de un cliente final.
- **«Corregir esta respuesta»** (T176, requisito 52): bajo cada respuesta del
  agente en el hilo, un «Corregir» discreto con objetivo de 44 pt
  (`MessageBubble`), que abre `conversacion/[id]/corregir` como hoja alta. Tres
  pasos: cómo debió responder y para quién (todo el negocio o solo este agente);
  antes de enviar, si es **dato** o **comportamiento** y qué pasa con cada uno, con
  la lección y la paráfrasis editables (lo que verá el partner, nunca el
  mensaje); los datos personales que la API marca (`pii`) se enseñan con sus
  palabras y bloquean enviar hasta quitarlos, y lo editado se vuelve a revisar
  (`PATCH` y luego `send`; un 422 `pii_present` vuelve a la lista). Un dato
  enviado se puede deshacer; un comportamiento queda como propuesta del partner.
- **Bandeja** (T170, 50.7): cada fila dice «La atiende {agente}»
  (`handled_by_agent`, mientras la lleva un agente) y, si espera, el motivo por
  su código (`waiting_reason` de la lista, `events.md` §2). En la conversación,
  el agente de `handled_by_agent` bajo el nombre y, en el pie, el motivo por su
  código (`waiting_code` del detalle) encima de las palabras del agente
  (`waiting_reason`, de la 045); con código y sin palabras ya no dice «El agente
  no dijo por qué».
- **Consumo** (50.6): «Queda poco», «No llega a fin de mes» o «Agotada»
  (`bag_state`), los días al ritmo de 7 días (`days_left`, o «Aún no hay datos
  para estimarlo») y «Pídeselo a {partner}» (`partner_name`), sin botón de pedir.
  El saldo va en la moneda de la bolsa (`balance.currency`).
- **Avisos** (T170, `events.md` §3.1): un tipo nuevo del teléfono,
  `agents.state` («Agentes y números»: el tope de un agente, sus pausas y las de
  sus números, y un número con problemas), con su grupo y su interruptor en
  Ajustes solo con el módulo `agents`; nace encendido y la API lo encendió en los
  teléfonos que ya había. Su URL es `auphere-customers://agents/<id>` (con
  `/channels/<id>` detrás para un número, que se ve en su agente) y `routeFor` la
  abre en `agente/[id]`; canal de Android `agents_v1` y categoría de iOS
  `agents`. Los tres de la bolsa (`client.wallet.*`) viajan como
  `client.balance` (`balance_v1`, `client_balance`, `auphere-customers://usage`
  → Consumo). Un aviso sin URL o con una que la app no conoce no abre nada.
- **Accesibilidad** (50.9): todo crece con el texto del teléfono (filas que se
  apilan, botones que parten la etiqueta), cada control tiene nombre para el
  lector de pantalla (los de cada número dicen cuál), los estados van en
  palabras además de en color, y los objetivos son de 48 × 48 (44 pt con su
  margen en «Corregir»).
- **Abierto en la API** (la app no lo rodea): las pausas de agentes y números
  no declaran `If-Match` ni `Idempotency-Key`; `GET /business` no lista
  servicios y sedes archivados (por eso «Restaurar» sale solo en el aviso de
  archivar); el 412 de Negocio trae
  quién por su id, no por su nombre; `PriceOut` y `HoursIn` van poco tipados en
  el OpenAPI.
- **Pruebas**: `__tests__/{agentes,negocio,corregir,fabrica-avisos}.test.tsx`
  (Jest y RNTL con `fireEvent` asíncrono, caché real de React Query) y el flujo
  de Maestro `e2e/agentes-negocio.yaml` (pausar y reanudar, cambiar el horario
  y deshacerlo).

## Versión 1.3.0 (spec 069, el diseño nuevo)

`version` 1.3.0 y `runtimeVersion` que la sigue: el diseño aprobado por el owner trae pantallas nuevas y tres módulos nativos (`react-native-svg`, `@shopify/react-native-skia` y `lucide-react-native`; licencias en [`licenses/app-movil-069.md`](licenses/app-movil-069.md)). Entra solo por las tiendas: nada llega por aire a la 1.2.0.

- **Aspecto:**
  - iconos Lucide (cromo nativo con símbolos del sistema);
  - títulos y cifras en Helvena, incrustada en todos los builds desde que se confirmó su licencia (2026-11-21); `APP_HELVENA=0` en un build local deja la del sistema, para medir. Pesos hasta 600;
  - color por función con los roles propios de la app del generador (`controlBorder`, la tinta al 50 %, para el borde de chips, horas, huecos, bloques y el segmento elegido: 3:1 o más, R3.5);
  - radios del diseño;
  - las microinteracciones de `motion/micro.tsx`.

  Android sigue en Material 3, sin vidrio imitado.
- **Funciones:** las de la spec 069, que vienen del diseño y de lo que la web ya tenía:
  - Bandeja multicanal, búsqueda y deslizar con «Deshacer»;
  - Inicio con cuatro tarjetas;
  - Reservas con mover, pedir confirmación, cancelar con oferta y teléfono obligatorio;
  - Ajustes con canales, privacidad y soporte.

  No se quita nada de la 1.2.0.
- **Quién responde, en la cabecera y en Contacto:** la misma regla que el pie (`composerMode`). Con la ventana cerrada para todos, o con la del agente vencida y hora de cierre, dice «{agente} ya no puede responder», con un punto gris. Nunca dice «Atiende {agente}» cuando no puede (R11.5). La lista no conoce la ventana y no lo dice.
- **«Deshacer» con lector de pantalla:** dura 20 s con VoiceOver o TalkBack activos, o lo que pida el «tiempo para actuar» de Android, y se anuncia junto con «Deshacer» (`undoMs()`, WCAG 2.2.1). Las cancelaciones de Reservas, que se envían al acabar ese plazo, esperan lo mismo.
- **Revisada contra las guías:**
  - nada se compra ni se pide dentro de la app: no hay «Recargar saldo» (3.1.3(f));
  - ningún permiso nuevo del sistema (5.1.1);
  - Ajustes enlaza la política de privacidad, como pide Play.
- **Datos de ejemplo:** `EXPO_PUBLIC_DEMO=1` en un build de desarrollo sirve toda la app con un negocio ficticio (`src/api/demo/`), para revisarla sin servidor. Ningún perfil de `eas.json` lo activa.
  - Su Reservas va con la hora real del negocio (Santiago), la misma que lee la app (`createDemo(…, { clock: "business" })`).
  - El ejemplo de Reservas de la 044 (`EXPO_PUBLIC_RESERVAS_DEMO`) sigue con su media mañana fija.
  - Solo se llega a él por el `require` con `__DEV__ && DEMO` de `client.ts` y `sse.ts`. Una regla de `eslint.config.js` rechaza cualquier import estático de `src/api/demo`.
- **Objetivos táctiles:** `slopFor(alto)` (`theme/theme.ts`) lleva un control pequeño al mínimo de su plataforma: 44 pt en iOS y 48 dp en Android. Lo usan los huecos y bloques de la cuadrícula y «Corregir».
- **Categorías de avisos de iOS, una a una:**
  - `ensureCategories` las registra en cola, nunca a la vez.
  - En el SDK 58, Expo convierte la respuesta fuera del hilo de JS (expo/expo#52462, sin arreglo publicado a 2026-11-21).
  - Con las cinco a la vez, la app se caía al arrancar en el simulador de iOS 26.0, con un build local de Xcode 26.0.1: 5 de 5. En cola, 0 de 6.
  - Sigue cayéndose si JS está ocupado cuando llega la respuesta, como al recargar el bundle en pleno arranque.
  - Con el build de EAS (Xcode 27.1), en el mismo simulador, no se cae: 0 de 21 arranques, también con el código anterior. Es del build local con un Xcode por debajo del mínimo (069, T061).
- **Lo que falta para enviarla:** es la spec 070 (fichas, capturas, cuenta de revisión, configuración de producción). Antes, las medidas de rendimiento y las puertas de la 069 (R22.5: T056, T057, T058 y T061).
- **La hoja de una reserva:** cada botón toma el ancho de sus palabras en una línea; van juntos si caben y, si no, uno por línea. Con mitades iguales, «Pedir confirmación» se partía dentro de la palabra junto a la campana (069, T052).

## Versión 1.2.0

`version` 1.2.0 (spec 047, T171) y `runtimeVersion` que la sigue: Agentes,
Negocio y las correcciones son pantallas y datos nuevos, y entran por las
tiendas (50.8). Por aire, solo arreglos de la 1.2.0. Sin módulos nativos nuevos
ni permisos nuevos; revisada contra las guías: nada se compra ni se pide dentro
de la app (App Store 3.1.1; «Pídeselo a {partner}» no lleva botón), ningún
permiso nuevo del sistema (5.1.1) y la ficha de datos de Play no cambia de
categoría (el texto de una corrección es contenido del usuario, como un
mensaje). Los builds no se lanzan sin que Luis lo pida.

## Versión 1.1.0

`version` 1.1.0 y `runtimeVersion` que la sigue: la 1.0.0 de TestFlight no
tiene `expo-glass-effect` y no puede recibir nada por aire. `preview` hace un
APK; `staging`, AAB para la pista interna de Play y el build de TestFlight. Lo
que falta crear (Play Console, Firebase, claves) y los comandos están en
[`specs/044-la-app-con-reservas/evidence/builds.md`](../specs/044-la-app-con-reservas/evidence/builds.md).

## Versión 1.3.1 (spec 087, Android como la demo)

`version` 1.3.1 y `runtimeVersion` que la sigue. Entra solo por las tiendas, por
dos razones:

- **Código nativo en Android.** `plugins/with-high-refresh-rate.js` escribe en
  la `MainActivity` la petición de la frecuencia de refresco más alta. Un OTA
  no lo lleva.
- **D19.** La 087 rediseña Android y añade ajustes (Apariencia e Idioma), y por
  aire solo van arreglos.

Revisado el 2026-12-02 contra la 1.3.0 de las tiendas (main `44a43298`):

- Sin dependencias, parches, assets ni permisos nuevos, y el plugin es el único
  cambio nativo.
- La API que usa la app es la misma que la de producción: la 087 no la toca, y
  su `openapi.json` es igual en develop y en main.
- Apariencia e Idioma se guardan en el teléfono. No añaden ningún tipo de dato:
  el idioma ya viajaba al entrar, con el registro del teléfono. La seguridad
  de los datos de Play y la privacidad del App Store no cambian.
- iOS no tiene cambio nativo, pero le llegan los cambios de la 087 que no son
  solo de Android: Ajustes, el botón de filtros de la Bandeja, Consumo, la
  pantalla de fallo, «Sin conexión», el titular de Entrar y el oscuro de la
  demo. Se probaron en el Honor, no en un iPhone.
- Novedades para las dos tiendas en `apps/mobile/store/{app-store,play}/ficha.md`.
  La de Play añade el diseño de Android.

### Android como la demo: superficies y letra (spec 087, Requisito 9)

En Android la cápsula de pestañas, su búsqueda y los botones de cabecera son
de vidrio sin desenfoque (`src/ui/glass-surface.ts`: `glassFill` al 92 %,
filo fino y, en la cápsula, `boxShadow` oscuro por fuera; nunca `elevation`,
que se ve a través; los botones de cabecera van sin sombra porque la cabecera
nativa la recorta). El
control segmentado lleva carril (`segTrack`) y pastilla rellena (`segThumb`)
sin borde, con la palabra elegida más gruesa. La letra de Android sigue la
escala de la demo (cuerpo 15,5; secundaria 13,5; pequeña 12).

La aurora de la demo (`src/ui/aurora.tsx`, dibujada con Skia en la GPU: con SVG
costaba un fotograma de 300 ms al aparecer cada pestaña) se pinta en las cuatro pilas de
pestañas: la cabecera no tiene fondo propio y dibuja el suelo con la parte de
arriba de la aurora (`headerBackground` → `AuroraGround`), y cada pantalla va
envuelta en `AuroraScreen` (`screenLayout` → `tabScreenLayout`), que sigue la
misma luz desde la altura de la cabecera y pone encima el fundido de 18 dp
(`HeaderFade`) en el que el contenido se deshace al subir. Las pantallas no
pintan fondo propio dentro de ella: usan `useScreenGround()`, que fuera de la
aurora devuelve el fondo del tema. En iOS nada de esto cambia.

### Revisión del owner del 2026-12-01 (spec 087, Requisito 10)

- **Barra de pestañas (Android).** Casi opaca (`barFill`), con filo claro
  (`barRim`) y sombra amplia, para que se distinga del fondo y de un botón que
  pase por debajo. Cada pestaña lleva su icono y su nombre debajo; la actual va
  sobre la lente, más clara que la barra (blanca en claro, un velo claro en
  oscuro), con el icono y el nombre en verde. La Bandeja conserva su icono de bandeja.
  La lente ocupa toda la celda salvo 2 dp por lado; al pulsar aparece la
  misma pastilla en la misma caja (no la onda del sistema) y al cambiar de
  pestaña la lente se estira hacia la nueva: borde delantero en 180 ms y
  trasero en 240 ms, sin rebote.
- **Botones de icono.** La onda de pulsación queda dentro de su forma
  (`foreground`, sin `borderless`). Ajustes se abre con un engranaje.
- **Inicio.** Quien espera a una persona va justo encima de «Lo último en la
  Bandeja», dentro de la página, y se cierra con su «X» sin atender; sigue
  cerrada para esa espera (`pinnedKey`) y vuelve cuando espera alguien más.
- **Bandeja.** Los grupos dibujan su borde en todo el contorno. En Android no
  hay barra de búsqueda nativa: un botón de búsqueda en la cabecera, junto a
  Ajustes, abre un campo encima de la lista (`InboxSearchField`); cerrarlo borra
  lo escrito. La barra de pestañas no lleva búsqueda.
  Los filtros son un solo botón «Filtros» con lo elegido resumido a su lado;
  abre una hoja con Estado, Canal (con logos) y Agente, que se aplican al
  momento, y «Quitar filtros». Una ficha elegida en el resto de la app es
  menta (`chipOn`/`onChipOn`) con su ✓, como en la demo.
- **Ajustes.** La persona en su tarjeta; Negocio y Rol en filas compactas. Los
  interruptores son los de la demo en Android (`ui/toggle.tsx`; en iOS, el del
  sistema). Apariencia (Sistema, Claro, Oscuro) e Idioma (Español, English) se
  guardan en el teléfono (`lib/preferences.ts`): la apariencia la lee
  `useTheme()` (sin tocar el modo noche de Android, que repintaba a destiempo)
  y el idioma `useLocale()`. Al cambiarla, el selector se mueve al instante, el
  tema cambia 120 ms después en un solo fotograma y un velo del fondo anterior
  se disuelve en 240 ms (`ui/theme-fade.tsx`). «Cerrar chats
  inactivos» es una fila que abre las cinco opciones con una frase que dice
  para qué sirve.
- **Reservas.** El botón de más acciones es un icono de filtros
  (`icons.filter`) que despliega sus opciones justo debajo
  (`DropdownButton`, `ui/dropdown.tsx`), cada una con su icono: Lista de
  espera y Ajustes de reservas (y, con aforo, Llegada sin reserva y Bloquear).
  En iOS es el menú del sistema con el mismo icono.

### Calidad «premium» (spec 087, Requisito 11)

- Una pantalla que falla muestra «Algo falló en esta pantalla» y «Reintentar»
  (`ui/crash-screen.tsx`, exportado como `ErrorBoundary` en `app/_layout.tsx`,
  `app/(app)/_layout.tsx` y la conversación) en lugar de cerrar la app.
- Sin conexión y sin datos aún, Inicio, Bandeja, Consumo, la conversación y la
  entrada dicen «Sin conexión» (`OfflineEmpty`); las consultas se pausan sin
  red y el esqueleto esperaría para siempre.
- Vibración sutil al cambiar de pestaña, al elegir en un desplegable y al tirar
  para recargar; las pestañas, la búsqueda, los segmentados y los interruptores
  marcan la pulsación dentro de su forma.
- La línea en directo (`api/sse.ts`) espera a `onlineManager` sin conexión en
  vez de reintentar cada 10 s.
- Entrar: el líquido solo se congela por debajo de 25 fps (`APP_SLOW_FRAME_MS`
  40; antes 20 lo congelaba cuando el teléfono bajaba a 30 Hz sin tocar nada) y
  la pantalla solo se desplaza si su contenido no cabe (`useScrollWhenNeeded`,
  también en las demás pantallas de entrada).
- Android pide la frecuencia de refresco más alta de la pantalla
  (`plugins/with-high-refresh-rate.js`, 120 Hz en el Honor).
- La onda de pulsación de Android se dibuja delante del contenido, recortada a
  la forma y con un velo translúcido (`colors.ripple`): detrás del contenido
  Android la pintaba como un rectángulo que tapaba las esquinas redondeadas.
- Las hojas que suben desde abajo tienen 28 dp de radio arriba (`SHEET_RADIUS`); su fondo oscuro cubre toda la
  pantalla, también tras las esquinas, y aparece con un fundido mientras la hoja
  sube.
- Bandeja: una fila solo se arrastra tras 28 dp en horizontal (`SWIPE_START`) y
  un toque que se movió más de 10 dp (un desplazamiento) no abre el chat.
- Reservas: en el mes solo hoy va en negro, por su fecha completa; no hay
  botón «Hoy» (a hoy se vuelve desde la tira de días o las flechas) y el título
  del día no lleva «· hoy».
- Los controles segmentados (y Lista/Cuadrícula) se mueven como la barra de
  pestañas: una pastilla que se desliza y se estira un poco, sin rebote
  (`useSlidingThumb`), y una opción que encoge bajo el dedo (`PressableOption`).
- Consumo: primero el gasto, debajo el saldo; el saldo dice en una línea cuánto
  dura y hasta cuándo («Para unos 4 meses · hasta el 31 mar 2027»,
  `untilDayShort`); el ritmo de los últimos 7 días queda para el lector.
- El modo oscuro es el de la demo (`DEMO_DARK` en `scripts/gen-tokens.mts`): sus
  valores sustituyen a los de `tokens.css` solo en la paleta de la app, así la
  consola web no cambia. La aurora en oscuro es casi neutra y se dibuja con
  difuminado y un grano imperceptible para que el degradado no muestre anillos. El
  grano va en coordenadas de la ventana y sobre el suelo pintado por Skia en la
  cabecera, el cuerpo y el fundido, y el lienzo cubre toda la pantalla: así no
  aparecen líneas donde se juntan.
- Ajustes, en Android, tiene la cabecera de las pestañas: sin fondo propio, con la
  aurora y el difuminado de lo que se desplaza bajo ella (`sheets.ts`, `AuroraScreen`).

## Versión 1.4.0 (spec 103, la Bandeja multiformato)

`version` 1.4.0 y `runtimeVersion` que la sigue. Cada mensaje se ve como lo que
es (foto, sticker, nota de voz, vídeo, documento, ubicación, contacto,
pedido…), con su nombre para el lector de pantalla, y el vídeo y la nota de
voz se reproducen dentro de la app.

**Entra solo por las tiendas, nunca por aire:** trae un módulo nativo nuevo,
`expo-video`, y una OTA a la 1.3.1 llamaría a un módulo que no está. La salida a
producción espera a que la API de producción tenga la 103 (Requisito 8.2).

- **`expo-video`, fijada en 58.0.12 exacta (sin `~`).**
  - `npx expo install` escribió `~58.0.12` y resolvió la 58.0.14. Su framework
    de iOS viene precompilado contra un ExpoModulesCore más nuevo: importa un
    símbolo (`AnyModule._classTypes`) que no existe en el ExpoModulesCore
    58.0.24 de `expo` 58.0.17. La app moría al arrancar en iOS (dyld, antes de
    cualquier JavaScript).
  - La 58.0.12 es la que lista `expo` 58.0.17. Casa con su ExpoModulesCore
    también en el framework de release que va a TestFlight (T030).
  - **Solo se mueve junto con `expo`.** `__tests__/version.test.ts` lo vigila:
    falla si deja de ser la 58.0.12 exacta.
  - Licencia MIT (650 Industries, Inc.), en la tabla de
    `specs/031-auphere-customers-movil/research.md`.
- **El plugin, sin nada en segundo plano.** En `app.config.ts`,
  `["expo-video", { supportsBackgroundPlayback: false, supportsPictureInPicture: false }]`:
  - el vídeo de un cliente solo suena con la pantalla delante;
  - sin reproducción en segundo plano ni imagen en imagen, así que ni el
    `Info.plist` ni el manifiesto ganan nada;
  - la misma prueba de la versión lo comprueba.
- **Cómo se pide.** El vídeo y la nota de voz salen de la ruta de archivos de
  la Bandeja, nunca de un enlace de almacenamiento ni del CDN del proveedor:
  - con `Authorization: Bearer` en las cabeceras del reproductor: la llevan
    todas sus peticiones (visto en T030), y la credencial se vuelve a leer en
    cada «Reintentar»;
  - **por rangos** (`206`): empieza a sonar antes de bajar el archivo entero y
    se puede saltar hacia atrás y hacia delante;
  - como archivo entero (`contentType: "progressive"`), porque la ruta no
    tiene extensión;
  - el reproductor se crea al tocar «Reproducir», nunca uno por fila.

  El Bearer y los rangos se vieron en T030 en el simulador de iOS 26, contra
  un stub de la ruta con su contrato, no contra la API real. En Android, sin
  probar.
- **Qué intenta reproducir cada plataforma** (`PLAYABLE`, en
  `src/features/inbox/thread/formats/read.ts`):

  | | Audio | Vídeo |
  |---|---|---|
  | iOS | `audio/ogg` (la nota de voz de WhatsApp), `audio/mpeg`, `audio/mp4`, `audio/aac` | `video/mp4` |
  | Android | los de iOS y `audio/amr` | `video/mp4`, `video/3gpp` |

  - **La ruta (`inbox_media.py`) sirve con su tipo solo lo de `INLINE_TYPES`.**
    Lo demás llega como `application/octet-stream`, en una URL sin extensión,
    y el reproductor no lo reconoce: un M4A declarado `audio/x-m4a` no sonó en
    T030. Por eso la lista solo lleva tipos de `INLINE_TYPES`.
  - En iOS, solo lo que se vio sonar en el simulador de iOS 26.0 (T030). AMR y
    3GPP no se midieron allí y se ofrecen para abrir fuera.
  - Android no se ha medido todavía: su lista es la de Media3, por lectura.
  - Lo que no está en la lista es el estado parcial: «Este formato no se
    reproduce aquí» y «Abrir {nombre}». Sin tipo, se intenta; si falla, el
    error también ofrece «Abrir».
- **Los cinco estados de cada archivo** (6.1):
  - cargando, con la caja de su tamaño final;
  - vacío: «No se pudo descargar el archivo»;
  - error: «Reintentar» y «Abrir». Sin credencial (el teléfono cerrado, o sin
    red al renovarla) también es el error, nunca un esqueleto sin fin;
  - parcial (arriba) e ideal.

  La tapa de «cargando» del vídeo solo cubre la primera carga. Al saltar o al
  recargar, `expo-video` vuelve a «cargando», y la imagen y los controles
  nativos siguen a la vista (T037).
- **Lector de pantalla** (7.1, 7.2):
  - la burbuja es un solo elemento para VoiceOver y TalkBack;
  - cada control de un formato (reproducir, pausar, abrir, reintentar, el
    mapa, un enlace) es también una acción de la burbuja, con las mismas
    palabras;
  - el estado parcial se dice;
  - cada control alcanza 44 pt (48 dp en Android) en los dos sentidos, contando
    su margen táctil.
- **Contraste** (T037). Lo que va dentro de la burbuja (una tarjeta, la caja
  de un archivo) se pinta sobre el fondo que elige la burbuja
  (`LOOK[…].inset`, en `bubble.tsx`):
  - el gris suave (`borderSoft`) en casi todas;
  - la tarjeta (`card`) en la del agente, donde el gris dejaba la línea
    secundaria a 3,96:1 en oscuro.

  El borde de «Reintentar» y «Abrir» es la tinta de la burbuja, y la barra de
  la nota de voz es esa tinta al 30 % (`TRACK_INK`). Queda en 3:1 o más en
  todas las burbujas, en claro y en oscuro.
- **El modo de ejemplo** (`EXPO_PUBLIC_DEMO=1`):
  - Pablo manda un vídeo, `al-morder.mp4` (`video/mp4`, 1,9 MB), junto al
    informe en PDF;
  - los archivos del ejemplo llevan su tipo y su tamaño;
  - los bytes los pide a la ruta de la Bandeja de `EXPO_PUBLIC_API_URL` (en
    desarrollo, `http://localhost:8000`), así que hace falta un servidor que
    los sirva. T030 usó un stub de la ruta con su contrato.
- **Maestro** (`e2e/bandeja-formatos.yaml`, T032): escrito y sin ejecutar.
  Maestro 2.11.0 no arranca su driver en el simulador de iOS 26
  (`iOS driver not ready in time`, también con 240 s). El recorrido se hizo a
  mano en T030. Cómo correrlo, en `e2e/README.md`.
