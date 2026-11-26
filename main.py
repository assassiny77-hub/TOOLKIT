
import customtkinter as ctk
import psutil
import platform
import time

# =========================
# PC TOOLKIT - VERSION 1.0
# =========================

ctk.set_appearance_mode("dark")

BG = "#0B0F17"
SIDEBAR = "#101722"
CARD = "#151E2C"
CARD2 = "#192536"
BLUE = "#3985FF"
CYAN = "#27C5D9"
PURPLE = "#A47BFF"
GREEN = "#35C98A"
WHITE = "#F1F5FC"
GRAY = "#8996AA"

app = ctk.CTk()
app.title("PC Toolkit")
app.geometry("1200x760")
app.minsize(950, 650)
app.configure(fg_color=BG)

# Main layout
app.grid_columnconfigure(1, weight=1)
app.grid_rowconfigure(0, weight=1)

# =========================
# SIDEBAR
# =========================

sidebar = ctk.CTkFrame(
    app, width=225, fg_color=SIDEBAR, corner_radius=0
)
sidebar.grid(row=0, column=0, sticky="nsew")
sidebar.grid_propagate(False)

logo = ctk.CTkFrame(sidebar, fg_color="transparent")
logo.pack(fill="x", padx=24, pady=(32, 35))

ctk.CTkLabel(
    logo, text="PC", text_color=BLUE,
    font=("Segoe UI", 30, "bold")
).pack(side="left")

ctk.CTkLabel(
    logo, text=" TOOLKIT",
    text_color=WHITE, font=("Segoe UI", 20, "bold")
).pack(side="left", pady=(6, 0))

ctk.CTkLabel(
    sidebar, text="MAIN MENU",
    text_color=GRAY, font=("Segoe UI", 11, "bold")
).pack(anchor="w", padx=25, pady=(0, 12))

# =========================
# CONTENT
# =========================

content = ctk.CTkFrame(app, fg_color=BG, corner_radius=0)
content.grid(row=0, column=1, sticky="nsew", padx=32, pady=28)

content.grid_columnconfigure(0, weight=1)
content.grid_rowconfigure(1, weight=1)

header = ctk.CTkFrame(content, fg_color="transparent")
header.grid(row=0, column=0, sticky="ew", pady=(0, 25))

header.grid_columnconfigure(0, weight=1)

page_title = ctk.CTkLabel(
    header, text="Dashboard",
    font=("Segoe UI", 29, "bold"), text_color=WHITE
)
page_title.grid(row=0, column=0, sticky="w")

subtitle = ctk.CTkLabel(
    header, text="Monitor your system performance in real time",
    font=("Segoe UI", 12), text_color=GRAY
)
subtitle.grid(row=1, column=0, sticky="w", pady=(5, 0))

status = ctk.CTkLabel(
    header, text="● SYSTEM ONLINE",
    text_color=GREEN, font=("Segoe UI", 11, "bold")
)
status.grid(row=0, column=1, rowspan=2, padx=10)

# =========================
# PAGE CONTAINER
# =========================

page_container = ctk.CTkFrame(content, fg_color="transparent")
page_container.grid(row=1, column=0, sticky="nsew")

page_container.grid_columnconfigure(0, weight=1)
page_container.grid_rowconfigure(0, weight=1)

pages = {}

for name in ["Dashboard", "Hardware", "Storage", "Settings"]:
    page = ctk.CTkFrame(page_container, fg_color="transparent")
    page.grid(row=0, column=0, sticky="nsew")
    pages[name] = page

# =========================
# NAVIGATION
# =========================

nav_buttons = {}

def show_page(name):
    for page in pages.values():
        page.grid_remove()

    pages[name].grid()

    page_title.configure(text=name)

    descriptions = {
        "Dashboard": "Monitor your system performance in real time",
        "Hardware": "Explore your computer hardware",
        "Storage": "Manage and monitor your disk space",
        "Settings": "Customize your PC Toolkit experience"
    }

    subtitle.configure(text=descriptions[name])

    for button_name, button in nav_buttons.items():
        button.configure(
            fg_color=CARD if button_name == name else "transparent",
            text_color=BLUE if button_name == name else GRAY
        )

