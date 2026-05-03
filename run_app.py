import os
import sys

site_packages = r'd:\anaconda\Lib\site-packages'
qt_plugin_path = os.path.join(site_packages, 'PySide6', 'plugins', 'platforms')

if os.path.exists(qt_plugin_path):
    os.environ['QT_QPA_PLATFORM_PLUGIN_PATH'] = qt_plugin_path
    print(f"Set QT_QPA_PLATFORM_PLUGIN_PATH to: {qt_plugin_path}")
else:
    print(f"Warning: Qt plugins not found at: {qt_plugin_path}")
    import PySide6
    pyside6_path = os.path.dirname(PySide6.__file__)
    alternative_path = os.path.join(pyside6_path, 'plugins', 'platforms')
    if os.path.exists(alternative_path):
        os.environ['QT_QPA_PLATFORM_PLUGIN_PATH'] = alternative_path
        print(f"Set QT_QPA_PLATFORM_PLUGIN_PATH to: {alternative_path}")

from log_analyzer_app import main

if __name__ == "__main__":
    main()
