from ui.main_window import CodeEditor, CodePage, MainWindow
from ui.startup_page import StartupWindow


def main():
    from logging_config import configure_logging
    configure_logging()
    from PySide6.QtWidgets import QApplication
    import sys
    app = QApplication(sys.argv)
    app.setApplicationName("SuLang IDE")
    app.setStyle("Fusion")
    window = StartupWindow()
    window.show()
    return app.exec()

__all__ = ["CodeEditor", "CodePage", "MainWindow", "StartupWindow", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
