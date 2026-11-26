import os
import sys
import time
import math
import ctypes
import tempfile
import platform
import subprocess
import shutil
import multiprocessing
from collections import deque
from datetime import datetime

import psutil

from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, QProcess, QThread, Signal
from PySide6.QtGui import (
    QColor, QPainter, QPen, QFont, QLinearGradient,
    QPainterPath, QBrush
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton,
    QVBoxLayout, QHBoxLayout, QStackedWidget, QProgressBar, QDialog,
    QPlainTextEdit, QMessageBox, QGridLayout, QSizePolicy, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QLineEdit,
    QScrollArea, QCheckBox, QGraphicsDropShadowEffect
)


APP_NAME = "TOOLKIT"
APP_VERSION = "1.3.0"


# ============================================================
# LOGGING
# ============================================================

class AppLogger:
    def __init__(self):
        self.messages = deque(maxlen=300)

    def log(self, message, level="INFO"):
        timestamp = datetime.now().strftime("%H:%M:%S")
        entry = f"[{timestamp}] [{level}] {message}"
        self.messages.append(entry)
        print(entry)


logger = AppLogger()


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def format_bytes(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "N/A"

    units = ["B", "KB", "MB", "GB", "TB"]

    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}"
        value /= 1024

    return "N/A"


def safe_percent(value):
    try:
        return max(0.0, min(100.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


def _cpu_burn_task(iterations):
    """Helper function for multiprocessing CPU benchmark."""
    acc = 0.0
    for i in range(1, iterations):
        acc += math.sqrt(i) * math.sin(i)
    return acc


def apply_glow(widget, color="#06b6d4", blur=22):
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(blur)
    shadow.setOffset(0, 4)
    c = QColor(color)
    c.setAlpha(45)
    shadow.setColor(c)
    widget.setGraphicsEffect(shadow)


# ============================================================
# BACKGROUND WORKERS (CLEANER & BENCHMARK)
# ============================================================

class CleanerWorker(QThread):
    progress = Signal(str)
    finished_scan = Signal(dict)
    finished_clean = Signal(int, int)

    def __init__(self, mode="scan", targets=None):
        super().__init__()
        self.mode = mode
        self.targets = targets or {}

    def get_target_paths(self):
        return {
            "user_temp": [tempfile.gettempdir()],
            "win_temp": [os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "Temp")],
            "prefetch": [os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "Prefetch")]
        }

    def scan_directory(self, folder):
        total_size = 0
        file_count = 0
        if not os.path.exists(folder):
            return 0, 0

        for root, dirs, files in os.walk(folder):
            for f in files:
                fp = os.path.join(root, f)
                try:
                    total_size += os.path.getsize(fp)
                    file_count += 1
                except OSError:
                    pass
        return total_size, file_count

    def clean_directory(self, folder):
        freed_bytes = 0
        deleted_files = 0
        if not os.path.exists(folder):
            return 0, 0

        for item in os.listdir(folder):
            item_path = os.path.join(folder, item)
            try:
                if os.path.isfile(item_path) or os.path.islink(item_path):
                    size = os.path.getsize(item_path)
                    os.unlink(item_path)
                    freed_bytes += size
                    deleted_files += 1
                elif os.path.isdir(item_path):
                    dir_size, dir_files = self.scan_directory(item_path)
                    shutil.rmtree(item_path, ignore_errors=False)
                    freed_bytes += dir_size
                    deleted_files += dir_files
            except OSError:
                pass
        return freed_bytes, deleted_files

    def empty_recycle_bin(self):
        if platform.system() != "Windows":
            return
        try:
            ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 7)
        except Exception:
            pass

    def run(self):
        paths = self.get_target_paths()

        if self.mode == "scan":
            results = {}
            for key, folders in paths.items():
                self.progress.emit(f"Scanning {key}...")
                size_sum = 0
                count_sum = 0
                for folder in folders:
                    s, c = self.scan_directory(folder)
                    size_sum += s
                    count_sum += c
                results[key] = (size_sum, count_sum)
            self.finished_scan.emit(results)

        elif self.mode == "clean":
            total_freed = 0
            total_deleted = 0

            for key, enabled in self.targets.items():
                if not enabled:
                    continue

                if key == "recycle_bin":
                    self.progress.emit("Emptying Recycle Bin...")
                    self.empty_recycle_bin()
                    continue

                if key in paths:
                    self.progress.emit(f"Cleaning {key}...")
                    for folder in paths[key]:
                        freed, deleted = self.clean_directory(folder)
                        total_freed += freed
                        total_deleted += deleted

            self.finished_clean.emit(total_freed, total_deleted)


class BenchmarkWorker(QThread):
    status_update = Signal(str, int)
    benchmark_finished = Signal(dict)

    def run(self):
        results = {}

        # 1. CPU Single-Core Test
        self.status_update.emit("Running CPU Single-Core benchmark...", 15)
        iterations_single = 3_500_000
        t0 = time.perf_counter()
        _cpu_burn_task(iterations_single)
        t1 = time.perf_counter()
        single_duration = max(t1 - t0, 0.001)
        single_score = int((iterations_single / single_duration) / 1500)
        results["cpu_single"] = single_score

        # 2. CPU Multi-Core Test
        self.status_update.emit("Running CPU Multi-Core benchmark...", 45)
        cores = psutil.cpu_count(logical=True) or 2
        iterations_multi = 3_000_000
        t0 = time.perf_counter()
        try:
            with multiprocessing.Pool(processes=cores) as pool:
                pool.map(_cpu_burn_task, [iterations_multi] * cores)
        except Exception:
            for _ in range(cores):
                _cpu_burn_task(iterations_multi)
        t1 = time.perf_counter()
        multi_duration = max(t1 - t0, 0.001)
        multi_score = int(((iterations_multi * cores) / multi_duration) / 1500)
        results["cpu_multi"] = multi_score

        # 3. RAM Bandwidth Test
        self.status_update.emit("Running RAM speed benchmark...", 70)
        block_size = 64 * 1024 * 1024  # 64 MB
        t0 = time.perf_counter()
        buf_a = bytearray(block_size)
        buf_b = bytearray(buf_a)
        del buf_a, buf_b
        t1 = time.perf_counter()
        ram_duration = max(t1 - t0, 0.001)
        ram_mb_s = (64 * 2) / ram_duration
        results["ram_speed"] = f"{ram_mb_s:.0f} MB/s"

        # 4. Disk Sequential Write/Read Test
        self.status_update.emit("Running Disk I/O benchmark...", 90)
        temp_file = os.path.join(tempfile.gettempdir(), "toolkit_bench_tmp.bin")
        test_data = os.urandom(32 * 1024 * 1024)  # 32 MB
        try:
            t0 = time.perf_counter()
            with open(temp_file, "wb") as f:
                f.write(test_data)
                f.flush()
                os.fsync(f.fileno())
            t1 = time.perf_counter()
            write_speed = 32 / max(t1 - t0, 0.001)

            t0 = time.perf_counter()
            with open(temp_file, "rb") as f:
                _ = f.read()
            t1 = time.perf_counter()
            read_speed = 32 / max(t1 - t0, 0.001)

            results["disk_write"] = f"{write_speed:.0f} MB/s"
            results["disk_read"] = f"{read_speed:.0f} MB/s"
        except Exception:
            results["disk_write"] = "N/A"
            results["disk_read"] = "N/A"
        finally:
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except OSError:
                    pass

        results["total_score"] = int((single_score * 0.4) + (multi_score * 0.6))
        self.status_update.emit("Benchmark complete!", 100)
        self.benchmark_finished.emit(results)


# ============================================================
# MODERN 21ST CENTURY GRAPHICAL COMPONENTS
# ============================================================

