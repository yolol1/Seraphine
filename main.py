# coding:utf-8
import os
import sys

# PyInstaller sets __file__ to a bundled module under _internal. Resources and
# runtime files live next to the executable, so frozen builds must use the
# executable directory as their working directory.
if getattr(sys, "frozen", False):
    os.chdir(os.path.dirname(os.path.abspath(sys.executable)))
else:
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

import asyncio
import signal
from app.common.single_instance import SingleInstance

TAG = "Main"


def main():
    args = sys.argv
    if len(args) == 2 and args[1] in ['--version', '-v']:
        from app.common.config import BETA, VERSION
        print(BETA or VERSION)
        return

    instance = SingleInstance("Seraphine")
    if not instance.is_primary:
        from PyQt5.QtCore import QCoreApplication

        duplicateApp = QCoreApplication(sys.argv)
        instance.notify_existing(timeout_ms=30000)
        duplicateApp.quit()
        return

    from PyQt5.QtCore import Qt, QTimer, QTranslator
    from PyQt5.QtGui import QFont
    from qasync import QApplication, QEventLoop

    from app.common.config import cfg
    from app.common.logger import logger
    from app.common.qfluentwidgets import FluentTranslator
    from app.common.shutdown_filter import ShutdownFilter
    from app.common.theme import applyTheme
    from app.view.main_window import MainWindow

    if cfg.get(cfg.dpiScale) == "Auto":
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    else:
        os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
        os.environ["QT_SCALE_FACTOR"] = str(cfg.get(cfg.dpiScale))
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)

    font = QFont("Microsoft YaHei UI")
    font.setPointSize(10)
    font.setStyleStrategy(QFont.PreferAntialias)
    font.setHintingPreference(QFont.PreferFullHinting)
    QApplication.setFont(font)

    app = QApplication(sys.argv)
    app.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings)
    app.setFont(font)

    mainWindow = None
    activationPending = False

    def activateExistingWindow():
        nonlocal activationPending
        if mainWindow is None:
            activationPending = True
            return
        activationPending = False
        mainWindow.showNormal()
        mainWindow.show()
        mainWindow.raise_()
        mainWindow.activateWindow()

    if not instance.start_server(activateExistingWindow):
        logger.warning("Failed to start single-instance activation server", TAG)

    # qconfig may resolve Theme.AUTO to the OS dark theme before the Qt
    # palette has been initialized. Apply the same concrete theme to both,
    # otherwise dark-theme text is painted over light-theme scroll areas.
    applyTheme()

    # 安装 Windows 关机消息过滤器: 吞掉关机消息并答复允许,
    # 避免 Qt closeEvent(托盘模式 ignore) 回 FALSE 阻塞关机
    app.installNativeEventFilter(ShutdownFilter(app))

    # 允许 Ctrl+C 退出: Windows 下 qasync 事件循环不会主动处理 SIGINT,
    # 用一个短间隔定时器让解释器有机会执行 Python 信号处理函数
    def _sigint_handler(*_):
        logger.info("SIGINT received, quitting application", TAG)
        QTimer.singleShot(0, app.quit)
    signal.signal(signal.SIGINT, _sigint_handler)

    _sigint_wakeup = QTimer()
    _sigint_wakeup.timeout.connect(lambda: None)
    _sigint_wakeup.start(200)

    eventLoop = QEventLoop(app)
    asyncio.set_event_loop(eventLoop)

    appCloseEvent = asyncio.Event()
    app.aboutToQuit.connect(appCloseEvent.set)

    locale = cfg.get(cfg.language).value
    fluentTranslator = FluentTranslator(locale)
    seraphineTranslator = QTranslator()
    seraphineTranslator.load(locale, "Seraphine", ".", "./app/resource/i18n")

    app.installTranslator(fluentTranslator)
    app.installTranslator(seraphineTranslator)

    mainWindow = MainWindow()
    app.aboutToQuit.connect(mainWindow.processListener.terminate)
    mainWindow.show()
    if activationPending:
        activateExistingWindow()

    eventLoop.run_until_complete(appCloseEvent.wait())
    eventLoop.close()
    instance.close()


if __name__ == '__main__':
    main()
