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
from PySide6.QtGui import QColor, QPainter, QPen, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton,
    QVBoxLayout, QHBoxLayout, QStackedWidget, QProgressBar, QDialog,
    QPlainTextEdit, QMessageBox, QGridLayout, QSizePolicy, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QLineEdit,
    QScrollArea, QCheckBox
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
        return max(0, min(100, float(value)))
    except (TypeError, ValueError):
        return 0


def _cpu_burn_task(iterations):
    """Helper function for multiprocessing CPU benchmark."""
    acc = 0.0
    for i in range(1, iterations):
        acc += math.sqrt(i) * math.sin(i)
    return acc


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
        paths = {
            "user_temp": [tempfile.gettempdir()],
            "win_temp": [os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "Temp")],
            "prefetch": [os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "Prefetch")]
        }
        return paths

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
                # File is currently locked/in use by Windows or another app
                pass
        return freed_bytes, deleted_files

    def empty_recycle_bin(self):
        if platform.system() != "Windows":
            return
        try:
            # SHERB_NOCONFIRMATION (1) | SHERB_NOPROGRESSUI (2) | SHERB_NOSOUND (4) = 7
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
# GRAPHICAL COMPONENTS
# ============================================================

class Gauge(QWidget):
    def __init__(self, title, color="#4f8cff", parent=None):
        super().__init__(parent)
        self.title = title
        self.color = QColor(color)
        self.value = 0
        self.setMinimumSize(170, 170)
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

        side = min(self.width(), self.height()) - 30

        rect = QRectF(
            (self.width() - side) / 2,
            (self.height() - side) / 2 + 8,
            side,
            side
        )

        pen = QPen(QColor("#252d3c"), 12)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)

        painter.setPen(pen)
        painter.drawArc(rect, 225 * 16, -270 * 16)

        pen.setColor(self.color)
        painter.setPen(pen)

        painter.drawArc(
            rect,
            225 * 16,
            int(-270 * 16 * self.value / 100)
        )

        painter.setPen(QColor("#f1f5ff"))
        painter.setFont(QFont("Segoe UI", 23, QFont.Weight.Bold))

        painter.drawText(
            rect,
            Qt.AlignmentFlag.AlignCenter,
            f"{self.value:.0f}%"
        )

        painter.setPen(QColor("#929db2"))
        painter.setFont(QFont("Segoe UI", 10))

        painter.drawText(
            QRectF(0, self.height() - 29, self.width(), 22),
            Qt.AlignmentFlag.AlignCenter,
            self.title
        )


