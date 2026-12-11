# Distribution and third-party notices

## bjVNet

bjVNet's own source code, examples and documentation are provided under the
[MIT License](LICENSE). Preserve the copyright and permission notices when
redistributing copies or substantial portions. Generated `network.sh` files
include this notice for the bjVNet code in the script and its accompanying
support files; preserve them together. This does not assign a license to the
user's configuration data or applications.

## Source installation policy

The supported distribution path is the GitHub source repository. Users create
their own virtual environment and install bjVNet and its GUI dependencies with:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[gui]'
```

pip obtains PySide6-Essentials, pyte and their dependencies from the user's configured
package index. bjVNet does not vendor or modify PySide6, Shiboken6 or Qt, and does
not include their binaries in its own Python package. pyte and wcwidth are also
installed separately, without vendoring or modification. A local `.venv`, installed
dependency packages and build outputs are not part of the source distribution.

This project does not currently publish a bundled executable, AppImage,
installer or container image containing Qt. Keeping dependencies separately
installed reduces the maintenance involved in redistributing their binaries;
it does not remove their license conditions.

## GUI dependencies

The GUI uses `PySide6-Essentials==6.10.2`, which requires
`shiboken6==6.10.2` and supplies Qt libraries, and `pyte==0.8.2`,
which parses the terminal screen and requires wcwidth. The application uses QtCore,
QtGui and QtWidgets; GUI tests also use QtTest.

| Component | Open-source license used here | Upstream |
|---|---|---|
| PySide6-Essentials | LGPL-3.0-only | [Qt for Python](https://doc.qt.io/qtforpython-6.10/) |
| Shiboken6 | LGPL-3.0-only | [Qt for Python sources](https://code.qt.io/cgit/pyside/pyside-setup.git/) |
| Qt libraries used by bjVNet | LGPLv3 option | [Qt licensing](https://doc.qt.io/qt-6.10/licensing.html) |
| pyte 0.8.2 | LGPLv3 | [pyte](https://github.com/selectel/pyte) |
| wcwidth (pyte dependency) | MIT | [wcwidth](https://github.com/jquast/wcwidth) |

PySide6 and Shiboken6 also offer alternative GPL and commercial licensing
options. Their copyrights remain with The Qt Company Ltd. and their respective
contributors. bjVNet's MIT license does not relicense these dependencies or any
third-party components included in their upstream packages.

Reference copies of [LGPLv3](LICENSES/LGPL-3.0-only.txt) and
[GPLv3](LICENSES/GPL-3.0-only.txt) are included with bjVNet's license notices.
They were obtained from the [SPDX license list](https://github.com/spdx/license-list-data/tree/main/text).
For the exact dependency versions and component notices, retain and consult the
upstream packages and their accompanying documentation.

## Redistributing dependencies

If a downstream distributor bundles Qt, PySide6, Shiboken6, pyte or wcwidth, the source-only
installation policy above no longer describes that distribution. The
distributor must assess the actual packaged components and their licenses.
For the LGPLv3 option this includes the required notices and GPLv3/LGPLv3 texts,
an appropriate way to provide the corresponding library source including any
modifications, and the user's ability to replace or relink a compatible
modified library and run the result. Do not prohibit reverse engineering for
debugging such library modifications. Preserve applicable upstream and
third-party notices. Check licenses again when adding Qt modules, since some
modules are available only under GPL or a commercial license.

See the [LGPLv3 terms](LICENSES/LGPL-3.0-only.txt) and
[Qt's LGPL obligations guide](https://www.qt.io/development/open-source-lgpl-obligations).
This notice documents the project's distribution policy; it is not a substitute
for the applicable licenses or a review of a different distribution format.
