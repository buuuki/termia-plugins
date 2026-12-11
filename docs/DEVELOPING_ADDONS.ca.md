# Desenvolupar un complement de Termia

[English](DEVELOPING_ADDONS.md) · [Español](DEVELOPING_ADDONS.es.md)

Aquesta guia crea un complement petit amb GTK 4 que afegeix **Eina de
salutació** al menú **Eines** de Termia. Comença amb una instal·lació de Termia
que admeti l'API 2 experimental de complements. Els complements s'executen
dins del procés de Termia amb els mateixos permisos que l'aplicació. Revisa
el codi de tercers abans d'executar-lo.

## Crear el complement

Executa aquestes ordres des de l'arrel de la teva còpia de `termia-plugins`.
L'exemple fa servir un directori temporal per al complement i el perfil de
prova. Mantén la mateixa sessió de terminal durant tota la guia.

```bash
plugin_repo="$PWD"
demo=$(mktemp -d)
plugin_dir="$demo/plugins/hello-tool"
mkdir -p "$plugin_dir/src/hello_tool" "$demo/config" "$demo/state" "$demo/data" "$demo/cache"
cp "$plugin_repo/LICENSE" "$plugin_dir/LICENSE"
```

Desa el manifest següent a `$plugin_dir/plugin.json`.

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

| Camp | Què espera Termia |
| --- | --- |
| `id` | El nom del directori del complement. Comença amb una lletra ASCII minúscula i fes servir lletres minúscules, dígits, guionets o guions baixos. |
| `name` | Els noms visibles per idioma, amb una entrada `en` que tingui text. |
| `version` | La versió del paquet. Comença amb una lletra o un dígit ASCII. Per a la resta, fes servir lletres, dígits, punts, signes de suma o guionets. |
| `api_version` | L'enter `2` en aquest exemple. El manifest, el mòdul de Python i Termia han de fer servir la mateixa versió. |
| `module` | L'identificador de Python del paquet dins de `src/`. Termia carrega `src/<module>/__init__.py`. |
| `icon` | Un nom d'icona de GTK amb text. |
| `capabilities` | Una llista de capacitats que ofereix Termia. Fes servir una llista buida si el complement pot funcionar tot sol. |
| `default_enabled` | Valor booleà opcional. El valor per defecte és `false`. La preferència d'activació desada té prioritat. |

Desa el punt d'entrada següent a `$plugin_dir/src/hello_tool/__init__.py`.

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

## Carregar el complement i provar-lo

Inicia Termia amb el perfil temporal. Fes servir la primera línia `host` amb
el llançador instal·lat. Fes servir la línia comentada si treballes des d'una
còpia de `termia` situada al costat de `termia-plugins` i ja tens les
dependències disponibles.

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

1. Obre **Complements** des del menú principal, activa **Eina de salutació** i prem **Desa**.
2. Obre **Eines → Eina de salutació**. Comprova que apareix la salutació. Tanca la finestra i torna-la a obrir.
3. Amb la finestra de la salutació oberta, desactiva **Eina de salutació** a **Complements** i prem **Desa**. La finestra es tanca i l'eina desapareix d'**Eines**.
4. Reinicia Termia després de canviar el manifest o els fitxers de Python per carregar els canvis.

Si el complement no apareix, comprova `TERMIA_PLUGINS_DIR` i la ruta del
manifest. Si consta com a incompatible, revisa les versions de l'API i les
capacitats sol·licitades. Si falla la càrrega, cerca errors d'importació a la
sortida del terminal i comprova que el mòdul ofereix una funció
`create()` que retorna un controlador amb els mètodes requerits.

## Fàbrica, cicle de vida i capacitats de Termia

Termia crida `create(**capabilities)` amb els noms exactes que demana el
manifest com a arguments de paraula clau. El controlador implementa
`show(language)` i `close()`. Mantén les operacions de GTK al fil principal.
A `close()`, destrueix les finestres i allibera les tasques en segon pla,
els temporitzadors i els altres recursos del complement.

Un complement amb dades pendents de desar pot oferir
`prepare_close() -> bool`. Retorna `True` per permetre la desactivació o el
tancament de Termia. Si falla el desament, informa de l'error i retorna
`False` per mantenir el complement actiu i permetre un altre intent.

Les capacitats depenen de la compilació de Termia. Els exemples mostren
com es fa servir cada capacitat.

| Capacitat de Termia | Per a què serveix i exemple |
| --- | --- |
| `attach_window`, `apply_style` | Associar una finestra GTK a Termia i aplicar-hi els estils de l'aplicació. Consulta [Consulta DNS](../dns/src/termia_dns/). |
| `diagnostics_context` | Llegir una instantània de diagnòstic. Consulta [Diagnòstics](../diagnostics/src/termia_diagnostics/). |
| `statistics_data`, `session_events` | Accedir a Estadístiques i rebre esdeveniments de sessió amb `on_session_event(event, value)`. Consulta [Estadístiques](../statistics/src/termia_statistics/). |
| `scp_upload_ui`, `sftp_explorer` | Implementar accions de fitxers de Termia. Consulta [SCP](../scp/src/termia_scp/) i [SFTP](../sftp/src/termia_sftp/). |
| `notes_data`, `notes_ensure_writable`, `notes_show_error`, `notes_show_toast` | Accedir a l'adaptador i a les funcions de Notes. El seu controlador també ofereix `show_session(language, server_id)` i `prepare_close()`. Consulta el [contracte de Notes](../notes/HOST_CONTRACT.md). |

Distribueix les traduccions amb el complement i fes servir l'anglès quan falti
una traducció. L'API és experimental. Prova cada compilació de Termia que
vulguis admetre.

## Generar i verificar el paquet

Executa aquestes ordres al mateix terminal després de tancar la instància
de prova. L'exemple utilitza la llicència GPL-3.0-or-later del repositori.
Quan empaquetis codi propi, inclou-hi la llicència que li correspongui.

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

La suma s'ha de verificar correctament. L'arxiu comprimit ha de contenir
`hello-tool/LICENSE`, `hello-tool/plugin.json` i
`hello-tool/src/hello_tool/__init__.py`. Mantén el perfil de prova i el codi
de bytes generat fora del paquet.

Comparteix l'arxiu comprimit amb la seva suma. Els usuaris poden seguir la
[guia d'instal·lació manual](../README.md#download-and-install-manually)
amb el nom del teu arxiu. El catàleg oficial signat de Termia proporciona
la llista de baixades de l'aplicació.
