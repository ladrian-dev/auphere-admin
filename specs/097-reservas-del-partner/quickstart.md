# Prueba a mano: el partner deja las reservas del cliente listas

En staging, con un cliente de prueba en modo servicios, Reservas encendido y una cuenta de Google de prueba que no sea la del negocio. Nunca con un cliente real.

## Equipo y ajustes (H1 y H2)

1. Como constructor del partner, abrir el cliente › Negocio. Deben salir Equipo y Reservas.
2. Dar de alta dos profesionales con horario y asignarlos a un servicio en «Quién lo hace».
3. Cambiar la hora del recordatorio.
4. Entrar como persona del cliente, en la consola y en la app. Deben verse los dos profesionales, el servicio asignado y el recordatorio cambiado.
5. Con las dos sesiones abiertas, cambiar el mismo ajuste en las dos. La segunda en guardar debe decir que alguien lo cambió.
6. Como analista del partner, Negocio debe verse sin botones.

## El enlace del calendario (H3)

1. Como partner, «Enviar enlace» en un profesional. Copiarlo.
2. Abrirlo en otro navegador, sin sesión. La dirección no debe enseñar el token. La página debe decir el negocio, el profesional y cuándo caduca.
3. «Conectar con Google» con la cuenta de prueba. Al volver, la página debe decir «Listo», con la cuenta.
4. En la consola del partner, la fila debe decir la cuenta conectada. En la del cliente y en la app, lo mismo (requisito 10.3).
5. Abrir el enlace otra vez: debe decir que ya se usó y no llevar a Google.
6. Como partner, desconectar. La fila pasa a sin calendario. En la pasada siguiente, los eventos futuros de ese profesional desaparecen de su Google.
7. Mandar un enlace nuevo y anularlo antes de abrirlo: al abrirlo, debe decir que se anuló.
8. Desde la consola del cliente, «Copiar enlace» debe dar un enlace del mismo tipo, con su fecha de caducidad.
9. En la auditoría del cliente (panel, `/tenants/<id>/audit`) deben verse:
   - el enlace creado, con `console:<correo>`;
   - el enlace usado, con la cuenta;
   - la desconexión, con `console:<correo>`.
10. (T045) Desde la consola del cliente, «Ir a Google» y volver sin elegir calendario. Luego, como partner, «Enviar enlace» a ese profesional y abrirlo: la página debe ofrecer «Conectar con Google» y **no** enseñar los calendarios de esa cuenta.
11. (T045) Abrir un enlace, pulsar «Conectar con Google» y, sin terminar en Google, anularlo como partner. Terminar en Google: la fila no debe quedar conectada.
12. (T045) Con un enlace vivo, conectar ese profesional desde la consola del cliente: el enlace debe quedar anulado, y la auditoría debe decir que se conectó por otra vía y quién.

## La tarjeta del agente (H4)

1. Con un cliente en modo servicios sin profesionales, la tarjeta «Agenda (Reservas)» del agente debe enlazar a Negocio › Equipo.