class PerformanceGraph(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = deque([0] * 60, maxlen=60)
        self.setMinimumHeight(190)

    def add_value(self, value):
        self.values.append(safe_percent(value))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(12, 12, -12, -12)

        painter.setPen(QPen(QColor("#252e3d"), 1))

        for i in range(1, 5):
            y = rect.top() + rect.height() * i / 5

            painter.drawLine(
                QPointF(rect.left(), y),
                QPointF(rect.right(), y)
            )

        if len(self.values) < 2:
            return

        points = []

        for index, value in enumerate(self.values):
            x = rect.left() + rect.width() * index / (
                len(self.values) - 1
            )

            y = rect.bottom() - rect.height() * value / 100
            points.append(QPointF(x, y))

        pen = QPen(QColor("#4f8cff"), 2.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

        painter.setPen(pen)

        for i in range(1, len(points)):
            painter.drawLine(points[i - 1], points[i])


class StatCard(QFrame):
    def __init__(self, title, value="--", subtitle="", parent=None):
        super().__init__(parent)
        self.setObjectName("StatCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(17, 15, 17, 15)
        layout.setSpacing(7)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("CardTitle")

        self.value_label = QLabel(value)
        self.value_label.setObjectName("CardValue")

        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("CardSubtitle")

        layout.addWidget(self.title_label)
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
        layout.setContentsMargins(18, 16, 18, 16)

        self.title = QLabel(title)
        self.title.setObjectName("SectionTitle")

        layout.addWidget(self.title)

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

        self.setWindowTitle("TOOLKIT – Logs")
        self.resize(750, 450)

        layout = QVBoxLayout(self)

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText("\n".join(logger.messages))

        layout.addWidget(self.text)

        buttons = QHBoxLayout()

        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)

        clear = QPushButton("Clear logs")
        clear.clicked.connect(self.clear_logs)

        close = QPushButton("Close")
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

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1250, 820)
        self.setMinimumSize(1000, 680)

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

        logger.log("TOOLKIT started successfully.")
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

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(225)

        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(17, 22, 17, 18)
        sidebar_layout.setSpacing(9)

        logo = QLabel("TOOLKIT")
        logo.setObjectName("Logo")

        sidebar_layout.addWidget(logo)

        version = QLabel(f"PC MANAGEMENT  •  v{APP_VERSION}")
        version.setObjectName("Version")

        sidebar_layout.addWidget(version)
        sidebar_layout.addSpacing(28)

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
            button = QPushButton(f"   {symbol}     {name}")
            button.setObjectName("NavButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)

            button.clicked.connect(
                lambda checked=False, page=name: self.show_page(page)
            )

            self.nav_buttons[name] = button
            sidebar_layout.addWidget(button)

        sidebar_layout.addStretch()

        logs_button = QPushButton("   ◷     View logs")
        logs_button.setObjectName("NavButton")
        logs_button.clicked.connect(self.show_logs)

        sidebar_layout.addWidget(logs_button)
        sidebar_layout.addSpacing(8)

        status = QLabel("●  SYSTEM ONLINE")
        status.setObjectName("OnlineStatus")

        sidebar_layout.addWidget(status)

        main_layout.addWidget(self.sidebar)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(25, 20, 25, 15)
        right_layout.setSpacing(17)

        header = QHBoxLayout()

        self.page_title = QLabel("Dashboard")
        self.page_title.setObjectName("PageTitle")

        self.clock_label = QLabel()
        self.clock_label.setObjectName("Clock")

        header.addWidget(self.page_title)
        header.addStretch()
        header.addWidget(self.clock_label)

        right_layout.addLayout(header)

        self.stack.setObjectName("PageStack")
        right_layout.addWidget(self.stack)

        main_layout.addWidget(right)

        self.create_pages()

        self.statusBar().showMessage("TOOLKIT is ready.")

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
        layout.setContentsMargins(2, 2, 8, 12)
        layout.setSpacing(17)

        scroll.setWidget(content)

        return scroll, content, layout

    def show_page(self, name):
        if name not in self.pages:
            return

        self.current_page = name
        self.stack.setCurrentWidget(self.pages[name])
        self.page_title.setText(name)

        for page, button in self.nav_buttons.items():
            button.setChecked(page == name)

        if name == "Processes":
            self.refresh_processes()

        if name == "Storage":
            self.refresh_storage()

        self.statusBar().showMessage(f"Opened section: {name}", 2500)

    # --------------------------------------------------------
    # DASHBOARD
    # --------------------------------------------------------

    def create_dashboard(self):
        scroll, content, layout = self.make_scroll_page()

        intro = QLabel("System performance and status overview")
        intro.setObjectName("Subtitle")

        layout.addWidget(intro)

        gauges = QHBoxLayout()
        gauges.setSpacing(15)

        self.cpu_gauge = Gauge("CPU", "#4f8cff")
        self.ram_gauge = Gauge("RAM", "#9b70ff")

        for gauge in (self.cpu_gauge, self.ram_gauge):
            panel = QFrame()
            panel.setObjectName("Panel")

            panel_layout = QVBoxLayout(panel)
            panel_layout.setContentsMargins(10, 10, 10, 10)
            panel_layout.addWidget(gauge)

            gauges.addWidget(panel)

        layout.addLayout(gauges)

        cards = QGridLayout()
        cards.setSpacing(13)

        self.disk_card = StatCard(
            "DISK C:", "--", "System drive usage"
        )

        self.download_card = StatCard(
            "DOWNLOAD", "--", "Incoming network traffic"
        )

        self.upload_card = StatCard(
            "UPLOAD", "--", "Outgoing network traffic"
        )

        self.uptime_card = StatCard(
            "UPTIME", "--", "Time since system startup"
        )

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

        graph_layout = QVBoxLayout(graph_panel)
        graph_layout.setContentsMargins(17, 14, 17, 14)

        graph_title = QLabel("CPU Usage")
        graph_title.setObjectName("SectionTitle")

        self.cpu_graph = PerformanceGraph()

        graph_layout.addWidget(graph_title)
        graph_layout.addWidget(self.cpu_graph)

        layout.addWidget(graph_panel)
        layout.addStretch()

        return scroll

    # --------------------------------------------------------
    # PERFORMANCE
    # --------------------------------------------------------

    def create_performance_page(self):
        scroll, content, layout = self.make_scroll_page()

        intro = QLabel("Detailed system performance monitoring")
        intro.setObjectName("Subtitle")

        layout.addWidget(intro)

        cpu_panel = QFrame()
        cpu_panel.setObjectName("Panel")

        cpu_layout = QVBoxLayout(cpu_panel)

        cpu_title = QLabel("PROCESSOR")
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

        ram_title = QLabel("MEMORY")
        ram_title.setObjectName("SectionTitle")

        ram_layout.addWidget(ram_title)

        self.performance_ram = QLabel("--")
        self.performance_ram.setObjectName("BigValue")

        ram_layout.addWidget(self.performance_ram)

        self.ram_progress = QProgressBar()
        self.ram_progress.setTextVisible(False)

        ram_layout.addWidget(self.ram_progress)

        self.performance_ram_details = QLabel("Loading...")
        self.performance_ram_details.setObjectName("Muted")

        ram_layout.addWidget(self.performance_ram_details)

        layout.addWidget(ram_panel)

        gpu_panel = QFrame()
        gpu_panel.setObjectName("Panel")

        gpu_layout = QVBoxLayout(gpu_panel)

        gpu_title = QLabel("GRAPHICS CARD")
        gpu_title.setObjectName("SectionTitle")

        gpu_layout.addWidget(gpu_title)

        self.gpu_name_label = QLabel(
            "Checking NVIDIA GPU availability..."
        )
        self.gpu_name_label.setObjectName("BigValue")

        gpu_layout.addWidget(self.gpu_name_label)

        self.gpu_usage_label = QLabel("Usage: --")
        self.gpu_temp_label = QLabel("Temperature: --")
        self.gpu_memory_label = QLabel("VRAM: --")
        self.gpu_power_label = QLabel("Power: --")

        for label in (
            self.gpu_usage_label,
            self.gpu_temp_label,
            self.gpu_memory_label,
            self.gpu_power_label
        ):
            label.setObjectName("InfoValue")
            gpu_layout.addWidget(label)

        self.gpu_progress = QProgressBar()
        self.gpu_progress.setTextVisible(False)

        gpu_layout.addWidget(self.gpu_progress)

        self.gpu_note = QLabel(
            "Available readings depend on your graphics card and driver."
        )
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

        intro = QLabel("Hardware and operating system information")
        intro.setObjectName("Subtitle")

        layout.addWidget(intro)

        system = InfoCard("SYSTEM")
        system.add_info("Operating system", platform.system())
        system.add_info("Version", platform.version())
        system.add_info("Architecture", platform.machine())
        system.add_info("Computer name", platform.node())
        system.add_info("Python version", platform.python_version())

        cpu = InfoCard("PROCESSOR")
        cpu.add_info(
            "Model",
            platform.processor() or "Unavailable"
        )
        cpu.add_info("Physical cores", psutil.cpu_count(logical=False))
        cpu.add_info("Logical cores", psutil.cpu_count(logical=True))

        memory = psutil.virtual_memory()

        ram = InfoCard("MEMORY")
        ram.add_info("Total RAM", format_bytes(memory.total))
        ram.add_info("Available RAM", format_bytes(memory.available))

        gpu = InfoCard("GRAPHICS CARD")
        self.hardware_gpu_label = gpu.add_info("GPU", "Detecting...")

        for card in (system, cpu, ram, gpu):
            layout.addWidget(card)

        layout.addStretch()

        return scroll

    # --------------------------------------------------------
    # STORAGE
    # --------------------------------------------------------

    def create_storage_page(self):
        scroll, content, layout = self.make_scroll_page()

        intro = QLabel("Disk and partition overview")
        intro.setObjectName("Subtitle")

        layout.addWidget(intro)

        self.storage_container = QVBoxLayout()
        self.storage_container.setSpacing(13)

        layout.addLayout(self.storage_container)

        refresh = QPushButton("Refresh drives")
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

                name = QLabel(
                    f"{partition.device}   •   {partition.mountpoint}"
                )
                name.setObjectName("SectionTitle")

                details = QLabel(
                    f"Used: {format_bytes(usage.used)} / "
                    f"{format_bytes(usage.total)}"
                )
                details.setObjectName("Muted")

                progress = QProgressBar()
                progress.setValue(int(usage.percent))
                progress.setFormat(f"{usage.percent:.1f} %")

                card_layout.addWidget(name)
                card_layout.addWidget(details)
                card_layout.addWidget(progress)

                self.storage_container.addWidget(card)

        except Exception as error:
            logger.log(
                f"Error loading drives: {error}",
                "ERROR"
            )

    # --------------------------------------------------------
    # PROCESS MANAGER
    # --------------------------------------------------------

    def create_processes_page(self):
        scroll, content, layout = self.make_scroll_page()

        intro = QLabel("Running processes and memory usage")
        intro.setObjectName("Subtitle")

        layout.addWidget(intro)

        controls = QHBoxLayout()

        self.process_search = QLineEdit()
        self.process_search.setPlaceholderText("Search processes...")
        self.process_search.textChanged.connect(self.filter_processes)

        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_processes)

        end_process = QPushButton("End process")
        end_process.clicked.connect(self.end_selected_process)
        end_process.setObjectName("DangerButton")

        controls.addWidget(self.process_search)
        controls.addWidget(refresh)
        controls.addWidget(end_process)

        layout.addLayout(controls)

        self.process_table = QTableWidget(0, 4)

        self.process_table.setHorizontalHeaderLabels([
            "PID",
            "Process Name",
            "RAM",
            "Status"
        ])

        self.process_table.setAlternatingRowColors(True)

        self.process_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )

        self.process_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )

        self.process_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )

        self.process_table.verticalHeader().setVisible(False)

        self.process_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )

        self.process_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )

        self.process_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )

        self.process_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )

        layout.addWidget(self.process_table)
        layout.addStretch()

        return scroll

    def refresh_processes(self):
        if not hasattr(self, "process_table"):
            return

        search = self.process_search.text().lower()
        rows = []

        for process in psutil.process_iter(
            ["pid", "name", "memory_info", "status"]
        ):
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
                str(status)
            ]

            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                self.process_table.setItem(row, column, item)

        self.process_table.setSortingEnabled(True)

        self.process_table.sortItems(
            2,
            Qt.SortOrder.DescendingOrder
        )

        self.statusBar().showMessage(
            f"Loaded {len(rows)} processes.",
            2500
        )

    def filter_processes(self):
        self.refresh_processes()

    def end_selected_process(self):
        selected = self.process_table.selectionModel().selectedRows()

        if not selected:
            QMessageBox.information(
                self,
                "TOOLKIT",
                "Please select a process first."
            )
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
            "End process",
            f"Are you sure you want to end {name} (PID {pid})?\n\n"
            "Unsaved data may be lost.",
            QMessageBox.StandardButton.Yes |
            QMessageBox.StandardButton.No,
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

            self.statusBar().showMessage(
                f"Process {name} has been terminated.",
                3500
            )

            self.refresh_processes()

        except psutil.NoSuchProcess:
            QMessageBox.warning(
                self,
                "Process not found",
                "The process may have already stopped."
            )

        except psutil.AccessDenied:
            QMessageBox.warning(
                self,
                "Access denied",
                "This process cannot be terminated without elevated permissions."
            )

        except Exception as error:
            logger.log(
                f"Error terminating process: {error}",
                "ERROR"
            )

            QMessageBox.critical(
                self,
                "Error",
                str(error)
            )

    # --------------------------------------------------------
    # SYSTEM CLEANER
    # --------------------------------------------------------

    def create_cleaner_page(self):
        scroll, content, layout = self.make_scroll_page()

        intro = QLabel("Clean temporary system files and free up disk space")
        intro.setObjectName("Subtitle")
        layout.addWidget(intro)

        summary_card = StatCard(
            "RECLAIMABLE SPACE",
            "0.0 B",
            "Click 'Scan System' to analyze temporary files"
        )
        self.cleaner_summary_card = summary_card
        layout.addWidget(summary_card)

        options_panel = QFrame()
        options_panel.setObjectName("Panel")
        options_layout = QVBoxLayout(options_panel)
        options_layout.setContentsMargins(18, 16, 18, 16)
        options_layout.setSpacing(12)

        options_title = QLabel("CLEANUP TARGETS")
        options_title.setObjectName("SectionTitle")
        options_layout.addWidget(options_title)

        self.cleaner_checks = {}
        self.cleaner_size_labels = {}

        targets = [
            ("user_temp", "User Temporary Files (%TEMP%)", True),
            ("win_temp", "Windows Temporary Files (C:\\Windows\\Temp)", True),
            ("prefetch", "Windows Prefetch Cache", False),
            ("recycle_bin", "Empty Windows Recycle Bin", True)
        ]

        for key, label_text, default_checked in targets:
            row = QHBoxLayout()
            cb = QCheckBox(label_text)
            cb.setChecked(default_checked)
            self.cleaner_checks[key] = cb

            size_lbl = QLabel("--" if key != "recycle_bin" else "System Bin")
            size_lbl.setObjectName("Muted")
            size_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.cleaner_size_labels[key] = size_lbl

            row.addWidget(cb)
            row.addStretch()
            row.addWidget(size_lbl)
            options_layout.addLayout(row)

        layout.addWidget(options_panel)

        self.cleaner_status_label = QLabel("Ready to scan.")
        self.cleaner_status_label.setObjectName("Muted")
        layout.addWidget(self.cleaner_status_label)

        buttons_layout = QHBoxLayout()
        buttons_layout.setSpacing(12)

        self.scan_btn = QPushButton("Scan System")
        self.scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scan_btn.clicked.connect(self.start_cleaner_scan)

        self.clean_btn = QPushButton("Clean Selected")
        self.clean_btn.setObjectName("DangerButton")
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
                    f"{format_bytes(size_val)} ({count_val} files)"
                )

        self.cleaner_summary_card.set_value(format_bytes(total_bytes))
        self.cleaner_summary_card.set_subtitle(
            f"Found {total_files} temporary files ready for cleanup"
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
            QMessageBox.information(
                self,
                "Cleaner",
                "Please select at least one cleanup target."
            )
            return

        reply = QMessageBox.question(
            self,
            "Confirm Cleanup",
            "Are you sure you want to permanently delete the selected temporary files?\n\n"
            "Files currently in use by Windows will be safely skipped.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        self.scan_btn.setEnabled(False)
        self.clean_btn.setEnabled(False)
        self.cleaner_status_label.setText("Cleaning selected items...")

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
            f"Last cleanup freed {freed_str} ({deleted_files} files removed)"
        )
        self.cleaner_status_label.setText(
            f"Cleanup finished! Freed {freed_str}."
        )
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

        intro = QLabel("Test your CPU, memory, and storage performance")
        intro.setObjectName("Subtitle")
        layout.addWidget(intro)

        score_panel = QFrame()
        score_panel.setObjectName("Panel")
        score_layout = QVBoxLayout(score_panel)
        score_layout.setContentsMargins(20, 20, 20, 20)
        score_layout.setSpacing(8)

        score_title = QLabel("OVERALL TOOLKIT SCORE")
        score_title.setObjectName("CardTitle")
        score_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.bench_total_score = QLabel("--")
        self.bench_total_score.setObjectName("LogoLarge")
        self.bench_total_score.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.bench_status_label = QLabel("Click 'Run Benchmark' to start performance test")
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
        grid.setSpacing(13)

        self.bench_single_card = StatCard(
            "CPU SINGLE-CORE", "--", "Single-thread floating point score"
        )
        self.bench_multi_card = StatCard(
            "CPU MULTI-CORE", "--", f"All {psutil.cpu_count(logical=True)} logical threads score"
        )
        self.bench_ram_card = StatCard(
            "MEMORY BANDWIDTH", "--", "RAM copy throughput"
        )
        self.bench_disk_card = StatCard(
            "DISK I/O SPEED", "--", "Sequential Write / Read"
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

        self.run_bench_btn = QPushButton("Run Benchmark")
        self.run_bench_btn.setMinimumHeight(46)
        self.run_bench_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_bench_btn.clicked.connect(self.start_benchmark)

        layout.addWidget(self.run_bench_btn)
        layout.addStretch()

        return scroll

    def start_benchmark(self):
        if self.benchmark_worker and self.benchmark_worker.isRunning():
            return

        self.run_bench_btn.setEnabled(False)
        self.bench_total_score.setText("...")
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

        self.bench_total_score.setText(f"{total:,} pts")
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

        intro = QLabel("Quick access to Windows system utilities")
        intro.setObjectName("Subtitle")

        layout.addWidget(intro)

        tools = [
            ("Task Manager", "taskmgr"),
            ("Resource Monitor", "resmon"),
            ("Device Manager", "devmgmt.msc"),
            ("System Information", "msinfo32"),
            ("Windows Services", "services.msc"),
            ("Disk Management", "diskmgmt.msc"),
            ("Control Panel", "control"),
            ("Command Prompt", "cmd"),
            ("PowerShell", "powershell"),
            ("Windows Settings", "start ms-settings:")
        ]

        grid = QGridLayout()
        grid.setSpacing(13)

        for index, (name, command) in enumerate(tools):
            button = QPushButton(name)
            button.setMinimumHeight(65)
            button.setCursor(Qt.CursorShape.PointingHandCursor)

            button.clicked.connect(
                lambda checked=False, cmd=command, n=name:
                self.launch_tool(cmd, n)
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
                    creationflags=getattr(
                        subprocess,
                        "CREATE_NO_WINDOW",
                        0
                    )
                )
            else:
                process = QProcess(self)
                process.startDetached(command)

            logger.log(f"Started tool: {name}")

            self.statusBar().showMessage(
                f"Launching: {name}",
                2500
            )

        except Exception as error:
            logger.log(
                f"Unable to launch {name}: {error}",
                "ERROR"
            )

            QMessageBox.warning(
                self,
                "Error",
                f"Could not launch {name}.\n\n{error}"
            )

    # --------------------------------------------------------
    # SETTINGS
    # --------------------------------------------------------

    def create_settings_page(self):
        scroll, content, layout = self.make_scroll_page()

        intro = QLabel("Application settings")
        intro.setObjectName("Subtitle")

        layout.addWidget(intro)

        appearance = InfoCard("APPEARANCE")
        appearance.add_info("Theme", "Dark")
        appearance.add_info("Color scheme", "Blue / Purple")
        appearance.add_info("Interface", "TOOLKIT UI")

        monitoring = InfoCard("MONITORING")
        monitoring.add_info("Refresh interval", "Every 1 second")
        monitoring.add_info("GPU monitoring", "NVIDIA nvidia-smi")
        monitoring.add_info("Graph history", "Last 60 readings")

        app = InfoCard("APPLICATION")
        app.add_info("Name", APP_NAME)
        app.add_info("Version", APP_VERSION)
        app.add_info("Framework", "Python + PySide6")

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

        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(30, 35, 30, 35)
        panel_layout.setSpacing(14)

        logo = QLabel("TOOLKIT")
        logo.setObjectName("LogoLarge")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)

        version = QLabel(f"Version {APP_VERSION}")
        version.setObjectName("Subtitle")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)

        description = QLabel(
            "A modern utility for PC monitoring and management.\n\n"
            "TOOLKIT allows you to monitor CPU usage, memory usage, "
            "graphics card performance, network activity and storage.\n\n"
            "The application also includes hardware information, "
            "a process manager, system cleaner, hardware benchmark "
            "and quick access to Windows system tools."
        )

        description.setObjectName("AboutText")
        description.setWordWrap(True)
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)

        panel_layout.addWidget(logo)
        panel_layout.addWidget(version)
        panel_layout.addSpacing(20)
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
            self.gpu_name_label.setText(
                "NVIDIA monitoring unavailable"
            )

            self.gpu_note.setText(
                "nvidia-smi was not found. Check your NVIDIA driver "
                "installation. This monitoring method may not support "
                "GPUs from other manufacturers."
            )

            self.gpu_usage_label.setText("Usage: N/A")
            self.gpu_temp_label.setText("Temperature: N/A")
            self.gpu_memory_label.setText("VRAM: N/A")
            self.gpu_power_label.setText("Power: N/A")

            if hasattr(self, "hardware_gpu_label"):
                self.hardware_gpu_label.setText(
                    "NVIDIA monitoring unavailable"
                )

            logger.log(
                "nvidia-smi not found. GPU monitoring disabled."
            )

            return

        self.gpu_executable = executable
        self.gpu_available = True

        self.gpu_process = QProcess(self)

        self.gpu_process.finished.connect(
            self.gpu_query_finished
        )

        self.gpu_process.errorOccurred.connect(
            self.gpu_query_error
        )

        self.query_gpu()

    def query_gpu(self):
        if not self.gpu_available or self.gpu_query_running:
            return

        if self.gpu_process is None:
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
            self.gpu_note.setText(
                "The NVIDIA driver did not provide GPU information."
            )
            return

        output = bytes(
            self.gpu_process.readAllStandardOutput()
        ).decode(
            "utf-8",
            errors="replace"
        ).strip()

        if not output:
            return

        try:
            parts = [
                part.strip()
                for part in output.splitlines()[0].split(",")
            ]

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

            self.gpu_usage_label.setText(
                f"Usage: {usage:.0f} %"
            )

            self.gpu_temp_label.setText(
                f"Temperature: {temperature:.0f} °C"
            )

            self.gpu_memory_label.setText(
                f"VRAM: {memory_used:.0f} / {memory_total:.0f} MB"
            )

            if power and power.lower() != "[n/a]":
                self.gpu_power_label.setText(
                    f"Power: {power} W"
                )
            else:
                self.gpu_power_label.setText("Power: N/A")

            self.gpu_progress.setValue(
                int(safe_percent(usage))
            )

            self.gpu_note.setText(
                "Data provided by the NVIDIA driver."
            )

            if hasattr(self, "hardware_gpu_label"):
                self.hardware_gpu_label.setText(name)

        except Exception as error:
            logger.log(
                f"Error reading GPU data: {error}",
                "ERROR"
            )

            self.gpu_note.setText(
                "Unable to read GPU information."
            )

    def gpu_query_error(self, error):
        self.gpu_query_running = False

        logger.log(
            f"GPU monitoring error: {error}",
            "ERROR"
        )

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
        self.clock_label.setText(
            datetime.now().strftime("%d.%m.%Y  |  %H:%M:%S")
        )

    def update_all(self):
        try:
            cpu = psutil.cpu_percent(interval=None)
            memory = psutil.virtual_memory()

            self.cpu_gauge.set_value(cpu)
            self.ram_gauge.set_value(memory.percent)
            self.cpu_graph.add_value(cpu)

            try:
                disk = psutil.disk_usage("C:\\")
                self.disk_card.set_value(
                    f"{disk.percent:.0f} %"
                )
            except (PermissionError, OSError):
                self.disk_card.set_value("N/A")

            self.performance_cpu.setText(f"{cpu:.0f} %")
            self.cpu_progress.setValue(int(cpu))

            self.performance_cpu_details.setText(
                f"Physical cores: {psutil.cpu_count(logical=False)}  •  "
                f"Logical cores: {psutil.cpu_count(logical=True)}"
            )

            self.performance_ram.setText(
                f"{format_bytes(memory.used)} / "
                f"{format_bytes(memory.total)}"
            )

            self.ram_progress.setValue(
                int(memory.percent)
            )

            self.performance_ram_details.setText(
                f"Used {memory.percent:.1f} %  •  "
                f"Available {format_bytes(memory.available)}"
            )

            self.update_network()
            self.update_uptime()
            self.update_clock()

        except Exception as error:
            logger.log(
                f"Monitoring update error: {error}",
                "ERROR"
            )

    def update_network(self):
        try:
            current = psutil.net_io_counters()
            now = time.time()

            elapsed = max(
                now - self.last_network_time,
                0.001
            )

            download = (
                current.bytes_recv - self.last_network.bytes_recv
            ) / elapsed

            upload = (
                current.bytes_sent - self.last_network.bytes_sent
            ) / elapsed

            self.download_card.set_value(
                f"{format_bytes(download)}/s"
            )

            self.upload_card.set_value(
                f"{format_bytes(upload)}/s"
            )

            self.last_network = current
            self.last_network_time = now

        except Exception as error:
            logger.log(
                f"Network monitoring error: {error}",
                "ERROR"
            )

    def update_uptime(self):
        try:
            uptime = int(
                time.time() - psutil.boot_time()
            )

            days, remainder = divmod(uptime, 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes, _ = divmod(remainder, 60)

            self.uptime_card.set_value(
                f"{days}d {hours}h {minutes}m"
            )

        except Exception:
            self.uptime_card.set_value("N/A")

    # --------------------------------------------------------
    # LOGS
    # --------------------------------------------------------

    def show_logs(self):
        dialog = LogWindow(self)
        dialog.exec()

    # --------------------------------------------------------
    # STYLESHEET
    # --------------------------------------------------------

    def apply_styles(self):
        self.setStyleSheet("""
            QWidget {
                background-color: #101522;
                color: #edf2ff;
                font-family: "Segoe UI";
                font-size: 10pt;
            }

            QMainWindow {
                background-color: #101522;
            }

            #Sidebar {
                background-color: #151c2b;
                border-right: 1px solid #252e40;
            }

            #Logo {
                color: #ffffff;
                font-size: 25px;
                font-weight: 900;
                letter-spacing: 3px;
            }

            #LogoLarge {
                color: #6d9cff;
                font-size: 42px;
                font-weight: 900;
                letter-spacing: 5px;
            }

            #Version {
                color: #78859c;
                font-size: 9px;
                letter-spacing: 1px;
            }

            #NavButton {
                background-color: transparent;
                color: #9ba8bd;
                border: none;
                border-radius: 9px;
                padding: 12px 10px;
                text-align: left;
                font-size: 10pt;
            }

            #NavButton:hover {
                background-color: #222d42;
                color: white;
            }

            #NavButton:checked {
                background-color: #293e65;
                color: #78a8ff;
                font-weight: bold;
                border-left: 3px solid #5b91ff;
            }

            #OnlineStatus {
                color: #57d6a0;
                font-size: 9pt;
                padding: 7px;
            }

            #PageTitle {
                font-size: 24px;
                font-weight: bold;
                color: #f3f6ff;
            }

            #Clock {
                color: #8996ad;
                font-size: 10pt;
            }

            #Subtitle {
                color: #8997ae;
                font-size: 11pt;
                padding-bottom: 3px;
            }

            #Panel, #StatCard {
                background-color: #192235;
                border: 1px solid #29364d;
                border-radius: 13px;
            }

            #SectionTitle {
                color: #e8efff;
                font-size: 11pt;
                font-weight: bold;
            }

            #CardTitle {
                color: #91a0b8;
                font-size: 9pt;
                font-weight: bold;
                letter-spacing: 1px;
            }

            #CardValue {
                color: #f4f7ff;
                font-size: 23px;
                font-weight: bold;
            }

            #CardSubtitle, #Muted {
                color: #8492aa;
                font-size: 9pt;
            }

            #InfoValue {
                color: #e5ecfa;
                font-size: 10pt;
            }

            #BigValue {
                color: #78a8ff;
                font-size: 27px;
                font-weight: bold;
            }

            #AboutText {
                color: #aab6cb;
                font-size: 12pt;
                line-height: 1.5;
            }

            QPushButton {
                background-color: #293d61;
                color: #edf3ff;
                border: 1px solid #3b527a;
                border-radius: 8px;
                padding: 10px 15px;
                font-weight: 600;
            }

            QPushButton:hover {
                background-color: #365486;
                border-color: #628fe0;
            }

            QPushButton:pressed {
                background-color: #20324f;
            }

            QPushButton:disabled {
                background-color: #1c263b;
                color: #5e6d87;
                border-color: #26324a;
            }

            #DangerButton {
                background-color: #6d303b;
                border-color: #934553;
            }

            #DangerButton:hover {
                background-color: #8b3948;
            }

            QCheckBox {
                color: #edf2ff;
                spacing: 10px;
                background: transparent;
            }

            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1px solid #3b527a;
                background-color: #101522;
            }

            QCheckBox::indicator:checked {
                background-color: #4f8cff;
                border-color: #78a8ff;
            }

            QProgressBar {
                background-color: #273248;
                border: none;
                border-radius: 5px;
                height: 10px;
                text-align: center;
            }

            QProgressBar::chunk {
                background-color: #5d91ff;
                border-radius: 5px;
            }

            QLineEdit {
                background-color: #192235;
                color: #edf2ff;
                border: 1px solid #34435c;
                border-radius: 8px;
                padding: 10px;
                selection-background-color: #426fba;
            }

            QTableWidget {
                background-color: #192235;
                alternate-background-color: #202b40;
                border: 1px solid #2c3a52;
                border-radius: 9px;
                gridline-color: #2b3850;
                selection-background-color: #345487;
                selection-color: white;
            }

            QHeaderView::section {
                background-color: #222e43;
                color: #b9c8df;
                border: none;
                padding: 10px;
                font-weight: bold;
            }

            QScrollArea {
                border: none;
                background: transparent;
            }

            QStatusBar {
                background-color: #151c2b;
                color: #8997ad;
                border-top: 1px solid #28344a;
            }

            QDialog {
                background-color: #151c2b;
            }

            QPlainTextEdit {
                background-color: #0e1420;
                color: #c7d5ed;
                border: 1px solid #303d54;
                border-radius: 8px;
                padding: 8px;
                font-family: Consolas;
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