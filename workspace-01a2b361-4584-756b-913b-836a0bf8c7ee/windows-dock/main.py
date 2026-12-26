"""A lightweight, single-window Windows dock. Python 3.10+ / PyQt6."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import sys
import time

import psutil
from PyQt6.QtCore import (QFileInfo, QObject, QPointF, QRectF, QRunnable, Qt,
                          QThreadPool, QTimer, pyqtSignal)
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QApplication, QFileDialog, QFileIconProvider,
                             QMenu, QMessageBox, QWidget)

ROOT = Path(__file__).resolve().parent
APPS_FILE = ROOT / "apps.json"
BASE, ENLARGED, GAP = 48.0, 70.0, 9.0
PADDING, HEIGHT, BOTTOM_MARGIN = 16.0, 156, 8
SCAN_MS = 5000


def expanded(path: str) -> str:
    return os.path.abspath(os.path.expanduser(os.path.expandvars(path)))


def normalized(path: str) -> str:
    return os.path.normcase(os.path.normpath(expanded(path)))


def shortcut_target(path: str) -> str:
    """Resolve ordinary Windows shell links; empty means the target is unavailable."""
    if not path.lower().endswith('.lnk'):
        return expanded(path)
    try:
        import win32com.client
        link = win32com.client.Dispatch('WScript.Shell').CreateShortcut(expanded(path))
        return expanded(link.TargetPath) if link.TargetPath else ''
    except Exception:
        return ''


def load_apps() -> list[dict]:
    if not APPS_FILE.exists():
        return []
    data = json.loads(APPS_FILE.read_text(encoding='utf-8'))
    if not isinstance(data, list):
        raise ValueError('apps.json must contain a JSON array.')
    result = []
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k].strip()
                                                   for k in ('name', 'path')):
            raise ValueError(f'Entry {index} must have non-empty string name and path fields.')
        if 'icon' in item and not isinstance(item['icon'], str):
            raise ValueError(f'Entry {index}: icon must be a string.')
        result.append({'name': item['name'], 'path': item['path'], 'icon': item.get('icon', '')})
    return result


def save_apps(apps: list[dict]) -> None:
    # Replace atomically so an interrupted write does not leave half a JSON file.
    temp = APPS_FILE.with_suffix('.json.tmp')
    try:
        temp.write_text(json.dumps(apps, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        os.replace(temp, APPS_FILE)
    finally:
        if temp.exists():
            temp.unlink()


class ScanSignals(QObject):
    finished = pyqtSignal(object)


class ProcessScan(QRunnable):
    def __init__(self):
        super().__init__()
        self.signals = ScanSignals()

    def run(self):
        processes = []
        try:
            for process in psutil.process_iter(['pid', 'name', 'exe']):
                try:
                    info = process.info
                    exe = info.get('exe') or ''
                    name = info.get('name') or ''
                    processes.append((info['pid'], normalized(exe) if exe else '', name.casefold()))
                except (psutil.NoSuchProcess, psutil.AccessDenied, OSError, ValueError):
                    continue
        finally:
            self.signals.finished.emit(processes)


def focus_window(pids: list[int]) -> bool:
    """Best effort: Windows may deny foreground activation for another process."""
    if not pids:
        return False
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    found = []
    wanted = set(pids)

    @callback_type
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in wanted and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(visit, 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    # A matching visible window exists even if Windows rejects foreground focus.
    return True


class Dock(QWidget):
    def __init__(self, apps: list[dict]):
        super().__init__(flags=(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                                Qt.WindowType.WindowStaysOnTopHint))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.apps = apps
        self.icons: list[QIcon] = []
        self.targets: list[str] = []
        self.sizes: list[float] = []
        self.processes: list[tuple[int, str, str]] = []
        self.hovered = -1
        self.hover_opacity = 0.0
        self.bounce_index = -1
        self.bounce_started = 0.0
        self.last_frame = time.monotonic()
        self.scan_running = False
        self.scan_job = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.animation = QTimer(self)
        self.animation.setInterval(16)
        self.animation.timeout.connect(self.animate)
        self.scan_timer = QTimer(self)
        self.scan_timer.timeout.connect(self.start_scan)
        self.scan_timer.start(SCAN_MS)
        self.screen = None
        QApplication.instance().primaryScreenChanged.connect(self.connect_screen)
        self.connect_screen(QApplication.primaryScreen())
        self.rebuild()
        QTimer.singleShot(0, self.start_scan)

    def connect_screen(self, screen):
        if self.screen is not None:
            try:
                self.screen.availableGeometryChanged.disconnect(self.position)
            except (TypeError, RuntimeError):
                pass
        self.screen = screen
        if screen is not None:
            screen.availableGeometryChanged.connect(self.position)
        if hasattr(self, 'sizes'):
            self.position()

    def rebuild(self):
        provider = QFileIconProvider()
        self.icons, self.targets = [], []
        for app in self.apps:
            target = shortcut_target(app['path'])
            self.targets.append(normalized(target) if target else '')
            icon_path = expanded(app['icon']) if app.get('icon') else ''
            icon = QIcon(icon_path) if icon_path and os.path.isfile(icon_path) else QIcon()
            if icon.isNull():
                icon = provider.icon(QFileInfo(expanded(app['path'])))
            if icon.isNull() and target:
                icon = provider.icon(QFileInfo(target))
            self.icons.append(icon)
        self.sizes = [BASE] * len(self.apps)
        self.hovered = self.bounce_index = -1
        self.hover_opacity = 0.0
        self.position()
        self.update()

    def max_apps(self) -> int:
        screen = self.screen or QApplication.primaryScreen()
        width = screen.availableGeometry().width() if screen else 1024
        return max(1, int((width - 2 * PADDING - 2 * (ENLARGED - BASE) + GAP) // (BASE + GAP)))

    def position(self, *_):
        screen = self.screen or QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        # Reserve the extra width required when several neighbours grow.
        desired = max(150, int(len(self.apps) * (BASE + GAP) + 2 * PADDING +
                               2 * (ENLARGED - BASE)))
        width = min(desired, area.width())
        self.setGeometry(area.x() + (area.width() - width) // 2,
                         area.y() + area.height() - HEIGHT - BOTTOM_MARGIN,
                         width, HEIGHT)

    def layout_centers(self):
        if not self.sizes:
            return []
        total = sum(self.sizes) + GAP * (len(self.sizes) - 1)
        left = (self.width() - total) / 2
        centers = []
        for size in self.sizes:
            centers.append(left + size / 2)
            left += size + GAP
        return centers

    def icon_at(self, point) -> int:
        centers = self.layout_centers()
        if not centers or point.y() < 38 or point.y() > self.height() - 8:
            return -1
        index = min(range(len(centers)), key=lambda i: abs(centers[i] - point.x()))
        return index if abs(centers[index] - point.x()) <= self.sizes[index] / 2 + GAP / 2 else -1

    def kick_animation(self):
        if not self.animation.isActive():
            self.last_frame = time.monotonic()
            self.animation.start()

    def animate(self):
        now = time.monotonic()
        dt = min(now - self.last_frame, 0.05)
        self.last_frame = now
        factor = 1 - math.exp(-14 * dt)
        moving = False
        for i, value in enumerate(self.sizes):
            weight = math.exp(-0.5 * ((i - self.hovered) / 0.85) ** 2) if self.hovered >= 0 else 0
            target = BASE + (ENLARGED - BASE) * weight
            self.sizes[i] += (target - value) * factor
            if abs(target - self.sizes[i]) > 0.05:
                moving = True
            else:
                self.sizes[i] = target
        opacity_target = 1.0 if self.hovered >= 0 else 0.0
        self.hover_opacity += (opacity_target - self.hover_opacity) * factor
        if abs(opacity_target - self.hover_opacity) > 0.01:
            moving = True
        else:
            self.hover_opacity = opacity_target
        if self.bounce_index >= 0:
            if now - self.bounce_started < 0.55:
                moving = True
            else:
                self.bounce_index = -1
        self.update()
        if not moving:
            self.animation.stop()

    def start_scan(self):
        if self.scan_running:
            return
        self.scan_running = True
        self.scan_job = ProcessScan()
        self.scan_job.signals.finished.connect(self.scan_finished)
        self.pool.start(self.scan_job)

    def scan_finished(self, processes):
        self.processes = processes
        self.scan_running = False
        self.scan_job = None
        self.update()

    def running_pids(self, index: int) -> list[int]:
        target = self.targets[index]
        if not target or not target.lower().endswith('.exe'):
            return []
        name = os.path.basename(target).casefold()
        # Only fall back to the process name when Windows hides its executable path.
        return [pid for pid, exe, process_name in self.processes
                if exe == target or (not exe and process_name == name)]

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bottom = self.height() - 16.0
        container = QRectF(8, bottom - 69, self.width() - 16, 69)
        # Layered translucent outlines approximate a soft shadow without a blur effect.
        p.setPen(Qt.PenStyle.NoPen)
        for radius in range(8, 0, -1):
            p.setBrush(QColor(0, 0, 0, 3 + (8 - radius)))
            r = container.adjusted(-radius, -radius / 3, radius, radius)
            p.drawRoundedRect(r, 25 + radius, 25 + radius)
        p.setBrush(QColor(31, 34, 42, 222))
        p.setPen(QPen(QColor(255, 255, 255, 55), 1))
        p.drawRoundedRect(container, 24, 24)
        p.setPen(QPen(QColor(255, 255, 255, 15), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(container.adjusted(1, 1, -1, -1), 23, 23)
        centers = self.layout_centers()
        baseline = bottom - 15
        for i, center in enumerate(centers):
            size = self.sizes[i]
            bounce = 0.0
            if i == self.bounce_index:
                phase = min((time.monotonic() - self.bounce_started) / 0.55, 1)
                bounce = 13 * abs(math.sin(phase * 2 * math.pi)) * (1 - phase)
            rect = QRectF(center - size / 2, baseline - size - bounce, size, size)
            if not self.icons[i].isNull():
                self.icons[i].paint(p, rect.toRect())
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(100, 110, 130))
                p.drawRoundedRect(rect, 10, 10)
                p.setPen(Qt.GlobalColor.white)
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.apps[i]['name'][:1].upper())
            if self.running_pids(i):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(240, 240, 245, 225))
                p.drawEllipse(QPointF(center, bottom - 7), 2.2, 2.2)
        if 0 <= self.hovered < len(centers) and self.hover_opacity > 0.01:
            p.save()
            p.setOpacity(self.hover_opacity)
            font = QFont(self.font())
            font.setPointSizeF(9)
            p.setFont(font)
            text = p.fontMetrics().elidedText(self.apps[self.hovered]['name'],
                                               Qt.TextElideMode.ElideRight, max(30, self.width() - 34))
            width = p.fontMetrics().horizontalAdvance(text) + 20
            x = max(4.0, min(centers[self.hovered] - width / 2, self.width() - width - 4.0))
            tip = QRectF(x, 5, width, 25)
            p.setPen(QPen(QColor(255, 255, 255, 45), 1))
            p.setBrush(QColor(38, 40, 47, 235))
            p.drawRoundedRect(tip, 10, 10)
            p.setPen(QColor(250, 250, 250))
            p.drawText(tip, Qt.AlignmentFlag.AlignCenter, text)
            p.restore()
        p.end()

    def mouseMoveEvent(self, event):
        index = self.icon_at(event.position())
        if index != self.hovered:
            self.hovered = index
            self.kick_animation()

    def leaveEvent(self, event):
        self.hovered = -1
        self.kick_animation()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        index = self.icon_at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and index >= 0:
            self.bounce_index = index
            self.bounce_started = time.monotonic()
            self.kick_animation()
            self.launch(index)
        elif event.button() == Qt.MouseButton.RightButton:
            self.context_menu(event.globalPosition().toPoint(), index)

    def launch(self, index):
        if focus_window(self.running_pids(index)):
            return
        path = expanded(self.apps[index]['path'])
        if not os.path.isfile(path):
            QMessageBox.warning(self, 'Cannot launch app', f'File not found:\n{path}')
            return
        try:
            os.startfile(path)
            QTimer.singleShot(1500, self.start_scan)
        except OSError as exc:
            QMessageBox.warning(self, 'Cannot launch app', str(exc))

    def context_menu(self, position, index):
        menu = QMenu(self)
        add = menu.addAction('Add App…')
        remove = menu.addAction('Remove App')
        remove.setEnabled(index >= 0)
        menu.addSeparator()
        quit_action = menu.addAction('Exit Dock')
        chosen = menu.exec(position)
        if chosen == add:
            path, _ = QFileDialog.getOpenFileName(self, 'Pin an app or shortcut', '',
                                                   'Applications and shortcuts (*.exe *.lnk)')
            if path:
                self.add_path(path)
        elif chosen == remove and index >= 0:
            updated = self.apps[:index] + self.apps[index + 1:]
            self.commit(updated)
        elif chosen == quit_action:
            self.close()

    def commit(self, apps):
        try:
            save_apps(apps)
        except OSError as exc:
            QMessageBox.warning(self, 'Could not save apps', str(exc))
            return
        self.apps = apps
        self.rebuild()

    def add_path(self, path):
        if not path.lower().endswith(('.exe', '.lnk')) or not os.path.isfile(path):
            QMessageBox.warning(self, 'Cannot pin app', 'Choose an existing .exe or .lnk file.')
            return
        if any(normalized(app['path']) == normalized(path) for app in self.apps):
            return
        if len(self.apps) >= self.max_apps():
            QMessageBox.information(self, 'Dock is full', 'There is no room for another icon on the primary screen.')
            return
        self.commit(self.apps + [{'name': Path(path).stem, 'path': path, 'icon': ''}])

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if any(url.isLocalFile() and url.toLocalFile().lower().endswith(('.exe', '.lnk')) for url in urls):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile() and url.toLocalFile().lower().endswith(('.exe', '.lnk')):
                self.add_path(url.toLocalFile())
        event.acceptProposedAction()

    def closeEvent(self, event):
        self.scan_timer.stop()
        self.animation.stop()
        # Ensure the worker has finished before destroying its signal object.
        self.pool.waitForDone()
        event.accept()


def main():
    if sys.platform != 'win32':
        print('This dock requires Windows 10 or Windows 11.', file=sys.stderr)
        return 1
    app = QApplication(sys.argv)
    app.setApplicationName('Floating Dock')
    app.setQuitOnLastWindowClosed(True)
    try:
        apps = load_apps()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        QMessageBox.critical(None, 'Invalid apps.json', f'Could not load {APPS_FILE}:\n{exc}')
        return 1
    dock = Dock(apps)
    if len(apps) > dock.max_apps():
        QMessageBox.critical(None, 'Too many pinned apps',
                             f'This screen supports up to {dock.max_apps()} icons. Edit apps.json and restart.')
        return 1
    dock.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
