# Desarrollar un complemento de Termia

[English](DEVELOPING_ADDONS.md) · [Català](DEVELOPING_ADDONS.ca.md)

Esta guía crea un complemento pequeño de GTK 4 que añade **Herramienta de
saludo** al menú **Herramientas** de Termia. Empieza con una instalación de
Termia que admita la API 2 experimental de complementos. Los complementos
se ejecutan en el proceso de Termia con los mismos permisos que la aplicación.
Revisa el código de terceros antes de ejecutarlo.

## Crear el complemento

Ejecuta estos comandos desde la raíz de tu copia de `termia-plugins`. El
ejemplo usa un directorio temporal para el complemento y el perfil de prueba.
Mantén la misma sesión de terminal durante toda la guía.

```bash
plugin_repo="$PWD"
demo=$(mktemp -d)
plugin_dir="$demo/plugins/hello-tool"
mkdir -p "$plugin_dir/src/hello_tool" "$demo/config" "$demo/state" "$demo/data" "$demo/cache"
cp "$plugin_repo/LICENSE" "$plugin_dir/LICENSE"
```

Guarda el siguiente manifiesto en `$plugin_dir/plugin.json`.

```json
{
  "id": "hello-tool",
  "name": {"en": "Hello Tool", "es": "Herramienta de saludo", "ca": "Eina de salutació"},
  "version": "0.1.0",
  "api_version": 2,
  "module": "hello_tool",
  "icon": "dialog-information-symbolic",
  "capabilities": ["attach_window"],
  "default_enabled": false
}
```

| Campo | Qué espera Termia |
| --- | --- |
| `id` | El nombre del directorio del complemento. Empieza con una letra ASCII minúscula y usa letras minúsculas, dígitos, guiones o guiones bajos. |
| `name` | Los nombres visibles por idioma, con una entrada `en` que tenga texto. |
| `version` | La versión del paquete. Empieza con una letra o un dígito ASCII. Para el resto usa letras, dígitos, puntos, signos de suma o guiones. |
| `api_version` | El entero `2` en este ejemplo. El manifiesto, el módulo de Python y Termia deben usar la misma versión. |
| `module` | El identificador de Python del paquete bajo `src/`. Termia carga `src/<module>/__init__.py`. |
| `icon` | Un nombre de icono de GTK con texto. |
| `capabilities` | Una lista de capacidades que proporciona Termia. Usa una lista vacía si el complemento puede funcionar por sí solo. |
| `default_enabled` | Valor booleano opcional. El valor predeterminado es `false`. La preferencia de activación guardada tiene prioridad. |

Guarda el siguiente punto de entrada en `$plugin_dir/src/hello_tool/__init__.py`.

```python
# SPDX-License-Identifier: GPL-3.0-or-later
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

API_VERSION = 2

LABELS = {
    "en": "Hello from a Termia add-on!",
    "es": "¡Hola desde un complemento de Termia!",
    "ca": "Hola des d'un complement de Termia!",
}


class HelloTool:
    def __init__(self, attach_window):
        self.attach_window = attach_window
        self.window = None

    def show(self, language):
        message = LABELS.get(language, LABELS["en"])
        if self.window is None:
            self.window = Gtk.Window(title="Hello Tool", default_width=360, default_height=120)
            self.window.set_child(Gtk.Label())
            self.window.connect("close-request", self.on_close_request)
            self.attach_window(self.window)
        self.window.get_child().set_label(message)
        self.window.present()

    def on_close_request(self, _window):
        self.close()
        return True

    def close(self):
        if self.window is not None:
            window = self.window
            self.window = None
            window.destroy()


def create(*, attach_window):
    return HelloTool(attach_window)
```

## Cargar el complemento y probarlo

Inicia Termia con el perfil temporal. Usa la primera línea `host` con el
lanzador instalado. Usa la línea comentada si trabajas desde una copia
de `termia` situada junto a `termia-plugins` y ya tienes sus dependencias.

```bash
host=(termia)
# host=(python3 -B "$plugin_repo/../termia/run_termia.py")
PYTHONDONTWRITEBYTECODE=1 \
XDG_CONFIG_HOME="$demo/config" \
XDG_DATA_HOME="$demo/data" \
XDG_STATE_HOME="$demo/state" \
XDG_CACHE_HOME="$demo/cache" \
TERMIA_CONFIG_DIR="$demo/config/termia" \
TERMIA_STATE_DIR="$demo/state" \
TERMIA_PLUGINS_DIR="$demo/plugins" \
TERMIA_DISABLE_PLUGINS=0 \
"${host[@]}"
```