for name in pages:
    button = ctk.CTkButton(
        sidebar,
        text="   " + name,
        height=47,
        corner_radius=10,
        anchor="w",
        font=("Segoe UI", 14, "bold"),
        fg_color="transparent",
        hover_color=CARD,
        text_color=GRAY,
        command=lambda n=name: show_page(n)
    )

    button.pack(fill="x", padx=13, pady=4)
    nav_buttons[name] = button

ctk.CTkLabel(
    sidebar,
    text="VERSION 1.0.0",
    text_color=GRAY,
    font=("Segoe UI", 10)
).pack(side="bottom", pady=25)

# =========================
# CARD CREATOR
# =========================

def make_card(parent, title, color):
    card = ctk.CTkFrame(
        parent, fg_color=CARD, corner_radius=16
    )

    ctk.CTkLabel(
        card, text=title,
        text_color=GRAY,
        font=("Segoe UI", 12, "bold")
    ).pack(anchor="w", padx=20, pady=(18, 5))

    value = ctk.CTkLabel(
        card, text="--",
        text_color=WHITE,
        font=("Segoe UI", 31, "bold")
    )
    value.pack(anchor="w", padx=20)

    detail = ctk.CTkLabel(
        card, text="Waiting for data...",
        text_color=GRAY,
        font=("Segoe UI", 11)
    )
    detail.pack(anchor="w", padx=20, pady=(2, 12))

    bar = ctk.CTkProgressBar(
        card, height=8,
        progress_color=color,
        fg_color="#263246",
        corner_radius=10
    )
    bar.pack(fill="x", padx=20, pady=(0, 20))
    bar.set(0)

    return card, value, detail, bar

# =========================
# DASHBOARD
# =========================

dashboard = pages["Dashboard"]

dashboard.grid_columnconfigure((0, 1), weight=1)
dashboard.grid_rowconfigure((0, 1), weight=1)

cpu_card, cpu_value, cpu_detail, cpu_bar = make_card(
    dashboard, "PROCESSOR USAGE", BLUE
)
cpu_card.grid(row=0, column=0, padx=7, pady=7, sticky="nsew")

ram_card, ram_value, ram_detail, ram_bar = make_card(
    dashboard, "MEMORY USAGE", PURPLE
)
ram_card.grid(row=0, column=1, padx=7, pady=7, sticky="nsew")

disk_card, disk_value, disk_detail, disk_bar = make_card(
    dashboard, "DISK USAGE", CYAN
)
disk_card.grid(row=1, column=0, padx=7, pady=7, sticky="nsew")

network_card, network_value, network_detail, network_bar = make_card(
    dashboard, "NETWORK DOWNLOAD", GREEN
)
network_card.grid(row=1, column=1, padx=7, pady=7, sticky="nsew")

# =========================
# HARDWARE PAGE
# =========================

hardware = pages["Hardware"]

hardware.grid_columnconfigure(0, weight=1)

hardware_card = ctk.CTkFrame(
    hardware, fg_color=CARD, corner_radius=16
)
hardware_card.pack(fill="x", padx=7, pady=7)

ctk.CTkLabel(
    hardware_card, text="SYSTEM INFORMATION",
    text_color=BLUE,
    font=("Segoe UI", 14, "bold")
).pack(anchor="w", padx=22, pady=(20, 12))

hardware_info = ctk.CTkLabel(
    hardware_card, text="Loading...",
    text_color=WHITE,
    font=("Segoe UI", 14),
    justify="left"
)
hardware_info.pack(anchor="w", padx=22, pady=(0, 22))

# =========================
# STORAGE PAGE
# =========================

storage = pages["Storage"]

storage_card = ctk.CTkFrame(
    storage, fg_color=CARD, corner_radius=16
)
storage_card.pack(fill="x", padx=7, pady=7)