class Gauge(QWidget):
    def __init__(self, title, subtitle="UTILIZATION", color_start="#06b6d4", color_end="#3b82f6", parent=None):
        super().__init__(parent)
        self.title = title
        self.subtitle = subtitle
        self.color_start = QColor(color_start)
        self.color_end = QColor(color_end)
        self.value = 0.0
        self.setMinimumSize(195, 195)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding
        )

    def set_value(self, value):
        self.value = safe_percent(value)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        side = min(self.width(), self.height()) - 34
        rect = QRectF(
            (self.width() - side) / 2,
            (self.height() - side) / 2 - 4,
            side,
            side
        )

        # Outer subtle track ring
        bg_pen = QPen(QColor("#1e293b"), 13)
        bg_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(bg_pen)
        painter.drawArc(rect, 225 * 16, -270 * 16)

        # Inner decorative thin ring
        inner_rect = rect.adjusted(16, 16, -16, -16)
        inner_pen = QPen(QColor(255, 255, 255, 14), 1.5)
        painter.setPen(inner_pen)
        painter.drawArc(inner_rect, 225 * 16, -270 * 16)

        # Gradient progress arc + soft glow
        if self.value > 0:
            gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
            gradient.setColorAt(0.0, self.color_start)
            gradient.setColorAt(1.0, self.color_end)

            # Soft outer glow stroke
            glow_color = QColor(self.color_start)
            glow_color.setAlpha(45)
            glow_pen = QPen(glow_color, 21)
            glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(glow_pen)
            painter.drawArc(rect, 225 * 16, int(-270 * 16 * self.value / 100))

            # Main crisp gradient arc
            fg_pen = QPen(QBrush(gradient), 13)
            fg_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(fg_pen)
            painter.drawArc(rect, 225 * 16, int(-270 * 16 * self.value / 100))

        # Main percentage text
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(QFont("Segoe UI", 26, QFont.Weight.Bold))
        text_rect = QRectF(rect.left(), rect.top() - 8, rect.width(), rect.height())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, f"{self.value:.0f}%")

        # Subtitle inside gauge
        painter.setPen(QColor("#64748b"))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        sub_rect = QRectF(rect.left(), rect.top() + 26, rect.width(), rect.height())
        painter.drawText(sub_rect, Qt.AlignmentFlag.AlignCenter, self.subtitle)

        # Bottom label
        painter.setPen(self.color_start)
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        painter.drawText(
            QRectF(0, self.height() - 26, self.width(), 22),
            Qt.AlignmentFlag.AlignCenter,
            self.title
        )