1. Abre **Complementos** desde el menú principal, activa **Herramienta de saludo** y pulsa **Guardar**.
2. Abre **Herramientas → Herramienta de saludo**. Comprueba que aparece el saludo. Cierra la ventana y vuelve a abrirla.
3. Con la ventana del saludo abierta, desactiva **Herramienta de saludo** en **Complementos** y pulsa **Guardar**. La ventana se cierra y la herramienta desaparece de **Herramientas**.
4. Reinicia Termia después de cambiar el manifiesto o los archivos de Python para cargar los cambios.

Si el complemento no aparece, comprueba `TERMIA_PLUGINS_DIR` y la ruta del
manifiesto. Si figura como incompatible, revisa las versiones de la API y las
capacidades solicitadas. Si falla la carga, busca errores de importación en la
salida de la terminal y comprueba que el módulo expone una función
`create()` que devuelve un controlador con los métodos requeridos.

## Fábrica, ciclo de vida y capacidades de Termia

Termia llama a `create(**capabilities)` con los nombres exactos que pide el
manifiesto como argumentos de palabra clave. El controlador implementa
`show(language)` y `close()`. Mantén las operaciones de GTK en el hilo
principal. En `close()`, destruye las ventanas y libera las tareas en segundo
plano, los temporizadores y los demás recursos del complemento.

Un complemento con datos pendientes de guardar puede ofrecer
`prepare_close() -> bool`. Devuelve `True` para permitir la desactivación o el
cierre de Termia. Si el guardado falla, informa del error y devuelve `False`
para mantener el complemento activo y permitir un reintento.

Las capacidades dependen de la compilación de Termia. Los ejemplos muestran
cómo usar cada capacidad.

| Capacidad de Termia | Para qué sirve y ejemplo |
| --- | --- |
| `attach_window`, `apply_style` | Asociar una ventana GTK a Termia y aplicarle los estilos de la aplicación. Consulta [Consulta DNS](../dns/src/termia_dns/). |
| `diagnostics_context` | Leer una instantánea de diagnóstico. Consulta [Diagnósticos](../diagnostics/src/termia_diagnostics/). |
| `statistics_data`, `session_events` | Acceder a Estadísticas y recibir eventos de sesión mediante `on_session_event(event, value)`. Consulta [Estadísticas](../statistics/src/termia_statistics/). |
| `scp_upload_ui`, `sftp_explorer` | Implementar acciones de archivos de Termia. Consulta [SCP](../scp/src/termia_scp/) y [SFTP](../sftp/src/termia_sftp/). |
| `notes_data`, `notes_ensure_writable`, `notes_show_error`, `notes_show_toast` | Acceder al adaptador y a las funciones de Notas. Su controlador también ofrece `show_session(language, server_id)` y `prepare_close()`. Consulta el [contrato de Notas](../notes/HOST_CONTRACT.md). |

Distribuye las traducciones con el complemento y usa el inglés cuando falte
una traducción. La API es experimental. Prueba cada compilación de Termia que
quieras admitir.

## Generar y verificar el paquete

Ejecuta estos comandos en la misma terminal tras cerrar la instancia de prueba.
El ejemplo utiliza la licencia GPL-3.0-or-later del repositorio. Cuando
empaquetes código propio, incluye la licencia que le corresponda.

```bash
tar -C "$demo/plugins" -cf "$demo/source.tar" hello-tool
python3 -B "$plugin_repo/package_plugin.py" hello-tool \
  --snapshot "$demo/source.tar" --output "$demo/dist"
(
  cd "$demo/dist" &&
    sha256sum --check termia-plugin-hello-tool-0.1.0.tar.gz.sha256 &&
    tar -tzf termia-plugin-hello-tool-0.1.0.tar.gz
)
```

La suma debe verificarse correctamente. El archivo comprimido debe contener
`hello-tool/LICENSE`, `hello-tool/plugin.json` y
`hello-tool/src/hello_tool/__init__.py`. Mantén el perfil de prueba y el código
de bytes generado fuera del paquete.

Comparte el archivo comprimido junto con su suma. Los usuarios pueden seguir
la [guía de instalación manual](../README.md#download-and-install-manually)
con el nombre de tu archivo. El catálogo oficial firmado de Termia suministra
la lista de descargas de la aplicación.
