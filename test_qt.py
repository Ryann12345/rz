import os
import sys

print(f"Python executable: {sys.executable}")
print(f"Python version: {sys.version}")

try:
    from PySide6.QtCore import qVersion
    print(f"Qt version: {qVersion()}")
except ImportError as e:
    print(f"PySide6 import error: {e}")
    sys.exit(1)

import PySide6
pyside6_dir = os.path.dirname(PySide6.__file__)
print(f"PySide6 directory: {pyside6_dir}")

plugin_dir = os.path.join(pyside6_dir, 'plugins', 'platforms')
print(f"Plugin directory: {plugin_dir}")
print(f"Plugin directory exists: {os.path.exists(plugin_dir)}")

if os.path.exists(plugin_dir):
    print(f"Plugins found: {os.listdir(plugin_dir)}")

qt_plugin_path = os.environ.get('QT_QPA_PLATFORM_PLUGIN_PATH', 'Not set')
print(f"QT_QPA_PLATFORM_PLUGIN_PATH: {qt_plugin_path}")

os.environ['QT_QPA_PLATFORM_PLUGIN_PATH'] = plugin_dir
print(f"Set QT_QPA_PLATFORM_PLUGIN_PATH to: {os.environ['QT_QPA_PLATFORM_PLUGIN_PATH']}")

print("\nTesting Qt application...")
from PySide6.QtWidgets import QApplication, QLabel

app = QApplication(sys.argv)
label = QLabel("Qt is working!")
label.show()
print("Qt application created successfully!")
print("If you don't see a window, the Qt platform plugin is still having issues.")