class PerformanceGraph(QWidget):
    def __init__(self, line_color="#06b6d4", parent=None):
        super().__init__(parent)
        self.values = deque([0.0] * 60, maxlen=60)
        self.line_color = QColor(line_color)
        self.setMinimumHeight(200)

    def add_value(self, value):
        self.values.append(safe_percent(value))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(10, 14, -10, -10)

        # Subtle horizontal grid lines + labels
        grid_pen = QPen(QColor(255, 255, 255, 16), 1, Qt.PenStyle.DashLine)
        painter.setFont(QFont("Segoe UI", 8))

        for i in range(1, 5):
            y = rect.top() + rect.height() * i / 5
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))

            pct = 100 - (i * 20)
            painter.setPen(QColor("#475569"))
            painter.drawText(QPointF(rect.left() + 4, y - 4), f"{pct}%")

        if len(self.values) < 2:
            return

        points = []
        for index, value in enumerate(self.values):
            x = rect.left() + rect.width() * index / (len(self.values) - 1)
            y = rect.bottom() - rect.height() * value / 100.0
            points.append(QPointF(x, y))

        # Build smooth curve path
        line_path = QPainterPath()
        line_path.moveTo(points[0])
        for i in range(1, len(points)):
            mid_x = (points[i - 1].x() + points[i].x()) / 2
            c1 = QPointF(mid_x, points[i - 1].y())
            c2 = QPointF(mid_x, points[i].y())
            line_path.cubicTo(c1, c2, points[i])

        # Area fill under curve
        fill_path = QPainterPath(line_path)
        fill_path.lineTo(points[-1].x(), rect.bottom())
        fill_path.lineTo(points[0].x(), rect.bottom())
        fill_path.closeSubpath()

        area_grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        c_top = QColor(self.line_color)
        c_top.setAlpha(75)
        c_bottom = QColor(self.line_color)
        c_bottom.setAlpha(0)
        area_grad.setColorAt(0.0, c_top)
        area_grad.setColorAt(1.0, c_bottom)

        painter.fillPath(fill_path, area_grad)

        # Glow under line
        glow_c = QColor(self.line_color)
        glow_c.setAlpha(60)
        painter.setPen(QPen(glow_c, 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(line_path)

        # Crisp main line
        painter.setPen(QPen(self.line_color, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(line_path)

        # Pulsing dot at the latest point
        last_pt = points[-1]
        painter.setBrush(QColor("#ffffff"))
        painter.setPen(QPen(self.line_color, 2.5))
        painter.drawEllipse(last_pt, 4.0, 4.0)


class StatCard(QFrame):
    def __init__(self, title, value="--", subtitle="", accent="#06b6d4", parent=None):
        super().__init__(parent)
        self.setObjectName("StatCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(6)

        top_row = QHBoxLayout()
        self.title_label = QLabel(title)
        self.title_label.setObjectName("CardTitle")

        dot = QLabel("●")
        dot.setStyleSheet(f"color: {accent}; font-size: 9px; background: transparent;")

        top_row.addWidget(self.title_label)
        top_row.addStretch()
        top_row.addWidget(dot)

        self.value_label = QLabel(value)
        self.value_label.setObjectName("CardValue")

        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("CardSubtitle")

        layout.addLayout(top_row)
        layout.addWidget(self.value_label)
        layout.addWidget(self.subtitle_label)
        layout.addStretch()

    def set_value(self, value):
        self.value_label.setText(str(value))

    def set_subtitle(self, value):
        self.subtitle_label.setText(str(value))


class InfoCard(QFrame):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        self.title = QLabel(title)
        self.title.setObjectName("SectionTitle")
        layout.addWidget(self.title)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("background-color: #1e293b; max-height: 1px; border: none;")
        layout.addWidget(line)

        self.content = QVBoxLayout()
        self.content.setSpacing(10)
        layout.addLayout(self.content)

    def add_info(self, name, value):
        row = QHBoxLayout()

        left = QLabel(name)
        left.setObjectName("Muted")

        right = QLabel(str(value))
        right.setObjectName("InfoValue")
        right.setAlignment(Qt.AlignmentFlag.AlignRight)

        row.addWidget(left)
        row.addWidget(right)

        self.content.addLayout(row)
        return right


# ============================================================
# LOG WINDOW
# ============================================================

class LogWindow(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowTitle("TOOLKIT — System Logs")
        self.resize(780, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        header = QLabel("REAL-TIME SYSTEM & APPLICATION LOGS")
        header.setObjectName("SectionTitle")
        layout.addWidget(header)

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText("\n".join(logger.messages))
        layout.addWidget(self.text)

        buttons = QHBoxLayout()

        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)

        clear = QPushButton("Clear Logs")
        clear.setObjectName("DangerButton")
        clear.clicked.connect(self.clear_logs)

        close = QPushButton("Close")
        close.setObjectName("PrimaryButton")
        close.clicked.connect(self.accept)

        buttons.addWidget(refresh)
        buttons.addWidget(clear)
        buttons.addStretch()
        buttons.addWidget(close)

        layout.addLayout(buttons)

    def refresh(self):
        self.text.setPlainText("\n".join(logger.messages))

    def clear_logs(self):
        logger.messages.clear()
        self.refresh()


# ============================================================
# MAIN APPLICATION
# ============================================================

class PCToolkit(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle(f"{APP_NAME}  •  v{APP_VERSION}")
        self.resize(1280, 840)
        self.setMinimumSize(1020, 700)

        self.last_network = psutil.net_io_counters()
        self.last_network_time = time.time()

        self.gpu_process = None
        self.gpu_available = False
        self.gpu_query_running = False

        self.cleaner_worker = None
        self.benchmark_worker = None

        self.gpu_info = {
            "name": "NVIDIA GPU not detected",
            "usage": None,
            "temperature": None,
            "memory_used": None,
            "memory_total": None,
            "power": None
        }

        self.current_page = "Dashboard"

        self.init_ui()
        self.init_timers()
        self.update_all()

        logger.log("TOOLKIT UI 2.0 initialized successfully.")
        logger.log(f"Application version: {APP_VERSION}")

        self.check_gpu_support()

    # --------------------------------------------------------
    # USER INTERFACE
    # --------------------------------------------------------

    def init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # --- MODERN SIDEBAR ---
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(240)

        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(18, 24, 18, 20)
        sidebar_layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_badge = QLabel("◈")
        brand_badge.setStyleSheet("color: #06b6d4; font-size: 24px; font-weight: bold; background: transparent;")
        logo = QLabel("TOOLKIT")
        logo.setObjectName("Logo")

        brand_row.addWidget(brand_badge)
        brand_row.addSpacing(6)
        brand_row.addWidget(logo)
        brand_row.addStretch()
        sidebar_layout.addLayout(brand_row)

        version = QLabel(f"SYSTEM SUITE  •  v{APP_VERSION}")
        version.setObjectName("Version")
        sidebar_layout.addWidget(version)
        sidebar_layout.addSpacing(22)

        nav_label = QLabel("NAVIGATION")
        nav_label.setStyleSheet("color: #475569; font-size: 8pt; font-weight: bold; letter-spacing: 1.5px; padding-left: 8px; background: transparent;")
        sidebar_layout.addWidget(nav_label)
        sidebar_layout.addSpacing(4)

        self.stack = QStackedWidget()
        self.pages = {}
        self.nav_buttons = {}

        navigation = [
            ("Dashboard", "⌂"),
            ("Performance", "◉"),
            ("Hardware", "▦"),
            ("Storage", "▤"),
            ("Processes", "☷"),
            ("Cleaner", "✦"),
            ("Benchmark", "⚡"),
            ("Tools", "⚙"),
            ("Settings", "☰"),
            ("About", "ⓘ")
        ]

        for name, symbol in navigation:
            button = QPushButton(f"  {symbol}    {name}")
            button.setObjectName("NavButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)

            button.clicked.connect(
                lambda checked=False, page=name: self.show_page(page)
            )

            self.nav_buttons[name] = button
            sidebar_layout.addWidget(button)

        sidebar_layout.addStretch()

        logs_button = QPushButton("  ◷    System Logs")
        logs_button.setObjectName("NavButton")
        logs_button.setCursor(Qt.CursorShape.PointingHandCursor)
        logs_button.clicked.connect(self.show_logs)
        sidebar_layout.addWidget(logs_button)
        sidebar_layout.addSpacing(10)

        # Online status pill
        status_pill = QFrame()
        status_pill.setStyleSheet("""
            QFrame {
                background-color: rgba(16, 185, 129, 0.12);
                border: 1px solid rgba(16, 185, 129, 0.35);
                border-radius: 10px;
            }
        """)
        pill_layout = QHBoxLayout(status_pill)
        pill_layout.setContentsMargins(12, 8, 12, 8)
        status = QLabel("●  ENGINE ONLINE")
        status.setObjectName("OnlineStatus")
        pill_layout.addWidget(status)

        sidebar_layout.addWidget(status_pill)
        main_layout.addWidget(self.sidebar)

        # --- MAIN CONTENT AREA ---
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(28, 22, 28, 16)
        right_layout.setSpacing(18)

        # Top glass header bar
        header_bar = QFrame()
        header_bar.setObjectName("HeaderBar")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(20, 14, 20, 14)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.page_title = QLabel("Dashboard")
        self.page_title.setObjectName("PageTitle")

        self.page_subtitle = QLabel("Real-time telemetry & system diagnostics")
        self.page_subtitle.setObjectName("HeaderSub")

        title_col.addWidget(self.page_title)
        title_col.addWidget(self.page_subtitle)

        self.clock_label = QLabel()
        self.clock_label.setObjectName("Clock")

        header.addLayout(title_col)
        header.addStretch()
        header.addWidget(self.clock_label)

        right_layout.addWidget(header_bar)

        self.stack.setObjectName("PageStack")
        right_layout.addWidget(self.stack)

        main_layout.addWidget(right)

        self.create_pages()

        self.statusBar().showMessage("TOOLKIT Engine ready.")

        self.apply_styles()
        self.show_page("Dashboard")

    def create_pages(self):
        self.add_page("Dashboard", self.create_dashboard())
        self.add_page("Performance", self.create_performance_page())
        self.add_page("Hardware", self.create_hardware_page())
        self.add_page("Storage", self.create_storage_page())
        self.add_page("Processes", self.create_processes_page())
        self.add_page("Cleaner", self.create_cleaner_page())
        self.add_page("Benchmark", self.create_benchmark_page())
        self.add_page("Tools", self.create_tools_page())
        self.add_page("Settings", self.create_settings_page())
        self.add_page("About", self.create_about_page())

    def add_page(self, name, widget):
        self.pages[name] = widget
        self.stack.addWidget(widget)

    def make_scroll_page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(2, 2, 10, 14)
        layout.setSpacing(18)

        scroll.setWidget(content)
        return scroll, content, layout

    def show_page(self, name):
        if name not in self.pages:
            return

        subtitles = {
            "Dashboard": "Real-time telemetry & system diagnostics",
            "Performance": "Live hardware load, thermals & memory metrics",
            "Hardware": "Detected system architecture & component specifications",
            "Storage": "Local drives, partitions & capacity breakdown",
            "Processes": "Active background tasks & memory allocation",
            "Cleaner": "Temporary cache analysis & disk space recovery",
            "Benchmark": "Synthetic multi-threaded CPU, RAM & I/O stress test",
            "Tools": "Direct launchpad for native Windows administration utilities",
            "Settings": "Interface configuration & telemetry intervals",
            "About": "Application build details & architecture overview"
        }

        self.current_page = name
        self.stack.setCurrentWidget(self.pages[name])
        self.page_title.setText(name)
        self.page_subtitle.setText(subtitles.get(name, ""))

        for page, button in self.nav_buttons.items():
            button.setChecked(page == name)

        if name == "Processes":
            self.refresh_processes()

        if name == "Storage":
            self.refresh_storage()

        self.statusBar().showMessage(f"Active module: {name}", 2500)

    # --------------------------------------------------------
    # DASHBOARD
    # --------------------------------------------------------

    def create_dashboard(self):
        scroll, content, layout = self.make_scroll_page()

        gauges = QHBoxLayout()
        gauges.setSpacing(16)

        self.cpu_gauge = Gauge("PROCESSOR", "CPU LOAD", "#06b6d4", "#3b82f6")
        self.ram_gauge = Gauge("MEMORY", "RAM USAGE", "#8b5cf6", "#ec4899")

        for gauge, glow_col in ((self.cpu_gauge, "#06b6d4"), (self.ram_gauge, "#8b5cf6")):
            panel = QFrame()
            panel.setObjectName("Panel")
            apply_glow(panel, glow_col, 24)

            panel_layout = QVBoxLayout(panel)
            panel_layout.setContentsMargins(14, 14, 14, 14)
            panel_layout.addWidget(gauge)

            gauges.addWidget(panel)

        layout.addLayout(gauges)

        cards = QGridLayout()
        cards.setSpacing(14)

        self.disk_card = StatCard("SYSTEM DRIVE (C:)", "--", "Primary OS partition usage", "#06b6d4")
        self.download_card = StatCard("NETWORK DOWN", "--", "Real-time download speed", "#10b981")
        self.upload_card = StatCard("NETWORK UP", "--", "Real-time upload speed", "#8b5cf6")
        self.uptime_card = StatCard("SYSTEM UPTIME", "--", "Continuous active runtime", "#f59e0b")

        card_list = [
            self.disk_card,
            self.download_card,
            self.upload_card,
            self.uptime_card
        ]

        for index, card in enumerate(card_list):
            cards.addWidget(card, index // 2, index % 2)

        layout.addLayout(cards)

        graph_panel = QFrame()
        graph_panel.setObjectName("Panel")
        apply_glow(graph_panel, "#06b6d4", 20)

        graph_layout = QVBoxLayout(graph_panel)
        graph_layout.setContentsMargins(20, 16, 20, 16)
        graph_layout.setSpacing(8)

        graph_header = QHBoxLayout()
        graph_title = QLabel("LIVE CPU TELEMETRY (60s HISTORY)")
        graph_title.setObjectName("SectionTitle")
        graph_badge = QLabel("REAL-TIME")
        graph_badge.setStyleSheet("""
            color: #06b6d4;
            background-color: rgba(6, 182, 212, 0.14);
            border: 1px solid rgba(6, 182, 212, 0.35);
            border-radius: 6px;
            padding: 2px 8px;
            font-size: 8pt;
            font-weight: bold;
        """)
        graph_header.addWidget(graph_title)
        graph_header.addStretch()
        graph_header.addWidget(graph_badge)

        self.cpu_graph = PerformanceGraph("#06b6d4")

        graph_layout.addLayout(graph_header)
        graph_layout.addWidget(self.cpu_graph)

        layout.addWidget(graph_panel)
        layout.addStretch()

        return scroll

    # --------------------------------------------------------
    # PERFORMANCE
    # --------------------------------------------------------

    def create_performance_page(self):
        scroll, content, layout = self.make_scroll_page()

        cpu_panel = QFrame()
        cpu_panel.setObjectName("Panel")
        cpu_layout = QVBoxLayout(cpu_panel)
        cpu_layout.setContentsMargins(20, 18, 20, 18)
        cpu_layout.setSpacing(10)

        cpu_title = QLabel("PROCESSOR TELEMETRY")
        cpu_title.setObjectName("SectionTitle")
        cpu_layout.addWidget(cpu_title)

        self.performance_cpu = QLabel("-- %")
        self.performance_cpu.setObjectName("BigValue")
        cpu_layout.addWidget(self.performance_cpu)

        self.cpu_progress = QProgressBar()
        self.cpu_progress.setTextVisible(False)
        cpu_layout.addWidget(self.cpu_progress)

        self.performance_cpu_details = QLabel("Loading...")
        self.performance_cpu_details.setObjectName("Muted")
        cpu_layout.addWidget(self.performance_cpu_details)

        layout.addWidget(cpu_panel)

        ram_panel = QFrame()
        ram_panel.setObjectName("Panel")
        ram_layout = QVBoxLayout(ram_panel)
        ram_layout.setContentsMargins(20, 18, 20, 18)
        ram_layout.setSpacing(10)

        ram_title = QLabel("MEMORY ALLOCATION")
        ram_title.setObjectName("SectionTitle")
        ram_layout.addWidget(ram_title)

        self.performance_ram = QLabel("--")
        self.performance_ram.setObjectName("BigValuePurple")
        ram_layout.addWidget(self.performance_ram)

        self.ram_progress = QProgressBar()
        self.ram_progress.setObjectName("PurpleBar")
        self.ram_progress.setTextVisible(False)
        ram_layout.addWidget(self.ram_progress)

        self.performance_ram_details = QLabel("Loading...")
        self.performance_ram_details.setObjectName("Muted")
        ram_layout.addWidget(self.performance_ram_details)

        layout.addWidget(ram_panel)

        gpu_panel = QFrame()
        gpu_panel.setObjectName("Panel")
        gpu_layout = QVBoxLayout(gpu_panel)
        gpu_layout.setContentsMargins(20, 18, 20, 18)
        gpu_layout.setSpacing(10)

        gpu_title = QLabel("GRAPHICS PROCESSOR (GPU)")
        gpu_title.setObjectName("SectionTitle")
        gpu_layout.addWidget(gpu_title)

        self.gpu_name_label = QLabel("Checking NVIDIA GPU availability...")
        self.gpu_name_label.setObjectName("BigValueEmerald")
        gpu_layout.addWidget(self.gpu_name_label)

        gpu_stats_grid = QGridLayout()
        gpu_stats_grid.setSpacing(10)

        self.gpu_usage_label = QLabel("Usage: --")
        self.gpu_temp_label = QLabel("Temperature: --")
        self.gpu_memory_label = QLabel("VRAM: --")
        self.gpu_power_label = QLabel("Power: --")

        for idx, label in enumerate((
            self.gpu_usage_label,
            self.gpu_temp_label,
            self.gpu_memory_label,
            self.gpu_power_label
        )):
            label.setObjectName("InfoValue")
            gpu_stats_grid.addWidget(label, idx // 2, idx % 2)

        gpu_layout.addLayout(gpu_stats_grid)

        self.gpu_progress = QProgressBar()
        self.gpu_progress.setObjectName("EmeraldBar")
        self.gpu_progress.setTextVisible(False)
        gpu_layout.addWidget(self.gpu_progress)

        self.gpu_note = QLabel("Available readings depend on your graphics card and driver.")
        self.gpu_note.setObjectName("Muted")
        self.gpu_note.setWordWrap(True)
        gpu_layout.addWidget(self.gpu_note)

        layout.addWidget(gpu_panel)
        layout.addStretch()

        return scroll

    # --------------------------------------------------------
    # HARDWARE
    # --------------------------------------------------------

    def create_hardware_page(self):
        scroll, content, layout = self.make_scroll_page()

        system = InfoCard("OPERATING SYSTEM")
        system.add_info("OS Platform", platform.system())
        system.add_info("Build Version", platform.version())
        system.add_info("Architecture", platform.machine())
        system.add_info("Host Name", platform.node())
        system.add_info("Python Runtime", platform.python_version())

        cpu = InfoCard("CENTRAL PROCESSOR")
        cpu.add_info("Processor Model", platform.processor() or "Unavailable")
        cpu.add_info("Physical Cores", psutil.cpu_count(logical=False))
        cpu.add_info("Logical Threads", psutil.cpu_count(logical=True))

        memory = psutil.virtual_memory()

        ram = InfoCard("SYSTEM MEMORY")
        ram.add_info("Total Installed RAM", format_bytes(memory.total))
        ram.add_info("Available Free RAM", format_bytes(memory.available))

        gpu = InfoCard("GRAPHICS HARDWARE")
        self.hardware_gpu_label = gpu.add_info("Primary GPU", "Detecting...")

        for card in (system, cpu, ram, gpu):
            layout.addWidget(card)

        layout.addStretch()
        return scroll

    # --------------------------------------------------------
    # STORAGE
    # --------------------------------------------------------

    def create_storage_page(self):
        scroll, content, layout = self.make_scroll_page()

        self.storage_container = QVBoxLayout()
        self.storage_container.setSpacing(14)
        layout.addLayout(self.storage_container)

        refresh = QPushButton("↻  Refresh Storage Drives")
        refresh.setObjectName("PrimaryButton")
        refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh.clicked.connect(self.refresh_storage)

        layout.addWidget(refresh)
        layout.addStretch()
        return scroll

    def refresh_storage(self):
        if not hasattr(self, "storage_container"):
            return

        while self.storage_container.count():
            item = self.storage_container.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        try:
            partitions = psutil.disk_partitions(all=False)

            for partition in partitions:
                try:
                    usage = psutil.disk_usage(partition.mountpoint)
                except (PermissionError, OSError):
                    continue

                card = QFrame()
                card.setObjectName("Panel")
                card_layout = QVBoxLayout(card)
                card_layout.setContentsMargins(20, 16, 20, 16)
                card_layout.setSpacing(8)

                top_row = QHBoxLayout()
                name = QLabel(f"▤  {partition.device}  ({partition.mountpoint})")
                name.setObjectName("SectionTitle")

                pct_badge = QLabel(f"{usage.percent:.1f}% USED")
                pct_badge.setStyleSheet("color: #06b6d4; font-weight: bold; font-size: 9pt; background: transparent;")

                top_row.addWidget(name)
                top_row.addStretch()
                top_row.addWidget(pct_badge)

                details = QLabel(
                    f"Used: {format_bytes(usage.used)}   •   "
                    f"Free: {format_bytes(usage.free)}   •   "
                    f"Total: {format_bytes(usage.total)}"
                )
                details.setObjectName("Muted")

                progress = QProgressBar()
                progress.setValue(int(usage.percent))
                progress.setTextVisible(False)

                card_layout.addLayout(top_row)
                card_layout.addWidget(details)
                card_layout.addWidget(progress)

                self.storage_container.addWidget(card)

        except Exception as error:
            logger.log(f"Error loading drives: {error}", "ERROR")

    # --------------------------------------------------------
    # PROCESS MANAGER
    # --------------------------------------------------------

    def create_processes_page(self):
        scroll, content, layout = self.make_scroll_page()

        controls = QHBoxLayout()
        controls.setSpacing(10)

        self.process_search = QLineEdit()
        self.process_search.setPlaceholderText("🔍  Filter running processes by name...")
        self.process_search.textChanged.connect(self.filter_processes)

        refresh = QPushButton("↻  Refresh")
        refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh.clicked.connect(self.refresh_processes)

        end_process = QPushButton("✕  End Process")
        end_process.clicked.connect(self.end_selected_process)
        end_process.setObjectName("DangerButton")
        end_process.setCursor(Qt.CursorShape.PointingHandCursor)

        controls.addWidget(self.process_search)
        controls.addWidget(refresh)
        controls.addWidget(end_process)

        layout.addLayout(controls)

        self.process_table = QTableWidget(0, 4)
        self.process_table.setHorizontalHeaderLabels([
            "PID",
            "PROCESS NAME",
            "MEMORY (RAM)",
            "STATUS"
        ])

        self.process_table.setAlternatingRowColors(True)
        self.process_table.setShowGrid(False)
        self.process_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.process_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.process_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.process_table.verticalHeader().setVisible(False)
        self.process_table.verticalHeader().setDefaultSectionSize(36)

        self.process_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.process_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.process_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.process_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

        layout.addWidget(self.process_table)
        return scroll

    def refresh_processes(self):
        if not hasattr(self, "process_table"):
            return

        search = self.process_search.text().lower()
        rows = []

        for process in psutil.process_iter(["pid", "name", "memory_info", "status"]):
            try:
                info = process.info
                name = info.get("name") or "Unknown process"

                if search and search not in name.lower():
                    continue

                memory = info.get("memory_info")
                memory_value = memory.rss if memory else 0

                rows.append((
                    info.get("pid", 0),
                    name,
                    memory_value,
                    info.get("status", "N/A")
                ))

            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        rows.sort(key=lambda item: item[2], reverse=True)

        self.process_table.setSortingEnabled(False)
        self.process_table.setRowCount(len(rows))

        for row, data in enumerate(rows):
            pid, name, memory, status = data
            values = [
                str(pid),
                name,
                format_bytes(memory),
                str(status).upper()
            ]

            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                self.process_table.setItem(row, column, item)

        self.process_table.setSortingEnabled(True)
        self.process_table.sortItems(2, Qt.SortOrder.DescendingOrder)

        self.statusBar().showMessage(f"Loaded {len(rows)} active processes.", 2500)

    def filter_processes(self):
        self.refresh_processes()

    def end_selected_process(self):
        selected = self.process_table.selectionModel().selectedRows()

        if not selected:
            QMessageBox.information(self, "TOOLKIT", "Please select a process first.")
            return

        row = selected[0].row()
        pid_item = self.process_table.item(row, 0)
        name_item = self.process_table.item(row, 1)

        if not pid_item:
            return

        pid = int(pid_item.text())
        name = name_item.text() if name_item else "Unknown process"

        answer = QMessageBox.question(
            self,
            "End Process",
            f"Are you sure you want to terminate {name} (PID {pid})?\n\nUnsaved data may be lost.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            process = psutil.Process(pid)
            process.terminate()
            try:
                process.wait(timeout=3)
            except psutil.TimeoutExpired:
                process.kill()

            logger.log(f"Process ended: {name}, PID {pid}.")
            self.statusBar().showMessage(f"Process {name} terminated.", 3500)
            self.refresh_processes()

        except psutil.NoSuchProcess:
            QMessageBox.warning(self, "Process Not Found", "The process has already stopped.")
        except psutil.AccessDenied:
            QMessageBox.warning(self, "Access Denied", "Elevated administrator privileges required.")
        except Exception as error:
            logger.log(f"Error terminating process: {error}", "ERROR")
            QMessageBox.critical(self, "Error", str(error))

    # --------------------------------------------------------
    # SYSTEM CLEANER
    # --------------------------------------------------------

    def create_cleaner_page(self):
        scroll, content, layout = self.make_scroll_page()

        summary_card = StatCard(
            "RECLAIMABLE DISK SPACE",
            "0.0 B",
            "Run a system scan to analyze temporary cache & junk files",
            "#06b6d4"
        )
        apply_glow(summary_card, "#06b6d4", 20)
        self.cleaner_summary_card = summary_card
        layout.addWidget(summary_card)

        options_panel = QFrame()
        options_panel.setObjectName("Panel")
        options_layout = QVBoxLayout(options_panel)
        options_layout.setContentsMargins(20, 18, 20, 18)
        options_layout.setSpacing(14)

        options_title = QLabel("CLEANUP TARGETS")
        options_title.setObjectName("SectionTitle")
        options_layout.addWidget(options_title)

        self.cleaner_checks = {}
        self.cleaner_size_labels = {}

        targets = [
            ("user_temp", "User Temporary Files (%TEMP%)", True),
            ("win_temp", "Windows System Temp (C:\\Windows\\Temp)", True),
            ("prefetch", "Windows Prefetch Cache", False),
            ("recycle_bin", "Empty Windows Recycle Bin", True)
        ]

        for key, label_text, default_checked in targets:
            row = QHBoxLayout()
            cb = QCheckBox(label_text)
            cb.setChecked(default_checked)
            self.cleaner_checks[key] = cb

            size_lbl = QLabel("--" if key != "recycle_bin" else "System Bin")
            size_lbl.setStyleSheet("color: #06b6d4; font-weight: bold; font-size: 9pt; background: transparent;")
            size_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.cleaner_size_labels[key] = size_lbl

            row.addWidget(cb)
            row.addStretch()
            row.addWidget(size_lbl)
            options_layout.addLayout(row)

        layout.addWidget(options_panel)

        self.cleaner_status_label = QLabel("Status: Ready to scan.")
        self.cleaner_status_label.setObjectName("Muted")
        layout.addWidget(self.cleaner_status_label)

        buttons_layout = QHBoxLayout()
        buttons_layout.setSpacing(14)

        self.scan_btn = QPushButton("✦  Scan System")
        self.scan_btn.setObjectName("PrimaryButton")
        self.scan_btn.setMinimumHeight(44)
        self.scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scan_btn.clicked.connect(self.start_cleaner_scan)

        self.clean_btn = QPushButton("🗑  Clean Selected")
        self.clean_btn.setObjectName("DangerButton")
        self.clean_btn.setMinimumHeight(44)
        self.clean_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clean_btn.clicked.connect(self.start_cleaner_clean)

        buttons_layout.addWidget(self.scan_btn)
        buttons_layout.addWidget(self.clean_btn)
        layout.addLayout(buttons_layout)

        layout.addStretch()
        return scroll

    def start_cleaner_scan(self):
        if self.cleaner_worker and self.cleaner_worker.isRunning():
            return

        self.scan_btn.setEnabled(False)
        self.clean_btn.setEnabled(False)
        self.cleaner_status_label.setText("Scanning system folders...")

        self.cleaner_worker = CleanerWorker(mode="scan")
        self.cleaner_worker.progress.connect(self.cleaner_status_label.setText)
        self.cleaner_worker.finished_scan.connect(self.on_cleaner_scan_finished)
        self.cleaner_worker.start()

    def on_cleaner_scan_finished(self, results):
        self.scan_btn.setEnabled(True)
        self.clean_btn.setEnabled(True)

        total_bytes = 0
        total_files = 0

        for key, (size_val, count_val) in results.items():
            total_bytes += size_val
            total_files += count_val
            if key in self.cleaner_size_labels:
                self.cleaner_size_labels[key].setText(
                    f"{format_bytes(size_val)}  ({count_val} files)"
                )

        self.cleaner_summary_card.set_value(format_bytes(total_bytes))
        self.cleaner_summary_card.set_subtitle(
            f"Found {total_files} temporary files ready for safe removal"
        )
        self.cleaner_status_label.setText("Scan completed.")
        logger.log(f"Cleaner scan finished: {format_bytes(total_bytes)} found.")

    def start_cleaner_clean(self):
        if self.cleaner_worker and self.cleaner_worker.isRunning():
            return

        selected_targets = {
            key: cb.isChecked() for key, cb in self.cleaner_checks.items()
        }

        if not any(selected_targets.values()):
            QMessageBox.information(self, "Cleaner", "Please select at least one cleanup target.")
            return

        reply = QMessageBox.question(
            self,
            "Confirm Cleanup",
            "Permanently delete the selected temporary files?\n\nActive files locked by Windows will be safely skipped.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        self.scan_btn.setEnabled(False)
        self.clean_btn.setEnabled(False)
        self.cleaner_status_label.setText("Cleaning selected targets...")

        self.cleaner_worker = CleanerWorker(mode="clean", targets=selected_targets)
        self.cleaner_worker.progress.connect(self.cleaner_status_label.setText)
        self.cleaner_worker.finished_clean.connect(self.on_cleaner_clean_finished)
        self.cleaner_worker.start()

    def on_cleaner_clean_finished(self, freed_bytes, deleted_files):
        self.scan_btn.setEnabled(True)
        self.clean_btn.setEnabled(True)

        freed_str = format_bytes(freed_bytes)
        self.cleaner_summary_card.set_value("0.0 B")
        self.cleaner_summary_card.set_subtitle(
            f"Cleanup reclaimed {freed_str} ({deleted_files} files removed)"
        )
        self.cleaner_status_label.setText(f"Cleanup finished! Freed {freed_str}.")
        logger.log(f"System cleanup finished: Freed {freed_str} ({deleted_files} files).")
        self.statusBar().showMessage(f"Cleanup complete: {freed_str} freed.", 4000)

        for key in ("user_temp", "win_temp", "prefetch"):
            if self.cleaner_checks[key].isChecked():
                self.cleaner_size_labels[key].setText("Cleaned")

    # --------------------------------------------------------
    # BENCHMARK
    # --------------------------------------------------------

    def create_benchmark_page(self):
        scroll, content, layout = self.make_scroll_page()

        score_panel = QFrame()
        score_panel.setObjectName("Panel")
        apply_glow(score_panel, "#8b5cf6", 26)
        score_layout = QVBoxLayout(score_panel)
        score_layout.setContentsMargins(24, 24, 24, 24)
        score_layout.setSpacing(10)

        score_title = QLabel("OVERALL TOOLKIT BENCHMARK SCORE")
        score_title.setObjectName("CardTitle")
        score_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.bench_total_score = QLabel("--")
        self.bench_total_score.setObjectName("ScoreHero")
        self.bench_total_score.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.bench_status_label = QLabel("Click 'Start Benchmark' to run multi-component stress tests")
        self.bench_status_label.setObjectName("Muted")
        self.bench_status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.bench_progress = QProgressBar()
        self.bench_progress.setValue(0)
        self.bench_progress.setTextVisible(False)

        score_layout.addWidget(score_title)
        score_layout.addWidget(self.bench_total_score)
        score_layout.addWidget(self.bench_status_label)
        score_layout.addWidget(self.bench_progress)

        layout.addWidget(score_panel)

        grid = QGridLayout()
        grid.setSpacing(14)

        self.bench_single_card = StatCard(
            "CPU SINGLE-CORE", "--", "Single-thread floating-point compute", "#06b6d4"
        )
        self.bench_multi_card = StatCard(
            "CPU MULTI-CORE", "--", f"All {psutil.cpu_count(logical=True)} logical threads active", "#8b5cf6"
        )
        self.bench_ram_card = StatCard(
            "MEMORY BANDWIDTH", "--", "Sequential RAM copy throughput", "#10b981"
        )
        self.bench_disk_card = StatCard(
            "STORAGE I/O", "--", "Sequential Write / Read speed", "#f59e0b"
        )

        bench_cards = [
            self.bench_single_card,
            self.bench_multi_card,
            self.bench_ram_card,
            self.bench_disk_card
        ]

        for idx, card in enumerate(bench_cards):
            grid.addWidget(card, idx // 2, idx % 2)

        layout.addLayout(grid)

        self.run_bench_btn = QPushButton("⚡  Start Benchmark")
        self.run_bench_btn.setObjectName("PrimaryButton")
        self.run_bench_btn.setMinimumHeight(48)
        self.run_bench_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_bench_btn.clicked.connect(self.start_benchmark)

        layout.addWidget(self.run_bench_btn)
        layout.addStretch()

        return scroll

    def start_benchmark(self):
        if self.benchmark_worker and self.benchmark_worker.isRunning():
            return

        self.run_bench_btn.setEnabled(False)
        self.bench_total_score.setText("RUNNING...")
        self.bench_progress.setValue(5)
        logger.log("Hardware benchmark started.")

        self.benchmark_worker = BenchmarkWorker()
        self.benchmark_worker.status_update.connect(self.on_benchmark_progress)
        self.benchmark_worker.benchmark_finished.connect(self.on_benchmark_finished)
        self.benchmark_worker.start()

    def on_benchmark_progress(self, message, percent):
        self.bench_status_label.setText(message)
        self.bench_progress.setValue(percent)

    def on_benchmark_finished(self, results):
        self.run_bench_btn.setEnabled(True)

        total = results.get("total_score", 0)
        single = results.get("cpu_single", 0)
        multi = results.get("cpu_multi", 0)
        ram = results.get("ram_speed", "N/A")
        disk_w = results.get("disk_write", "N/A")
        disk_r = results.get("disk_read", "N/A")

        self.bench_total_score.setText(f"{total:,} PTS")
        self.bench_single_card.set_value(f"{single:,} pts")
        self.bench_multi_card.set_value(f"{multi:,} pts")
        self.bench_ram_card.set_value(ram)
        self.bench_disk_card.set_value(f"{disk_w} / {disk_r}")

        logger.log(
            f"Benchmark finished: Total {total} pts (Single: {single}, Multi: {multi}, RAM: {ram})"
        )
        self.statusBar().showMessage("Hardware benchmark completed.", 4000)

    # --------------------------------------------------------
    # WINDOWS TOOLS
    # --------------------------------------------------------

    def create_tools_page(self):
        scroll, content, layout = self.make_scroll_page()

        tools = [
            ("Task Manager", "taskmgr", "Monitor active apps & services"),
            ("Resource Monitor", "resmon", "Deep hardware & handle inspector"),
            ("Device Manager", "devmgmt.msc", "Hardware drivers & controllers"),
            ("System Information", "msinfo32", "Full BIOS & OS environment report"),
            ("Windows Services", "services.msc", "Background system daemons"),
            ("Disk Management", "diskmgmt.msc", "Partition & volume manager"),
            ("Control Panel", "control", "Classic Windows configuration"),
            ("Command Prompt", "cmd", "Windows CLI terminal"),
            ("PowerShell", "powershell", "Advanced automation shell"),
            ("Windows Settings", "start ms-settings:", "Modern system preferences")
        ]

        grid = QGridLayout()
        grid.setSpacing(14)

        for index, (name, command, desc) in enumerate(tools):
            button = QPushButton(f"⚙  {name}\n{desc}")
            button.setObjectName("ToolTile")
            button.setMinimumHeight(74)
            button.setCursor(Qt.CursorShape.PointingHandCursor)

            button.clicked.connect(
                lambda checked=False, cmd=command, n=name: self.launch_tool(cmd, n)
            )

            grid.addWidget(button, index // 2, index % 2)

        layout.addLayout(grid)
        layout.addStretch()

        return scroll

    def launch_tool(self, command, name):
        try:
            if command.startswith("start "):
                subprocess.Popen(
                    command,
                    shell=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                )
            else:
                process = QProcess(self)
                process.startDetached(command)

            logger.log(f"Started tool: {name}")
            self.statusBar().showMessage(f"Launching: {name}", 2500)

        except Exception as error:
            logger.log(f"Unable to launch {name}: {error}", "ERROR")
            QMessageBox.warning(self, "Error", f"Could not launch {name}.\n\n{error}")

    # --------------------------------------------------------
    # SETTINGS
    # --------------------------------------------------------

    def create_settings_page(self):
        scroll, content, layout = self.make_scroll_page()

        appearance = InfoCard("VISUAL INTERFACE")
        appearance.add_info("Theme Engine", "Obsidian Glass Dark UI 2.0")
        appearance.add_info("Accent Palette", "Electric Cyan / Neon Violet")
        appearance.add_info("Hardware Acceleration", "Antialiased QPainter")

        monitoring = InfoCard("TELEMETRY ENGINE")
        monitoring.add_info("Polling Interval", "1000 ms (1 Hz)")
        monitoring.add_info("GPU Backend", "NVIDIA NVML / nvidia-smi")
        monitoring.add_info("History Buffer", "60 samples rolling window")

        app = InfoCard("BUILD INFORMATION")
        app.add_info("Application", APP_NAME)
        app.add_info("Version", APP_VERSION)
        app.add_info("Stack", "Python + PySide6 + psutil")

        for card in (appearance, monitoring, app):
            layout.addWidget(card)

        layout.addStretch()
        return scroll

    # --------------------------------------------------------
    # ABOUT
    # --------------------------------------------------------

    def create_about_page(self):
        scroll, content, layout = self.make_scroll_page()

        panel = QFrame()
        panel.setObjectName("Panel")
        apply_glow(panel, "#06b6d4", 24)

        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(36, 42, 36, 42)
        panel_layout.setSpacing(14)

        logo = QLabel("◈  TOOLKIT")
        logo.setObjectName("LogoLarge")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)

        version = QLabel(f"RELEASE v{APP_VERSION}  •  MODERN WINDOWS SUITE")
        version.setStyleSheet("color: #06b6d4; font-weight: bold; letter-spacing: 2px; font-size: 9pt; background: transparent;")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)

        description = QLabel(
            "A next-generation desktop utility for Windows PC telemetry, maintenance, and benchmarking.\n\n"
            "TOOLKIT provides real-time CPU, RAM, NVIDIA GPU, storage, and network diagnostics "
            "alongside a built-in process manager, temporary file cleaner, hardware benchmark suite, "
            "and instant access to native Windows administration tools."
        )

        description.setObjectName("AboutText")
        description.setWordWrap(True)
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)

        panel_layout.addWidget(logo)
        panel_layout.addWidget(version)
        panel_layout.addSpacing(18)
        panel_layout.addWidget(description)

        layout.addWidget(panel)
        layout.addStretch()

        return scroll

    # --------------------------------------------------------
    # GPU MONITORING
    # --------------------------------------------------------

    def check_gpu_support(self):
        executable = shutil.which("nvidia-smi")

        if not executable:
            self.gpu_name_label.setText("NVIDIA Monitoring Unavailable")
            self.gpu_note.setText(
                "nvidia-smi was not found. Check your NVIDIA driver installation."
            )
            self.gpu_usage_label.setText("Usage: N/A")
            self.gpu_temp_label.setText("Temperature: N/A")
            self.gpu_memory_label.setText("VRAM: N/A")
            self.gpu_power_label.setText("Power: N/A")

            if hasattr(self, "hardware_gpu_label"):
                self.hardware_gpu_label.setText("NVIDIA monitoring unavailable")

            logger.log("nvidia-smi not found. GPU monitoring disabled.")
            return

        self.gpu_executable = executable
        self.gpu_available = True

        self.gpu_process = QProcess(self)
        self.gpu_process.finished.connect(self.gpu_query_finished)
        self.gpu_process.errorOccurred.connect(self.gpu_query_error)

        self.query_gpu()

    def query_gpu(self):
        if not self.gpu_available or self.gpu_query_running or self.gpu_process is None:
            return

        self.gpu_query_running = True

        command = [
            self.gpu_executable,
            "--query-gpu=name,utilization.gpu,temperature.gpu,"
            "memory.used,memory.total,power.draw",
            "--format=csv,noheader,nounits"
        ]

        self.gpu_process.start(command[0], command[1:])

    def gpu_query_finished(self, exit_code, exit_status):
        self.gpu_query_running = False

        if exit_code != 0:
            self.gpu_note.setText("The NVIDIA driver did not provide GPU information.")
            return

        output = bytes(self.gpu_process.readAllStandardOutput()).decode("utf-8", errors="replace").strip()
        if not output:
            return

        try:
            parts = [part.strip() for part in output.splitlines()[0].split(",")]
            if len(parts) < 6:
                raise ValueError("Incomplete nvidia-smi data")

            name = parts[0]
            usage = float(parts[1])
            temperature = float(parts[2])
            memory_used = float(parts[3])
            memory_total = float(parts[4])
            power = parts[5]

            self.gpu_info.update({
                "name": name,
                "usage": usage,
                "temperature": temperature,
                "memory_used": memory_used,
                "memory_total": memory_total,
                "power": power
            })

            self.gpu_name_label.setText(name)
            self.gpu_usage_label.setText(f"Core Load: {usage:.0f} %")
            self.gpu_temp_label.setText(f"Temperature: {temperature:.0f} °C")
            self.gpu_memory_label.setText(f"VRAM: {memory_used:.0f} / {memory_total:.0f} MB")

            if power and power.lower() != "[n/a]":
                self.gpu_power_label.setText(f"Board Power: {power} W")
            else:
                self.gpu_power_label.setText("Board Power: N/A")

            self.gpu_progress.setValue(int(safe_percent(usage)))
            self.gpu_note.setText("Live telemetry provided by NVIDIA driver.")

            if hasattr(self, "hardware_gpu_label"):
                self.hardware_gpu_label.setText(name)

        except Exception as error:
            logger.log(f"Error reading GPU data: {error}", "ERROR")
            self.gpu_note.setText("Unable to read GPU information.")

    def gpu_query_error(self, error):
        self.gpu_query_running = False
        logger.log(f"GPU monitoring error: {error}", "ERROR")

    # --------------------------------------------------------
    # MONITORING UPDATES
    # --------------------------------------------------------

    def init_timers(self):
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self.update_all)
        self.update_timer.start(1000)

        self.gpu_timer = QTimer(self)
        self.gpu_timer.timeout.connect(self.query_gpu)
        self.gpu_timer.start(3000)

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start(1000)

    def update_clock(self):
        self.clock_label.setText(datetime.now().strftime("%d.%m.%Y   •   %H:%M:%S"))

    def update_all(self):
        try:
            cpu = psutil.cpu_percent(interval=None)
            memory = psutil.virtual_memory()

            self.cpu_gauge.set_value(cpu)
            self.ram_gauge.set_value(memory.percent)
            self.cpu_graph.add_value(cpu)

            try:
                disk = psutil.disk_usage("C:\\")
                self.disk_card.set_value(f"{disk.percent:.0f} %")
            except (PermissionError, OSError):
                self.disk_card.set_value("N/A")

            self.performance_cpu.setText(f"{cpu:.0f} %")
            self.cpu_progress.setValue(int(cpu))

            self.performance_cpu_details.setText(
                f"Physical Cores: {psutil.cpu_count(logical=False)}   •   "
                f"Logical Threads: {psutil.cpu_count(logical=True)}"
            )

            self.performance_ram.setText(
                f"{format_bytes(memory.used)} / {format_bytes(memory.total)}"
            )

            self.ram_progress.setValue(int(memory.percent))

            self.performance_ram_details.setText(
                f"In Use: {memory.percent:.1f} %   •   "
                f"Available: {format_bytes(memory.available)}"
            )

            self.update_network()
            self.update_uptime()
            self.update_clock()

        except Exception as error:
            logger.log(f"Monitoring update error: {error}", "ERROR")

    def update_network(self):
        try:
            current = psutil.net_io_counters()
            now = time.time()
            elapsed = max(now - self.last_network_time, 0.001)

            download = (current.bytes_recv - self.last_network.bytes_recv) / elapsed
            upload = (current.bytes_sent - self.last_network.bytes_sent) / elapsed

            self.download_card.set_value(f"{format_bytes(download)}/s")
            self.upload_card.set_value(f"{format_bytes(upload)}/s")

            self.last_network = current
            self.last_network_time = now

        except Exception as error:
            logger.log(f"Network monitoring error: {error}", "ERROR")

    def update_uptime(self):
        try:
            uptime = int(time.time() - psutil.boot_time())
            days, remainder = divmod(uptime, 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes, _ = divmod(remainder, 60)
            self.uptime_card.set_value(f"{days}d {hours}h {minutes}m")
        except Exception:
            self.uptime_card.set_value("N/A")

    # --------------------------------------------------------
    # LOGS
    # --------------------------------------------------------

    def show_logs(self):
        dialog = LogWindow(self)
        dialog.exec()

    # --------------------------------------------------------
    # MODERN 21ST CENTURY STYLESHEET
    # --------------------------------------------------------

    def apply_styles(self):
        self.setStyleSheet("""
            QWidget {
                background-color: #090d16;
                color: #f1f5f9;
                font-family: "Segoe UI", "Inter", sans-serif;
                font-size: 10pt;
            }

            QMainWindow {
                background-color: #090d16;
            }

            #Sidebar {
                background-color: #0d1320;
                border-right: 1px solid #1e293b;
            }

            #Logo {
                color: #f8fafc;
                font-size: 21px;
                font-weight: 900;
                letter-spacing: 3px;
                background: transparent;
            }

            #LogoLarge {
                color: #f8fafc;
                font-size: 40px;
                font-weight: 900;
                letter-spacing: 5px;
                background: transparent;
            }

            #ScoreHero {
                color: #06b6d4;
                font-size: 46px;
                font-weight: 900;
                letter-spacing: 2px;
                background: transparent;
            }

            #Version {
                color: #64748b;
                font-size: 8.5pt;
                font-weight: bold;
                letter-spacing: 1.5px;
                background: transparent;
            }

            #NavButton {
                background-color: transparent;
                color: #94a3b8;
                border: 1px solid transparent;
                border-radius: 10px;
                padding: 11px 12px;
                text-align: left;
                font-size: 10pt;
                font-weight: 500;
            }

            #NavButton:hover {
                background-color: #151f32;
                color: #f8fafc;
                border: 1px solid #1e293b;
            }

            #NavButton:checked {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 rgba(6, 182, 212, 0.22), stop:1 rgba(59, 130, 246, 0.08));
                color: #38bdf8;
                font-weight: 700;
                border: 1px solid rgba(6, 182, 212, 0.45);
            }

            #OnlineStatus {
                color: #10b981;
                font-size: 8.5pt;
                font-weight: bold;
                letter-spacing: 1px;
                background: transparent;
            }

            #HeaderBar {
                background-color: #0f1624;
                border: 1px solid #1e293b;
                border-radius: 14px;
            }

            #PageTitle {
                font-size: 22px;
                font-weight: 800;
                color: #f8fafc;
                background: transparent;
            }

            #HeaderSub {
                font-size: 9pt;
                color: #64748b;
                background: transparent;
            }

            #Clock {
                color: #94a3b8;
                background-color: #151f32;
                border: 1px solid #1e293b;
                border-radius: 8px;
                padding: 6px 12px;
                font-size: 9.5pt;
                font-weight: 600;
            }

            #Panel, #StatCard {
                background-color: #0f1624;
                border: 1px solid #1e293b;
                border-radius: 16px;
            }

            #StatCard:hover {
                border: 1px solid #334155;
                background-color: #121b2c;
            }

            #SectionTitle {
                color: #e2e8f0;
                font-size: 10.5pt;
                font-weight: 700;
                letter-spacing: 0.8px;
                background: transparent;
            }

            #CardTitle {
                color: #64748b;
                font-size: 8.5pt;
                font-weight: 800;
                letter-spacing: 1.2px;
                background: transparent;
            }

            #CardValue {
                color: #f8fafc;
                font-size: 24px;
                font-weight: 800;
                background: transparent;
            }

            #CardSubtitle, #Muted {
                color: #64748b;
                font-size: 9pt;
                background: transparent;
            }

            #InfoValue {
                color: #e2e8f0;
                font-size: 10pt;
                font-weight: 600;
                background: transparent;
            }

            #BigValue {
                color: #06b6d4;
                font-size: 28px;
                font-weight: 800;
                background: transparent;
            }

            #BigValuePurple {
                color: #a855f7;
                font-size: 28px;
                font-weight: 800;
                background: transparent;
            }

            #BigValueEmerald {
                color: #10b981;
                font-size: 22px;
                font-weight: 800;
                background: transparent;
            }

            #AboutText {
                color: #94a3b8;
                font-size: 11pt;
                line-height: 1.6;
                background: transparent;
            }

            QPushButton {
                background-color: #151f32;
                color: #e2e8f0;
                border: 1px solid #283548;
                border-radius: 10px;
                padding: 10px 16px;
                font-weight: 600;
            }

            QPushButton:hover {
                background-color: #1e293b;
                border-color: #06b6d4;
                color: #ffffff;
            }

            QPushButton:pressed {
                background-color: #0f172a;
            }

            QPushButton:disabled {
                background-color: #0d1320;
                color: #475569;
                border-color: #1e293b;
            }

            #PrimaryButton {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #06b6d4, stop:1 #3b82f6);
                color: #ffffff;
                border: none;
                font-weight: 700;
                font-size: 10.5pt;
            }

            #PrimaryButton:hover {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #22d3ee, stop:1 #60a5fa);
            }

            #DangerButton {
                background-color: rgba(239, 68, 68, 0.16);
                color: #f87171;
                border: 1px solid rgba(239, 68, 68, 0.45);
                font-weight: 700;
            }

            #DangerButton:hover {
                background-color: #ef4444;
                color: #ffffff;
                border-color: #ef4444;
            }

            #ToolTile {
                background-color: #0f1624;
                border: 1px solid #1e293b;
                border-radius: 14px;
                text-align: left;
                padding: 14px 18px;
                font-size: 10pt;
            }

            #ToolTile:hover {
                background-color: #151f32;
                border-color: #06b6d4;
            }

            QCheckBox {
                color: #e2e8f0;
                spacing: 12px;
                background: transparent;
                font-weight: 500;
            }

            QCheckBox::indicator {
                width: 20px;
                height: 20px;
                border-radius: 6px;
                border: 1.5px solid #334155;
                background-color: #090d16;
            }

            QCheckBox::indicator:checked {
                background-color: #06b6d4;
                border-color: #22d3ee;
            }

            QProgressBar {
                background-color: #162033;
                border: none;
                border-radius: 5px;
                height: 10px;
            }

            QProgressBar::chunk {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #06b6d4, stop:1 #3b82f6);
                border-radius: 5px;
            }

            #PurpleBar::chunk {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #8b5cf6, stop:1 #ec4899);
                border-radius: 5px;
            }

            #EmeraldBar::chunk {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #10b981, stop:1 #06b6d4);
                border-radius: 5px;
            }

            QLineEdit {
                background-color: #0f1624;
                color: #f8fafc;
                border: 1px solid #1e293b;
                border-radius: 10px;
                padding: 10px 14px;
                selection-background-color: #06b6d4;
            }

            QLineEdit:focus {
                border: 1px solid #06b6d4;
            }

            QTableWidget {
                background-color: #0f1624;
                alternate-background-color: #131c2e;
                border: 1px solid #1e293b;
                border-radius: 14px;
                selection-background-color: rgba(6, 182, 212, 0.25);
                selection-color: #38bdf8;
                outline: none;
            }

            QTableWidget::item {
                padding: 6px 10px;
                border: none;
            }

            QHeaderView::section {
                background-color: #151f32;
                color: #94a3b8;
                border: none;
                border-bottom: 1px solid #1e293b;
                padding: 11px 10px;
                font-size: 8.5pt;
                font-weight: 800;
                letter-spacing: 1px;
            }

            QScrollArea {
                border: none;
                background: transparent;
            }

            QScrollBar:vertical {
                background: #090d16;
                width: 8px;
                margin: 0px;
            }

            QScrollBar::handle:vertical {
                background: #1e293b;
                min-height: 30px;
                border-radius: 4px;
            }

            QScrollBar::handle:vertical:hover {
                background: #334155;
            }

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }

            QStatusBar {
                background-color: #0d1320;
                color: #64748b;
                border-top: 1px solid #1e293b;
                font-size: 9pt;
            }

            QDialog {
                background-color: #0d1320;
            }

            QPlainTextEdit {
                background-color: #090d16;
                color: #38bdf8;
                border: 1px solid #1e293b;
                border-radius: 10px;
                padding: 10px;
                font-family: "Consolas", monospace;
            }
        """)

    # --------------------------------------------------------
    # APPLICATION SHUTDOWN
    # --------------------------------------------------------

    def closeEvent(self, event):
        logger.log("TOOLKIT is shutting down.")
        event.accept()


# ============================================================
# APPLICATION ENTRY POINT
# ============================================================

def main():
    multiprocessing.freeze_support()
    app = QApplication(sys.argv)

    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")

    window = PCToolkit()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()