ctk.CTkLabel(
    storage_card, text="DISK INFORMATION",
    text_color=CYAN,
    font=("Segoe UI", 14, "bold")
).pack(anchor="w", padx=22, pady=(20, 12))

storage_info = ctk.CTkLabel(
    storage_card, text="Loading...",
    text_color=WHITE,
    font=("Segoe UI", 14),
    justify="left"
)
storage_info.pack(anchor="w", padx=22, pady=(0, 22))

# =========================
# SETTINGS PAGE
# =========================

settings = pages["Settings"]

settings_card = ctk.CTkFrame(
    settings, fg_color=CARD, corner_radius=16
)
settings_card.pack(fill="x", padx=7, pady=7)

ctk.CTkLabel(
    settings_card, text="APPEARANCE",
    text_color=BLUE,
    font=("Segoe UI", 14, "bold")
).pack(anchor="w", padx=22, pady=(20, 10))

def change_theme(value):
    ctk.set_appearance_mode(value)

theme = ctk.CTkOptionMenu(
    settings_card,
    values=["Dark", "Light", "System"],
    command=change_theme,
    fg_color=BLUE,
    button_color=BLUE
)
theme.pack(anchor="w", padx=22, pady=(0, 22))

# =========================
# SYSTEM INFORMATION
# =========================

cpu_name = platform.processor() or platform.machine()
cores = psutil.cpu_count(logical=False)
threads = psutil.cpu_count(logical=True)

hardware_info.configure(
    text=(
        f"Processor: {cpu_name}\n\n"
        f"Physical cores: {cores}\n"
        f"Logical threads: {threads}\n\n"
        f"Total RAM: {psutil.virtual_memory().total / (1024**3):.1f} GB\n\n"
        f"Operating system: {platform.system()} {platform.release()}"
    )
)

# =========================
# LIVE MONITORING
# =========================

previous_net = psutil.net_io_counters()
previous_time = time.monotonic()

def update_stats():
    global previous_net, previous_time

    cpu = psutil.cpu_percent(interval=None)
    ram = psutil.virtual_memory()

    cpu_value.configure(text=f"{cpu:.1f}%")
    cpu_detail.configure(text="Current processor load")
    cpu_bar.set(cpu / 100)

    ram_value.configure(text=f"{ram.percent:.1f}%")
    ram_detail.configure(
        text=f"{ram.used / (1024**3):.1f} GB used / "
             f"{ram.total / (1024**3):.1f} GB"
    )
    ram_bar.set(ram.percent / 100)

    try:
        disk = psutil.disk_usage("C:\\")
        disk_value.configure(text=f"{disk.percent:.1f}%")
        disk_detail.configure(
            text=f"{disk.used / (1024**3):.1f} GB used / "
                 f"{disk.total / (1024**3):.1f} GB"
        )
        disk_bar.set(disk.percent / 100)

        storage_info.configure(
            text=(
                f"Drive C:\\\n\n"
                f"Total capacity: {disk.total / (1024**3):.1f} GB\n"
                f"Used space: {disk.used / (1024**3):.1f} GB\n"
                f"Free space: {disk.free / (1024**3):.1f} GB\n"
                f"Usage: {disk.percent:.1f}%"
            )
        )
    except Exception:
        disk_value.configure(text="Unavailable")

    current_net = psutil.net_io_counters()
    current_time = time.monotonic()
    elapsed = max(current_time - previous_time, 0.001)

    download = max(0, current_net.bytes_recv - previous_net.bytes_recv)
    speed = download / elapsed / (1024**2)

    network_value.configure(text=f"{speed:.2f} MB/s")
    network_detail.configure(text="Current download speed")

    network_bar.set(min(speed / 100, 1))

    previous_net = current_net
    previous_time = current_time

    app.after(1000, update_stats)

# Start application
show_page("Dashboard")
psutil.cpu_percent(interval=None)
app.after(1000, update_stats)

app.mainloop()
